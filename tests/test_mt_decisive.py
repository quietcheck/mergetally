from mt_decisive import decisive_reviews

BOB = {"login": "Bob", "id": 2, "type": "User"}
T1 = "2026-11-01T10:00:00Z"
T2 = "2026-11-01T11:00:00Z"


def review(user, state="APPROVED", at=T1):
    return {"id": 1, "user": user, "state": state, "commit_id": "a1b2c3d4", "submitted_at": at,
            "dismissed_state": None, "dismissal_commit_id": None}


def test_latest_review_decides():
    assert decisive_reviews([]) == []
    assert decisive_reviews([review(BOB), review(BOB, "CHANGES_REQUESTED", T2)]) == [
        {"index": 0, "decisive": False}, {"index": 1, "decisive": True}]


def test_tie_goes_to_later_position():
    assert decisive_reviews([review(BOB), review(BOB, "CHANGES_REQUESTED")]) == [
        {"index": 0, "decisive": False}, {"index": 1, "decisive": True}]


def test_ignored_reviews():
    assert decisive_reviews([review(BOB), review(BOB, "COMMENTED", T2)]) == [{"index": 0, "decisive": True}]
    assert decisive_reviews([review(None), review(BOB)]) == [{"index": 1, "decisive": True}]
