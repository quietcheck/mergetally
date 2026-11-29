"""Map GitHub REST objects to the normalized core input (spec section A).

Pure functions. Anything of an unexpected type becomes null.
"""

import re

ACTOR_TYPES = ("User", "Bot", "Organization")
CHANGE_KINDS = ("push", "force_push", "pr_merge", "merge_queue_merge")
REVIEW_STATES = ("APPROVED", "CHANGES_REQUESTED", "COMMENTED", "DISMISSED", "PENDING")
DISMISSED_STATES = ("APPROVED", "CHANGES_REQUESTED", "COMMENTED")
SUITE_RESULTS = ("pass", "fail", "bypass")
GHOST_LOGIN = "ghost"

_CO_AUTHOR = re.compile(r"^[ \t]*co-authored-by:[^<\r\n]*<([^>\r\n]*)>[ \t]*$", re.IGNORECASE | re.MULTILINE)
_NOREPLY = re.compile(
    r"^(?:[0-9]+\+)?([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\[bot\])?)@users\.noreply\.github\.com$",
    re.IGNORECASE,
)


def _str(value):
    return value if isinstance(value, str) and value != "" else None


def _int(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _dict(value):
    return value if isinstance(value, dict) else {}


def actor(user):
    """GitHub Simple User -> Actor, or None. The deleted-user placeholder becomes None (A2)."""
    if not isinstance(user, dict):
        return None
    login = _str(user.get("login"))
    if login == GHOST_LOGIN:
        return None
    kind = user.get("type")
    return {"login": login, "id": _int(user.get("id")), "type": kind if kind in ACTOR_TYPES else None}


def change(activity):
    """Repository activity -> Change without pull mapping (pull_numbers [], pulls_mapped False)."""
    activity = _dict(activity)
    kind = activity.get("activity_type")
    return {
        "id": _int(activity.get("id")),
        "kind": kind if kind in CHANGE_KINDS else None,
        "before": _str(activity.get("before")),
        "after": _str(activity.get("after")),
        "actor": actor(activity.get("actor")),
        "at": _str(activity.get("timestamp")),
        "pull_numbers": [],
        "pulls_mapped": False,
    }


def co_authors(message):
    """Return (logins, unmapped) from Co-authored-by trailers of a commit message.

    Only GitHub noreply addresses map to a login. unmapped counts trailers whose
    address does not.
    """
    logins = []
    unmapped = 0
    if not isinstance(message, str):
        return logins, unmapped
    for match in _CO_AUTHOR.finditer(message):
        hit = _NOREPLY.match(match.group(1).strip())
        if hit is None:
            unmapped += 1
            continue
        login = hit.group(1)
        if login.casefold() not in [known.casefold() for known in logins]:
            logins.append(login)
    return logins, unmapped


def commit(item):
    """PR commit list entry -> (Commit, unmapped co-author count)."""
    item = _dict(item)
    logins, unmapped = co_authors(_dict(item.get("commit")).get("message"))
    return {"sha": _str(item.get("sha")), "author": actor(item.get("author")), "co_author_logins": logins}, unmapped


def dismissals(events):
    """Issue events -> {review_id: (dismissed_state, dismissal_commit_id)} from review_dismissed events."""
    found = {}
    if not isinstance(events, list):
        return found
    for event in events:
        event = _dict(event)
        if event.get("event") != "review_dismissed":
            continue
        dismissed = _dict(event.get("dismissed_review"))
        review_id = _int(dismissed.get("review_id"))
        if review_id is None:
            continue
        state = dismissed.get("state")
        state = state.upper() if isinstance(state, str) else None
        found[review_id] = (state if state in DISMISSED_STATES else None, _str(dismissed.get("dismissal_commit_id")))
    return found


def review(item, dismissed):
    """PR review -> Review. dismissed is the result of dismissals()."""
    item = _dict(item)
    state = item.get("state")
    state = state.upper() if isinstance(state, str) else None
    review_id = _int(item.get("id"))
    dismissed_state, dismissal_commit = (None, None)
    if state == "DISMISSED" and review_id is not None and review_id in dismissed:
        dismissed_state, dismissal_commit = dismissed[review_id]
    return {
        "id": review_id,
        "user": actor(item.get("user")),
        "state": state if state in REVIEW_STATES else None,
        "commit_id": _str(item.get("commit_id")),
        "submitted_at": _str(item.get("submitted_at")),
        "dismissed_state": dismissed_state,
        "dismissal_commit_id": dismissal_commit,
    }


def pull(item):
    """GET pull -> Pull without commits and reviews (filled by the collector)."""
    item = _dict(item)
    assignees = item.get("assignees")
    people = [actor(a) for a in assignees] if isinstance(assignees, list) else []
    # A deleted assignee (null actor) is missing information, not "no assignee".
    complete = isinstance(assignees, list) and None not in people
    return {
        "number": _int(item.get("number")),
        # Backslashes become "/" so a title cannot pair one with the summary's "\|" escape and
        # break out of its table cell (titles stay editable after a merge).
        "title": item.get("title").replace("\\", "/") if isinstance(item.get("title"), str) else None,
        "author": actor(item.get("user")),
        "head_sha": _str(_dict(item.get("head")).get("sha")),
        "merged_at": _str(item.get("merged_at")),
        "merged_by": actor(item.get("merged_by")),
        "assignees": {"complete": complete, "items": [p for p in people if p is not None]},
        "commits": {"complete": False, "items": []},
        "reviews": {"complete": False, "items": []},
    }


def rule_suite(item):
    """Rule suite -> RuleSuite (A7)."""
    item = _dict(item)
    result = item.get("result")
    login = _str(item.get("actor_name"))
    actor_id = _int(item.get("actor_id"))
    suite_actor = None
    if login != GHOST_LOGIN and (login is not None or actor_id is not None):
        suite_actor = {"login": login, "id": actor_id, "type": None}
    return {
        "before_sha": _str(item.get("before_sha")),
        "after_sha": _str(item.get("after_sha")),
        "actor": suite_actor,
        "result": result if result in SUITE_RESULTS else None,
        "pushed_at": _str(item.get("pushed_at")),
    }
