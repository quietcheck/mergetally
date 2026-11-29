from mt_report import code_span, render_json, render_summary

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
CHANGE = {"id": 1, "kind": "pr_merge", "before": "fff000", "after": "aaa111", "actor": ALICE,
          "at": "2026-11-01T11:00:00Z", "pull_numbers": [1], "pulls_mapped": True}
CHECKED = {"checked": True, "complete": True, "items": []}
ENDING = [
    "APPROVED means a person approved the final commit of the pull request. It does not check that the merged content matches the reviewed content.",
    "",
    "mergetally does not check whether the approver had write access at review time or was a required code owner.",
    "",
    "Agent work committed under a personal account looks like that person's work.",
]


def doc(changes, pulls, suites=CHECKED, chc=True, puc=True):
    return {"repo": {"full_name": "acme/widgets"},
            "window": {"since": "2026-11-01T09:00:00Z", "until": "2026-11-01T12:00:00Z"},
            "changes": {"complete": chc, "items": list(changes)},
            "pulls": {"complete": puc, "items": list(pulls)},
            "rule_suites": suites, "config": CFG}


def test_code_span():
    assert code_span("a|b") == "`a\\|b`"
    assert code_span("a`b``c") == "`a'b''c`"
    assert code_span(None) == "-"
    assert code_span("x" * 250) == "`" + "x" * 200 + "`"


def test_render_json():
    assert render_json({}) == "{}\n"


def test_summary():
    expected = "\n".join([
        "# mergetally report (data: complete)",
        "",
        "Changes: 1 (flag 0, warning 0, unknown 0, ok 1)",
        "",
        "Counts:",
        "- APPROVED: 1",
        "",
        "| change | pull requests | codes | severity |",
        "| --- | --- | --- | --- |",
        "| 1 `pr_merge` `aaa111` by `alice` | #1 `Add feature` | APPROVED | ok |",
        "",
    ] + ENDING) + "\n"
    assert render_summary(doc([CHANGE], [GOOD])) == expected


def test_incomplete_and_unchecked():
    lines = render_summary(doc([CHANGE], [GOOD], chc=False, puc=False)).split("\n")
    assert lines[1] == "Some data could not be read. Incomplete collections: changes, pulls. Changes with UNKNOWN: 0."
    assert render_summary(doc([CHANGE], [GOOD], suites=None)).endswith(
        "Admin bypasses were not checked (set `bypass-token` to a token with Administration: Read-only).\n")
