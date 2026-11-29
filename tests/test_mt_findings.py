from mt_findings import build_findings, incomplete_collections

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
CHECKED = {"checked": True, "complete": True, "items": []}
NOT_CHECKED = {"checked": False, "complete": False, "items": []}


def change(cid=1, kind="pr_merge", numbers=(1,)):
    return {"id": cid, "kind": kind, "before": "fff000", "after": "aaa111", "actor": ALICE,
            "at": "2026-11-01T11:00:00Z", "pull_numbers": list(numbers), "pulls_mapped": True}


def doc(changes, pulls, suites=CHECKED, chc=True, puc=True):
    return {"repo": {"full_name": "acme/widgets"},
            "window": {"since": "2026-11-01T09:00:00Z", "until": "2026-11-01T12:00:00Z"},
            "changes": {"complete": chc, "items": list(changes)},
            "pulls": {"complete": puc, "items": list(pulls)},
            "rule_suites": suites, "config": CFG}


def test_empty_and_approved():
    assert build_findings(doc([], [])) == {"status": "complete", "results": [], "counts": {}, "notes": []}
    assert build_findings(doc([change()], [GOOD])) == {
        "status": "complete",
        "results": [{"change_id": 1, "kind": "pr_merge", "after": "aaa111", "pull_numbers": [1],
                     "codes": ["APPROVED"], "severity": "ok"}],
        "counts": {"APPROVED": 1}, "notes": []}


def test_force_push_and_duplicates():
    out = build_findings(doc([change(kind="force_push", numbers=[])], []))
    assert out["status"] == "incomplete"
    assert out["notes"] == ["history before a force push may be incomplete"]
    assert len(build_findings(doc([change(1), change(1, "push", [])], [GOOD]))["results"]) == 1


def test_bypass_not_checked_and_incomplete():
    out = build_findings(doc([change()], [GOOD], suites=NOT_CHECKED))
    assert out["results"][0]["codes"] == ["APPROVED", "BYPASS_NOT_CHECKED"]
    assert out["status"] == "complete"
    assert incomplete_collections(doc([change()], [GOOD], chc=False, puc=None)) == ["changes", "pulls"]


def test_rule_suites_incomplete():
    suites = {"checked": True, "complete": False, "items": []}
    assert incomplete_collections(doc([change()], [GOOD], suites=suites)) == ["rule_suites"]
    assert build_findings(doc([change()], [GOOD], suites=suites))["status"] == "incomplete"
