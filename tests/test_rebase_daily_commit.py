"""The Daily's commit survives an engineering merge that regenerated output/.

Reproduces run 48493844343 (10 December 2026): a PR merged while the Daily
ran, both sides rewrote output/archive.html, and the plain rebase stopped.
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import rebase_daily_commit as rdc  # noqa: E402


def sh(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, text=True,
                          capture_output=True).stdout.strip()


class RebaseDailyCommit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        self.origin = t / "origin.git"
        sh(t, "init", "-q", "--bare", "-b", "main", str(self.origin))
        seed = t / "seed"
        sh(t, "clone", "-q", str(self.origin), str(seed))
        self._ident(seed)
        (seed / "output").mkdir()
        (seed / "output/archive.html").write_text("base\n")
        (seed / "code.py").write_text("base\n")
        (seed / "pla_watch.db").write_text("db-base\n")
        sh(seed, "add", "-A")
        sh(seed, "commit", "-qm", "base")
        sh(seed, "push", "-q", "origin", "main")
        self.daily = t / "daily"
        self.engineer = t / "engineer"
        for c in (self.daily, self.engineer):
            sh(t, "clone", "-q", str(self.origin), str(c))
            self._ident(c)

    @staticmethod
    def _ident(c):
        sh(c, "config", "user.name", "t")
        sh(c, "config", "user.email", "t@example.invalid")

    def _engineer_merges(self, path, text):
        (self.engineer / path).write_text(text)
        sh(self.engineer, "commit", "-qam", "engineering merge")
        sh(self.engineer, "push", "-q", "origin", "main")

    def _daily_commits(self, files):
        for path, text in files.items():
            (self.daily / path).write_text(text)
        sh(self.daily, "commit", "-qam", "Daily update")

    def test_output_only_conflict_is_resolved_and_rebased(self):
        self._engineer_merges("output/archive.html", "engineer render\n")
        self._engineer_merges("code.py", "new renderer\n")
        self._daily_commits({"output/archive.html": "daily render\n",
                             "pla_watch.db": "db-daily\n"})
        self.assertEqual(rdc.rebase(cwd=str(self.daily)), 0)
        self.assertFalse(rdc.rebase_in_progress(str(self.daily)))
        # Rebased onto main: the engineering code is present, the Daily's DB kept.
        self.assertEqual((self.daily / "code.py").read_text(), "new renderer\n")
        self.assertEqual((self.daily / "pla_watch.db").read_text(), "db-daily\n")
        # The placeholder is this run's render; the workflow re-renders next.
        self.assertEqual((self.daily / "output/archive.html").read_text(), "daily render\n")
        self.assertEqual(sh(self.daily, "rev-parse", "HEAD~1"),
                         sh(self.engineer, "rev-parse", "HEAD"))
        self.assertEqual(sh(self.daily, "status", "--porcelain"), "")

    def test_conflict_outside_output_aborts_and_keeps_the_commit(self):
        self._engineer_merges("code.py", "engineer\n")
        self._daily_commits({"code.py": "daily\n"})
        before = sh(self.daily, "rev-parse", "HEAD")
        self.assertEqual(rdc.rebase(cwd=str(self.daily)), 1)
        self.assertFalse(rdc.rebase_in_progress(str(self.daily)))
        self.assertEqual(sh(self.daily, "rev-parse", "HEAD"), before)

    def test_mixed_conflict_is_not_partially_resolved(self):
        self._engineer_merges("output/archive.html", "engineer render\n")
        self._engineer_merges("code.py", "engineer\n")
        self._daily_commits({"output/archive.html": "daily render\n", "code.py": "daily\n"})
        before = sh(self.daily, "rev-parse", "HEAD")
        self.assertEqual(rdc.rebase(cwd=str(self.daily)), 1)
        self.assertEqual(sh(self.daily, "rev-parse", "HEAD"), before)

    def test_clean_rebase(self):
        self._engineer_merges("code.py", "engineer\n")
        self._daily_commits({"output/archive.html": "daily render\n"})
        self.assertEqual(rdc.rebase(cwd=str(self.daily)), 0)
        self.assertEqual((self.daily / "code.py").read_text(), "engineer\n")


class DailyWorkflowUsesIt(unittest.TestCase):
    def test_commit_step_rebases_rerenders_and_retries_push(self):
        wf = (ROOT / ".github/workflows/daily_update.yml").read_text()
        start = wf.index("- name: Commit updated database and site output")
        step = wf[start:wf.index("- name: Deploy to GitHub Pages", start)]
        self.assertNotIn("git pull --rebase", step)
        order = [step.index(s) for s in (
            "python scripts/rebase_daily_commit.py",
            "python scripts/verify_db_current.py --repair",
            "python scripts/corpus_commit.py check",
            "python site/render.py",
            "python scripts/validate_output.py",
            "git push origin HEAD:main")]
        self.assertEqual(order, sorted(order))
        self.assertIn("for ATTEMPT in 1 2 3", step)
        # The re-render is unconditional: it must not depend on a Japan switch.
        render = step.index("python site/render.py")
        self.assertNotIn("JAPAN_MOD_OFFICIAL_LINKS_ENABLED", step[step.index("for ATTEMPT"):render])


if __name__ == "__main__":
    unittest.main()
