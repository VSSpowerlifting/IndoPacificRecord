"""Offline Daily decisions: disposable Git snapshots and authenticated API mocks.

No production workflows, source fetches, model calls or tracked DB writes.
"""
import copy
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from scripts import code_qualification as q
from scripts import pr_ci_scope
from scripts.validate_output import validate
from tests.test_pr_ci_scope import add, mod, raw
from tests.test_pr_workflow_contract import _parse

ROOT = Path(__file__).resolve().parent.parent
ENVIRONMENT = "a" * 64


class API:
    def __init__(self, run, job):
        self.run, self.job = run, job
        self.calls = []

    def get(self, path):
        self.calls.append(path)
        if path == "actions/workflows/pr_offline_checks.yml":
            return {"id": 12, "path": q.WORKFLOW, "state": "active"}
        if path.startswith("actions/workflows/12/runs?"):
            return {"workflow_runs": [self.run]}
        if path == "actions/runs/42/attempts/2/jobs?per_page=100":
            return {"total_count": 1, "jobs": [self.job]}
        raise AssertionError("Unexpected API call: " + path)


class QualificationSnapshots(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.git = q.Git(self.root)
        self.git.run("init", "-q")
        self.git.run("config", "user.name", "Qualification test")
        self.git.run("config", "user.email", "qualification@example.invalid")
        for path, content in {
            "pipeline.py": "# original code\n",
            q.WORKFLOW: (ROOT / q.WORKFLOW).read_text(),
            ".github/workflows/daily_update.yml": (ROOT / ".github/workflows/daily_update.yml").read_text(),
            ".gitignore": "/pla_watch.db*\n",
            "corpus/manifest.json": "original manifest",
            "corpus/pages/0-0-0.part": "original part",
            "output/index.html": "original render",
            "output/data/articles.json": "[]",
            "docs/NOTE.md": "Synthetic operating note.\n",
            "README.md": "Synthetic readme.\n",
        }.items():
            self.write(path, content)
        self.commit("base")
        self.base = self.git.revision()
        self.write("pipeline.py", "# reviewed change\n")
        self.commit("PR head")
        self.head = self.git.revision()
        # Build a genuine two-parent synthetic merge without sharing any refs.
        tree = self.git.run("rev-parse", "HEAD^{tree}").decode().strip()
        self.synthetic = self.git.run("commit-tree", tree, "-p", self.base,
                                   "-p", self.head, "-m", "synthetic PR merge").decode().strip()
        # A squash merge on main need not retain the synthetic merge or PR head.
        self.git.run("checkout", "--detach", self.base)
        self.git.run("read-tree", "--reset", "-u", tree)
        self.commit("reviewed squash merge")
        self.current = self.git.revision()
        self.tested = self.current
        self.run = {"id": 42, "run_attempt": 2, "workflow_id": 12,
                    "repository": {"full_name": q.REPOSITORY},
                    "head_repository": {"full_name": q.REPOSITORY},
                    "event": "push", "head_branch": "main", "path": q.WORKFLOW,
                    "status": "completed", "conclusion": "success", "head_sha": self.tested}
        self.job = {"id": 99, "run_id": 42, "run_attempt": 2, "name": "offline-checks",
                    "status": "completed", "conclusion": "success", "head_sha": self.tested,
                    "labels": ["ubuntu-24.04"], "steps": [
                        {"name": name, "status": "completed", "conclusion": "success"}
                        for name in (*q.REQUIRED_STEPS,
                                     f"Qualification environment {ENVIRONMENT}")]}
        self.api = API(self.run, self.job)

    def write(self, path, content):
        dest = self.root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content)

    def commit(self, message):
        self.git.run("add", ".")
        self.git.run("commit", "-qm", message)

    def decision(self, environment=ENVIRONMENT, workflow=None):
        return q.decide(self.api, self.git, environment, workflow or self.current)

    def test_every_required_step_is_a_step_of_the_workflow(self):
        """A renamed step would send every Daily to the full suite."""
        workflow = (Path(q.__file__).resolve().parents[1] / q.WORKFLOW).read_text()
        for name in q.REQUIRED_STEPS:
            self.assertEqual(workflow.count("      - name: " + name + "\n"), 1, name)

    def test_trusted_full_main_push_with_exact_equivalent_inputs(self):
        result = self.decision()
        self.assertTrue(result["reused"], result)
        self.assertEqual(result["current"], self.current)
        self.assertEqual(result["evidence"]["tested"], self.tested)
        self.assertEqual(result["evidence"]["attempt"], 2)
        self.assertIn("attempts/2/jobs", self.api.calls[-1])

    def test_data_growth_and_operational_state_do_not_requalify_code(self):
        before = self.git.inputs(self.current)
        for path in ("corpus/manifest.json", "corpus/pages/0-0-0.part", "corpus/pages/0-0-1.part",
                     "output/index.html", "output/data/articles.json",
                     "output/record/new-98765.html", "output/week-2026-11-02.html",
                     ".github/state/last_daily_run_date.txt", ".github/state/llm_usage.jsonl"):
            self.write(path, "legitimate later snapshot")
        self.commit("routine data growth")
        self.assertEqual(before, self.git.inputs(self.git.revision()))
        self.assertTrue(self.decision()["reused"])

    def test_all_unknown_execution_inputs_invalidate(self):
        paths = ("pipeline.py", "requirements.txt", "uv.lock", q.WORKFLOW,
                 "tests/test_new.py", "migrations/999_new.sql", "site/preview/templates/base.html",
                 "analysis/prompts/new.txt", "config/source_policy.json", "desks/china/manifest.json",
                 "docs/source-rights.md", "state/unknown.json", "scripts/new_tool.py",
                 ".github/workflows/new.yml", "requirements-dev.txt", "docs/tool.py",
                 "docs/evidence/receipt/README.md", "README.md", "docs/SITE_MODES.md",
                 "briefs/NOTE.md", "site/NOTE.md", "corpus/loader.py", "corpus/pages/x.part")
        for path in paths:
            with self.subTest(path=path):
                prior = self.git.revision()
                self.write(path, "changed behavior")
                self.commit("changed input")
                result = self.decision()
                self.assertFalse(result["reused"])
                self.assertIn("execution inputs changed", result["reason"])
                self.git.run("checkout", "--detach", prior)

    def test_deleted_input_and_mutable_path_mode_change_invalidate(self):
        (self.root / "pipeline.py").unlink()
        self.commit("removed code")
        self.assertFalse(self.decision()["reused"])
        self.git.run("checkout", "--detach", self.current)
        self.git.run("update-index", "--chmod=+x", "output/index.html")
        self.git.run("commit", "-qm", "executable generated path")
        self.assertFalse(self.decision()["reused"])

    def test_wrong_repository_workflow_event_revision_attempt_or_runner(self):
        mutations = (
            ("run", "repository", {"full_name": "attacker/fork"}),
            ("run", "head_repository", {"full_name": "attacker/fork"}),
            ("run", "workflow_id", 13), ("run", "path", ".github/workflows/forged.yml"),
            ("run", "event", "workflow_dispatch"), ("run", "head_sha", self.base),
            ("run", "event", "pull_request"), ("run", "head_branch", "attacker"),
            ("job", "run_attempt", 1), ("job", "run_id", 43),
            ("job", "head_sha", self.base), ("job", "labels", ["self-hosted"]),
        )
        for kind, key, value in mutations:
            with self.subTest(kind=kind, key=key):
                target = getattr(self, kind)
                before = copy.deepcopy(target[key])
                target[key] = value
                self.assertFalse(self.decision()["reused"])
                target[key] = before

    def test_failed_skipped_cancelled_incomplete_and_focused_checks_rejected(self):
        for target in (self.run, self.job, *self.job["steps"]):
            for conclusion in ("failure", "skipped", "cancelled", None):
                with self.subTest(target=target.get("name", "run"), conclusion=conclusion):
                    target["conclusion"] = conclusion
                    self.assertFalse(self.decision()["reused"])
            target["conclusion"] = "success"
        self.run["status"] = "in_progress"
        self.assertFalse(self.decision()["reused"])
        self.run["status"] = "completed"
        # A success badge cannot override the scope recalculated from Git.
        for mode in ("focused", "docs"):
            with patch.object(self.git, "scope",
                              return_value=pr_ci_scope.classify(["docs/NOTE.md"]) if mode == "docs"
                              else pr_ci_scope.classify(["site/preview/timelines.css"])):
                self.assertFalse(self.decision()["reused"])

    def test_forged_or_missing_environment_receipt_rejected(self):
        receipt = self.job["steps"][-1]
        for name in ("qualified", f"Qualified inputs {self.synthetic} environment {ENVIRONMENT}",
                     f"Qualification environment {'b' * 64}"):
            with self.subTest(name=name):
                receipt["name"] = name
                self.assertFalse(self.decision()["reused"])
        self.job["steps"].pop()
        self.assertFalse(self.decision()["reused"])

    def test_pr_cannot_forge_a_trusted_synthetic_tree_or_workflow_revision(self):
        tree = self.git.run("rev-parse", self.tested + "^{tree}").decode().strip()
        foreign = self.git.run("commit-tree", tree, "-m", "unrelated root").decode().strip()
        merge = self.git.run("commit-tree", tree, "-p", foreign, "-p", self.head,
                             "-m", "wrong base").decode().strip()
        self.run.update(event="pull_request", head_sha=self.head)
        self.job["head_sha"] = self.head
        # Even an equivalent tree with hand-crafted merge parents and a green
        # full job cannot authenticate the PR's actually executed workflow.
        self.job["steps"][-1]["name"] = f"Qualified inputs {merge} environment {ENVIRONMENT}"
        result = self.decision()
        self.assertFalse(result["reused"])
        self.assertIn("trusted main-push", result["reason"])

    def test_wrong_main_revision_even_with_equal_tree_is_rejected(self):
        self.run["head_sha"] = self.synthetic
        self.job["head_sha"] = self.synthetic
        result = self.decision()
        self.assertFalse(result["reused"])
        self.assertIn("not an ancestor", result["reason"])

    def test_desk_and_bot_written_data_and_document_wording_are_accepted(self):
        # The paths that kept Daily on the fallback: bot-written official-link
        # pages, Brief pages and documentation-only merges (#1114).
        for path in ("output/briefs/brief-0042.html", "output/briefs/media/cover.webp",
                     "output/indonesia-official-links/2026-11.html",
                     "output/singapore-official-links/2026-12.html",
                     "output/the-pla-watch/posts/2026-08-15.json", "output/assets/new.js",
                     "output/new.py", "docs/NOTE.md", ".claude/agents/reviewer.md"):
            with self.subTest(path=path):
                if path.startswith(".claude/"):
                    # Present at test time, so only its wording changes below.
                    self.write(path, "Synthetic agent note.\n")
                    self.commit("add agent note")
                    self.current = self.tested = self.git.revision()
                    self.run["head_sha"] = self.job["head_sha"] = self.tested
                self.write(path, "later synthetic wording or data")
                self.commit("candidate differs only in data or document wording")
                result = self.decision()
                self.assertTrue(result["reused"], result)
                self.assertEqual(result["evidence"]["tested"], self.tested)

    def test_document_presence_mode_and_read_documents_stay_inputs(self):
        # Tests check that linked documents exist, so adding, deleting or
        # making one executable still changes the map. So does any document
        # that executed code reads (DOCS_READ).
        for change in ("delete", "chmod", "add", "read"):
            with self.subTest(change=change):
                prior = self.git.revision()
                if change == "delete":
                    (self.root / "docs/NOTE.md").unlink()
                elif change == "chmod":
                    (self.root / "docs/NOTE.md").chmod(0o755)
                elif change == "add":
                    self.write("docs/NEW_NOTE.md", "new synthetic note")
                else:
                    self.write("README.md", "reworded readme")
                self.commit("document " + change)
                result = self.decision()
                self.assertFalse(result["reused"])
                self.assertIn("execution inputs changed", result["reason"])
                self.git.run("checkout", "-q", "--detach", prior)

    def test_main_push_scope_runs_full_for_every_input_change(self):
        from scripts.pr_ci_scope import main_push_scope, Scope
        cases = (
            # path, content, expected main-push mode
            ("output/record/new-123.html", "new rendered record", "data"),
            ("output/new-code.js", "generated asset", "data"),
            ("docs/NOTE.md", "reworded note", "data"),
            # A PR with these diffs takes the docs / focused lane; on main the
            # push runs the full suite so it writes a reusable receipt.
            ("README.md", "reworded readme", "full"),
            ("docs/NEW_NOTE.md", "new note", "full"),
            ("site/preview/timelines.css", "body {}", "full"),
            ("pipeline.py", "# changed\n", "full"),
        )
        for path, content, expected in cases:
            with self.subTest(path=path):
                prior = self.git.revision()
                self.write(path, content)
                self.commit("push " + path)
                scope = main_push_scope(self.root, prior, self.git.revision(), [path])
                self.assertEqual(scope.mode, expected)
                if expected == "data":
                    self.assertEqual(scope, Scope("data", False, False))
                else:
                    self.assertTrue(scope.browser)
        prior = self.git.revision()
        self.git.run("update-index", "--chmod=+x", "output/index.html")
        self.git.run("commit", "-qm", "executable generated path")
        self.assertEqual(main_push_scope(self.root, prior, self.git.revision(),
                                         ["output/index.html"]).mode, "full")

    def test_data_lane_push_is_skipped_and_earlier_full_run_reused(self):
        # A later data-only main push runs no suite and writes no receipt.
        # Daily must reject that run as evidence and match the earlier full run.
        self.write("docs/NOTE.md", "reworded after the full run")
        self.write("output/indonesia-official-links/2026-11.html", "bot page")
        self.commit("data and wording push")
        data_push = self.git.revision()
        data_run = dict(self.run, id=41, run_attempt=1, head_sha=data_push)
        self.api.get = (lambda path, inner=self.api.get:
                        {"workflow_runs": [data_run, self.run]}
                        if path.startswith("actions/workflows/12/runs?") else inner(path))
        result = self.decision(workflow=data_push)
        self.assertTrue(result["reused"], result)
        self.assertEqual(result["evidence"]["tested"], self.tested)
        self.assertEqual(result["current"], data_push)
        # The data push alone is never evidence.
        self.api.get = (lambda path, inner=self.api.get:
                        {"workflow_runs": [data_run]}
                        if path.startswith("actions/workflows/12/runs?") else inner(path))
        result = self.decision(workflow=data_push)
        self.assertFalse(result["reused"])
        self.assertIn("did not run the full suite", result["reason"])

    def test_dirty_document_wording_and_data_do_not_block_but_read_documents_do(self):
        self.write("docs/NOTE.md", "working-tree wording")
        self.write("output/index.html", "working-tree render")
        self.assertTrue(self.decision()["reused"])
        self.write("README.md", "working-tree readme")
        self.assertFalse(self.decision()["reused"])

    def test_genuine_current_db_growth_still_passes_mandatory_runtime_check(self):
        from tests.test_migrations import build_legacy_db
        from tests.test_reconcile import migrate, add_run, add_article
        db = self.root / "pla_watch.db"
        build_legacy_db(db)
        migrate(db)
        add_run(db, 98765)
        add_article(db, 98765, 98765, "qualification-fixture")
        # Checkpoint disposable WAL before committing its self-contained image.
        with sqlite3.connect(db) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        for sidecar in self.root.glob("pla_watch.db-*"):
            sidecar.unlink()
        self.write("corpus/pages/0-0-0.part", "grown")
        self.commit("valid production snapshot growth")
        self.assertTrue(self.decision()["reused"])
        checked = subprocess.run([sys.executable, str(ROOT / "scripts/verify_db_current.py"),
                                  "--db", str(db)], capture_output=True)
        self.assertEqual(checked.returncode, 0, checked.stderr.decode())
        self.assertIn(b"integrity and foreign keys clean", checked.stdout)

    def test_current_environment_and_executing_daily_version_must_match(self):
        for environment in (None, "", "b" * 64):
            self.assertFalse(self.decision(environment)["reused"])
        self.write(".github/workflows/daily_update.yml", "different workflow")
        self.commit("workflow advanced since queue trigger")
        self.assertIn("executing Daily workflow differs", self.decision()["reason"])

    def test_unavailable_forged_or_incomplete_api_evidence_falls_back(self):
        for response in ({}, {"total_count": 2, "jobs": [self.job]}):
            with patch.object(self.api, "get", side_effect=lambda path: response):
                self.assertFalse(self.decision()["reused"])
        for failure in (OSError("offline"), TimeoutError("unavailable")):
            with patch.object(self.api, "get", side_effect=failure):
                self.assertFalse(self.decision()["reused"])
        self.api.run = dict(self.run, conclusion="failure")
        self.assertFalse(self.decision()["reused"])

    def test_replay_required_when_source_replay_was_applicable(self):
        with patch.object(self.git, "scope",
                          return_value=pr_ci_scope.classify(["tests/test_topic_pilot.py"])):
            self.assertFalse(self.decision()["reused"])
            self.job["steps"].append({"name": "Replay all frozen pilot sources and independent review excerpts",
                                      "status": "completed", "conclusion": "success"})
            self.assertTrue(self.decision()["reused"])

    def test_dirty_or_untracked_inputs_cannot_reuse(self):
        self.write("pipeline.py", "uncommitted executable")
        self.assertFalse(self.decision()["reused"])
        self.git.run("restore", "pipeline.py")
        self.write("untracked.py", "untracked executable")
        self.assertFalse(self.decision()["reused"])

    def test_qualified_code_does_not_validate_broken_current_output(self):
        self.write("output/index.html", "{{ broken render }}")
        self.write("output/data/articles.json", "not json")
        self.commit("broken data/render snapshot")
        self.assertTrue(self.decision()["reused"])
        errors, _ = validate(self.root / "output")
        self.assertTrue(any("unrendered Jinja" in e for e in errors))
        self.assertTrue(any("does not parse" in e for e in errors))

    def test_qualified_code_does_not_validate_broken_current_database(self):
        with sqlite3.connect(self.root / "pla_watch.db") as db:
            db.execute("CREATE TABLE incorrect (id INTEGER)")
        self.write("corpus/pages/0-0-0.part", "wrong")
        self.commit("invalid production schema")
        self.assertTrue(self.decision()["reused"])
        result = subprocess.run([sys.executable, str(ROOT / "scripts/verify_db_current.py"),
                                 "--db", str(self.root / "pla_watch.db")], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"not fully current", result.stderr)


class ResolvedEnvironment(unittest.TestCase):
    """Declared-pin identity over a disposable requirements file and a fake
    Playwright package directory; no browser, apt or network."""

    IMAGE = {"ImageOS": "ubuntu24", "ImageVersion": "20261031.1",
             "RUNNER_OS": "Linux", "RUNNER_ARCH": "X64"}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "checkout"
        self.root.mkdir()
        (self.root / "requirements.txt").write_text("playwright>=1.59.0\njinja2>=3.1.4\n")
        package = Path(tmp.name) / "site-packages" / "playwright"
        self.manifest = package / "driver" / "package" / "browsers.json"
        self.manifest.parent.mkdir(parents=True)
        (package / "__init__.py").write_text("")
        self.browsers([("chromium", "1217"), ("chromium-headless-shell", "1217"),
                       ("firefox", "1500")])
        self.playwright = "1.59.0"
        for patcher in (
                patch.dict(os.environ, self.IMAGE),
                patch.object(q.importlib.util, "find_spec",
                             lambda name: SimpleNamespace(origin=str(package / "__init__.py"))),
                patch.object(q.importlib.metadata, "version",
                             lambda name: self.playwright if name == "playwright" else "0"),
                # Neither apt nor a browser launch is part of the identity.
                patch.object(q.subprocess, "check_output",
                             side_effect=AssertionError("dpkg must not be queried")),
                patch.dict(sys.modules, {"playwright.sync_api": None})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def browsers(self, entries):
        self.manifest.write_text(json.dumps({"comment": "synthetic", "browsers": [
            {"name": name, "revision": revision, "browserVersion": "147.0." + revision}
            for name, revision in entries]}))

    def identity(self):
        return q.environment_identity(self.root)

    def test_patch_releases_and_native_packages_do_not_change_identity(self):
        original = self.identity()
        self.assertRegex(original, r"^[0-9a-f]{64}$")
        self.assertEqual(original, self.identity())
        # Weekly runner patch build and --with-deps-style native drift.
        with patch.dict(os.environ, {"ImageVersion": "20261031.7"}):
            self.assertEqual(original, self.identity())
        with patch.object(q.importlib.metadata, "distributions",
                          side_effect=AssertionError("RECORD must not be read")):
            self.assertEqual(original, self.identity())

    def test_declared_pins_change_identity(self):
        original = self.identity()
        with patch.dict(os.environ, {"ImageVersion": "20261107.1"}):
            self.assertNotEqual(original, self.identity())
        with patch.dict(os.environ, {"ImageOS": "ubuntu22"}):
            self.assertNotEqual(original, self.identity())
        # Any other Python minor version, whichever interpreter runs the test.
        other = (sys.version_info[0], sys.version_info[1] + 1, 0, "final", 0)
        with patch.object(q.sys, "version_info", other):
            self.assertNotEqual(original, self.identity())
        self.playwright = "1.60.0"
        self.assertNotEqual(original, self.identity())
        self.playwright = "1.59.0"
        self.browsers([("chromium", "1218"), ("chromium-headless-shell", "1217")])
        self.assertNotEqual(original, self.identity())
        self.browsers([("chromium", "1217"), ("chromium-headless-shell", "1218")])
        self.assertNotEqual(original, self.identity())
        self.browsers([("chromium", "1217"), ("chromium-headless-shell", "1217"),
                       ("firefox", "1500")])
        self.assertEqual(original, self.identity())
        (self.root / "requirements.txt").write_text("playwright>=1.60.0\njinja2>=3.1.4\n")
        self.assertNotEqual(original, self.identity())

    def test_missing_pins_fail_closed(self):
        for key in self.IMAGE:
            with self.subTest(key=key), patch.dict(os.environ, {key: ""}):
                with self.assertRaises(q.Unqualified):
                    self.identity()
        for entries in ([("chromium", "1217")],
                        [("chromium", "1217"), ("chromium", "1218"), ("chromium-headless-shell", "1")],
                        [("chromium", ""), ("chromium-headless-shell", "1217")]):
            with self.subTest(entries=entries):
                self.browsers(entries)
                with self.assertRaises(q.Unqualified):
                    self.identity()
        self.browsers([("chromium", "1217"), ("chromium-headless-shell", "1217")])
        with patch.object(q.importlib.util, "find_spec", lambda name: None):
            with self.assertRaises(q.Unqualified):
                self.identity()
        (self.root / "requirements.txt").unlink()
        with self.assertRaises(q.Unqualified):
            self.identity()

    def test_unavailable_environment_selects_full_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "github-output"
            with patch.object(sys, "argv", ["qualification", "environment", "--github-output", str(output)]), \
                    patch.object(q, "environment_identity", side_effect=OSError("unavailable")):
                q.main()
            self.assertEqual(output.read_text(), "digest=\n")


class DailyCaller(unittest.TestCase):
    def setUp(self):
        self.doc = _parse((ROOT / ".github/workflows/daily_update.yml").read_text())
        self.steps = self.doc["jobs"]["update"]["steps"]
        self.named = {s["name"]: s for s in self.steps}

    def test_only_development_suite_is_conditional_on_reuse(self):
        suite = self.named["Run offline test suite"]
        self.assertIn("steps.qualification.outputs.reused != 'true'", suite["if"])
        for name in ("Apply database migrations", "Verify database schema and invariants",
                     "Reconciliation contract check", "Run pipeline", "Validate rendered output",
                     "Assert offline tests left the tracked database unchanged",
                     "Deploy to GitHub Pages"):
            self.assertNotIn("qualification", self.named[name].get("if", ""))
            self.assertNotIn("continue-on-error", self.named[name])
        self.assertEqual(self.doc["permissions"]["actions"], "read")
        env = self.named["Resolve trusted full qualification"]["env"]
        self.assertEqual(env["DAILY_WORKFLOW_SHA"], "${{ github.workflow_sha }}")

    def test_fallback_failure_stops_before_collection_or_spending(self):
        # Execute the actual workflow fallback shell under Actions' bash -e
        # semantics with a disposable failing Python. Later collection cannot run.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            fake = root / "python"
            fake.write_text("#!/bin/sh\nexit 17\n")
            fake.chmod(0o755)
            command = self.named["Run offline test suite"]["run"]
            result = subprocess.run(["bash", "-e", "-c", command + "\ntouch collected-or-spent"],
                                    cwd=root, env=dict(os.environ, PATH=temp + os.pathsep + os.environ["PATH"]))
            self.assertEqual(result.returncode, 17)
            self.assertFalse((root / "collected-or-spent").exists())
        # Each real consumer retains Actions' implicit success() gating.
        for name in ("Run pipeline", "Fetch permitted shared Daily machine outputs",
                     "Admit Vietnam Daily handoff", "Collect Vietnam Government Office bibliographic records",
                     "Fetch Japan MOD collector branch for governed admission"):
            self.assertNotIn("always()", self.named[name]["if"])
            self.assertNotIn("failure()", self.named[name]["if"])

    def test_failure_recovery_is_still_gated_on_actual_collection(self):
        recovery = self.named["Persist scraped articles (if pipeline failed)"]
        self.assertIn("failure()", recovery["if"])
        self.assertIn("steps.pipeline.outcome == 'success'", recovery["if"])
        self.assertIn("steps.pipeline.outcome == 'failure'", recovery["if"])
        self.assertIn("python scripts/corpus_commit.py persist", recovery["run"])
        self.assertNotIn("output/", recovery["run"])
        names = [s["name"] for s in self.steps]
        self.assertEqual(names.index("Persist scraped articles (if pipeline failed)"),
                         names.index("Commit updated database and site output") + 1)
        self.assertLess(names.index("Keep this run's database"),
                        names.index("Commit billing-failure marker (if the account was blocked)"))

    def test_page_budget_checks_the_fresh_render_before_commit(self):
        names = [s["name"] for s in self.steps]
        budget = "Check page delivery budgets on the fresh render"
        position = names.index(budget)
        self.assertEqual(names[position - 1], "Validate rendered output")
        self.assertLess(position, names.index("Commit updated database and site output"))
        self.assertLess(position, names.index("Deploy to GitHub Pages"))
        step = self.named[budget]
        # Every route under the fresh render: no --only subset, no softening.
        self.assertIn("scripts/verify_frontend_delivery.py --root output", step["run"])
        self.assertNotIn("--only", step["run"])
        self.assertEqual(step["if"], "steps.timecheck.outputs.should_run == 'true'")
        self.assertNotIn("continue-on-error", step)
        self.assertNotIn("qualification", step["if"])
        # Commit and deploy keep implicit success(): a budget failure holds both.
        for name in ("Commit updated database and site output", "Deploy to GitHub Pages"):
            self.assertNotIn("always()", self.named[name]["if"])
            self.assertNotIn("failure()", self.named[name]["if"])
        # The post-rebase re-render is checked the same way before its push.
        commit = self.named["Commit updated database and site output"]["run"]
        self.assertLess(commit.index("python scripts/validate_output.py"),
                        commit.index("python scripts/verify_frontend_delivery.py --root output"))
        self.assertLess(commit.index("python scripts/verify_frontend_delivery.py --root output"),
                        commit.index("git push"))

    def test_pr_ci_and_daily_install_and_launch_the_same_chromium(self):
        pr = {s["name"]: s for s in _parse((ROOT / q.WORKFLOW).read_text())
              ["jobs"]["offline-checks"]["steps"]}
        pr_install = pr["Install Chromium for the browser-backed tests"]["run"]
        daily_install = self.named["Install Playwright browser"]["run"]
        self.assertEqual(pr_install, daily_install)
        self.assertEqual(daily_install.strip(), "playwright install chromium")
        self.assertEqual(self.named["Verify Chromium launches"]["run"],
                         pr["Verify Chromium launches"]["run"])
        # Daily proves the launch before any measurement, migration or spending.
        names = [s["name"] for s in self.steps]
        launch = names.index("Verify Chromium launches")
        self.assertEqual(names[launch - 1], "Install Playwright browser")
        for later in ("Measure qualification environment", "Apply database migrations",
                      "Run pipeline"):
            self.assertLess(launch, names.index(later))
        self.assertNotIn("continue-on-error", self.named["Verify Chromium launches"])


class ClaudeMarkdownLane(unittest.TestCase):
    """PR lanes treat plain Markdown under .claude/ as documentation. These
    cases live here because the drift guard below does not scan this module."""

    AGENT = ".claude/agents/reviewer.md"

    def scope(self, *records):
        return pr_ci_scope.classify_entries(pr_ci_scope.parse_raw(raw(*records)))

    def test_plain_added_or_modified_markdown_is_documentation(self):
        for path in (self.AGENT, ".claude/commands/release.md",
                     ".claude/skills/review/references/notes.md", ".claude/NOTES.md"):
            for record in (add(path), mod(path)):
                with self.subTest(record=record):
                    self.assertTrue(q.documentation(path))
                    self.assertEqual(self.scope(record),
                                     pr_ci_scope.Scope("docs", False, False))
                    self.assertEqual(self.scope(record, mod("CLAUDE.md")).mode, "docs")

    def test_settings_hooks_scripts_and_other_files_stay_full(self):
        for path in (".claude/settings.json", ".claude/settings.local.json",
                     ".claude/hooks/guard.sh", ".claude/hooks/guard.py",
                     ".claude/scripts/build.py", ".claude/skills/review/run.sh",
                     ".claude/skills/review", ".claudex/agents/reviewer.md",
                     "site/.claude/agents/reviewer.md"):
            for records in ((add(path),), (mod(path),), (add(self.AGENT), mod(path))):
                with self.subTest(records=records):
                    self.assertEqual(self.scope(*records).mode, "full")

    def test_unsafe_markdown_shapes_stay_full(self):
        deleted = ("100644", "000000", "D", self.AGENT)
        cases = {
            "deletion": (deleted,),
            # --no-renames reports a rename as a deletion plus an addition.
            "rename": (deleted, add(".claude/agents/renamed.md")),
            "added symlink": (add(self.AGENT, mode="120000"),),
            "became a symlink": (("100644", "120000", "T", self.AGENT),),
            "added executable": (add(self.AGENT, mode="100755"),),
            "made executable": (mod(self.AGENT, new="100755"),),
            "lost executable bit": (mod(self.AGENT, old="100755"),),
        }
        for name, records in cases.items():
            with self.subTest(name):
                self.assertEqual(self.scope(*records).mode, "full")
                self.assertEqual(self.scope(mod("docs/ROADMAP.md"), *records).mode, "full")


class DocumentReaders(unittest.TestCase):
    """Re-derive which tracked documents executed code names in a string
    literal. Each must be in DOCS_READ (a full execution input) or be a
    reviewed mention, so a new reader cannot leave its document free."""

    # Reviewed: named as path-classifier constants or synthetic test paths,
    # never opened. Adding a name here needs the same review.
    MENTIONS = frozenset({
        "AGENTS.md", "CLAUDE.md", "EDITORIAL_QA_CHECKLIST.md", "PROJECT_STATE.md",
        "docs/ROADMAP.md", "docs/SHADOW_REVIEW.md",
    })
    LITERAL = re.compile(r"""["']([^"'\s]*\.md)(?:#[^"']*)?["']""")
    TOKEN = re.compile(r"""["']([A-Za-z0-9_.-]+)["']""")
    # Any extension: .claude/ is free whatever its file type.
    CLAUDE = re.compile(r"""["'](?:\./)?(\.claude/[^"'\s]*)["']""")

    def test_documents_read_by_executed_code_stay_inputs(self):
        files = [f for f in subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
                 .decode("utf-8", "surrogateescape").split("\0") if f]
        documents = {f for f in files if q.documentation(f)}
        by_name = {}
        for d in documents:
            by_name.setdefault(d.rsplit("/", 1)[-1], set()).add(d)
        name_count = {}
        for f in files:
            name = f.rsplit("/", 1)[-1]
            name_count[name] = name_count.get(name, 0) + 1
        found = {}
        for f in files:
            if (not f.endswith((".py", ".sh", ".js")) or f.startswith(("output/", "docs/"))
                    # The rule's own list and its synthetic fixtures.
                    or f in ("scripts/code_qualification.py", "scripts/pr_ci_scope.py",
                             "tests/test_code_qualification.py")):
                continue
            lines = (ROOT / f).read_text(encoding="utf-8", errors="replace").splitlines()
            for i, line in enumerate(lines):
                if line.lstrip().startswith("#"):
                    continue
                for literal in self.CLAUDE.findall(line):
                    found.setdefault(literal, set()).add(f)
                for literal in self.LITERAL.findall(line):
                    if literal.startswith("./"):
                        literal = literal[2:]
                    if "/" in literal:
                        for d in documents:
                            if d == literal or d.endswith("/" + literal):
                                found.setdefault(d, set()).add(f)
                        continue
                    if literal in documents:
                        found.setdefault(literal, set()).add(f)
                    window = set(self.TOKEN.findall(" ".join(lines[max(0, i - 2):i + 1])))
                    for d in by_name.get(literal, ()):
                        parent = d.rsplit("/", 2)[-2] if "/" in d else ""
                        if name_count[literal] == 1 or parent in window:
                            found.setdefault(d, set()).add(f)
        unreviewed = {d: sorted(r) for d, r in found.items()
                      if d not in q.DOCS_READ and d not in self.MENTIONS}
        self.assertEqual(unreviewed, {}, "add each to DOCS_READ or review it as a mention")
        # And no listed document has lost its last reader: a stale entry
        # would force needless full runs whenever it is edited.
        self.assertEqual(sorted(q.DOCS_READ - set(found)), [],
                         "remove each from DOCS_READ in scripts/pr_ci_scope.py")
        # The scan still sees the readers it must: guards against a silent no-op.
        self.assertIn("DECISION_LOG.md", found)
        self.assertIn("docs/SITE_MODES.md", found)

    def test_listed_documents_are_tracked_and_classified_as_documents(self):
        for path in q.DOCS_READ | self.MENTIONS:
            with self.subTest(path=path):
                self.assertTrue((ROOT / path).is_file())
                self.assertTrue(q.documentation(path))
        for path in q.DOCS_READ:
            self.assertFalse(q.non_execution(path))


if __name__ == "__main__":
    unittest.main()
