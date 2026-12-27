"""The corpus command runs as a script, where Python puts scripts/ on sys.path.

Importing it in the suite would hide a missing project-root bootstrap.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "corpus_commit.py"


class DailyReconcilerEntrypointContracts(unittest.TestCase):
    def test_help_loads_core_with_isolated_interpreter_from_other_cwd(self):
        with tempfile.TemporaryDirectory() as cwd:
            proc = subprocess.run(
                [sys.executable, "-I", str(SCRIPT), "--help"],
                cwd=cwd, capture_output=True, text=True, timeout=15,
                env={**os.environ, "PYTHONPATH": ""},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("resolve", proc.stdout)
            self.assertNotIn("ModuleNotFoundError", proc.stderr)


if __name__ == "__main__":
    unittest.main()
