"""scripts/merge_when_green.py: merge only when the exact head is fully green.

Offline: synthetic GitHub API payloads only, no network and no gh call.
"""
import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "merge_when_green", Path(__file__).resolve().parents[1] / "scripts/merge_when_green.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

SHA = "a" * 40
REQ = ["offline-checks"]


def pr(**change):
    p = {"state": "open", "draft": False, "base": {"ref": "main"}, "head": {"sha": SHA}}
    p.update(change)
    return p


def run(name, status="completed", conclusion="success", id=1):
    return {"name": name, "status": status, "conclusion": conclusion, "id": id}


GREEN = [run("offline-checks", id=10), run("retry-budget-offline", id=11),
         run("path-filtered", conclusion="skipped", id=12)]


class Verdict(unittest.TestCase):
    def test_all_completed_green_merges(self):
        self.assertEqual(m.verdict(pr(), GREEN, [], SHA, REQ), [])

    def test_a_running_required_check_refuses(self):
        # The #1170 failure: merged while offline-checks was still in progress.
        runs = [run("offline-checks", status="in_progress", conclusion=None, id=10)] + GREEN[1:]
        self.assertIn("check_incomplete:offline-checks", m.verdict(pr(), runs, [], SHA, REQ))

    def test_any_incomplete_or_failed_check_refuses(self):
        for r, reason in ((run("x", status="queued", conclusion=None, id=20), "check_incomplete:x"),
                          (run("x", conclusion="failure", id=20), "check_failed:x:failure"),
                          (run("x", conclusion="cancelled", id=20), "check_failed:x:cancelled"),
                          (run("x", conclusion="timed_out", id=20), "check_failed:x:timed_out"),
                          (run("x", conclusion="action_required", id=20),
                           "check_failed:x:action_required")):
            self.assertIn(reason, m.verdict(pr(), GREEN + [r], [], SHA, REQ))

    def test_a_skipped_or_missing_required_check_is_not_evidence(self):
        skipped = [run("offline-checks", conclusion="skipped", id=10)] + GREEN[1:]
        self.assertIn("required_not_success:offline-checks:skipped",
                      m.verdict(pr(), skipped, [], SHA, REQ))
        self.assertIn("required_missing:offline-checks", m.verdict(pr(), GREEN[1:], [], SHA, REQ))
        self.assertIn("no_checks_on_head", m.verdict(pr(), [], [], SHA, []))

    def test_the_latest_run_of_a_name_counts(self):
        rerun = [run("offline-checks", conclusion="failure", id=5)] + GREEN
        self.assertEqual(m.verdict(pr(), rerun, [], SHA, REQ), [])
        regressed = GREEN + [run("offline-checks", conclusion="failure", id=99)]
        self.assertIn("check_failed:offline-checks:failure",
                      m.verdict(pr(), regressed, [], SHA, REQ))

    def test_the_pr_must_be_open_ready_on_main_at_the_reviewed_head(self):
        for change, reason in (({"state": "closed"}, "pr_not_open"),
                               ({"draft": True}, "pr_is_draft"),
                               ({"base": {"ref": "release"}}, "base_not_main"),
                               ({"head": {"sha": "b" * 40}}, "head_moved")):
            self.assertIn(reason, m.verdict(pr(**change), GREEN, [], SHA, REQ))

    def test_commit_statuses_must_succeed(self):
        for state in ("pending", "failure", "error"):
            self.assertIn("status_%s:deploy" % state,
                          m.verdict(pr(), GREEN, [{"state": state, "context": "deploy"}], SHA, REQ))
        self.assertEqual(m.verdict(pr(), GREEN, [{"state": "success", "context": "d"}], SHA, REQ), [])

    def test_the_public_repo_requires_offline_checks_by_default(self):
        self.assertEqual(m.DEFAULT_REQUIRED["VSSpowerlifting/IndoPacificRecord"], REQ)


if __name__ == "__main__":
    unittest.main()
