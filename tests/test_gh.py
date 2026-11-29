"""Offline tests for the github/ layer (gh_client, gh_normalize, gh_collect, main).

Run from the repository root: python3 -m unittest tests.test_gh
"""

import json
import os
import sys
import unittest
import urllib.parse
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import gh_client  # noqa: E402
import gh_collect  # noqa: E402
import gh_normalize as norm  # noqa: E402
import main  # noqa: E402
from mt_findings import build_findings  # noqa: E402

API = "https://api.github.com"
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)
TOKEN = "ghs_SECRETSECRETSECRET"
R = "/repos/acme/widget"


def sha(n):
    return format(n, "040x")


def user(login, uid, kind="User"):
    return {"login": login, "id": uid, "type": kind}


ALICE = user("alice", 1)
BOB = user("bob", 2)
CAROL = user("carol", 3)
DEPENDABOT = user("dependabot[bot]", 49699333, "Bot")
COPILOT = user("Copilot", 198982749, "Bot")


class FakeGitHub:
    """Routes GET URLs to canned responses. A route value is a list of pages or (status, body)."""

    def __init__(self):
        self.routes = {}
        self.calls = []
        self.seen_headers = []

    def add(self, path, body, status=200, query=None):
        self.routes[(path, query)] = (status, body)

    def pages(self, path, pages):
        for index, page in enumerate(pages):
            self.routes[(path, "page=" + str(index + 1) if index else None)] = (200, page)
        self.routes[(path, "__pages__")] = len(pages)

    def __call__(self, url, headers):
        self.calls.append(url)
        self.seen_headers.append(dict(headers))
        parts = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(parts.query))
        page = int(query.get("page", "1"))
        key = (parts.path, "page=" + str(page) if page > 1 else None)
        if key not in self.routes:
            key = (parts.path, None)
        if key not in self.routes:
            return 404, {}, b'{"message":"Not Found"}'
        status, body = self.routes[key]
        out = {}
        total = self.routes.get((parts.path, "__pages__"))
        if total and page < total:
            query["page"] = str(page + 1)
            out["link"] = '<' + API + parts.path + "?" + urllib.parse.urlencode(query) + '>; rel="next"'
        return status, out, json.dumps(body).encode()


def activity(aid, kind, before, after, actor, at):
    return {"id": aid, "activity_type": kind, "before": before, "after": after, "actor": actor,
            "timestamp": at, "ref": "refs/heads/main"}


def merged_pull(number, author, head, merged_at="2026-11-25T10:00:00Z", assignees=(), base="main"):
    return {"number": number, "title": "PR " + str(number), "user": author, "head": {"sha": head},
            "merged_at": merged_at, "merged_by": ALICE, "assignees": list(assignees), "base": {"ref": base}}


def review(rid, who, state, commit, at="2026-11-25T09:00:00Z"):
    return {"id": rid, "user": who, "state": state, "commit_id": commit, "submitted_at": at}


def base_repo(fake, created="2020-01-01T00:00:00Z"):
    fake.add(R, {"default_branch": "main", "created_at": created})


def add_merge(fake, number, author, landed, head, reviews, commits=None, events=None, assignees=()):
    """One PR whose commits `landed` land on main; landed[-1] is the merge/squash commit."""
    for item in landed:
        fake.add(R + "/commits/" + item + "/pulls", [merged_pull(number, author, head, assignees=assignees)])
    fake.add(R + "/pulls/" + str(number), merged_pull(number, author, head, assignees=assignees))
    fake.add(R + "/pulls/" + str(number) + "/commits",
             commits if commits is not None else [{"sha": head, "author": author, "commit": {"message": "x"}}])
    fake.add(R + "/pulls/" + str(number) + "/reviews", reviews)
    if events is not None:
        fake.add(R + "/issues/" + str(number) + "/events", events)


def compare(fake, before, after, landed, status="ahead"):
    fake.add(R + "/compare/" + before + "..." + after,
             {"status": status, "total_commits": len(landed), "commits": [{"sha": s} for s in landed]})


def run_collect(fake, days=7, config=None, suites_fake=None, budget=900):
    client = gh_client.Client(API, TOKEN, budget, fetch=fake, sleep=lambda s: None)
    suites = gh_client.Client(API, "bypass", 100, fetch=suites_fake, sleep=lambda s: None) if suites_fake else None
    config = config or {"allow_bots": [], "agent_logins": list(gh_collect.DEFAULT_AGENT_LOGINS)}
    collector = gh_collect.Collector(client, "acme", "widget", config, suites)
    doc = collector.collect(days, NOW)
    return doc, build_findings(doc), collector, client


OLD = activity(1, "push", sha(1), sha(2), ALICE, "2026-11-01T00:00:00Z")


class ClientTests(unittest.TestCase):
    def test_link_next(self):
        value = '<https://api.github.com/x?page=2>; rel="next", <https://api.github.com/x?page=5>; rel="last"'
        self.assertEqual(gh_client.parse_link_next(value), "https://api.github.com/x?page=2")
        self.assertIsNone(gh_client.parse_link_next('<https://api.github.com/x?page=1>; rel="prev"'))
        self.assertIsNone(gh_client.parse_link_next(None))

    def test_rejects_non_https(self):
        with self.assertRaises(ValueError):
            gh_client.Client("http://api.github.com", TOKEN, 10)

    def test_refuses_foreign_next_page(self):
        def fetch(url, headers):
            return 200, {"link": '<https://evil.example/x?page=2>; rel="next"'}, b"[1]"
        client = gh_client.Client(API, TOKEN, 10, fetch=fetch)
        items, complete = client.paginate("repos/a/b/pulls", None, "x", 100)
        self.assertEqual((items, complete), ([1], False))
        self.assertEqual(client.used, 1)

    def test_refuses_foreign_url_and_same_host_other_scheme(self):
        calls = []
        client = gh_client.Client(API, TOKEN, 10, fetch=lambda u, h: calls.append(u))
        self.assertEqual(client.get_url("https://api.github.com.evil.example/x", "x"), (None, None))
        self.assertEqual(client.get_url("http://api.github.com/x", "x"), (None, None))
        self.assertEqual(calls, [])

    def test_ghes_path_prefix(self):
        client = gh_client.Client("https://ghe.example/api/v3", TOKEN, 10, fetch=lambda u, h: (200, {}, b"{}"))
        self.assertEqual(client.get_url("https://ghe.example/api/v3/repos/a/b", "x")[0], {})
        self.assertEqual(client.get_url("https://ghe.example/other", "x"), (None, None))

    def test_redirect_handler_refuses(self):
        self.assertIsNone(gh_client._NoRedirect().redirect_request(None, None, 301, "", {}, "https://x"))

    def test_budget(self):
        client = gh_client.Client(API, TOKEN, 2, fetch=lambda u, h: (200, {}, b"{}"))
        self.assertEqual(client.get("a"), {})
        self.assertEqual(client.get("b"), {})
        self.assertIsNone(client.get("c"))
        self.assertIn("c: request budget exhausted", client.errors)

    def test_rate_limit_retries_once_with_short_wait(self):
        answers = [(403, {"retry-after": "5"}, b"{}"), (200, {}, b'{"ok": 1}')]
        slept = []
        client = gh_client.Client(API, TOKEN, 10, fetch=lambda u, h: answers.pop(0), sleep=slept.append)
        self.assertEqual(client.get("x"), {"ok": 1})
        self.assertEqual(slept, [5])

    def test_rate_limit_long_wait_fails(self):
        slept = []
        client = gh_client.Client(API, TOKEN, 10, fetch=lambda u, h: (429, {"retry-after": "3600"}, b"{}"),
                                  sleep=slept.append)
        self.assertIsNone(client.get("x"))
        self.assertEqual(slept, [])

    def test_rate_limit_second_failure_is_final(self):
        slept = []
        client = gh_client.Client(API, TOKEN, 10, fetch=lambda u, h: (403, {"retry-after": "1"}, b"{}"),
                                  sleep=slept.append)
        self.assertIsNone(client.get("x"))
        self.assertEqual((slept, client.used), ([1], 2))

    def test_errors_never_hold_token_or_body(self):
        client = gh_client.Client(API, TOKEN, 10, fetch=lambda u, h: (500, {}, TOKEN.encode()))
        client.get("x")
        self.assertNotIn(TOKEN, " ".join(client.errors))

    def test_headers_and_quoting(self):
        fake = FakeGitHub()
        client = gh_client.Client(API, TOKEN, 10, fetch=fake)
        client.get("repos/a/b/commits/../x")
        self.assertEqual(fake.seen_headers[0]["Authorization"], "Bearer " + TOKEN)
        self.assertNotIn("/../", fake.calls[0])

    def test_large_and_bad_bodies(self):
        client = gh_client.Client(API, TOKEN, 10, fetch=lambda u, h: (200, {}, b"x" * (gh_client.MAX_BODY + 1)))
        self.assertIsNone(client.get("x"))
        client = gh_client.Client(API, TOKEN, 10, fetch=lambda u, h: (200, {}, b"\xff"))
        self.assertIsNone(client.get("x"))

    def test_network_exception(self):
        def boom(url, headers):
            raise OSError("down")
        client = gh_client.Client(API, TOKEN, 10, fetch=boom)
        self.assertIsNone(client.get("x"))


class NormalizeTests(unittest.TestCase):
    def test_actor(self):
        self.assertIsNone(norm.actor({"login": "ghost", "id": 10137, "type": "User"}))
        self.assertIsNone(norm.actor(None))
        self.assertEqual(norm.actor({"login": "m", "id": True, "type": "Mannequin"}),
                         {"login": "m", "id": None, "type": None})

    def test_co_authors(self):
        message = ("Fix\n\nCo-authored-by: Bob <2+bob@users.noreply.github.com>\n"
                   "co-authored-by: B <BOB@users.noreply.github.com>\n"
                   "Co-authored-by: D <49699333+dependabot[bot]@users.noreply.github.com>\n"
                   "Co-authored-by: Eve <eve@example.com>\n"
                   "Not a trailer Co-authored-by: X <x@users.noreply.github.com>\n")
        self.assertEqual(norm.co_authors(message), (["bob", "dependabot[bot]"], 1))
        self.assertEqual(norm.co_authors(None), ([], 0))
        self.assertEqual(norm.co_authors("Co-authored-by: a <a-@users.noreply.github.com>"), ([], 1))

    def test_dismissed_review(self):
        events = [{"event": "review_dismissed",
                   "dismissed_review": {"state": "approved", "review_id": 7, "dismissal_commit_id": sha(9)}},
                  {"event": "labeled"}]
        found = norm.dismissals(events)
        self.assertEqual(found, {7: ("APPROVED", sha(9))})
        out = norm.review(review(7, BOB, "DISMISSED", sha(3)), found)
        self.assertEqual((out["dismissed_state"], out["dismissal_commit_id"]), ("APPROVED", sha(9)))
        out = norm.review(review(7, BOB, "APPROVED", sha(3)), found)
        self.assertIsNone(out["dismissed_state"])

    def test_review_state_and_missing(self):
        out = norm.review({"id": 1, "state": "weird", "user": None}, {})
        self.assertEqual((out["state"], out["user"], out["submitted_at"]), (None, None, None))

    def test_pull_with_deleted_assignee_is_incomplete(self):
        pull = norm.pull(merged_pull(5, ALICE, sha(5), assignees=[{"login": "ghost", "id": 10137, "type": "User"}]))
        self.assertEqual(pull["assignees"], {"complete": False, "items": []})

    def test_rule_suite(self):
        out = norm.rule_suite({"actor_id": 1, "actor_name": "alice", "after_sha": sha(2), "result": "bypass"})
        self.assertEqual(out["actor"], {"login": "alice", "id": 1, "type": None})
        self.assertIsNone(norm.rule_suite({"result": "maybe"})["result"])


class CollectTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeGitHub()
        base_repo(self.fake)

    def activity(self, *items):
        self.fake.add(R + "/activity", list(items) + [OLD])

    def result(self, output, change_id):
        return [r for r in output["results"] if r["change_id"] == change_id][0]

    def test_approved_squash_merge(self):
        self.activity(activity(10, "pr_merge", sha(2), sha(11), ALICE, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(11), [sha(11)])
        add_merge(self.fake, 5, ALICE, [sha(11)], sha(50), [review(1, BOB, "APPROVED", sha(50))])
        doc, out, _, _ = run_collect(self.fake)
        self.assertEqual(self.result(out, 10)["codes"], ["APPROVED", "BYPASS_NOT_CHECKED"])
        self.assertEqual(out["status"], "complete")
        self.assertEqual([c["id"] for c in doc["changes"]["items"]], [10])

    def test_stale_and_self_approval(self):
        self.activity(activity(10, "pr_merge", sha(2), sha(11), ALICE, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(11), [sha(11)])
        add_merge(self.fake, 5, ALICE, [sha(11)], sha(50),
                  [review(1, BOB, "APPROVED", sha(49)), review(2, ALICE, "APPROVED", sha(50))])
        _, out, _, _ = run_collect(self.fake)
        self.assertIn("STALE_APPROVAL", self.result(out, 10)["codes"])

    def test_dismissed_by_push_is_stale(self):
        self.activity(activity(10, "pr_merge", sha(2), sha(11), ALICE, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(11), [sha(11)])
        events = [{"event": "review_dismissed",
                   "dismissed_review": {"state": "approved", "review_id": 1, "dismissal_commit_id": sha(50)}}]
        add_merge(self.fake, 5, ALICE, [sha(11)], sha(50), [review(1, BOB, "DISMISSED", sha(49))], events=events)
        _, out, _, _ = run_collect(self.fake)
        self.assertIn("STALE_APPROVAL", self.result(out, 10)["codes"])

    def test_dismissal_events_failing_marks_reviews_incomplete(self):
        self.activity(activity(10, "pr_merge", sha(2), sha(11), ALICE, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(11), [sha(11)])
        add_merge(self.fake, 5, ALICE, [sha(11)], sha(50), [review(1, BOB, "DISMISSED", sha(49))])
        doc, out, _, _ = run_collect(self.fake)
        self.assertFalse(doc["pulls"]["items"][0]["reviews"]["complete"])
        self.assertEqual(out["status"], "incomplete")
        self.assertIn("UNKNOWN", self.result(out, 10)["codes"])

    def test_rebase_merge_maps_every_commit_with_few_requests(self):
        landed = [sha(21), sha(22), sha(23)]
        self.activity(activity(10, "pr_merge", sha(2), sha(23), ALICE, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(23), landed)
        commits = [{"sha": s, "author": ALICE, "commit": {"message": "x"}} for s in landed]
        add_merge(self.fake, 5, ALICE, landed, sha(23), [review(1, BOB, "APPROVED", sha(23))], commits=commits)
        doc, out, _, _ = run_collect(self.fake)
        self.assertEqual(self.result(out, 10)["pull_numbers"], [5])
        pulls_lookups = [u for u in self.fake.calls if u.endswith("/pulls?per_page=100") and "/commits/" in u]
        self.assertEqual(len(pulls_lookups), 3)

    def test_direct_push_without_pull(self):
        self.activity(activity(10, "push", sha(2), sha(12), BOB, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(12), [sha(12)])
        self.fake.add(R + "/commits/" + sha(12) + "/pulls", [])
        _, out, _, _ = run_collect(self.fake)
        self.assertEqual(self.result(out, 10)["codes"], ["BYPASS_NOT_CHECKED", "DIRECT_PUSH"])
        self.assertEqual(out["status"], "complete")

    def test_push_that_merges_an_open_pull_is_evaluated(self):
        self.activity(activity(10, "push", sha(2), sha(12), BOB, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(12), [sha(12)])
        add_merge(self.fake, 6, BOB, [sha(12)], sha(12), [])
        _, out, _, _ = run_collect(self.fake)
        result = self.result(out, 10)
        self.assertEqual(result["pull_numbers"], [6])
        self.assertIn("DIRECT_PUSH", result["codes"])
        self.assertIn("NO_APPROVAL", result["codes"])

    def test_unmerged_or_other_base_pulls_ignored(self):
        self.activity(activity(10, "push", sha(2), sha(12), BOB, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(12), [sha(12)])
        self.fake.add(R + "/commits/" + sha(12) + "/pulls",
                      [merged_pull(7, BOB, sha(12), merged_at=None), merged_pull(8, BOB, sha(12), base="dev")])
        _, out, _, _ = run_collect(self.fake)
        self.assertEqual(self.result(out, 10)["pull_numbers"], [])

    def test_force_push(self):
        self.activity(activity(10, "force_push", sha(2), sha(13), BOB, "2026-11-25T10:00:00Z"))
        _, out, _, _ = run_collect(self.fake)
        self.assertEqual(self.result(out, 10)["codes"], ["BYPASS_NOT_CHECKED", "FORCE_PUSH", "UNKNOWN"])

    def test_compare_failures_are_unknown(self):
        cases = [None, {"status": "diverged", "total_commits": 1, "commits": [{"sha": sha(14)}]},
                 {"status": "ahead", "total_commits": 300, "commits": []},
                 {"status": "ahead", "total_commits": 2, "commits": [{"sha": sha(14)}]},
                 {"status": "ahead", "total_commits": 1, "commits": [{"sha": "../../x"}]}]
        for body in cases:
            fake = FakeGitHub()
            base_repo(fake)
            fake.add(R + "/activity", [activity(10, "pr_merge", sha(2), sha(14), BOB, "2026-11-25T10:00:00Z"), OLD])
            if body is not None:
                fake.add(R + "/compare/" + sha(2) + "..." + sha(14), body)
            doc, out, _, _ = run_collect(fake)
            self.assertFalse(doc["changes"]["items"][0]["pulls_mapped"], body)
            self.assertIn("UNKNOWN", out["results"][0]["codes"])

    def test_bad_shas_never_reach_urls(self):
        self.activity(activity(10, "push", "../../../x", sha(14), BOB, "2026-11-25T10:00:00Z"),
                      activity(11, "push", "0" * 40, sha(15), BOB, "2026-11-25T11:00:00Z"))
        doc, out, _, _ = run_collect(self.fake)
        self.assertFalse(any("compare" in u for u in self.fake.calls))
        self.assertTrue(all("UNKNOWN" in r["codes"] for r in out["results"]))

    def test_pull_fetch_failure(self):
        self.activity(activity(10, "pr_merge", sha(2), sha(11), ALICE, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(11), [sha(11)])
        self.fake.add(R + "/commits/" + sha(11) + "/pulls", [merged_pull(5, ALICE, sha(50))])
        doc, out, _, _ = run_collect(self.fake)
        self.assertFalse(doc["pulls"]["complete"])
        self.assertIn("UNKNOWN", self.result(out, 10)["codes"])
        self.assertEqual(out["status"], "incomplete")

    def test_review_pagination(self):
        self.activity(activity(10, "pr_merge", sha(2), sha(11), ALICE, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(11), [sha(11)])
        add_merge(self.fake, 5, ALICE, [sha(11)], sha(50), [])
        self.fake.pages(R + "/pulls/5/reviews", [[review(1, BOB, "COMMENTED", sha(50))],
                                                  [review(2, CAROL, "APPROVED", sha(50))]])
        doc, out, _, _ = run_collect(self.fake)
        self.assertEqual(len(doc["pulls"]["items"][0]["reviews"]["items"]), 2)
        self.assertIn("APPROVED", self.result(out, 10)["codes"])

    def test_pr_commit_cap(self):
        self.activity(activity(10, "pr_merge", sha(2), sha(11), ALICE, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(11), [sha(11)])
        commits = [{"sha": sha(1000 + i), "author": ALICE, "commit": {"message": "x"}} for i in range(250)]
        add_merge(self.fake, 5, ALICE, [sha(11)], sha(50), [review(1, BOB, "APPROVED", sha(50))], commits=commits)
        doc, out, _, _ = run_collect(self.fake)
        self.assertFalse(doc["pulls"]["items"][0]["commits"]["complete"])
        self.assertEqual(out["status"], "incomplete")

    def test_window_stop_is_complete(self):
        self.activity(activity(10, "push", sha(2), sha(12), BOB, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(12), [sha(12)])
        self.fake.add(R + "/commits/" + sha(12) + "/pulls", [])
        doc, _, _, _ = run_collect(self.fake)
        self.assertTrue(doc["changes"]["complete"])
        self.assertEqual(doc["window"]["since"], "2026-11-19T12:00:00Z")

    def test_activity_running_out_on_old_repo_is_incomplete(self):
        self.fake.add(R + "/activity", [])
        doc, out, collector, _ = run_collect(self.fake)
        self.assertFalse(doc["changes"]["complete"])
        self.assertEqual(out["status"], "incomplete")
        self.assertTrue(collector.notes)

    def test_activity_running_out_on_new_repo_is_complete(self):
        fake = FakeGitHub()
        base_repo(fake, created="2026-11-24T00:00:00Z")
        fake.add(R + "/activity", [])
        doc, out, _, _ = run_collect(fake)
        self.assertTrue(doc["changes"]["complete"])
        self.assertEqual(out["status"], "complete")

    def test_activity_failure(self):
        doc, out, _, _ = run_collect(self.fake)
        self.assertFalse(doc["changes"]["complete"])
        self.assertEqual(out["status"], "incomplete")

    def test_repository_unavailable(self):
        fake = FakeGitHub()
        doc, out, collector, _ = run_collect(fake)
        self.assertEqual(out["status"], "incomplete")
        self.assertEqual(doc["changes"]["items"], [])

    def test_allowlisted_bot(self):
        config = {"allow_bots": ["dependabot[bot]"], "agent_logins": list(gh_collect.DEFAULT_AGENT_LOGINS)}
        self.activity(activity(10, "pr_merge", sha(2), sha(11), DEPENDABOT, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(11), [sha(11)])
        commits = [{"sha": sha(50), "author": DEPENDABOT, "commit": {"message": "bump"}}]
        add_merge(self.fake, 5, DEPENDABOT, [sha(11)], sha(50), [], commits=commits)
        _, out, _, _ = run_collect(self.fake, config=config)
        self.assertIn("ALLOWLISTED_BOT_MERGE", self.result(out, 10)["codes"])

    def test_bot_with_unmapped_co_author_is_not_allowlisted(self):
        config = {"allow_bots": ["dependabot[bot]"], "agent_logins": list(gh_collect.DEFAULT_AGENT_LOGINS)}
        self.activity(activity(10, "pr_merge", sha(2), sha(11), DEPENDABOT, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(11), [sha(11)])
        commits = [{"sha": sha(50), "author": DEPENDABOT,
                    "commit": {"message": "bump\n\nCo-authored-by: Eve <eve@example.com>"}}]
        add_merge(self.fake, 5, DEPENDABOT, [sha(11)], sha(50), [], commits=commits)
        doc, out, _, _ = run_collect(self.fake, config=config)
        self.assertFalse(doc["pulls"]["items"][0]["commits"]["complete"])
        self.assertIn("BOT_MERGE", self.result(out, 10)["codes"])
        self.assertNotIn("ALLOWLISTED_BOT_MERGE", self.result(out, 10)["codes"])

    def test_human_pull_ignores_unmapped_co_author(self):
        self.activity(activity(10, "pr_merge", sha(2), sha(11), ALICE, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(11), [sha(11)])
        commits = [{"sha": sha(50), "author": ALICE, "commit": {"message": "x\n\nCo-authored-by: E <e@example.com>"}}]
        add_merge(self.fake, 5, ALICE, [sha(11)], sha(50), [review(1, BOB, "APPROVED", sha(50))], commits=commits)
        doc, out, _, _ = run_collect(self.fake)
        self.assertTrue(doc["pulls"]["items"][0]["commits"]["complete"])
        self.assertEqual(out["status"], "complete")

    def test_agent_pull_self_approved(self):
        self.activity(activity(10, "pr_merge", sha(2), sha(11), BOB, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(11), [sha(11)])
        add_merge(self.fake, 5, COPILOT, [sha(11)], sha(50), [review(1, BOB, "APPROVED", sha(50))],
                  commits=[{"sha": sha(50), "author": COPILOT, "commit": {"message": "x"}}], assignees=[BOB])
        _, out, _, _ = run_collect(self.fake)
        self.assertIn("POSSIBLY_SELF_APPROVED", self.result(out, 10)["codes"])

    def test_rule_suites(self):
        self.activity(activity(10, "push", sha(2), sha(12), BOB, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(12), [sha(12)])
        self.fake.add(R + "/commits/" + sha(12) + "/pulls", [])
        suites = FakeGitHub()
        suites.add(R + "/rulesets/rule-suites", [{"after_sha": sha(12), "result": "bypass", "actor_name": "bob"}])
        doc, out, _, _ = run_collect(self.fake, suites_fake=suites)
        self.assertEqual(self.result(out, 10)["codes"], ["ADMIN_BYPASS", "DIRECT_PUSH"])
        self.assertEqual(out["status"], "complete")
        self.assertIn("rule_suite_result=bypass", suites.calls[0])
        self.assertIn("time_period=week", suites.calls[0])
        self.assertFalse(any("rule-suites" in u for u in self.fake.calls))

    def test_rule_suites_long_window_or_forbidden(self):
        self.activity(activity(10, "push", sha(2), sha(12), BOB, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(12), [sha(12)])
        self.fake.add(R + "/commits/" + sha(12) + "/pulls", [])
        suites = FakeGitHub()
        suites.add(R + "/rulesets/rule-suites", [])
        doc, out, _, _ = run_collect(self.fake, days=30, suites_fake=suites)
        self.assertEqual((doc["rule_suites"]["checked"], doc["rule_suites"]["complete"]), (True, False))
        self.assertEqual(out["status"], "incomplete")
        forbidden = FakeGitHub()
        forbidden.add(R + "/rulesets/rule-suites", {"message": "x"}, status=403)
        doc, out, _, _ = run_collect(self.fake, suites_fake=forbidden)
        self.assertIn("BYPASS_NOT_CHECKED", out["results"][0]["codes"])
        self.assertEqual(out["status"], "incomplete")

    def test_budget_exhaustion_is_unknown(self):
        self.activity(activity(10, "pr_merge", sha(2), sha(11), ALICE, "2026-11-25T10:00:00Z"))
        compare(self.fake, sha(2), sha(11), [sha(11)])
        add_merge(self.fake, 5, ALICE, [sha(11)], sha(50), [review(1, BOB, "APPROVED", sha(50))])
        for budget in range(1, 7):
            _, out, _, client = run_collect(self.fake, budget=budget)
            self.assertEqual(out["status"], "incomplete", budget)
            self.assertLessEqual(client.used, budget)
        _, out, _, _ = run_collect(self.fake, budget=7)
        self.assertEqual(out["status"], "complete")


class ReviewFixTests(unittest.TestCase):
    """Cases from the first independent review of the github layer."""

    def setUp(self):
        self.fake = FakeGitHub()
        base_repo(self.fake)

    def result(self, output, change_id):
        return [r for r in output["results"] if r["change_id"] == change_id][0]

    def test_stacked_pull_is_not_hidden(self):
        a1, b1, merge = sha(31), sha(32), sha(33)
        self.fake.add(R + "/activity", [activity(10, "pr_merge", sha(2), merge, ALICE, "2026-11-25T10:00:00Z"), OLD])
        compare(self.fake, sha(2), merge, [a1, b1, merge])
        commits_b = [{"sha": s, "author": ALICE, "commit": {"message": "x"}} for s in (a1, b1)]
        add_merge(self.fake, 8, ALICE, [b1, merge], b1, [review(1, BOB, "APPROVED", b1)], commits=commits_b)
        add_merge(self.fake, 7, CAROL, [a1], a1, [])
        _, out, _, _ = run_collect(self.fake)
        result = self.result(out, 10)
        self.assertEqual(result["pull_numbers"], [7, 8])
        self.assertIn("NO_APPROVAL", result["codes"])

    def test_merge_queue_with_two_pulls(self):
        self.fake.add(R + "/activity", [activity(10, "merge_queue_merge", sha(2), sha(42), user("github-merge-queue[bot]", 9, "Bot"),
                                                 "2026-11-25T10:00:00Z"), OLD])
        compare(self.fake, sha(2), sha(42), [sha(41), sha(42)])
        add_merge(self.fake, 3, ALICE, [sha(41)], sha(41), [review(1, BOB, "APPROVED", sha(41))],
                  commits=[{"sha": sha(41), "author": ALICE, "commit": {"message": "x"}}])
        add_merge(self.fake, 4, BOB, [sha(42)], sha(42), [review(2, ALICE, "APPROVED", sha(42))],
                  commits=[{"sha": sha(42), "author": BOB, "commit": {"message": "x"}}])
        _, out, _, _ = run_collect(self.fake)
        self.assertEqual(self.result(out, 10)["pull_numbers"], [3, 4])
        self.assertIn("APPROVED", self.result(out, 10)["codes"])

    def test_agent_pull_with_unlinked_commit_author_is_incomplete(self):
        self.fake.add(R + "/activity", [activity(10, "pr_merge", sha(2), sha(11), BOB, "2026-11-25T10:00:00Z"), OLD])
        compare(self.fake, sha(2), sha(11), [sha(11)])
        add_merge(self.fake, 5, COPILOT, [sha(11)], sha(50), [review(1, BOB, "APPROVED", sha(50))],
                  commits=[{"sha": sha(50), "author": None, "commit": {"message": "x"}}], assignees=[CAROL])
        doc, out, _, _ = run_collect(self.fake)
        self.assertFalse(doc["pulls"]["items"][0]["commits"]["complete"])
        self.assertIn("REQUESTER_UNKNOWN", self.result(out, 10)["codes"])
        self.assertEqual(out["status"], "incomplete")

    def test_dismissed_without_event_is_no_approval(self):
        self.fake.add(R + "/activity", [activity(10, "pr_merge", sha(2), sha(11), ALICE, "2026-11-25T10:00:00Z"), OLD])
        compare(self.fake, sha(2), sha(11), [sha(11)])
        add_merge(self.fake, 5, ALICE, [sha(11)], sha(50), [review(1, BOB, "DISMISSED", sha(49))], events=[])
        _, out, _, _ = run_collect(self.fake)
        self.assertIn("NO_APPROVAL", self.result(out, 10)["codes"])
        self.assertNotIn("STALE_APPROVAL", self.result(out, 10)["codes"])

    def test_full_page_without_link(self):
        full = [{"n": i} for i in range(gh_client.PER_PAGE)]
        fake = FakeGitHub()
        fake.add("/x", full)
        client = gh_client.Client(API, TOKEN, 10, fetch=fake)
        self.assertEqual(client.paginate("x", {}, "x", 1000)[1], False)
        fake.add("/x", [], query="page=2")
        client = gh_client.Client(API, TOKEN, 10, fetch=fake)
        items, complete = client.paginate("x", {}, "x", 1000)
        self.assertEqual((len(items), complete), (gh_client.PER_PAGE, True))
        fake = FakeGitHub()
        fake.add(R + "/activity", [activity(i, "push", sha(2), sha(3), BOB, "2026-11-25T10:00:00Z")
                                   for i in range(gh_client.PER_PAGE)])
        base_repo(fake, created="2026-11-25T00:00:00Z")
        doc, _, _, _ = run_collect(fake, budget=5)
        self.assertFalse(doc["changes"]["complete"])

    def test_activity_out_of_order(self):
        self.fake.add(R + "/activity", [activity(10, "force_push", sha(2), sha(3), BOB, "2026-11-25T10:00:00Z"), OLD,
                                        activity(11, "force_push", sha(3), sha(4), BOB, "2026-11-24T10:00:00Z")])
        doc, out, _, _ = run_collect(self.fake)
        self.assertFalse(doc["changes"]["complete"])
        self.assertEqual(out["status"], "incomplete")
        fake = FakeGitHub()
        base_repo(fake)
        fake.add(R + "/activity", [activity(10, "force_push", sha(2), sha(3), BOB, "2026-11-24T10:00:00Z"),
                                   activity(11, "force_push", sha(3), sha(4), BOB, "2026-11-25T10:00:00Z"), OLD])
        doc, _, collector, _ = run_collect(fake)
        self.assertFalse(doc["changes"]["complete"])
        self.assertIn("activity was not in time order", collector.notes)

    def test_stop_on_last_item_checks_next_page(self):
        self.fake.pages(R + "/activity", [[activity(10, "force_push", sha(2), sha(3), BOB, "2026-11-25T10:00:00Z"), OLD],
                                          [activity(11, "force_push", sha(3), sha(4), BOB, "2026-11-24T10:00:00Z")]])
        doc, _, _, _ = run_collect(self.fake)
        self.assertFalse(doc["changes"]["complete"])
        fake = FakeGitHub()
        base_repo(fake)
        fake.pages(R + "/activity", [[activity(10, "force_push", sha(2), sha(3), BOB, "2026-11-25T10:00:00Z"), OLD],
                                     [activity(9, "push", sha(1), sha(2), BOB, "2026-10-01T10:00:00Z")]])
        doc, _, _, _ = run_collect(fake)
        self.assertTrue(doc["changes"]["complete"])

    def test_unparsable_timestamp_is_kept(self):
        self.fake.add(R + "/activity", [activity(10, "force_push", sha(2), sha(3), BOB, "not a time"), OLD])
        doc, _, _, _ = run_collect(self.fake)
        self.assertEqual([c["id"] for c in doc["changes"]["items"]], [10])

    def test_foreign_ref(self):
        item = activity(10, "force_push", sha(2), sha(3), BOB, "2026-11-25T10:00:00Z")
        item["ref"] = "refs/heads/dev"
        self.fake.add(R + "/activity", [item, OLD])
        doc, _, _, _ = run_collect(self.fake)
        self.assertFalse(doc["changes"]["complete"])
        self.assertEqual(doc["changes"]["items"], [])

    def test_compare_next_page_outside_api(self):
        fake = FakeGitHub()
        base_repo(fake)
        fake.add(R + "/activity", [activity(10, "pr_merge", sha(2), sha(11), ALICE, "2026-11-25T10:00:00Z"), OLD])
        body = {"status": "ahead", "total_commits": 2, "commits": [{"sha": sha(10)}]}
        original = fake.__call__

        def fetch(url, headers):
            status, out, raw = original(url, headers)
            if "/compare/" in url:
                status = 200
                out = {"link": '<https://evil.example/c?page=2>; rel="next"'}
                raw = json.dumps(body).encode()
            return status, out, raw
        client = gh_client.Client(API, TOKEN, 50, fetch=fetch)
        collector = gh_collect.Collector(client, "acme", "widget",
                                         {"allow_bots": [], "agent_logins": []})
        doc = collector.collect(7, NOW)
        self.assertFalse(doc["changes"]["items"][0]["pulls_mapped"])
        self.assertFalse(any("evil" in u for u in fake.calls))

    def test_userinfo_and_default_port(self):
        client = gh_client.Client(API, TOKEN, 10, fetch=lambda u, h: (200, {}, b"{}"))
        self.assertFalse(client.same_api("https://user@api.github.com/x"))
        self.assertFalse(client.same_api("https://api.github.com:444/x"))
        self.assertFalse(client.same_api("https://api.github.com:bad/x"))
        self.assertTrue(client.same_api("https://api.github.com:443/x"))
        with self.assertRaises(ValueError):
            gh_client.Client("https://u:p@api.github.com", TOKEN, 10)

    def test_retry_hits_budget(self):
        client = gh_client.Client(API, TOKEN, 1, fetch=lambda u, h: (403, {"retry-after": "1"}, b"{}"),
                                  sleep=lambda s: None)
        self.assertIsNone(client.get("x"))
        self.assertEqual(client.used, 1)
        self.assertIn("x: request budget exhausted", client.errors)

    def test_deep_json(self):
        client = gh_client.Client(API, TOKEN, 10, fetch=lambda u, h: (200, {}, b"[" * 200000))
        self.assertIsNone(client.get("x"))

    def test_real_opener_refuses_redirect(self):
        import io
        import urllib.request
        import urllib.response
        from email.message import Message
        calls = []

        class Fake301(urllib.request.BaseHandler):
            handler_order = 100  # before the real HTTPS handler, so nothing leaves the machine

            def https_open(self, req):
                calls.append((req.full_url, req.unredirected_hdrs.get("Authorization")))
                headers = Message()
                headers["Location"] = "https://evil.example/steal"
                response = urllib.response.addinfourl(io.BytesIO(b""), headers, req.full_url, 301)
                response.msg = "Moved"
                return response

        fetch = gh_client._default_opener(Fake301())
        client = gh_client.Client(API, TOKEN, 10, fetch=fetch)
        self.assertIsNone(client.get("repos/a/b"))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], API + "/repos/a/b")
        self.assertIn("repos/a/b: HTTP 301", client.errors)

    def test_slow_body(self):
        class Slow:
            def read(self, n):
                import time as _t
                _t.sleep(0.02)
                return b"x"
        old = gh_client.REQUEST_SECONDS
        gh_client.REQUEST_SECONDS = 0.05
        try:
            with self.assertRaises(gh_client._TooSlow):
                gh_client._read_limited(Slow())
        finally:
            gh_client.REQUEST_SECONDS = old

    def test_kind_and_ghost_suite_actor(self):
        self.assertIsNone(norm.change({"activity_type": "branch_deletion"})["kind"])
        self.assertIsNone(norm.rule_suite({"actor_name": "ghost", "actor_id": 10137})["actor"])

def replay_fetch(recording):
    """A fetch that answers from a raw-responses.json recording (contract tests)."""
    table = {}
    for entry in recording:
        if isinstance(entry, dict):
            table[(entry["path"], entry["query"])] = entry

    def fetch(url, headers):
        parts = urllib.parse.urlsplit(url)
        entry = table.get((parts.path, parts.query))
        if entry is None:
            return 599, {}, b""
        out = {}
        if entry.get("link"):
            out["link"] = entry["link"].replace("<" + "/", "<" + API + "/")
        body = json.dumps(entry["body"]).encode() if entry["status"] == 200 else b""
        return entry["status"], out, body
    return fetch


class RecordingTests(unittest.TestCase):
    def test_record_and_replay_give_the_same_document(self):
        fake = FakeGitHub()
        base_repo(fake)
        fake.add(R + "/activity", [activity(10, "pr_merge", sha(2), sha(11), ALICE, "2026-11-25T10:00:00Z"), OLD])
        compare(fake, sha(2), sha(11), [sha(11)])
        add_merge(fake, 5, ALICE, [sha(11)], sha(50), [])
        fake.pages(R + "/pulls/5/reviews", [[review(1, BOB, "COMMENTED", sha(50))] * 100,
                                            [review(2, CAROL, "APPROVED", sha(50))]])
        client = gh_client.Client(API, TOKEN, 900, fetch=fake)
        client.recording = []
        config = {"allow_bots": [], "agent_logins": list(gh_collect.DEFAULT_AGENT_LOGINS)}
        first = gh_collect.Collector(client, "acme", "widget", config).collect(7, NOW)
        recording = json.loads(json.dumps(client.recording))
        self.assertNotIn(TOKEN, json.dumps(recording))
        self.assertTrue(all(not e["path"].startswith("http") for e in recording))
        again = gh_client.Client(API, TOKEN, 900, fetch=replay_fetch(recording))
        second = gh_collect.Collector(again, "acme", "widget", config).collect(7, NOW)
        self.assertEqual(first, second)
        self.assertEqual(build_findings(second)["status"], "complete")

    def test_recording_cap(self):
        client = gh_client.Client(API, TOKEN, 10, fetch=lambda u, h: (200, {}, b"[" + b"1," * 50 + b"1]"))
        client.recording = []
        old = gh_client.MAX_RECORDING
        gh_client.MAX_RECORDING = 150
        try:
            client.get("a")
            client.get("b")
            client.get("c")
        finally:
            gh_client.MAX_RECORDING = old
        self.assertEqual(client.recording[-1], "truncated")
        self.assertEqual(len(client.recording), 2)


class MainTests(unittest.TestCase):
    def env(self, **extra):
        env = {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REPOSITORY": "acme/widget",
               "INPUT_GITHUB_TOKEN": TOKEN, "INPUT_DAYS": "7"}
        env.update(extra)
        return env

    def test_events(self):
        for event in ("pull_request", "pull_request_target", "push", ""):
            with self.assertRaises(SystemExit):
                main.run(self.env(GITHUB_EVENT_NAME=event), NOW, fetch=FakeGitHub())

    def test_bad_inputs(self):
        for extra in ({"INPUT_DAYS": "0"}, {"INPUT_DAYS": "x"}, {"INPUT_DAYS": "91"},
                      {"GITHUB_REPOSITORY": "a/b/c"}, {"GITHUB_REPOSITORY": "a/$(x)"},
                      {"GITHUB_REPOSITORY": "../x"}, {"GITHUB_REPOSITORY": "a/.."},
                      {"INPUT_GITHUB_TOKEN": ""}, {"GITHUB_API_URL": "http://x"},
                      {"INPUT_MAX_REQUESTS": "1"}):
            with self.assertRaises(SystemExit, msg=str(extra)):
                main.run(self.env(**extra), NOW, fetch=FakeGitHub())

    def test_summary_escapes_and_lists_collection_errors(self):
        fake = FakeGitHub()
        base_repo(fake)
        fake.add(R + "/activity", [activity(10, "pr_merge", sha(2), sha(11), ALICE, "2026-11-25T10:00:00Z"), OLD])
        compare(fake, sha(2), sha(11), [sha(11)])
        evil = merged_pull(5, ALICE, sha(50))
        evil["title"] = "x | `y`\n::error::z"
        fake.add(R + "/commits/" + sha(11) + "/pulls", [evil])
        fake.add(R + "/pulls/5", evil)
        fake.add(R + "/pulls/5/commits", [])
        fake.add(R + "/pulls/5/reviews", [])
        doc, output, summary, used = main.run(self.env(), NOW, fetch=fake)
        self.assertIn("`x \\| 'y' ::error::z`", summary)
        self.assertNotIn("\n::error", summary)
        self.assertNotIn(TOKEN, summary)
        self.assertNotIn("## Data collection", summary)
        fake.add(R + "/pulls/5/reviews", {"message": "x"}, status=500)
        _, _, summary, _ = main.run(self.env(), NOW, fetch=fake)
        self.assertIn("## Data collection", summary)
        self.assertIn("- pull 5 reviews: HTTP 500", summary)

    def test_internal_error_gives_incomplete_report(self):
        original = gh_collect.Collector.collect
        gh_collect.Collector.collect = lambda self, days, now: 1 / 0
        try:
            doc, output, summary, _ = main.run(self.env(), NOW, fetch=FakeGitHub())
        finally:
            gh_collect.Collector.collect = original
        self.assertEqual(output["status"], "incomplete")
        self.assertIn("internal error (ZeroDivisionError)", summary)

    def test_summary_truncation(self):
        fake = FakeGitHub()
        base_repo(fake)
        fake.add(R + "/activity", [activity(10, "force_push", sha(2), sha(3), BOB, "2026-11-25T10:00:00Z"), OLD])
        old = main.SUMMARY_LIMIT
        main.SUMMARY_LIMIT = 100
        try:
            _, output, summary, _ = main.run(self.env(), NOW, fetch=fake)
        finally:
            main.SUMMARY_LIMIT = old
        self.assertIn("too large for a step summary", summary)
        self.assertIn("(data: incomplete)", summary)

    def test_agent_logins_default(self):
        self.assertEqual(gh_collect.parse_logins("", gh_collect.DEFAULT_AGENT_LOGINS),
                         gh_collect.DEFAULT_AGENT_LOGINS)
        self.assertEqual(gh_collect.parse_logins("a, b\nc", []), ["a", "b", "c"])


class PreShipFixTests(unittest.TestCase):
    """Cases from the pre-ship review of the whole Action."""

    def env(self, **extra):
        env = {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REPOSITORY": "acme/widget",
               "INPUT_GITHUB_TOKEN": TOKEN, "INPUT_DAYS": "7"}
        env.update(extra)
        return env

    def approved_merge(self, fake, extra_landed=()):
        """PR 5 approved by Bob; its merge lands sha(11) plus extra_landed commits."""
        base_repo(fake)
        landed = list(extra_landed) + [sha(11)]
        fake.add(R + "/activity", [activity(10, "pr_merge", sha(2), sha(11), ALICE, "2026-11-25T10:00:00Z"), OLD])
        compare(fake, sha(2), sha(11), landed)
        add_merge(fake, 5, ALICE, [sha(11)], sha(50), [review(1, BOB, "APPROVED", sha(50))])

    def test_landed_commit_without_pull_makes_merge_unknown(self):
        fake = FakeGitHub()
        self.approved_merge(fake, extra_landed=[sha(12)])
        fake.add(R + "/commits/" + sha(12) + "/pulls", [])
        doc, out, collector, _ = run_collect(fake)
        result = out["results"][0]
        self.assertIn("UNKNOWN", result["codes"])
        self.assertNotIn("APPROVED", result["codes"])
        self.assertFalse(doc["changes"]["items"][0]["pulls_mapped"])
        self.assertTrue(any("belongs to no merged pull request" in n for n in collector.notes))

    def test_landed_commit_mapping_only_to_unmerged_pull_is_unknown(self):
        fake = FakeGitHub()
        self.approved_merge(fake, extra_landed=[sha(12)])
        open_pull = merged_pull(9, CAROL, sha(12))
        open_pull["merged_at"] = None
        fake.add(R + "/commits/" + sha(12) + "/pulls", [open_pull])
        _, out, _, _ = run_collect(fake)
        self.assertIn("UNKNOWN", out["results"][0]["codes"])

    def test_all_commits_mapped_is_still_approved(self):
        fake = FakeGitHub()
        self.approved_merge(fake)
        _, out, _, _ = run_collect(fake)
        self.assertIn("APPROVED", out["results"][0]["codes"])

    def test_direct_push_commits_need_no_pull(self):
        fake = FakeGitHub()
        base_repo(fake)
        fake.add(R + "/activity", [activity(10, "push", sha(2), sha(11), ALICE, "2026-11-25T10:00:00Z"), OLD])
        compare(fake, sha(2), sha(11), [sha(11)])
        fake.add(R + "/commits/" + sha(11) + "/pulls", [])
        doc, out, _, _ = run_collect(fake)
        self.assertTrue(doc["changes"]["items"][0]["pulls_mapped"])
        self.assertEqual(out["results"][0]["codes"], ["BYPASS_NOT_CHECKED", "DIRECT_PUSH"])

    def test_backslash_in_title_cannot_break_the_table(self):
        fake = FakeGitHub()
        base_repo(fake)
        fake.add(R + "/activity", [activity(10, "pr_merge", sha(2), sha(11), ALICE, "2026-11-25T10:00:00Z"), OLD])
        compare(fake, sha(2), sha(11), [sha(11)])
        evil = merged_pull(5, ALICE, sha(50))
        evil["title"] = "a \\| fake | cell \\\\|"
        fake.add(R + "/commits/" + sha(11) + "/pulls", [evil])
        fake.add(R + "/pulls/5", evil)
        fake.add(R + "/pulls/5/commits", [])
        fake.add(R + "/pulls/5/reviews", [])
        doc, _, summary, _ = main.run(self.env(), NOW, fetch=fake)
        self.assertEqual(doc["pulls"]["items"][0]["title"], "a /| fake | cell //|")
        row = [line for line in summary.splitlines() if line.startswith("| 10 ")][0]
        self.assertNotIn("\\\\", row)
        # Every pipe inside the title is escaped exactly once.
        self.assertIn("`a /\\| fake \\| cell //\\|`", row)

    def test_run_time_limit(self):
        fake = FakeGitHub()
        base_repo(fake)
        client = gh_client.Client(API, TOKEN, 900, fetch=fake, sleep=lambda s: None)
        clock = [0.0]
        client._clock = lambda: clock[0]
        client.deadline = 100.0
        self.assertIsNotNone(client.get(R, None, "repo"))
        clock[0] = 100.0
        self.assertIsNone(client.get(R, None, "repo"))
        self.assertIn("repo: run time limit reached", client.errors)
        self.assertEqual(client.used, 1)

    def test_rate_wait_past_deadline_is_not_slept(self):
        slept = []
        client = gh_client.Client(API, TOKEN, 900, fetch=lambda u, h: (429, {"retry-after": "30"}, b""),
                                  sleep=slept.append)
        client._clock = lambda: 0.0
        client.deadline = 10.0
        self.assertIsNone(client.get(R, None, "repo"))
        self.assertEqual(slept, [])
        self.assertEqual(client.used, 1)

    def test_nothing_readable_says_so(self):
        fake = FakeGitHub()
        fake.add(R, {"message": "x"}, status=500)
        _, output, summary, _ = main.run(self.env(), NOW, fetch=fake)
        self.assertEqual(output["status"], "incomplete")
        self.assertNotIn(main.NO_CHANGES, summary)
        self.assertIn("No changes could be read", summary)

    def test_empty_window_still_says_no_changes(self):
        fake = FakeGitHub()
        base_repo(fake)
        fake.add(R + "/activity", [OLD])
        _, output, summary, _ = main.run(self.env(), NOW, fetch=fake)
        self.assertEqual(output["status"], "complete")
        self.assertIn(main.NO_CHANGES, summary)

    def test_record_input_must_be_true_or_false(self):
        for value in ("True", " true ", "FALSE", ""):
            main.parse_flag(value, "record-input")
        for value in ("yes", "1", "on"):
            with self.assertRaises(SystemExit):
                main.run(self.env(INPUT_RECORD_INPUT=value), NOW, fetch=FakeGitHub())

    def test_redact(self):
        raw = [{"commit": {"author": {"name": "Real Name", "email": "r@x.example", "date": "d"},
                           "committer": {"name": "R", "email": "e", "date": "d"},
                           "verification": {"payload": "p", "signature": "s"}, "message": "m"},
                "author": {"login": "alice", "id": 1, "type": "User"},
                "temp_clone_token": "t", "email": "e2", "name": "repo-name"}]
        out = main.redact(raw)
        self.assertEqual(out[0]["commit"]["author"], {"name": None, "email": None, "date": "d"})
        self.assertIsNone(out[0]["commit"]["verification"])
        self.assertIsNone(out[0]["temp_clone_token"])
        self.assertIsNone(out[0]["email"])
        self.assertEqual(out[0]["name"], "repo-name")
        self.assertEqual(out[0]["author"], {"login": "alice", "id": 1, "type": "User"})
        self.assertEqual(out[0]["commit"]["message"], "m")
        self.assertEqual(raw[0]["commit"]["author"]["email"], "r@x.example")

    def test_main_writes_files_and_outputs(self):
        import tempfile
        fake = FakeGitHub()
        self.approved_merge(fake)
        fake.add(R + "/pulls/5/commits", [{"sha": sha(50), "author": ALICE,
                                           "commit": {"message": "x", "author": {"name": "N", "email": "n@x.example", "date": "d"}}}])
        with tempfile.TemporaryDirectory() as tmp:
            out_file = os.path.join(tmp, "out.txt")
            summary_file = os.path.join(tmp, "summary.md")
            env = self.env(RUNNER_TEMP=tmp, GITHUB_OUTPUT=out_file, GITHUB_STEP_SUMMARY=summary_file,
                           INPUT_RECORD_INPUT="true")
            original_run = main.run
            main.run = lambda e, now, fetch=None, sleep=None: original_run(e, NOW, fetch=fake, sleep=lambda s: None)
            saved = dict(os.environ)
            os.environ.clear()
            os.environ.update(env)
            try:
                main.main()
            finally:
                main.run = original_run
                os.environ.clear()
                os.environ.update(saved)
            with open(out_file, encoding="utf-8") as handle:
                outputs = dict(line.split("=", 1) for line in handle.read().splitlines())
            self.assertEqual(outputs["status"], "complete")
            self.assertEqual(outputs["dir"], os.path.join(tmp, "mergetally"))
            self.assertEqual(outputs["debug-dir"], os.path.join(tmp, "mergetally-debug"))
            self.assertEqual(os.listdir(outputs["dir"]), ["mergetally.json"])
            self.assertEqual(sorted(os.listdir(outputs["debug-dir"])), ["normalized-input.json", "raw-responses.json"])
            with open(os.path.join(outputs["debug-dir"], "raw-responses.json"), encoding="utf-8") as handle:
                raw = handle.read()
            self.assertNotIn("n@x.example", raw)
            self.assertNotIn(TOKEN, raw)
            with open(outputs["json-path"], encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["status"], "complete")
            with open(summary_file, encoding="utf-8") as handle:
                self.assertIn("APPROVED", handle.read())

    def test_main_without_record_input_has_empty_debug_dir(self):
        import tempfile
        fake = FakeGitHub()
        self.approved_merge(fake)
        with tempfile.TemporaryDirectory() as tmp:
            out_file = os.path.join(tmp, "out.txt")
            original_run = main.run
            main.run = lambda e, now, fetch=None, sleep=None: original_run(e, NOW, fetch=fake, sleep=lambda s: None)
            saved = dict(os.environ)
            os.environ.clear()
            os.environ.update(self.env(RUNNER_TEMP=tmp, GITHUB_OUTPUT=out_file))
            try:
                main.main()
            finally:
                main.run = original_run
                os.environ.clear()
                os.environ.update(saved)
            with open(out_file, encoding="utf-8") as handle:
                self.assertIn("debug-dir=\n", handle.read())
            self.assertFalse(os.path.exists(os.path.join(tmp, "mergetally-debug")))


if __name__ == "__main__":
    unittest.main()
