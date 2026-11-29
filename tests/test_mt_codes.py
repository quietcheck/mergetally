from mt_codes import pull_codes, severity

ALICE = {"login": "alice", "id": 1, "type": "User"}
BOB = {"login": "Bob", "id": 2, "type": "User"}
RENOVATE = {"login": "renovate[bot]", "id": 29139614, "type": "Bot"}
COPILOT = {"login": "Copilot", "id": 198982749, "type": "Bot"}
CFG = {"allow_bots": ["dependabot[bot]"], "agent_logins": ["Copilot", "copilot-swe-agent", "copilot-swe-agent[bot]"]}


def pull(number, author, approvers, assignees=()):
    reviews = [{"id": 1, "user": user, "state": "APPROVED", "commit_id": "a1b2c3d4",
                "submitted_at": "2026-11-01T10:00:00Z", "dismissed_state": None, "dismissal_commit_id": None}
               for user in approvers]
    return {"number": number, "title": "Add feature", "author": author, "head_sha": "a1b2c3d4",
            "merged_at": "2026-11-01T11:00:00Z", "merged_by": author,
            "assignees": {"complete": True, "items": list(assignees)},
            "commits": {"complete": True, "items": [{"sha": "c0ffee", "author": author, "co_author_logins": []}]},
            "reviews": {"complete": True, "items": reviews}}


def test_severity():
    assert severity([]) == "ok"
    assert severity(["APPROVED", "UNKNOWN"]) == "unknown"
    assert severity(["ADMIN_BYPASS", "UNKNOWN", "APPROVED"]) == "warning"
    assert severity(["DIRECT_PUSH", "ADMIN_BYPASS"]) == "flag"


def test_pull_codes():
    assert pull_codes(pull(1, ALICE, [BOB]), CFG) == ["APPROVED"]
    assert pull_codes(pull(5, RENOVATE, []), CFG) == ["BOT_MERGE", "NO_APPROVAL"]
    assert pull_codes(pull(7, COPILOT, [ALICE], [ALICE]), CFG) == ["APPROVED", "POSSIBLY_SELF_APPROVED"]
