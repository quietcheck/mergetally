from mt_approval import approval_code, qualifying_reviews

ALICE = {"login": "alice", "id": 1, "type": "User"}
BOB = {"login": "Bob", "id": 2, "type": "User"}
DEPENDABOT = {"login": "dependabot[bot]", "id": 49699333, "type": "Bot"}
HEAD = "a1b2c3d4"
OLD = "0f0f0f0f"


def review(user, state="APPROVED", commit=HEAD, dstate=None, dcommit=None):
    return {"id": 1, "user": user, "state": state, "commit_id": commit, "submitted_at": "2026-11-01T10:00:00Z",
            "dismissed_state": dstate, "dismissal_commit_id": dcommit}


def pull(reviews, rc=True, author=ALICE):
    return {"number": 1, "title": "Add feature", "author": author, "head_sha": HEAD,
            "merged_at": "2026-11-01T11:00:00Z", "merged_by": author,
            "assignees": {"complete": True, "items": []},
            "commits": {"complete": True, "items": [{"sha": "c0ffee", "author": author, "co_author_logins": []}]},
            "reviews": {"complete": rc, "items": list(reviews)}}


def test_approved():
    assert approval_code(pull([review(BOB)])) == "APPROVED"
    assert qualifying_reviews(pull([review(BOB)])) == [0]


def test_not_approved():
    assert approval_code(pull([])) == "NO_APPROVAL"
    assert approval_code(pull([review(BOB, commit=OLD)])) == "STALE_APPROVAL"
    assert approval_code(pull([review(DEPENDABOT)])) == "BOT_ONLY_APPROVAL"
    assert approval_code(pull([review(BOB, "DISMISSED", dstate="APPROVED")])) == "NO_APPROVAL"


def test_incomplete_reviews():
    assert approval_code(pull([review(BOB)], rc=False)) == "UNKNOWN"


def test_reviewer_not_comparable_with_author():
    author = {"login": None, "id": 1, "type": "User"}
    reviewer = {"login": "bob", "id": None, "type": "User"}
    assert approval_code(pull([review(reviewer)], author=author)) == "UNKNOWN"
    assert qualifying_reviews(pull([review(reviewer)], author=author)) == []
