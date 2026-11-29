"""Fixture-only scenarios: NOT live-tested in v0.1 (see README).

Admin bypass, merge queue, Copilot agent pull requests, Dependabot and
bot-only approval, each run through the github/ layer and the core with
GitHub-shaped responses. Field values that are still unconfirmed live (for
example the merge-queue actor and the Copilot author type) are assumptions.

Run from the repository root: python3 -I tests/test_notlive.py
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from test_gh import (ALICE, BOB, CAROL, COPILOT, DEPENDABOT, OLD, R, FakeGitHub, activity, add_merge,  # noqa: E402
                     base_repo, compare, review, run_collect, sha, user)
import gh_collect  # noqa: E402

MERGE_QUEUE = user("github-merge-queue[bot]", 9919, "Bot")
ACTIONS_BOT = user("github-actions[bot]", 41898282, "Bot")
RENOVATE = user("renovate[bot]", 29139614, "Bot")


def config(allow=()):
    return {"allow_bots": list(allow), "agent_logins": list(gh_collect.DEFAULT_AGENT_LOGINS)}


class NotLive(unittest.TestCase):
    def setUp(self):
        self.fake = FakeGitHub()
        base_repo(self.fake)

    def one(self, author, reviews, commits=None, assignees=(), kind="pr_merge", actor=ALICE, cfg=None, suites=None):
        self.fake.add(R + "/activity", [activity(10, kind, sha(2), sha(11), actor, "2026-11-25T10:00:00Z"), OLD])
        compare(self.fake, sha(2), sha(11), [sha(11)])
        if commits is None:
            commits = [{"sha": sha(50), "author": author, "commit": {"message": "x"}}]
        add_merge(self.fake, 5, author, [sha(11)], sha(50), reviews, commits=commits, assignees=assignees)
        doc, out, _, _ = run_collect(self.fake, config=cfg or config(), suites_fake=suites)
        return out["results"][0], out

    def test_admin_bypass_on_approved_merge(self):
        suites = FakeGitHub()
        suites.add(R + "/rulesets/rule-suites",
                   [{"id": 1, "actor_id": 1, "actor_name": "alice", "after_sha": sha(11), "result": "bypass",
                     "ref": "refs/heads/main"}])
        result, out = self.one(ALICE, [review(1, BOB, "APPROVED", sha(50))], suites=suites)
        self.assertEqual(result["codes"], ["ADMIN_BYPASS", "APPROVED"])
        self.assertEqual(result["severity"], "warning")
        self.assertEqual(out["status"], "complete")

    def test_merge_queue_merge(self):
        result, _ = self.one(ALICE, [review(1, BOB, "APPROVED", sha(50))], kind="merge_queue_merge", actor=MERGE_QUEUE)
        self.assertIn("APPROVED", result["codes"])
        result, _ = self.one(ALICE, [], kind="merge_queue_merge", actor=MERGE_QUEUE)
        self.assertIn("NO_APPROVAL", result["codes"])

    def test_copilot_approved_by_its_requester(self):
        commits = [{"sha": sha(50), "author": COPILOT,
                    "commit": {"message": "x\n\nCo-authored-by: bob <2+bob@users.noreply.github.com>"}}]
        result, _ = self.one(COPILOT, [review(1, BOB, "APPROVED", sha(50))], commits=commits, assignees=[BOB])
        self.assertEqual(result["codes"], ["APPROVED", "BYPASS_NOT_CHECKED", "POSSIBLY_SELF_APPROVED"])

    def test_copilot_independent_approver(self):
        result, _ = self.one(COPILOT, [review(1, CAROL, "APPROVED", sha(50))], assignees=[BOB])
        self.assertIn("APPROVED", result["codes"])
        self.assertNotIn("POSSIBLY_SELF_APPROVED", result["codes"])
        self.assertNotIn("REQUESTER_UNKNOWN", result["codes"])

    def test_copilot_requester_unknown(self):
        result, _ = self.one(COPILOT, [review(1, CAROL, "APPROVED", sha(50))])
        self.assertIn("REQUESTER_UNKNOWN", result["codes"])

    def test_copilot_unreviewed(self):
        result, _ = self.one(COPILOT, [])
        self.assertIn("NO_APPROVAL", result["codes"])
        self.assertIn("BOT_MERGE", result["codes"])

    def test_dependabot_allowlisted(self):
        result, _ = self.one(DEPENDABOT, [], cfg=config(["dependabot[bot]"]))
        self.assertEqual(result["codes"], ["ALLOWLISTED_BOT_MERGE", "BYPASS_NOT_CHECKED"])

    def test_dependabot_not_allowlisted(self):
        result, _ = self.one(DEPENDABOT, [])
        self.assertIn("BOT_MERGE", result["codes"])
        self.assertIn("NO_APPROVAL", result["codes"])

    def test_dependabot_with_human_commit_is_not_allowlisted(self):
        commits = [{"sha": sha(49), "author": DEPENDABOT, "commit": {"message": "bump"}},
                   {"sha": sha(50), "author": ALICE, "commit": {"message": "fix"}}]
        result, _ = self.one(DEPENDABOT, [], commits=commits, cfg=config(["dependabot[bot]"]))
        self.assertIn("BOT_MERGE", result["codes"])
        self.assertNotIn("ALLOWLISTED_BOT_MERGE", result["codes"])

    def test_renovate_allowlisted_needs_its_own_entry(self):
        result, _ = self.one(RENOVATE, [], commits=[{"sha": sha(50), "author": RENOVATE, "commit": {"message": "x"}}],
                             cfg=config(["dependabot[bot]"]))
        self.assertIn("BOT_MERGE", result["codes"])

    def test_bot_only_approval(self):
        result, _ = self.one(ALICE, [review(1, ACTIONS_BOT, "APPROVED", sha(50))])
        self.assertIn("BOT_ONLY_APPROVAL", result["codes"])
        self.assertEqual(result["severity"], "flag")


if __name__ == "__main__":
    unittest.main()
