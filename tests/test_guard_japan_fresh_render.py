"""The Japan release guard against a fresh render of the tracked database.

Kept out of tests/test_guard_japan_official_reference_release.py: the
render-only release workflow's contract job runs that module before the render
dependencies are installed, and this test needs the preview renderer. Test
discovery (PR offline checks and the Daily pre-collection suite) runs it with
those dependencies on every event.
"""
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.guard_japan_official_reference_release import validate_japan_release_html

REPO = Path(__file__).resolve().parents[1]


class JapanGuardFreshRenderTests(unittest.TestCase):
    def test_fresh_render_of_the_real_database_passes(self):
        # The page the Daily will publish from the tracked database: the full
        # guard (five newest machine entries, one official link each, held
        # records) reconciled against the same database.
        db = REPO / "pla_watch.db"
        if not db.is_file():
            self.skipTest("tracked database absent")
        preview = str(REPO / "site" / "preview")
        added = preview not in sys.path
        if added:
            sys.path.insert(0, preview)
        try:
            import generate_preview as gp
        finally:
            if added:
                sys.path.remove(preview)
        before = db.read_bytes()
        with tempfile.TemporaryDirectory(prefix="ipr-japan-guard-") as folder:
            out = Path(folder) / "site"
            gp.build(out, "Japan release guard", db,
                     snapshot=gp.snapshot_from_corpus(db))
            html = (out / "japan.html").read_text(encoding="utf-8")
        self.assertIn("data-japan-machine-explanations", html)
        self.assertEqual(validate_japan_release_html(html, db), [])
        self.assertEqual(db.read_bytes(), before)
        self.assertFalse((REPO / "pla_watch.db-wal").exists())


if __name__ == "__main__":
    unittest.main()
