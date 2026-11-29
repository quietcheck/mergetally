"""Approval code of one pull request (C5-C9, C13, C14). Uses mt_identity and mt_decisive."""

from mt_decisive import decisive_reviews
from mt_identity import actor_known, compare_instants, same_actor, same_sha

_STATES = ("APPROVED", "CHANGES_REQUESTED", "DISMISSED", "COMMENTED", "PENDING")
_CHECKED = ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")
_KINDS = ("User", "Bot", "Organization")


def _dict(value):
    return value if isinstance(value, dict) else {}


def _kind(actor):
    kind = _dict(actor).get("type")
    return kind if isinstance(kind, str) else None


def _nonempty_str(value):
    return isinstance(value, str) and bool(value)


def _int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _comparable(a, b):
    """A11: both have an int id, or both have a non-empty str login."""
    if _int(a.get("id")) and _int(b.get("id")):
        return True
    return _nonempty_str(a.get("login")) and _nonempty_str(b.get("login"))


def _pull_ok(pull):
    """C6 pull-level check."""
    merged = pull.get("merged_at")
    return (_nonempty_str(pull.get("head_sha"))
            and compare_instants(merged, merged) is not None
            and actor_known(pull.get("author")))


def _parts(pull):
    """Return (pull dict, review list, set of decisive indexes)."""
    pull = _dict(pull)
    items = _dict(pull.get("reviews")).get("items")
    items = items if isinstance(items, list) else []
    decisive = {e["index"] for e in decisive_reviews(items) if e["decisive"] is True}
    return pull, items, decisive


def _undecidable(pull, items):
    """C6: True when the pull cannot be decided."""
    if not _pull_ok(pull):
        return True
    author = _dict(pull.get("author"))
    for item in items:
        review = _dict(item)
        state = review.get("state")
        if state not in _STATES:
            return True
        if state not in _CHECKED:
            continue
        user = _dict(review.get("user"))
        if (not actor_known(user) or _kind(user) not in _KINDS
                or compare_instants(review.get("submitted_at"), pull.get("merged_at")) is None
                or not _nonempty_str(review.get("commit_id"))
                or not _comparable(user, author)):
            return True
    return False


def qualifying_reviews(pull):
    """Return the indexes (into pull["reviews"]["items"]) of the qualifying approvals, in input order."""
    pull, items, decisive = _parts(pull)
    if not _pull_ok(pull):
        return []
    author = _dict(pull.get("author"))
    out = []
    for i in range(len(items)):
        review = _dict(items[i])
        user = _dict(review.get("user"))
        if (i in decisive and review.get("state") == "APPROVED" and _kind(user) == "User"
                and _comparable(user, author) and not same_actor(user, author)
                and compare_instants(review.get("submitted_at"), pull.get("merged_at")) in (0, -1)
                and same_sha(review.get("commit_id"), pull.get("head_sha"))):
            out.append(i)
    return out


def approval_code(pull):
    """Return one of APPROVED, STALE_APPROVAL, BOT_ONLY_APPROVAL, NO_APPROVAL or UNKNOWN."""
    pull, items, decisive = _parts(pull)
    if _dict(pull.get("reviews")).get("complete") is not True:
        return "UNKNOWN"
    if qualifying_reviews(pull):
        return "APPROVED"
    if _undecidable(pull, items):
        return "UNKNOWN"
    author = _dict(pull.get("author"))
    merged = pull.get("merged_at")
    dec = [_dict(items[i]) for i in range(len(items)) if i in decisive]
    for review in dec:
        user = _dict(review.get("user"))
        if _kind(user) != "User" or same_actor(user, author):
            continue
        state = review.get("state")
        if state == "APPROVED" and compare_instants(review.get("submitted_at"), merged) in (0, -1) \
                and not same_sha(review.get("commit_id"), pull.get("head_sha")):
            return "STALE_APPROVAL"
        if (state == "DISMISSED" and review.get("dismissed_state") == "APPROVED"
                and _nonempty_str(review.get("dismissal_commit_id"))):
            return "STALE_APPROVAL"
    approved = [r for r in dec if r.get("state") == "APPROVED"]
    if approved and all(_kind(_dict(r.get("user"))) == "Bot" for r in approved):
        return "BOT_ONLY_APPROVAL"
    return "NO_APPROVAL"
