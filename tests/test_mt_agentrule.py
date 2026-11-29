from mt_agentrule import agent_rule

ALICE = {"login": "alice", "id": 1, "type": "User"}
BOB = {"login": "Bob", "id": 2, "type": "User"}
CAROL = {"login": "carol", "id": 3, "type": "User"}
COPILOT = {"login": "Copilot", "id": 198982749, "type": "Bot"}
CFG = {"allow_bots": ["dependabot[bot]"], "agent_logins": ["Copilot", "copilot-swe-agent", "copilot-swe-agent[bot]"]}


def pull(approver, assignees=(ALICE,), author=COPILOT):
    review = {"id": 1, "user": approver, "state": "APPROVED", "commit_id": "a1b2c3d4",
              "submitted_at": "2026-11-01T10:00:00Z", "dismissed_state": None, "dismissal_commit_id": None}
    return {"number": 7, "title": "Add feature", "author": author, "head_sha": "a1b2c3d4",
            "merged_at": "2026-11-01T11:00:00Z", "merged_by": author,
            "assignees": {"complete": True, "items": list(assignees)},
            "commits": {"complete": True, "items": [{"sha": "c0ffee", "author": author, "co_author_logins": []}]},
            "reviews": {"complete": True, "items": [review]}}


def test_requester_approved_own_agent_work():
    assert agent_rule(pull(ALICE), "APPROVED", CFG) == ["POSSIBLY_SELF_APPROVED"]
    assert agent_rule(pull(BOB), "APPROVED", CFG) == []


def test_requester_unknown():
    assert agent_rule(pull(ALICE, assignees=[]), "APPROVED", CFG) == ["REQUESTER_UNKNOWN"]


def test_rule_does_not_apply():
    assert agent_rule(pull(ALICE), "UNKNOWN", CFG) == []
    assert agent_rule(pull(ALICE, author=CAROL), "APPROVED", CFG) == []
