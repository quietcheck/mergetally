from mt_botrule import bot_rule

ALICE = {"login": "alice", "id": 1, "type": "User"}
DEPENDABOT = {"login": "dependabot[bot]", "id": 49699333, "type": "Bot"}
RENOVATE = {"login": "renovate[bot]", "id": 29139614, "type": "Bot"}
CFG = {"allow_bots": ["dependabot[bot]"], "agent_logins": ["Copilot", "copilot-swe-agent", "copilot-swe-agent[bot]"]}


def pull(author, cc=True, co=(), items=None):
    if items is None:
        items = [{"sha": "c0ffee", "author": author, "co_author_logins": list(co)}]
    return {"number": 5, "title": "Add feature", "author": author, "head_sha": "a1b2c3d4",
            "merged_at": "2026-11-01T11:00:00Z", "merged_by": author,
            "assignees": {"complete": True, "items": []},
            "commits": {"complete": cc, "items": items},
            "reviews": {"complete": True, "items": []}}


def test_allowlisted_bot():
    assert bot_rule(pull(DEPENDABOT), "NO_APPROVAL", CFG) == ["ALLOWLISTED_BOT_MERGE"]
    assert bot_rule(pull(DEPENDABOT), "APPROVED", CFG) == ["APPROVED"]


def test_other_bots_and_people():
    assert bot_rule(pull(RENOVATE), "NO_APPROVAL", CFG) == ["NO_APPROVAL", "BOT_MERGE"]
    assert bot_rule(pull(DEPENDABOT, cc=False), "NO_APPROVAL", CFG) == ["NO_APPROVAL", "BOT_MERGE"]
    assert bot_rule(pull(ALICE), "STALE_APPROVAL", CFG) == ["STALE_APPROVAL"]


def test_allowlist_limits():
    assert bot_rule(pull(DEPENDABOT), "UNKNOWN", CFG) == ["ALLOWLISTED_BOT_MERGE", "UNKNOWN"]
    assert bot_rule(pull(DEPENDABOT, items=[]), "NO_APPROVAL", CFG) == ["NO_APPROVAL", "BOT_MERGE"]
    assert bot_rule(pull(DEPENDABOT, co=["alice"]), "NO_APPROVAL", CFG) == ["NO_APPROVAL", "BOT_MERGE"]
