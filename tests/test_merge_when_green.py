"""scripts/merge_when_green.py: merge only when the exact head is fully green.

Offline: synthetic GitHub API payloads only, no network and no gh call.
"""
import contextlib
import importlib.util
import io
import unittest
from pathlib import Path
from unittest import mock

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
LISTED = "VSSpowerlifting/IndoPacificRecord"
UNLISTED = "example/unlisted"


def call_main(argv, runs=GREEN, status=None, base_name=None):
    """Run main() against a fake API; return (exit code, output, API calls)."""
    calls = []

    def gh_json(*args):
        calls.append(args)
        if "PUT" in args:
            return {"merged": True, "sha": "c" * 40}
        if "check-runs" in args[-1]:
            return [{"check_runs": runs}]
        if "/status?" in args[-1]:
            return status or {"statuses": [], "total_count": 0}
        base = {"ref": "main", "repo": {"full_name": base_name}} if base_name else {"ref": "main"}
        return pr(title="Synthetic change", base=base)

    out = io.StringIO()
    with mock.patch.object(m, "gh_json", gh_json), contextlib.redirect_stdout(out):
        code = m.main(argv)
    return code, out.getvalue(), calls


def merged(calls):
    return any("PUT" in args for args in calls)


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

    def test_no_named_required_check_refuses(self):
        for required in ([], [""], ["  "], ["", ""], REQ + [""]):
            with self.subTest(required=required):
                self.assertIn("no_required_checks_configured",
                              m.verdict(pr(), GREEN, [], SHA, required))

    def test_the_public_repo_requires_offline_checks_by_default(self):
        self.assertEqual(m.DEFAULT_REQUIRED["VSSpowerlifting/IndoPacificRecord"], REQ)


class RequiredCheckConfiguration(unittest.TestCase):
    def assert_refused(self, argv, reason, runs=GREEN):
        code, out, calls = call_main(argv, runs)
        self.assertEqual(code, 1, out)
        self.assertTrue(out.startswith("REFUSED"), out)
        self.assertIn(reason, out)
        self.assertFalse(merged(calls))

    def test_an_unlisted_repository_without_require_is_refused(self):
        self.assert_refused(["--repo", UNLISTED, "7", SHA], "no_required_checks_configured")

    def test_a_blank_require_does_not_bypass_the_refusal(self):
        for repo in (UNLISTED, LISTED):
            for blank in ("", "   "):
                with self.subTest(repo=repo, blank=blank):
                    self.assert_refused(["--repo", repo, "7", SHA, "--require", blank],
                                        "no_required_checks_configured")

    def test_require_still_works_for_an_unlisted_repository(self):
        argv = ["--repo", UNLISTED, "7", SHA, "--require", "offline-checks"]
        code, out, calls = call_main(argv)
        self.assertEqual(code, 0, out)
        self.assertTrue(merged(calls))

    def test_a_named_check_must_still_exist_and_succeed(self):
        argv = ["--repo", UNLISTED, "7", SHA, "--require", "offline-checks"]
        self.assert_refused(argv, "required_missing:offline-checks", GREEN[1:])
        failed = [run("offline-checks", conclusion="failure", id=10)] + GREEN[1:]
        self.assert_refused(argv, "check_failed:offline-checks:failure", failed)
        skipped = [run("offline-checks", conclusion="skipped", id=10)] + GREEN[1:]
        self.assert_refused(argv, "required_not_success:offline-checks:skipped", skipped)

    def test_require_adds_to_the_default_of_a_listed_repository(self):
        argv = ["--repo", LISTED, "7", SHA, "--require", "retry-budget-offline"]
        code, out, calls = call_main(argv)
        self.assertEqual(code, 0, out)
        self.assertTrue(merged(calls))
        self.assert_refused(argv, "required_missing:offline-checks", GREEN[1:])
        skipped = [run("offline-checks", conclusion="skipped", id=10)] + GREEN[1:]
        self.assert_refused(argv, "required_not_success:offline-checks:skipped", skipped)
        self.assert_refused(argv, "required_missing:retry-budget-offline", GREEN[:1])

    def test_a_partial_list_of_commit_statuses_is_refused(self):
        page = [{"state": "success", "context": "s%d" % n} for n in range(100)]
        argv = ["--repo", LISTED, "7", SHA]
        code, out, calls = call_main(argv, status={"statuses": page, "total_count": 101})
        self.assertEqual(code, 1, out)
        self.assertIn("statuses_incomplete:100_of_101", out)
        self.assertFalse(merged(calls))
        code, out, _ = call_main(argv, status={"statuses": page, "total_count": 100})
        self.assertEqual(code, 0, out)
        code, out, calls = call_main(argv, status={"statuses": page})
        self.assertEqual(code, 1, out)
        self.assertIn("statuses_incomplete:100_of_None", out)
        self.assertFalse(merged(calls))

    def test_letter_case_or_a_former_name_does_not_drop_the_default(self):
        only_extra = [run("x", id=20)]
        for given, current in ((LISTED.lower(), None), ("example/former-name", LISTED)):
            argv = ["--repo", given, "7", SHA, "--require", "x"]
            code, out, calls = call_main(argv, runs=only_extra, base_name=current)
            self.assertEqual(code, 1, out)
            self.assertIn("required_missing:offline-checks", out)
            self.assertFalse(merged(calls))

    def test_a_listed_repository_needs_no_flag(self):
        code, out, calls = call_main(["--repo", LISTED, "7", SHA])
        self.assertEqual(code, 0, out)
        self.assertTrue(merged(calls))


class GreenLine(unittest.TestCase):
    def green_line(self, runs):
        code, out, _ = call_main(["--repo", LISTED, "7", SHA, "--dry-run"], runs)
        self.assertEqual(code, 0, out)
        return out

    def test_skipped_and_neutral_checks_are_named_apart_from_successes(self):
        out = self.green_line(GREEN + [run("advisory", conclusion="neutral", id=13)])
        self.assertIn("succeeded (2): offline-checks, retry-budget-offline; "
                      "skipped (1): path-filtered; neutral (1): advisory; "
                      "required ['offline-checks'] succeeded", out)

    def test_an_empty_group_says_none(self):
        self.assertIn("succeeded (1): offline-checks; skipped (0): none; neutral (0): none;",
                      self.green_line([run("offline-checks")]))

    def test_only_the_latest_run_of_a_name_is_reported(self):
        out = self.green_line([run("offline-checks", id=10), run("x", id=11),
                               run("x", conclusion="skipped", id=12)])
        self.assertIn("succeeded (1): offline-checks; skipped (1): x;", out)


if __name__ == "__main__":
    unittest.main()
