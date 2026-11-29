from mt_identity import actor_known, compare_instants, login_in, same_actor, same_sha

ALICE = {"login": "alice", "id": 1, "type": "User"}


def test_same_actor():
    assert same_actor(ALICE, {"login": "ALICE", "id": 1, "type": "User"}) is True
    assert same_actor(ALICE, {"login": "alice", "id": 7, "type": "User"}) is False
    assert same_actor(None, ALICE) is False


def test_logins_and_shas():
    assert login_in("DEPENDABOT[bot]", ["renovate[bot]", "dependabot[bot]"]) is True
    assert same_sha("ABC123", "abc123") is True
    assert actor_known({"login": None, "id": None, "type": "User"}) is False


def test_compare_instants():
    assert compare_instants("2026-11-01T15:30:00+05:30", "2026-11-01T10:00:00Z") == 0
    assert compare_instants("2026-11-01T10:00:00", "2026-11-01T10:00:00Z") is None
