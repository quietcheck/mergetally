"""Contract tests: replay real GitHub responses through github/ -> core.

Each folder under tests/contract/ holds one live run's recording (raw-responses.json), the
normalized input it produced (normalized-input.json) and its report (mergetally.json), all
scrubbed with the privacy scrubber (decision 0011). Replaying the recording must reproduce the
normalized input and the report exactly.

Run from the repository root: python3 -I tests/test_contract.py
"""

import json
import os
import sys
import unittest
import urllib.parse
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import main  # noqa: E402
from test_gh import replay_fetch  # noqa: E402

CONTRACT = os.path.join(ROOT, "tests", "contract")


def tracked(recording):
    """replay_fetch plus a record of which (path, query) entries were asked for."""
    keys = [(e["path"], e["query"]) for e in recording]
    inner = replay_fetch(recording)
    seen = set()

    def fetch(url, headers):
        parts = urllib.parse.urlsplit(url)
        seen.add((parts.path, parts.query))
        return inner(url, headers)
    return fetch, keys, seen


def load(folder, name):
    with open(os.path.join(CONTRACT, folder, name), encoding="utf-8") as handle:
        return json.load(handle)


def replay(folder):
    raw = load(folder, "raw-responses.json")
    expected_doc = load(folder, "normalized-input.json")
    repo = expected_doc["repo"]
    config = expected_doc["config"]
    env = {
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REPOSITORY": repo["owner"] + "/" + repo["name"],
        "INPUT_DAYS": str(expected_doc["window"]["days"]),
        "INPUT_MAX_REQUESTS": "900",
        "INPUT_GITHUB_TOKEN": "replay-token",
        "INPUT_ALLOW_BOTS": ",".join(config["allow_bots"]),
        "INPUT_AGENT_LOGINS": ",".join(config["agent_logins"]),
    }
    now = datetime.fromisoformat(expected_doc["window"]["until"].replace("Z", "+00:00"))
    fetch, keys, seen = tracked(raw["main"])
    doc, output, _summary, used = main.run(env, now, fetch=fetch, sleep=lambda s: None)
    return {"doc": doc, "output": output, "used": used, "expected_doc": expected_doc,
            "expected_output": load(folder, "mergetally.json"), "keys": keys, "seen": seen,
            "notes": list(expected_doc.get("notes", []))}


class Live20261127(unittest.TestCase):
    """M2 live check: scenarios S1-S8 and S10-S13 on a private test repository.

    SHAs, ids, logins and times in the data are scrubbed replacements (consistent across files).
    """

    @classmethod
    def setUpClass(cls):
        r = replay("live-2026-11-27")
        cls.doc, cls.output, cls.used = r["doc"], r["output"], r["used"]
        cls.expected_doc, cls.expected_output = r["expected_doc"], r["expected_output"]
        cls.keys, cls.seen = r["keys"], r["seen"]

    def test_recording_has_no_duplicate_requests(self):
        self.assertEqual(len(self.keys), len(set(self.keys)))

    def test_every_recorded_response_was_used(self):
        self.assertEqual(set(self.keys), self.seen)

    def test_normalized_input_matches(self):
        self.assertEqual(self.doc, self.expected_doc)

    def test_report_matches(self):
        self.assertEqual(json.loads(json.dumps(self.output)), self.expected_output)

    def test_same_requests_as_live(self):
        self.assertEqual(self.used, len(self.keys))

    def test_scenarios(self):
        by_pull = {}
        pushes = []
        for result in self.output["results"]:
            codes = set(result["codes"])
            if result["pull_numbers"]:
                for number in result["pull_numbers"]:
                    by_pull[number] = (result["kind"], codes)
            else:
                pushes.append((result["kind"], codes))
        expected = {1: "APPROVED", 2: "APPROVED", 3: "APPROVED", 4: "STALE_APPROVAL",
                    5: "NO_APPROVAL", 6: "NO_APPROVAL", 7: "NO_APPROVAL", 8: "NO_APPROVAL",
                    11: "APPROVED"}
        for number, code in expected.items():
            self.assertEqual(by_pull[number][0], "pr_merge", number)
            self.assertIn(code, by_pull[number][1], number)
        # S11: a direct push that marked open PR #9 merged.
        self.assertEqual(by_pull[9][0], "push")
        self.assertTrue({"DIRECT_PUSH", "NO_APPROVAL"} <= by_pull[9][1])
        # S13: open PR A (#10) is not credited; B (#11) is.
        self.assertNotIn(10, by_pull)
        # setup and S10 are plain direct pushes; S12 is a force push; the repository's
        # initial branch_creation is not a known change kind and stays unknown.
        self.assertEqual(sum(1 for kind, codes in pushes if kind == "push" and "DIRECT_PUSH" in codes), 2)
        self.assertTrue(any(kind == "force_push" and {"FORCE_PUSH", "UNKNOWN"} <= codes for kind, codes in pushes))
        self.assertTrue(any(kind is None and "UNKNOWN" in codes for kind, codes in pushes))
        # Incomplete only because S12 force-pushed main; that is the report's sole note.
        self.assertEqual(self.output["status"], "incomplete")
        self.assertEqual(self.output["notes"], ["history before a force push may be incomplete"])

    def test_scrubbed_placeholders_present(self):
        # The scrubber replaced both people with placeholders; the privacy check itself runs in
        # Scrub-Recording.ps1 against the private blocklist, which never enters this repository.
        text = json.dumps(self.expected_doc)
        # Double hyphens are not allowed in GitHub logins, so these can never be real accounts.
        self.assertIn('"login": "owner--user"', text)
        self.assertIn('"login": "reviewer--user"', text)


if __name__ == "__main__":
    unittest.main()
