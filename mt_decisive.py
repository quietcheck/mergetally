"""Decisive review of each reviewer of one pull request (C5). Uses mt_identity."""

from mt_identity import actor_known, compare_instants, same_actor

_STATES = ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")


def decisive_reviews(reviews):
    """Return [{"index": i, "decisive": True|False|None}] for every candidate review in reviews."""
    if not isinstance(reviews, list):
        reviews = []
    cands = []
    for pos, item in enumerate(reviews):
        if not isinstance(item, dict):
            continue
        state = item.get("state")
        if isinstance(state, str) and state in _STATES and actor_known(item.get("user")):
            cands.append((pos, item))
    out = []
    for k, (pos, r) in enumerate(cands):
        later = False
        undecided = False
        for j, (q, o) in enumerate(cands):
            if j == k or not same_actor(r.get("user"), o.get("user")):
                continue
            c = compare_instants(o.get("submitted_at"), r.get("submitted_at"))
            if c == 1 or (c == 0 and q > pos):
                later = True
                break
            if c is None:
                undecided = True
        decisive = False if later else (None if undecided else True)
        out.append({"index": pos, "decisive": decisive})
    return out
