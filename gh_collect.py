"""Collect the normalized core input from GitHub (the github/ layer).

Every failure, truncation or budget stop shows up as complete: false or
pulls_mapped: false, so the core reports UNKNOWN instead of a clean result.
Error labels are built only from fixed text and integers, never from data
returned by GitHub.
"""

import re
from datetime import datetime, timedelta, timezone

import gh_normalize as norm
from gh_client import parse_link_next

MAX_CHANGES = 2000
MAX_COMPARE_COMMITS = 250
PR_COMMIT_CAP = 250  # GET pulls/{n}/commits never returns more than this
MAX_LIST = 3000
SUITE_DAYS = 28  # rule suites look back at most one month; be conservative
DEFAULT_AGENT_LOGINS = ["Copilot", "copilot-swe-agent", "copilot-swe-agent[bot]"]
_SHA = re.compile(r"^(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})$")
_ZERO = re.compile(r"^0+$")
_EVALUATED = ("push", "pr_merge", "merge_queue_merge")


def _instant(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.utcoffset() is not None else None


def _iso(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _in(login, logins):
    return isinstance(login, str) and login.casefold() in [entry.casefold() for entry in logins]


def suite_period(days):
    if days <= 1:
        return "day"
    if days <= 7:
        return "week"
    return "month"


class Collector:
    def __init__(self, client, owner, name, config, suites_client=None):
        self.client = client
        self.suites_client = suites_client
        self.owner = owner
        self.name = name
        self.config = config
        self.notes = []
        self.default_branch = None
        self._pulls = {}  # number -> Pull dict, or None when fetching failed

        self.pulls_failed = False

    def _repo_path(self, *parts):
        return "/".join(["repos", self.owner, self.name] + [str(p) for p in parts])

    def _note(self, text):
        if text not in self.notes:
            self.notes.append(text)

    # ---- pull requests -------------------------------------------------

    def _load_pull(self, number):
        if number in self._pulls:
            return self._pulls[number]
        client = self.client
        label = "pull " + str(number)
        data = client.get(self._repo_path("pulls", number), what=label)
        if not isinstance(data, dict) or norm._int(data.get("number")) != number:
            self._pulls[number] = None
            self.pulls_failed = True
            return None
        pull = norm.pull(data)
        author = pull["author"] or {}
        strict = author.get("type") == "Bot" or _in(author.get("login"), self.config["agent_logins"])

        raw, complete = client.paginate(self._repo_path("pulls", number, "commits"), {"per_page": 100},
                                        label + " commits", PR_COMMIT_CAP)
        if len(raw) >= PR_COMMIT_CAP:
            complete = False
        commits = []
        unmapped = 0
        unknown_authors = 0
        for item in raw:
            entry, missing = norm.commit(item)
            commits.append(entry)
            unmapped += missing
            if entry["author"] is None or entry["author"]["login"] is None:
                unknown_authors += 1
        if strict and unmapped:
            # Bot and agent rules read co-authors; an address we cannot map to a
            # login is missing information there.
            complete = False
            self._note("pull " + str(number) + ": co-author without a GitHub noreply address")
        if strict and unknown_authors:
            # The same rules read commit authors; a commit not linked to an account
            # could be the approver's.
            complete = False
            self._note("pull " + str(number) + ": commit author not linked to a GitHub account")
        pull["commits"] = {"complete": complete, "items": commits}

        raw, complete = client.paginate(self._repo_path("pulls", number, "reviews"), {"per_page": 100},
                                        label + " reviews", MAX_LIST)
        dismissed = {}
        if any(isinstance(r, dict) and isinstance(r.get("state"), str) and r["state"].upper() == "DISMISSED"
               for r in raw):
            events, events_ok = client.paginate(self._repo_path("issues", number, "events"), {"per_page": 100},
                                                label + " events", MAX_LIST)
            dismissed = norm.dismissals(events)
            complete = complete and events_ok
        pull["reviews"] = {"complete": complete, "items": [norm.review(r, dismissed) for r in raw]}
        self._pulls[number] = pull
        return pull

    # ---- change -> pull numbers ---------------------------------------

    def _landed(self, before, after, label):
        """Return the landed commit SHAs (lower case, oldest first), or None if unknown."""
        client = self.client
        url = client.url(self._repo_path("compare", before + "..." + after), {"per_page": 100})
        data, headers = client.get_url(url, label + " compare")
        if not isinstance(data, dict):
            return None
        status = data.get("status")
        total = norm._int(data.get("total_commits"))
        if status == "identical":
            return []
        if status != "ahead" or total is None or total > MAX_COMPARE_COMMITS:
            if total is not None and total > MAX_COMPARE_COMMITS:
                client._note(label + " compare", "more than " + str(MAX_COMPARE_COMMITS) + " commits")
            return None
        shas = []
        while True:
            page = data.get("commits") if isinstance(data, dict) else None
            if not isinstance(page, list):
                return None
            for item in page:
                sha = norm._str(item.get("sha")) if isinstance(item, dict) else None
                if sha is None or not _SHA.match(sha):
                    return None
                shas.append(sha.lower())
            nxt = parse_link_next((headers or {}).get("link"))
            if nxt is None:
                break
            data, headers = client.get_url(nxt, label + " compare")
            if data is None:
                return None
        if len(shas) != total or len(set(shas)) != total:
            return None
        return shas

    def _map_change(self, change, label):
        """Fill pull_numbers and pulls_mapped for one change of an evaluated kind."""
        before, after = change["before"], change["after"]
        if before is None or after is None or not _SHA.match(before) or not _SHA.match(after) or _ZERO.match(before):
            return
        landed = self._landed(before, after, label)
        if landed is None:
            return
        numbers = set()
        # A pull request merge must account for every commit it landed (A3): a commit that maps
        # to no merged pull request on the default branch leaves the change unmapped (UNKNOWN),
        # so it can never be judged only by its other commits' reviews. A direct push's own
        # commits have no pull request by definition.
        strict = change.get("kind") in ("pr_merge", "merge_queue_merge")
        # Every landed commit is looked up: a stacked pull request that GitHub
        # marked merged shares commits with the one that was merged on purpose.
        for sha in reversed(landed):
            found, ok = self.client.paginate(self._repo_path("commits", sha, "pulls"), {},
                                             label + " commit pulls", 100)
            if not ok:
                return
            mapped_here = False
            for item in found:
                if not isinstance(item, dict):
                    return
                base = item.get("base") if isinstance(item.get("base"), dict) else {}
                if base.get("ref") != self.default_branch or norm._str(item.get("merged_at")) is None:
                    continue
                number = norm._int(item.get("number"))
                if number is None:
                    return
                numbers.add(number)
                mapped_here = True
                self._load_pull(number)
            if strict and not mapped_here:
                self._note(label + ": a landed commit belongs to no merged pull request")
                return
        change["pull_numbers"] = sorted(numbers)
        change["pulls_mapped"] = True

    # ---- whole document -------------------------------------------------

    def collect(self, days, now):
        since = now - timedelta(days=days)
        config = self.config
        doc = {
            "repo": {"owner": self.owner, "name": self.name, "default_branch": None},
            "window": {"days": days, "since": _iso(since), "until": _iso(now)},
            "changes": {"complete": False, "items": []},
            "pulls": {"complete": False, "items": []},
            "rule_suites": {"checked": False, "complete": False, "items": []},
            "config": {"allow_bots": list(config["allow_bots"]), "agent_logins": list(config["agent_logins"])},
        }
        repo = self.client.get(self._repo_path(), what="repository")
        branch = norm._str(repo.get("default_branch")) if isinstance(repo, dict) else None
        if branch is None:
            self._note("repository metadata unavailable; nothing evaluated")
            if self.suites_client is not None:
                doc["rule_suites"]["checked"] = True
            return doc
        self.default_branch = branch
        doc["repo"]["default_branch"] = branch

        def older(item):
            moment = _instant(item.get("timestamp")) if isinstance(item, dict) else None
            return moment is not None and moment < since

        raw, complete, stopped = self.client.paginate_until(
            self._repo_path("activity"), {"ref": "refs/heads/" + branch, "direction": "desc", "per_page": 100},
            "activity", MAX_CHANGES, older)
        if complete and not stopped:
            created = _instant(repo.get("created_at"))
            if created is None or created < since:
                # GitHub does not document how long activity is kept; reaching the end
                # without passing the window start may mean older history is gone.
                complete = False
                self._note("activity ended before the window start; older history may be missing")
        refs = ("refs/heads/" + branch, branch)
        if any(not isinstance(item, dict) or item.get("ref") not in refs for item in raw):
            complete = False
            self._note("activity returned changes of another branch")
            raw = [item for item in raw if isinstance(item, dict) and item.get("ref") in refs]
        moments = [_instant(item.get("timestamp")) for item in raw]
        known = [m for m in moments if m is not None]
        if any(later < earlier for earlier, later in zip(known[1:], known)):
            complete = False
            self._note("activity was not in time order")
        changes = [norm.change(item) for item in reversed(raw)]  # oldest first

        for position, change in enumerate(changes):
            label = "change " + str(position + 1)
            if change["kind"] == "force_push":
                change["pulls_mapped"] = True
            elif change["kind"] in _EVALUATED:
                self._map_change(change, label)
        doc["changes"] = {"complete": complete, "items": changes}

        loaded = [self._pulls[n] for n in sorted(self._pulls) if self._pulls[n] is not None]
        doc["pulls"] = {"complete": not self.pulls_failed, "items": loaded}

        if self.suites_client is not None:
            raw, ok = self.suites_client.paginate(
                self._repo_path("rulesets", "rule-suites"),
                {"ref": "refs/heads/" + branch, "time_period": suite_period(days), "rule_suite_result": "bypass",
                 "per_page": 100},
                "rule suites", MAX_LIST)
            if days > SUITE_DAYS:
                ok = False
                self._note("admin bypasses can be checked only for the last " + str(SUITE_DAYS)
                           + " days; bypass data for this window is incomplete")
            doc["rule_suites"] = {"checked": True, "complete": ok, "items": [norm.rule_suite(s) for s in raw]}
        return doc


def empty_doc(owner, name, days, now, config, suites_checked):
    """A document that says nothing was read: every collection incomplete."""
    since = now - timedelta(days=days)
    return {
        "repo": {"owner": owner, "name": name, "default_branch": None},
        "window": {"days": days, "since": _iso(since), "until": _iso(now)},
        "changes": {"complete": False, "items": []},
        "pulls": {"complete": False, "items": []},
        "rule_suites": {"checked": bool(suites_checked), "complete": False, "items": []},
        "config": {"allow_bots": list(config["allow_bots"]), "agent_logins": list(config["agent_logins"])},
    }


def parse_logins(text, default):
    """Split an input on commas, whitespace and newlines; empty input gives default."""
    if not isinstance(text, str):
        return list(default)
    logins = [part for part in re.split(r"[\s,]+", text) if part]
    return logins if logins else list(default)


def now_utc():
    return datetime.now(timezone.utc)
