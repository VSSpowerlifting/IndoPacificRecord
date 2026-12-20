"""
Workflow ordering contract.

The daily workflow's correctness is largely a property of step ORDER, and order
is easy to break silently in a later edit. These tests parse
`.github/workflows/daily_update.yml` as text and assert the orderings that
matter, so a reordering fails here rather than in production at 12:23 UTC.

Deliberately text-based: PyYAML is not a dependency of this project, and adding
one to the daily collection path to parse a file we only need to check the shape
of would be the wrong trade. The assertions key off step names, which are stable
and human-meaningful.

Nothing here contacts GitHub or deploys. Only the Health gate's and the alert's
own shell is run, in a temporary folder with a stand-in checker.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

WORKFLOW = REPO_ROOT / ".github" / "workflows" / "daily_update.yml"


def workflow_text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def step_names(text: str):
    """Step names in file order."""
    return re.findall(r"^      - name:\s*(.+?)\s*$", text, re.M)


def job_text(text: str, job: str) -> str:
    """One top-level job's block: from its header to the next job header."""
    match = re.search(r"^  %s:\n" % re.escape(job), text, re.M)
    if match is None:
        raise AssertionError("no job %r in the workflow" % job)
    rest = text[match.end():]
    following = re.search(r"^  [A-Za-z_][\w-]*:\s*$", rest, re.M)
    return text[match.start():match.end() + (following.start() if following else len(rest))]


def index_of(names, fragment: str) -> int:
    for i, name in enumerate(names):
        if fragment.lower() in name.lower():
            return i
    raise AssertionError(
        "no workflow step matching %r; steps are: %s" % (fragment, names))


def strip_comment(line: str) -> str:
    """
    Drop a trailing shell/YAML comment, honouring quotes.

    Stripping only whole-line comments was not enough: a trailing
    `fetch-depth: 0   # ... push-back step` or `echo hi  # git push` puts the
    command vocabulary these tests key off into a line that survives, so a step
    could appear to push, or appear to verify, purely from prose. Quote-aware
    because the workflow legitimately contains `echo "### ..."`, where the hash
    is data rather than a comment.

    A `#` opens a comment only outside quotes and at the start of a word, which
    is the shell's own rule. Backslash escapes are not modelled; the workflow
    contains none, and a test parser that silently guessed at them would be
    worse than one with a stated limit.
    """
    out = []
    quote = None
    prev_ws = True                      # start of line counts as a word break
    for ch in line:
        if quote is not None:
            out.append(ch)
            if ch == quote:
                quote = None
            prev_ws = False
        elif ch in ("'", '"'):
            quote = ch
            out.append(ch)
            prev_ws = False
        elif ch == "#" and prev_ws:
            break
        else:
            out.append(ch)
            prev_ws = ch.isspace()
    return "".join(out).rstrip()


def step_blocks(text: str):
    """
    (name, executable-body) per step.

    Comments are stripped from the body: the workflow's comments quote the very
    commands under test (`git pull --rebase`, `git push`), and matching prose
    would attribute a rebase to whichever step the comment happens to precede.
    """
    parts = re.split(r"^      - name:", text, flags=re.M)[1:]
    out = []
    for part in parts:
        lines = part.splitlines()
        name = lines[0].strip()
        body = "\n".join(strip_comment(line) for line in lines[1:])
        out.append((name, body))
    return out


class TestPrePipelineGates(unittest.TestCase):
    """Migrations and the offline suite must precede any collection."""

    def setUp(self):
        self.text = workflow_text()
        self.names = step_names(self.text)

    def test_migrations_apply_before_pipeline(self):
        self.assertLess(index_of(self.names, "Apply database migrations"),
                        index_of(self.names, "Run pipeline"))

    def test_migrations_verified_before_pipeline(self):
        self.assertLess(index_of(self.names, "Verify database schema"),
                        index_of(self.names, "Run pipeline"))

    def test_apply_precedes_verify(self):
        self.assertLess(index_of(self.names, "Apply database migrations"),
                        index_of(self.names, "Verify database schema"))

    def test_offline_suite_runs_before_pipeline(self):
        self.assertLess(index_of(self.names, "Run offline test suite"),
                        index_of(self.names, "Run pipeline"),
                        "tests must gate collection, not follow it")

    def test_reconciliation_contract_runs_before_pipeline(self):
        self.assertLess(index_of(self.names, "Reconciliation contract"),
                        index_of(self.names, "Run pipeline"))

    def test_tests_run_before_any_commit_or_deploy(self):
        suite = index_of(self.names, "Run offline test suite")
        for later in ("Commit updated database", "Deploy to GitHub Pages",
                      "Record successful run"):
            self.assertLess(suite, index_of(self.names, later))

    def test_db_cleanliness_asserted_after_tests(self):
        self.assertLess(index_of(self.names, "Run offline test suite"),
                        index_of(self.names, "Assert offline tests left the tracked"))
        self.assertLess(index_of(self.names, "Assert offline tests left the tracked"),
                        index_of(self.names, "Run pipeline"))


class TestPostRebaseVerification(unittest.TestCase):
    """
    Every rebase that can precede a push must verify the database first.

    The reconciler now migrates its output before merging rows, so these checks
    are ordinarily no-ops. They exist so a regressed database fails closed
    instead of reaching origin.
    """

    def setUp(self):
        self.text = workflow_text()

    def test_every_push_is_preceded_by_verification(self):
        offenders = []
        for name, block in step_blocks(self.text):
            if "git push" not in block:
                continue
            push_at = block.index("git push")
            verify_at = block.find("verify_db_current.py")
            if verify_at == -1 or verify_at > push_at:
                offenders.append(name)
        self.assertEqual(
            offenders, [],
            "these steps push without a preceding database verification: %s"
            % offenders,
        )

    def test_every_rebase_step_verifies(self):
        offenders = []
        for name, block in step_blocks(self.text):
            if "git pull --rebase" not in block:
                continue
            if "verify_db_current.py" not in block:
                offenders.append(name)
        self.assertEqual(
            offenders, [],
            "these steps rebase without verifying the result: %s" % offenders,
        )

    def test_verification_follows_the_rebase_not_precedes_it(self):
        for name, block in step_blocks(self.text):
            if "git pull --rebase" not in block or "verify_db_current.py" not in block:
                continue
            self.assertLess(
                block.index("git pull --rebase"),
                block.index("verify_db_current.py"),
                "%s verifies before its rebase, which proves nothing" % name,
            )


class TestRepairIsScoped(unittest.TestCase):
    """
    `--repair` may only appear on a path that commits pla_watch.db, and must be
    provably included in the pushed commit.
    """

    def setUp(self):
        self.text = workflow_text()

    def test_repair_only_on_db_committing_paths(self):
        for name, block in step_blocks(self.text):
            if "verify_db_current.py --repair" not in block:
                continue
            self.assertIn(
                "git add pla_watch.db", block,
                "%s repairs the database but does not commit it" % name,
            )

    def test_repair_paths_prove_inclusion_in_the_pushed_commit(self):
        for name, block in step_blocks(self.text):
            if "verify_db_current.py --repair" not in block:
                continue
            self.assertIn(
                "git diff --quiet HEAD -- pla_watch.db", block,
                "%s does not prove the repaired database is in the commit "
                "it pushes" % name,
            )
            # A second, non-repairing verification must gate the push.
            tail = block[block.index("git diff --quiet HEAD -- pla_watch.db"):]
            self.assertIn(
                "verify_db_current.py", tail,
                "%s does not re-verify after repairing" % name,
            )

    def test_marker_paths_do_not_repair(self):
        for fragment in ("billing-failure marker", "Record successful run"):
            for name, block in step_blocks(self.text):
                if fragment.lower() not in name.lower():
                    continue
                self.assertNotIn(
                    "--repair", block,
                    "%s is a marker-only path and must not alter the database"
                    % fragment,
                )

    def test_marker_paths_guard_their_staging_scope(self):
        for fragment in ("billing-failure marker", "Record successful run"):
            for name, block in step_blocks(self.text):
                if fragment.lower() not in name.lower():
                    continue
                self.assertIn(
                    "Scope violation", block,
                    "%s does not guard against staging unrelated files"
                    % fragment,
                )


class TestPreservedSemantics(unittest.TestCase):
    """Remediation must not have altered existing publication behaviour."""

    def setUp(self):
        self.text = workflow_text()
        self.names = step_names(self.text)

    def test_no_force_push(self):
        self.assertNotIn("push --force", self.text)
        self.assertNotIn("push -f ", self.text)

    def test_persist_on_failure_still_gated_on_failure(self):
        self.assertIn("failure() &&", self.text)

    def test_billing_marker_still_runs_always(self):
        self.assertIn("always() &&", self.text)

    def test_health_gate_is_still_last(self):
        names = step_names(job_text(self.text, "update"))
        self.assertEqual(index_of(names, "Health gate"), len(names) - 1)

    def test_health_gate_still_follows_deploy_and_success_marker(self):
        gate = index_of(self.names, "Health gate")
        self.assertGreater(gate, index_of(self.names, "Deploy to GitHub Pages"))
        self.assertGreater(gate, index_of(self.names, "Record successful run"))

    def test_validator_still_gates_deploy(self):
        self.assertLess(index_of(self.names, "Validate rendered output"),
                        index_of(self.names, "Deploy to GitHub Pages"))

    def test_persist_step_still_commits_only_the_database(self):
        for name, block in step_blocks(self.text):
            if "Persist scraped articles" not in name:
                continue
            self.assertNotIn(
                "git add pla_watch.db output/", block,
                "the persist path must never stage output/ — it would bypass "
                "the validator gate",
            )


class TestVietnamHandoffStep(unittest.TestCase):
    """The private Vietnam handoff is admitted before the pipeline renders, off
    by default, and a hold never fails the shared Daily."""

    def setUp(self):
        self.text = workflow_text()
        self.names = step_names(self.text)
        self.body = dict(step_blocks(self.text))["Admit Vietnam Daily handoff"]

    def test_runs_after_gates_and_before_pipeline(self):
        step = index_of(self.names, "Admit Vietnam Daily handoff")
        self.assertLess(index_of(self.names, "Verify database schema"), step)
        self.assertLess(index_of(self.names, "Reconciliation contract"), step)
        self.assertLess(step, index_of(self.names, "Run pipeline"))

    def test_owner_switch_and_no_failure_propagation(self):
        self.assertIn("vars.VIETNAM_DAILY_HANDOFF_ENABLED == 'true'", self.body)
        self.assertIn("steps.timecheck.outputs.should_run == 'true'", self.body)
        self.assertIn("continue-on-error: true", self.body)
        self.assertIn("|| status=$?", self.body)

    def test_only_the_handoff_secrets_reach_the_step(self):
        secrets = set(re.findall(r"secrets\.([A-Z_]+)", self.body))
        self.assertEqual(secrets, {"VIETNAM_PRIVATE_BRIDGE_KEY",
                                   "VIETNAM_SOURCE_USE_REVIEW_KEY",
                                   "VIETNAM_PRIVATE_PROVENANCE_TOKEN"})
        self.assertNotIn("ANTHROPIC_API_KEY", self.body)
        self.assertIn("python -m core.vietnam_daily_handoff --database pla_watch.db",
                      self.body)
        self.assertNotRegex(self.body, r"git (add|commit|push)")


class TestSourceHealthAlertIsNotADeployFailure(unittest.TestCase):
    """A published Daily with source-health problems stays visible and notified,
    but the job that collected, committed and deployed concludes success."""

    def setUp(self):
        self.text = workflow_text()
        self.update = job_text(self.text, "update")
        self.alert = job_text(self.text, "source-health")
        self.gate = dict(step_blocks(self.update))["Health gate"]

    def test_gate_records_and_exports_problems_then_succeeds(self):
        self.assertIn("id: health", self.update.split("- name: Health gate", 1)[1][:80])
        self.assertIn("health_problems: ${{ steps.health.outputs.problems }}", self.update)
        self.assertIn("health_summary: ${{ steps.health.outputs.summary }}", self.update)
        self.assertIn('echo "problems=${PROBLEMS}"', self.gate)
        self.assertIn('>> "$GITHUB_OUTPUT"', self.gate)
        self.assertNotIn("exit 1", self.gate)
        # The problems stay annotated where they were found.
        for title in ("Shared Daily handoff failed", "API account blocked", "Source liveness"):
            self.assertIn("::error title=" + title, self.gate)

    def test_alert_job_runs_only_after_a_successful_update_that_found_problems(self):
        self.assertIn("name: Source health alert (site published)", self.alert)
        self.assertIn("needs: update", self.alert)
        condition = re.search(r"^    if: (.+)$", self.alert, re.M).group(1)
        self.assertEqual(condition, "needs.update.outputs.health_problems != '' && "
                                    "needs.update.outputs.health_problems != '0'")
        # No status function: GitHub's implicit success() keeps an `update`
        # failure from being duplicated or masked by this alert.
        self.assertNotRegex(condition, r"\b(?:always|failure|cancelled|success)\s*\(")

    def test_alert_job_fails_loudly_and_holds_no_write_scope(self):
        self.assertIn("permissions: {}", self.alert)
        self.assertNotIn("uses:", self.alert)
        self.assertNotIn("secrets.", self.alert)
        self.assertIn("::error title=Source health alert (site published)::", self.alert)
        self.assertIn("This is not a deploy failure.", self.alert)
        self.assertIn("exit 1", self.alert)
        # Outputs reach the shell through env, never interpolated into run:.
        run = self.alert.split("run: |", 1)[1]
        self.assertNotIn("${{", run)

    def shell(self, block, cwd, **env):
        script = textwrap.dedent(block.split("        run: |\n", 1)[1])
        (cwd / "bin").mkdir(exist_ok=True)
        if not (cwd / "bin" / "python").exists():
            (cwd / "bin" / "python").symlink_to(sys.executable)
        return subprocess.run(
            ["bash", "-e", "-c", script], cwd=cwd, capture_output=True, text=True,
            env=dict(os.environ, TODAY_NY="2026-12-19", SHARED_DAILY_FETCH_FAILURES="0",
                     GITHUB_OUTPUT=str(cwd / "output"), GITHUB_STEP_SUMMARY=str(cwd / "summary"),
                     PATH=str(cwd / "bin") + os.pathsep + os.environ["PATH"], **env))

    def test_the_alert_names_the_unhealthy_sources(self):
        named = ("import os; open(os.environ['UNHEALTHY_SOURCES_FILE'], 'w', encoding='utf-8')"
                 ".write('MOD China (国防部), Example $(x) source')\n")
        for checker, problems, summary in (
                (named + "raise SystemExit(1)\n", "1",
                 "source liveness: MOD China (国防部), Example $(x) source"),
                ("raise RuntimeError('broken checker')\n", "1", "source liveness"),
                ("raise SystemExit(0)\n", "0", "")):
            with self.subTest(summary=summary), tempfile.TemporaryDirectory() as tmp:
                cwd = Path(tmp)
                (cwd / "scripts").mkdir()
                (cwd / "scripts" / "check_source_liveness.py").write_text(
                    checker, encoding="utf-8")
                gate = self.shell(self.gate, cwd)
                self.assertEqual(gate.returncode, 0, gate.stderr)
                self.assertEqual((cwd / "output").read_text(encoding="utf-8").splitlines(),
                                 ["problems=" + problems, "summary=" + summary])
                if problems == "0":
                    continue
                alert = self.shell(dict(step_blocks(self.alert))["Source health alert"], cwd,
                                   HEALTH_PROBLEMS=problems, HEALTH_SUMMARY=summary)
                self.assertEqual(alert.returncode, 1)
                self.assertIn("1 source-health problem(s): %s." % summary, alert.stdout)

    def test_only_two_jobs(self):
        jobs = re.findall(r"^  ([A-Za-z_][\w-]*):\s*$", self.text.split("\njobs:\n", 1)[1], re.M)
        self.assertEqual(jobs, ["update", "source-health"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
