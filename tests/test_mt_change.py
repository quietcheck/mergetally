from mt_change import change_codes, find_pull

ALICE = {"login": "alice", "id": 1, "type": "User"}
BOB = {"login": "Bob", "id": 2, "type": "User"}
CFG = {"allow_bots": ["dependabot[bot]"], "agent_logins": ["Copilot", "copilot-swe-agent", "copilot-swe-agent[bot]"]}
GOOD = {"number": 1, "title": "Add feature", "author": ALICE, "head_sha": "a1b2c3d4",
        "merged_at": "2026-11-01T11:00:00Z", "merged_by": ALICE,
        "assignees": {"complete": True, "items": []},
        "commits": {"complete": True, "items": [{"sha": "c0ffee", "author": ALICE, "co_author_logins": []}]},
        "reviews": {"complete": True, "items": [
            {"id": 1, "user": BOB, "state": "APPROVED", "commit_id": "a1b2c3d4", "submitted_at": "2026-11-01T10:00:00Z",
             "dismissed_state": None, "dismissal_commit_id": None}]}}


def change(kind="pr_merge", numbers=(1,)):
    return {"id": 1, "kind": kind, "before": "fff000", "after": "aaa111", "actor": ALICE,
            "at": "2026-11-01T11:00:00Z", "pull_numbers": list(numbers), "pulls_mapped": True}


def test_pull_request_merge():
    assert change_codes(change(), [GOOD], CFG) == {"codes": ["APPROVED"], "notes": []}
    assert change_codes(change(numbers=[]), [GOOD], CFG) == {"codes": ["UNKNOWN"], "notes": []}
    assert change_codes(change(numbers=[9]), [GOOD], CFG) == {"codes": ["UNKNOWN"], "notes": []}


def test_pushes():
    assert change_codes(change("push", []), [GOOD], CFG) == {"codes": ["DIRECT_PUSH"], "notes": []}
    assert change_codes(change("force_push", []), [GOOD], CFG) == {
        "codes": ["FORCE_PUSH", "UNKNOWN"], "notes": ["history before a force push may be incomplete"]}


def test_find_pull():
    assert find_pull([GOOD], 2) is None
