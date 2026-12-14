"""The shared Brief release scope excludes other desks and publication data."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts.guard_briefs_render_scope import (
    REVIEWED_OUTPUT_PATHS, classify_output_changes, is_reviewed_path,
    restore_unreviewed_output,
)


class BriefsOutputScopeTests(unittest.TestCase):
    def test_exact_native_and_historical_routes_are_reviewed(self):
        self.assertTrue(is_reviewed_path("output/analysis.html"))
        self.assertTrue(is_reviewed_path("output/briefs/china-western-pacific-deployment-coordination-2026.html"))
        self.assertTrue(is_reviewed_path("output/briefs/bersama-lima-2026-five-power-coordination-at-sea.html"))
        self.assertTrue(is_reviewed_path("output/briefs/japan-us-amraam-final-assembly-sm3-production.html"))
        self.assertTrue(is_reviewed_path("output/shell.js"))
        self.assertTrue(is_reviewed_path("output/briefs/trident-resolve-regional-scale-specific-chinese-tasks.html"))
        self.assertTrue(is_reviewed_path("output/the-pla-watch/posts/2026-08-15.html"))
        self.assertTrue(is_reviewed_path("output/assets/catalogue/media/no-17-trident-resolve-basarnas-drone.jpg"))
        self.assertEqual(len([p for p in REVIEWED_OUTPUT_PATHS if "/posts/" in p]), 14)

    def test_every_published_brief_page_is_in_scope(self):
        from core.brief_collection import load_collection
        from core.desk_registry import load_registry
        root = Path(__file__).resolve().parents[1]
        collection = load_collection([], load_registry(), briefs_dir=root / "briefs")
        for brief in collection.briefs:
            with self.subTest(slug=brief["slug"]):
                self.assertTrue(is_reviewed_path("output/" + brief["url"]))

    def test_unrelated_routes_and_media_are_not_implicitly_admitted(self):
        for path in (
            "output/indonesia.html",
            "output/korea.html",
            "output/briefs/unreviewed.html",
            "output/briefs/an-unpublished-draft.html",
            "output/the-pla-watch/media/2026-08-01-veil.jpg",
            "output/assets/editorial/other-photo.jpg",
            "output/assets/editorial/trident-resolve-basarnas-drone.jpg",
            "output/briefs/unreviewed-feed.xml",
        ):
            with self.subTest(path=path):
                self.assertFalse(is_reviewed_path(path))


    def test_unreviewed_generated_routes_return_to_exact_baseline(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "output").mkdir()
            (root / ".gitignore").write_text("output/hidden-preview.bin\\n", encoding="utf-8")
            (root / "output" / "analysis.html").write_text("old reviewed", encoding="utf-8")
            (root / "output" / "indonesia.html").write_text("old country page", encoding="utf-8")

            def git(*args):
                subprocess.run(
                    ["git", *args], cwd=root, check=True,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                )

            git("init", "-q")
            git("config", "user.name", "test")
            git("config", "user.email", "test@example.invalid")
            git("add", "-A")
            git("commit", "-qm", "baseline")
            (root / "output" / "analysis.html").write_text("new reviewed", encoding="utf-8")
            (root / "output" / "indonesia.html").write_text("new unreviewed", encoding="utf-8")
            (root / "output" / "hidden-preview.bin").write_bytes(b"generated ignored file")

            changed, unexpected = classify_output_changes(root)
            self.assertIn("output/indonesia.html", unexpected)
            self.assertIn("output/hidden-preview.bin", unexpected)
            restore_unreviewed_output(root, unexpected)

            remaining, remaining_unexpected = classify_output_changes(root)
            self.assertEqual(remaining, {"output/analysis.html"})
            self.assertEqual(remaining_unexpected, set())
            self.assertEqual(
                (root / "output" / "indonesia.html").read_text(encoding="utf-8"),
                "old country page",
            )
            self.assertFalse((root / "output" / "hidden-preview.bin").exists())

    def test_sitemap_drops_routes_the_reconciliation_removed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "output").mkdir()
            entry = "  <url>\n    <loc>https://example.org/%s</loc>\n  </url>\n"
            head = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset>\n'
            baseline = head + entry % "analysis.html" + "</urlset>\n"
            (root / "output" / "sitemap.xml").write_text(baseline, encoding="utf-8")

            def git(*args):
                subprocess.run(["git", *args], cwd=root, check=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)

            git("init", "-q")
            git("config", "user.name", "test")
            git("config", "user.email", "test@example.invalid")
            git("add", "-A")
            git("commit", "-qm", "baseline")
            (root / "output" / "record").mkdir()
            (root / "output" / "record" / "source-x.html").write_text("new", encoding="utf-8")
            (root / "output" / "sitemap.xml").write_text(
                head + entry % "analysis.html" + entry % "record/source-x.html" + "</urlset>\n",
                encoding="utf-8")

            _, unexpected = classify_output_changes(root)
            self.assertEqual(unexpected, {"output/record/source-x.html"})
            restore_unreviewed_output(root, unexpected)
            self.assertEqual((root / "output" / "sitemap.xml").read_text(encoding="utf-8"), baseline)
            self.assertEqual(classify_output_changes(root), (set(), set()))

    def test_guard_sees_tracked_and_ignored_untracked_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "output").mkdir()
            (root / ".gitignore").write_text("output/hidden-preview.bin\n", encoding="utf-8")
            (root / "output" / "analysis.html").write_text("old", encoding="utf-8")
            (root / "output" / "indonesia.html").write_text("old", encoding="utf-8")

            def git(*args):
                subprocess.run(
                    ["git", *args], cwd=root, check=True,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                )

            git("init", "-q")
            git("config", "user.name", "test")
            git("config", "user.email", "test@example.invalid")
            git("add", "-A")
            git("commit", "-qm", "baseline")
            (root / "output" / "analysis.html").write_text("new", encoding="utf-8")
            (root / "output" / "indonesia.html").write_text("new", encoding="utf-8")
            (root / "output" / "hidden-preview.bin").write_bytes(b"not reviewed")

            changed, unexpected = classify_output_changes(root)
            self.assertEqual(
                changed,
                {
                    "output/analysis.html",
                    "output/indonesia.html",
                    "output/hidden-preview.bin",
                },
            )
            self.assertEqual(
                unexpected,
                {"output/indonesia.html", "output/hidden-preview.bin"},
            )


if __name__ == "__main__":
    unittest.main()
