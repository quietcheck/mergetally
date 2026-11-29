from mt_bypass import bypass_codes

ALICE = {"login": "alice", "id": 1, "type": "User"}


def change(after="aaa111"):
    return {"id": 1, "kind": "pr_merge", "before": "fff000", "after": after, "actor": ALICE,
            "at": "2026-11-01T11:00:00Z", "pull_numbers": [1], "pulls_mapped": True}


def suites(items, checked=True, complete=True):
    return {"checked": checked, "complete": complete, "items": [
        {"before_sha": "fff000", "after_sha": after, "actor": ALICE, "result": result,
         "pushed_at": "2026-11-01T11:00:00Z"} for after, result in items]}


def test_not_checked():
    assert bypass_codes(change(), suites([], checked=False)) == ["BYPASS_NOT_CHECKED"]


def test_bypass():
    assert bypass_codes(change(), suites([("aaa111", "bypass")])) == ["ADMIN_BYPASS"]
    assert bypass_codes(change("AAA111"), suites([("aaa111", "bypass")])) == ["ADMIN_BYPASS"]
    assert bypass_codes(change(), suites([("aaa111", "pass")])) == []


def test_incomplete_suites():
    assert bypass_codes(change(), suites([("bbb222", "bypass")], complete=False)) == ["BYPASS_NOT_CHECKED"]
