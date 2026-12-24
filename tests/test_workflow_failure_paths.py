"""
Which failures may persist the database, and which may not.

The 2026-08-14 defect (CI run 475) was not a bad command — every command in the
persist step was correct. It was a bad *predicate*: `failure()` is job-scoped, so
it was equally true when the pipeline had never run. Five pre-pipeline gates can
fail, none of them can have produced collection data, and all five reached a step
whose documented purpose is salvaging collected articles. It committed the test
residue the cleanliness gate had just rejected and pushed it as `483d154`, under
a message announcing a collection that did not happen.

String assertions cannot catch that class of bug, so these tests do two things
the rest of the contract suite does not:

  * evaluate the step's real `if:` expression against the nine job states it can
    actually be in, using a small evaluator for the GitHub expression subset the
    workflow uses; and
  * execute the step's real `run:` body in throwaway git repositories with a
    throwaway `origin`, to see what it actually commits and pushes.

Offline: no network, no GitHub, no production paths. Every repository, database
and remote here is a temporary file that is deleted again.
"""

from __future__ import annotations

import ast
import contextlib
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests.test_corpus_commit import corpus_repo               # noqa: E402
from tests.test_workflow_contract import (                     # noqa: E402
    WORKFLOW, step_blocks, strip_comment, workflow_text,
)

PERSIST_STEP = "Persist scraped articles"
PIPELINE_STEP = "Run pipeline"
SAVE_STEP = "Keep this run's database"


# ── Extracting a step's `if:` and `run:` ──────────────────────────────────────

def _step_source(name_fragment: str) -> str:
    """Raw text of one step, comments intact."""
    parts = re.split(r"^      - name:", workflow_text(), flags=re.M)[1:]
    for part in parts:
        if name_fragment.lower() in part.splitlines()[0].lower():
            return part
    raise AssertionError("no step matching %r" % name_fragment)


def _block_scalar(step_src: str, key: str) -> str:
    """
    The value of `key:` in a step, whether inline or a `|`/`>` block scalar.

    Written by hand rather than with PyYAML on purpose: the daily collection path
    must not grow a YAML dependency just so its tests can read it (the same trade
    test_workflow_contract.py documents).
    """
    lines = step_src.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^        %s:(.*)$" % re.escape(key), line)
        if not m:
            continue
        inline = m.group(1).strip()
        if inline and inline not in ("|", ">", "|-", ">-"):
            return inline
        body = []
        for follow in lines[i + 1:]:
            if follow.strip() == "":
                body.append("")
                continue
            if not follow.startswith("          "):
                break
            body.append(follow[10:])
        return "\n".join(body)
    raise AssertionError("step has no %r key" % key)


# ── A small evaluator for the GitHub expression subset in use ─────────────────

class ExprError(AssertionError):
    pass


def evaluate_if(expr: str, *, job_failed: bool, outputs: dict, outcomes: dict,
                cancelled: bool = False):
    """
    Evaluate a workflow `if:` expression.

    Supports exactly what the workflow uses: `&&`, `||`, parentheses, `==`, `!=`,
    single-quoted strings, `failure()`, `success()`, `always()`, `cancelled()`,
    `steps.<id>.outputs.<name>` and `steps.<id>.outcome`. Anything else raises
    rather than being quietly treated as truthy — a test that guesses about the
    predicate under test is worth nothing.

    An id that never ran yields '' for `outcome`, which is what Actions reports.
    A cancelled job (by hand or by its time limit) is neither failed nor
    successful: `failure()` is false in it even after a failed step.
    """
    tokens = re.findall(r"\(|\)|&&|\|\||==|!=|'[^']*'|[A-Za-z0-9_.]+", expr)
    pos = 0

    def peek():
        return tokens[pos] if pos < len(tokens) else None

    def take():
        nonlocal pos
        tok = tokens[pos]
        pos += 1
        return tok

    def primary():
        tok = take()
        if tok == "(":
            val = or_expr()
            if take() != ")":
                raise ExprError("unbalanced parentheses in %r" % expr)
            return val
        if tok.startswith("'"):
            return tok[1:-1]
        if tok == "failure":
            _call()
            return job_failed and not cancelled
        if tok == "success":
            _call()
            return not job_failed and not cancelled
        if tok == "always":
            _call()
            return True
        if tok == "cancelled":
            _call()
            return cancelled
        m = re.match(r"^steps\.([A-Za-z0-9_-]+)\.outputs\.([A-Za-z0-9_-]+)$", tok)
        if m:
            return outputs.get(m.group(1), {}).get(m.group(2), "")
        m = re.match(r"^steps\.([A-Za-z0-9_-]+)\.outcome$", tok)
        if m:
            return outcomes.get(m.group(1), "")
        m = re.match(r"^github\.([A-Za-z0-9_.]+)$", tok)
        if m:
            return outputs.get("github", {}).get(m.group(1).split(".")[-1], "")
        raise ExprError("unsupported token %r in %r" % (tok, expr))

    def _call():
        if peek() == "(":
            take()
            if take() != ")":
                raise ExprError("expected () in %r" % expr)

    def comparison():
        left = primary()
        while peek() in ("==", "!="):
            op = take()
            right = primary()
            left = (left == right) if op == "==" else (left != right)
        return left

    def and_expr():
        left = comparison()
        while peek() == "&&":
            take()
            right = comparison()
            left = bool(left) and bool(right)
        return left

    def or_expr():
        left = and_expr()
        while peek() == "||":
            take()
            right = and_expr()
            left = bool(left) or bool(right)
        return left

    value = or_expr()
    if pos != len(tokens):
        raise ExprError("trailing tokens in %r" % expr)
    return bool(value)


class TestEvaluatorIsHonest(unittest.TestCase):
    """The evaluator must not be the thing that passes the tests."""

    def test_known_expressions(self):
        cases = [
            ("failure()", True, dict(job_failed=True)),
            ("failure()", False, dict(job_failed=False)),
            ("success()", True, dict(job_failed=False)),
            ("always()", True, dict(job_failed=True)),
            ("failure()", False, dict(job_failed=True, cancelled=True)),
            ("success()", False, dict(job_failed=False, cancelled=True)),
            ("always()", True, dict(job_failed=False, cancelled=True)),
            ("cancelled()", True, dict(job_failed=False, cancelled=True)),
            ("cancelled()", False, dict(job_failed=True)),
        ]
        for expr, expected, kw in cases:
            self.assertEqual(
                evaluate_if(expr, outputs={}, outcomes={}, **kw), expected, expr)

    def test_operator_precedence_and_parentheses(self):
        self.assertTrue(evaluate_if(
            "failure() && (steps.p.outcome == 'success' || "
            "steps.p.outcome == 'failure')",
            job_failed=True, outputs={}, outcomes={"p": "failure"}))
        self.assertFalse(evaluate_if(
            "failure() && (steps.p.outcome == 'success' || "
            "steps.p.outcome == 'failure')",
            job_failed=True, outputs={}, outcomes={"p": "skipped"}))

    def test_unknown_token_raises_rather_than_passing(self):
        with self.assertRaises(ExprError):
            evaluate_if("mystery.thing", job_failed=True, outputs={}, outcomes={})

    def test_missing_outcome_is_empty_string_not_truthy(self):
        self.assertFalse(evaluate_if(
            "steps.p.outcome == 'failure'",
            job_failed=True, outputs={}, outcomes={}))


# ── The nine job states the persist step can be in ───────────────────────────

def _persist_predicate(*, job_failed, should_run, pipeline_outcome, cancelled=False,
                       step=PERSIST_STEP):
    return evaluate_if(
        _block_scalar(_step_source(step), "if"),
        job_failed=job_failed, cancelled=cancelled,
        outputs={"timecheck": {"should_run": should_run}},
        outcomes={"pipeline": pipeline_outcome},
    )


class TestPersistEligibility(unittest.TestCase):
    """
    Each case is a real situation the daily run can be in. The comment on each
    is the reason the answer is what it is — not a restatement of the assertion.
    """

    # ── Cases 1–5: the pipeline never ran, so there is nothing to salvage ──

    def test_1_migration_apply_failure_does_not_persist(self):
        self.assertFalse(_persist_predicate(
            job_failed=True, should_run="true", pipeline_outcome="skipped"))

    def test_2_migration_verification_failure_does_not_persist(self):
        self.assertFalse(_persist_predicate(
            job_failed=True, should_run="true", pipeline_outcome="skipped"))

    def test_3_offline_test_failure_does_not_persist(self):
        self.assertFalse(_persist_predicate(
            job_failed=True, should_run="true", pipeline_outcome="skipped"))

    def test_4_reconciliation_contract_failure_does_not_persist(self):
        self.assertFalse(_persist_predicate(
            job_failed=True, should_run="true", pipeline_outcome="skipped"))

    def test_5_db_cleanliness_gate_failure_does_not_persist(self):
        """
        This is CI run 475 exactly. Under the old `failure()`-only predicate it
        was true, and the step pushed the residue the gate had just rejected.
        """
        self.assertFalse(_persist_predicate(
            job_failed=True, should_run="true", pipeline_outcome="skipped"))

    def test_5b_an_id_that_never_ran_is_not_eligible(self):
        """Belt and braces: an unset outcome must not read as eligible."""
        self.assertFalse(_persist_predicate(
            job_failed=True, should_run="true", pipeline_outcome=""))

    # ── Case 6: the pipeline ran and failed — the reason this step exists ──

    def test_6_pipeline_failure_persists(self):
        self.assertTrue(_persist_predicate(
            job_failed=True, should_run="true", pipeline_outcome="failure"))

    # ── Case 7: the ruling ────────────────────────────────────────────────

    def test_7_pipeline_success_then_downstream_failure_persists(self):
        """
        Output validation failing after a clean pipeline still destroys the day
        unless the database is salvaged: the normal commit carries implicit
        success() and is skipped. Salvage is database-only, so the unvalidated
        render still cannot reach production.
        """
        self.assertTrue(_persist_predicate(
            job_failed=True, should_run="true", pipeline_outcome="success"))

    # ── Case 8: nothing failed ────────────────────────────────────────────

    def test_8_successful_run_uses_the_normal_commit_path_only(self):
        self.assertFalse(_persist_predicate(
            job_failed=False, should_run="true", pipeline_outcome="success"))

    # ── Case 9: cancelled by hand or by a time limit ──────────────────────

    #: What reads the pipeline's work after it stopped.
    AFTER = (SAVE_STEP, PERSIST_STEP, "Commit LLM usage telemetry")

    def test_9_a_cancelled_run_keeps_what_the_pipeline_collected(self):
        """Cancelled while it ran, or after it had succeeded or failed."""
        for step in self.AFTER:
            for outcome in ("cancelled", "success", "failure"):
                with self.subTest(step=step, outcome=outcome):
                    self.assertTrue(_persist_predicate(
                        step=step, job_failed=outcome == "failure", cancelled=True,
                        should_run="true", pipeline_outcome=outcome))

    def test_9b_a_run_cancelled_before_its_pipeline_keeps_nothing(self):
        """Cancelled in the offline tests, say: the database may hold residue."""
        for step in self.AFTER:
            for outcome, should_run in (("skipped", "true"), ("", "true"), ("cancelled", "false")):
                with self.subTest(step=step, outcome=outcome, should_run=should_run):
                    self.assertFalse(_persist_predicate(
                        step=step, job_failed=False, cancelled=True,
                        should_run=should_run, pipeline_outcome=outcome))

    # ── Guard rails ───────────────────────────────────────────────────────

    def test_guarded_run_never_persists(self):
        for outcome in ("skipped", "", "failure", "success"):
            self.assertFalse(_persist_predicate(
                job_failed=True, should_run="false", pipeline_outcome=outcome),
                "should_run=false must never persist (outcome=%r)" % outcome)

    def test_the_old_predicate_would_fail_these_tests(self):
        """
        Proof the suite has teeth: the predicate as it stood on 2026-08-14 is
        true for the pre-pipeline cases above, so this test would fail if the
        fix were reverted to it.
        """
        old = "failure() && steps.timecheck.outputs.should_run == 'true'"
        self.assertTrue(evaluate_if(
            old, job_failed=True,
            outputs={"timecheck": {"should_run": "true"}},
            outcomes={"pipeline": "skipped"}),
            "the old predicate is supposed to be the bug — if this fails the "
            "test no longer describes run 475")

    def test_pipeline_step_has_the_id_the_predicate_depends_on(self):
        src = _step_source(PIPELINE_STEP)
        self.assertRegex(
            src, re.compile(r"^        id: pipeline\s*$", re.M),
            "the persist predicate reads steps.pipeline.outcome; without this "
            "id it silently evaluates to the empty string forever",
        )

    def test_predicate_actually_references_the_pipeline_outcome(self):
        expr = _block_scalar(_step_source(PERSIST_STEP), "if")
        self.assertIn(
            "steps.pipeline.outcome", expr,
            "persistence must be gated on proof the pipeline executed",
        )


# ── Executing the real shell body ────────────────────────────────────────────

class TestPersistBodyBehaviour(unittest.TestCase):
    """Runs the step's real `run:` body, and the real script it calls, in a
    throwaway repository with small databases on the production schema."""

    @classmethod
    def setUpClass(cls):
        cls.body = _block_scalar(_step_source(PERSIST_STEP), "run")
        cls.save = _block_scalar(_step_source(SAVE_STEP), "run")

    def setUp(self):
        self.repo = corpus_repo(self)
        shims = self.repo.tmp / "bin"
        shims.mkdir()
        (shims / "python").write_text(
            '#!/bin/sh\nscript="$1"; shift\nexec "%s" "%s/$script" "$@"\n'
            % (sys.executable, REPO_ROOT))
        (shims / "python").chmod(0o755)
        self.env = {**os.environ, "PATH": "%s%s%s" % (shims, os.pathsep, os.environ["PATH"]),
                    "RUNNER_TEMP": str(self.repo.tmp), "GITHUB_RUN_ID": "77",
                    "GITHUB_RUN_ATTEMPT": "1"}

    def bash(self, body, **env):
        proc = subprocess.run(["bash", "-e", "-c", body], cwd=str(self.repo.work),
                              env={**self.env, **env}, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT)
        return proc.returncode, proc.stdout.decode("utf-8", "replace")

    def run_body(self, pipeline_outcome="failure", between=lambda: None):
        rc, out = self.bash(self.save)
        self.assertEqual(rc, 0, out)
        between()
        return self.bash(self.body, PIPELINE_OUTCOME=pipeline_outcome)

    def test_no_database_delta_creates_no_commit(self):
        rc, out = self.run_body()
        self.assertEqual(rc, 0, out)
        self.assertIn("No newly collected records to persist.", out)
        self.assertEqual(self.repo.subjects(), ["seed"], out)

    def test_only_the_database_is_committed_and_the_render_is_left_out(self):
        self.repo.collect("day")
        (self.repo.work / "output/index.html").write_text("UNVALIDATED RENDER")
        rc, out = self.run_body()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.repo.git("show", "--name-only", "--format=", "origin/main"),
                         "corpus/manifest.json\ncorpus/pages/0-0-0.part")
        self.assertIn("analysis incomplete", self.repo.subjects()[0])
        self.assertIn("day", self.repo.published())

    def test_message_does_not_claim_analysis_failed_when_it_did_not(self):
        self.repo.collect("day")
        rc, out = self.run_body(pipeline_outcome="success")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("analysis incomplete", self.repo.subjects()[0])
        self.assertIn("a later publication step did not finish", self.repo.subjects()[0])

    def test_a_pipeline_killed_while_writing_keeps_only_what_it_committed(self):
        """Killed inside a transaction whose pages had already reached the file."""
        self.repo.collect("day")
        killed = subprocess.run([sys.executable, "-c", """if 1:
            import os, signal, sqlite3, sys
            db = sqlite3.connect(sys.argv[1], isolation_level=None)
            db.execute("PRAGMA cache_size=1")
            db.execute("BEGIN")
            db.execute("UPDATE articles SET url = replace(url, 'day', 'half-written')")
            for column in range(200):
                db.execute("CREATE TABLE unfinished_%d (value)" % column)
            os.kill(os.getpid(), signal.SIGKILL)
            """, str(self.repo.work / "pla_watch.db")])
        self.assertEqual(killed.returncode, -signal.SIGKILL)
        left = [path for path in self.repo.work.glob("pla_watch.db-*") if path.stat().st_size]
        self.assertTrue(left, "the kill left no unfinished transaction behind")
        rc, out = self.run_body(pipeline_outcome="cancelled")
        self.assertEqual(rc, 0, out)
        self.assertIn("analysis incomplete", self.repo.subjects()[0])
        published = self.repo.published()
        self.assertIn("day", published)
        self.assertNotIn("half-written", published)

    def test_a_failed_commit_step_leaves_nothing_for_a_later_step_to_push(self):
        """The telemetry step pushes the branch. It must not carry the run's
        unvalidated commit, nor merge the salvaged rows a second time."""
        self.repo.collect("day")

        def commit_step_stopped():
            (self.repo.work / "output/index.html").write_text("UNVALIDATED RENDER")
            self.repo.git("commit", "-qam", "Daily update")
        rc, out = self.run_body("success", commit_step_stopped)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.repo.git("rev-parse", "HEAD"),
                         self.repo.git("rev-parse", "origin/main"))
        self.assertEqual(self.repo.git("status", "--porcelain"), "")
        self.assertEqual(self.repo.git("show", "origin/main:output/index.html"), "baseline render")


class TestPipelineStops(unittest.TestCase):
    """GitHub signals the process a step started, waits a few seconds and kills
    that process. Anything it had started itself keeps running."""

    def test_an_interrupt_reaches_the_pipeline_itself(self):
        tmp = Path(tempfile.mkdtemp(prefix="pipeline-stop-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        worker = tmp / "worker.py"
        worker.write_text(
            "import pathlib, sys, time\n"
            "here = pathlib.Path(__file__).parent\n"
            "try:\n"
            "    (here / 'started').write_text(sys.argv[1])\n"
            "    time.sleep(60)\n"
            "except KeyboardInterrupt:\n"
            "    (here / 'stopped').write_text('')\n"
            "    raise SystemExit(130)\n")
        (tmp / "python").write_text('#!/bin/sh\nexec "%s" "%s" "$1"\n' % (sys.executable, worker))
        (tmp / "python").chmod(0o755)
        (tmp / "step.sh").write_text(_block_scalar(_step_source(PIPELINE_STEP), "run"))
        for metadata_only, script in (("false", "pipeline.py"), ("true", "site/render.py")):
            with self.subTest(script):
                for name in ("started", "stopped"):
                    (tmp / name).unlink(missing_ok=True)
                step = subprocess.Popen(
                    ["bash", "-e", str(tmp / "step.sh")], start_new_session=True,
                    # A test run started in the background ignores interrupts.
                    preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),
                    env={**os.environ, "PATH": "%s%s%s" % (tmp, os.pathsep, os.environ["PATH"]),
                         "VPCP_METADATA_ONLY": metadata_only})
                try:
                    deadline = time.monotonic() + 30
                    while not (tmp / "started").exists() and time.monotonic() < deadline:
                        time.sleep(0.05)
                    time.sleep(0.2)
                    self.assertEqual((tmp / "started").read_text(), script)
                    step.send_signal(signal.SIGINT)
                    self.assertEqual(step.wait(timeout=15), 130)
                    self.assertTrue((tmp / "stopped").exists())
                finally:
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(step.pid, signal.SIGKILL)
                    step.wait()


# ── Parser robustness ────────────────────────────────────────────────────────

class TestCommentsCannotFoolTheParser(unittest.TestCase):
    """
    The contract suite decides whether a step pushes, rebases or verifies by
    looking for command text in its body. Prose that quotes those commands must
    therefore never survive into the body — from a whole-line comment or a
    trailing one.
    """

    SYNTHETIC = (
        "      - name: Innocent step\n"
        "        run: |\n"
        "          echo hello        # git push origin main\n"
        "          # git pull --rebase origin main\n"
        "          echo '#not-a-comment'\n"
        '          echo "### heading"\n'
    )

    def test_whole_line_comment_is_stripped(self):
        (_, body), = step_blocks(self.SYNTHETIC)
        self.assertNotIn("git pull --rebase", body)

    def test_trailing_comment_is_stripped(self):
        (_, body), = step_blocks(self.SYNTHETIC)
        self.assertNotIn("git push", body)

    def test_hash_inside_quotes_is_data_not_a_comment(self):
        (_, body), = step_blocks(self.SYNTHETIC)
        self.assertIn("'#not-a-comment'", body)
        self.assertIn('"### heading"', body)

    def test_real_workflow_keeps_its_quoted_hash(self):
        joined = "\n".join(b for _, b in step_blocks(workflow_text()))
        self.assertIn("### ❌ API account blocked", joined,
                      "a quoted hash was mistaken for a comment")

    def test_strip_comment_leaves_ordinary_lines_alone(self):
        self.assertEqual(strip_comment("  git push origin main"),
                         "  git push origin main")


# ── The tracked database must survive the suite ──────────────────────────────

TRACKED_FILENAME = "pla_watch.db"

#: Names that, in this repository, denote the repository root.
ROOT_NAMES = frozenset({"REPO_ROOT", "ROOT_DIR", "ROOT", "PROJECT_ROOT"})

#: Names conventionally bound to the tracked database. Consulted only for names
#: this module never assigns — an imported `DB_PATH` is the tracked file; one
#: assigned locally to a temporary path is not.
IMPORTED_TRACKED_NAMES = frozenset({"DB_PATH", "TRACKED_DB", "PROD_DB"})


def _sqlite_connect_names(tree):
    """
    Every local name that reaches `sqlite3.connect`, whatever the import style.

    Returns (module_aliases, function_names) — so `sqlite3.connect`,
    `_sq.connect`, `connect` and `db_connect` are all recognised. The previous
    guard matched the literal text `sqlite3.connect(` and therefore missed the
    exact line that caused run 475 (`import sqlite3 as _sq` … `_sq.connect`).
    """
    modules, funcs = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "sqlite3":
                    modules.add(alias.asname or "sqlite3")
        elif isinstance(node, ast.ImportFrom) and node.module == "sqlite3":
            for alias in node.names:
                if alias.name == "connect":
                    funcs.add(alias.asname or "connect")
    return modules, funcs


def _assignments(tree):
    """name -> [assigned value nodes]. Deliberately scope-insensitive: a test
    module that binds one name to both a temporary and the tracked path is
    already a problem worth flagging."""
    out = {}
    for node in ast.walk(tree):
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets = [node.target]
        for t in targets:
            if isinstance(t, ast.Name) and node.value is not None:
                out.setdefault(t.id, []).append(node.value)
    return out


def _denotes_tracked_db(node, assigned, depth=0):
    """
    Does this expression resolve to the tracked production database?

    True for `REPO_ROOT / "pla_watch.db"`, `str(prod)`, a bare `prod` bound to
    it, an imported `DB_PATH`, and `f"file:{prod}?mode=ro"` — the URI form is
    included deliberately: DECISION_LOG 2026-08-14 records that `mode=ro`
    cannot even open this WAL database without a `-shm`, so it is not an
    escape hatch for tests either.

    False for temporary and fixture paths, which never mention the repo root.
    """
    if node is None or depth > 4:
        return False
    subtree = list(ast.walk(node))
    names = {n.id for n in subtree if isinstance(n, ast.Name)}
    consts = {c.value for c in subtree
              if isinstance(c, ast.Constant) and isinstance(c.value, str)}

    # REPO_ROOT / "pla_watch.db", in any wrapper (str(), f-string, Path()).
    if any(TRACKED_FILENAME in c for c in consts) and (names & ROOT_NAMES):
        return True
    # config.DB_PATH / dbmod.DB_PATH style module attributes.
    if any(isinstance(a, ast.Attribute) and a.attr in IMPORTED_TRACKED_NAMES
           for a in subtree):
        return True
    # Names: resolve through local assignment, else fall back to convention.
    for name in names:
        if name in assigned:
            if any(_denotes_tracked_db(v, assigned, depth + 1)
                   for v in assigned[name]):
                return True
        elif name in IMPORTED_TRACKED_NAMES:
            return True
    return False


def tracked_db_connections(source: str):
    """
    [(lineno, rendered_call)] for every sqlite3 connection in `source` whose
    target resolves to the tracked database.

    Structural, not textual: it reads imports and assignments, so it is immune
    to aliasing. It stays small on purpose — this recognises one hazard, it is
    not a static analyser.
    """
    tree = ast.parse(source)
    modules, funcs = _sqlite_connect_names(tree)
    assigned = _assignments(tree)
    hits = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        is_connect = (
            (isinstance(fn, ast.Attribute) and fn.attr == "connect"
             and isinstance(fn.value, ast.Name) and fn.value.id in modules)
            or (isinstance(fn, ast.Name) and fn.id in funcs)
        )
        if not is_connect:
            continue
        target = node.args[0] if node.args else next(
            (kw.value for kw in node.keywords if kw.arg == "database"), None)
        if _denotes_tracked_db(target, assigned):
            hits.append((node.lineno, ast.dump(fn)))
    return hits


class TestTrackedDatabaseGuardItself(unittest.TestCase):
    """
    The detector is tested before it is trusted.

    Its predecessor was a regex that matched the literal `sqlite3.connect(` and
    silently missed the aliased call that actually caused run 475 — a guard
    nobody had pointed at the code it was supposed to catch. These cases are
    that missing proof.
    """

    MUST_FLAG = {
        "the exact pre-fix line (run 475)":
            "import sqlite3 as _sq\n"
            "prod = REPO_ROOT / 'pla_watch.db'\n"
            "con = _sq.connect(str(prod))\n",
        "plain module import":
            "import sqlite3\n"
            "con = sqlite3.connect(str(REPO_ROOT / 'pla_watch.db'))\n",
        "a different module alias":
            "import sqlite3 as sq3\n"
            "con = sq3.connect(str(REPO_ROOT / 'pla_watch.db'))\n",
        "from-import of connect":
            "from sqlite3 import connect\n"
            "prod = REPO_ROOT / 'pla_watch.db'\n"
            "con = connect(prod)\n",
        "from-import with an alias":
            "from sqlite3 import connect as db_connect\n"
            "prod = REPO_ROOT / 'pla_watch.db'\n"
            "con = db_connect(str(prod))\n",
        "database= keyword":
            "import sqlite3\n"
            "prod = REPO_ROOT / 'pla_watch.db'\n"
            "con = sqlite3.connect(database=prod)\n",
        "a mode=ro URI is not an escape hatch":
            "import sqlite3\n"
            "prod = REPO_ROOT / 'pla_watch.db'\n"
            "con = sqlite3.connect(f'file:{prod}?mode=ro', uri=True)\n",
        "indirection through a second name":
            "import sqlite3\n"
            "prod = REPO_ROOT / 'pla_watch.db'\n"
            "target = prod\n"
            "con = sqlite3.connect(str(target))\n",
        "an imported DB_PATH":
            "import sqlite3\n"
            "from config import DB_PATH\n"
            "con = sqlite3.connect(str(DB_PATH))\n",
    }

    MUST_NOT_FLAG = {
        "the canonical scratch-copy helper":
            "from scripts.reconcile_db import _read_only\n"
            "prod = REPO_ROOT / 'pla_watch.db'\n"
            "with _read_only(str(prod)) as con:\n"
            "    pass\n",
        "an ordinary temporary database":
            "import sqlite3\n"
            "con = sqlite3.connect(str(self.db_path))\n",
        "a tempfile path that happens to share the filename":
            "import sqlite3\n"
            "copy = Path(tmp) / 'pla_watch.db'\n"
            "con = sqlite3.connect(str(copy))\n",
        "a fixture database":
            "import sqlite3\n"
            "con = sqlite3.connect(str(FIXTURES / 'legacy.db'))\n",
        "a locally reassigned DB_PATH pointing at a temp file":
            "import sqlite3\n"
            "DB_PATH = tmp / 'scratch.db'\n"
            "con = sqlite3.connect(DB_PATH)\n",
        "merely naming the file in an assertion":
            "self.assertIn('pla_watch.db', block)\n"
            "self.assertEqual(REPO_ROOT / 'pla_watch.db', TRACKED)\n",
        "hashing the tracked file without connecting":
            "import hashlib\n"
            "TRACKED = REPO_ROOT / 'pla_watch.db'\n"
            "digest = hashlib.sha256(TRACKED.read_bytes()).hexdigest()\n",
        "a docstring mentioning the path":
            "'''connects to REPO_ROOT / \"pla_watch.db\" — or it used to.'''\n",
    }

    def test_flags_every_unsafe_import_style(self):
        for label, src in self.MUST_FLAG.items():
            with self.subTest(case=label):
                self.assertTrue(
                    tracked_db_connections(src),
                    "guard missed an unsafe connection: %s" % label)

    def test_does_not_flag_safe_code(self):
        for label, src in self.MUST_NOT_FLAG.items():
            with self.subTest(case=label):
                self.assertEqual(
                    tracked_db_connections(src), [],
                    "guard falsely flagged safe code: %s" % label)


class TestTrackedDatabaseIsNotOpenedForWriting(unittest.TestCase):
    """
    The regression that produced run 475's residue. The tracked database is
    WAL-mode, so a plain `sqlite3.connect()` is not a read: it creates -wal/-shm
    and can checkpoint pages back into the file.
    """

    TRACKED = REPO_ROOT / "pla_watch.db"

    def test_no_test_connects_to_the_tracked_database(self):
        offenders = []
        for path in sorted((REPO_ROOT / "tests").rglob("*.py")):
            try:
                hits = tracked_db_connections(
                    path.read_text(encoding="utf-8"))
            except SyntaxError as exc:
                self.fail("%s does not parse: %s" % (path, exc))
            offenders += ["%s:%d" % (path.relative_to(REPO_ROOT), line)
                          for line, _ in hits]
        self.assertEqual(
            offenders, [],
            "these tests connect to the tracked database; read a scratch copy "
            "via reconcile_db._read_only instead: %s" % offenders)

    def test_repeated_runs_leave_the_tracked_database_byte_identical(self):
        if not self.TRACKED.exists():
            self.skipTest("production database not present")
        import hashlib
        from tests.test_pipeline_compat import TestNeutralLanguagePersistence

        digest = lambda: hashlib.sha256(self.TRACKED.read_bytes()).hexdigest()
        before = digest()
        loader = unittest.TestLoader()
        for _ in range(3):
            suite = loader.loadTestsFromTestCase(TestNeutralLanguagePersistence)
            with open(os.devnull, "w") as sink:
                result = unittest.TextTestRunner(
                    stream=sink, verbosity=0).run(suite)
            self.assertTrue(result.wasSuccessful())
            self.assertEqual(
                digest(), before,
                "the tracked database changed while its own tests ran")


class TestTheCommitStep(unittest.TestCase):
    """The Daily's own commit step, run against a main that moves under it."""

    # Rendering and its checks need the whole site; the step's order and its
    # handling of the database and of Git are what is tested here.
    STUB = """#!/bin/sh
case "$1" in
  site/render.py) echo "$(ls corpus/pages | wc -l) $(cat corpus/manifest.json | grep generation)" > output/index.html; %s; exit 0;;
  scripts/validate_output.py|scripts/verify_frontend_delivery.py|-m) exit 0;;
esac
script="$1"; shift
case "$script" in scripts/verify_db_current.py) set -- "$@" --db pla_watch.db;; esac
exec "%s" "%s/$script" "$@"
"""

    def setUp(self):
        self.repo = corpus_repo(self)
        self.other = None
        self.step = _block_scalar(_step_source("Commit updated database and site output"), "run")

    def run_step(self, during_render=":"):
        shims = self.repo.tmp / "bin"
        shims.mkdir(exist_ok=True)
        (shims / "python").write_text(self.STUB % (during_render, sys.executable, REPO_ROOT))
        (shims / "python").chmod(0o755)
        env = {**os.environ, "PATH": "%s%s%s" % (shims, os.pathsep, os.environ["PATH"]),
               "RUNNER_TEMP": str(self.repo.tmp), "GITHUB_RUN_ID": "77", "GITHUB_RUN_ATTEMPT": "1"}
        proc = subprocess.run(["bash", "-e", "-c", self.step], cwd=str(self.repo.work), env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return proc.returncode, proc.stdout.decode("utf-8", "replace")

    def save(self):
        from scripts import corpus_commit
        corpus_commit.save(self.repo.tmp / "corpus", self.repo.work)

    def test_a_quiet_day_commits_the_database_and_the_site(self):
        self.repo.collect("day")
        self.save()
        rc, out = self.run_step()
        self.assertEqual(rc, 0, out)
        self.assertIn("day", self.repo.published())
        self.assertIn("Daily update", self.repo.subjects()[0])
        self.assertIn("output/index.html", self.repo.git("show", "--name-only", "--format=", "origin/main"))

    def test_a_push_lost_to_another_writer_starts_again_and_keeps_both(self):
        self.repo.collect("day")
        self.save()
        # Prepared now, pushed while the first attempt is rendering.
        push = self.repo.tmp / "race"
        self.repo.overtake(push=False)
        push.write_text("")
        rc, out = self.run_step("if [ -e '%s' ]; then rm '%s'; git -C '%s' push -q origin HEAD:main; fi"
                                % (push, push, self.repo.other))
        self.assertEqual(rc, 0, out)
        self.assertIn("starting again from the new main", out)
        self.assertEqual(self.repo.published(), {"published": 7000, "other": 7001, "day": 7002})
        self.assertEqual(len(self.repo.subjects()), 3)

    def test_a_render_that_writes_the_database_is_not_pushed(self):
        self.repo.collect("day")
        self.save()
        rc, out = self.run_step("'%s' -c \"import sqlite3; c=sqlite3.connect('pla_watch.db'); "
                                "c.execute('UPDATE articles SET summary_english=1'); c.commit()\""
                                % sys.executable)
        self.assertNotEqual(rc, 0, out)
        self.assertEqual(self.repo.subjects(), ["seed"])

    def test_repeating_a_finished_step_adds_nothing(self):
        self.repo.collect("day")
        self.save()
        self.assertEqual(self.run_step()[0], 0)
        rc, out = self.run_step()
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.repo.subjects()), 2)

if __name__ == "__main__":
    unittest.main(verbosity=2)
