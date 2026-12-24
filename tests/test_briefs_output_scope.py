"""The shared Brief release scope excludes other desks and publication data."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from core.cited_source_records import cited_path
from scripts.guard_briefs_render_scope import (
    REVIEWED_OUTPUT_PATHS, approved_brief_paths, classify_output_changes, is_reviewed_path,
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

    def test_an_approval_admits_only_that_briefs_own_files(self):
        import json
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            brief = {"editorial_status": "approved", "issue_number": 90, "week_ending": "2030-01-05",
                     "approval": {"approved_by": "Fixture owner", "approved_on": "2030-01-05"},
                     "publisher_references": [
                         {"url": "https://ministry.example/a", "publisher": "p", "issuer": "i",
                          "original_title": "t", "lang": "en", "independence": "official"},
                         {"url": "https://www.mindef.gov.sg/b", "publisher": "p", "issuer": "i",
                          "original_title": "t", "lang": "en", "independence": "official"}]}
            records = {
                "briefs/new-brief.json": brief,
                "briefs/a-draft.json": dict(brief, editorial_status="draft", issue_number=None),
                "briefs/earlier.json": dict(brief, issue_number=29),
                "briefs/numbered-draft.json": dict(brief, editorial_status="draft",
                                                   issue_number=92),
                # Marked approved, but nothing records who approved it or when.
                "briefs/no-record.json": dict(brief, issue_number=93, approval=None),
                "briefs/half-record.json": dict(brief, issue_number=94,
                                                approval={"approved_by": "Fixture owner"}),
                "site/assets/editorial/manifest.json": [
                    {"id": slug, "match": {"briefs": [slug]},
                     "derivatives": [{"file": "derivatives/%s-1600.jpg" % slug}]}
                    for slug in ("new-brief", "a-draft", "numbered-draft")],
                "site/assets/catalogue/admissions.json": {"entries": [
                    {"issue": 90, "week_ending": "2030-01-05", "status": "admitted",
                     "served": "assets/catalogue/media/new-brief.jpg"},
                    {"issue": 91, "week_ending": "2030-01-05", "status": "admitted",
                     "served": "assets/catalogue/media/other.jpg"}]},
            }
            for name, value in records.items():
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(json.dumps(value), encoding="utf-8")
            # The second reference is link-only, so it admits no Record page.
            self.assertEqual(approved_brief_paths(root), {
                "output/briefs/new-brief.html",
                "output/assets/editorial/derivatives/new-brief-1600.jpg",
                "output/assets/catalogue/media/new-brief.jpg",
                "output/" + cited_path("https://ministry.example/a")})

    def test_a_media_record_cannot_admit_another_path(self):
        import json
        brief = {"editorial_status": "approved", "issue_number": 90, "week_ending": "2030-01-05",
                 "approval": {"approved_by": "Fixture owner", "approved_on": "2030-01-05"}}
        cases = [("indonesia.html", "derivatives/new-brief-1600.jpg", "new-brief"),
                 ("assets/catalogue/media/../../../indonesia.html",
                  "../../indonesia.html", "new-brief"),
                 ("assets/catalogue/media/sub/x.jpg", "derivatives/other-1600.jpg", "new-brief"),
                 (None, "derivatives/new-brief.html", "new-brief"),
                 (None, "derivatives/../../indonesia-1600.jpg", "../../indonesia")]
        for served, derivative, ident in cases:
            with self.subTest(served=served, derivative=derivative), \
                    tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                records = {
                    "briefs/new-brief.json": brief,
                    "site/assets/editorial/manifest.json": [
                        {"id": ident, "match": {"briefs": ["new-brief"]},
                         "derivatives": [{"file": derivative}]}],
                    "site/assets/catalogue/admissions.json": {"entries": [
                        {"issue": 90, "week_ending": "2030-01-05", "status": "admitted",
                         "served": served}]},
                }
                for name, value in records.items():
                    (root / name).parent.mkdir(parents=True, exist_ok=True)
                    (root / name).write_text(json.dumps(value), encoding="utf-8")
                expected = {"output/briefs/new-brief.html"}
                if derivative == "derivatives/new-brief-1600.jpg":
                    expected.add("output/assets/editorial/" + derivative)
                self.assertEqual(approved_brief_paths(root), expected)

    def test_the_release_check_counts_an_approved_briefs_files_as_reviewed(self):
        import json
        approval = {"approved_by": "Fixture owner", "approved_on": "2030-01-05"}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            records = {
                "briefs/new-brief.json": {
                    "editorial_status": "approved", "issue_number": 90,
                    "week_ending": "2030-01-05", "approval": approval},
                "briefs/waiting.json": {"editorial_status": "draft", "issue_number": None},
                "site/assets/editorial/manifest.json": [],
                "site/assets/catalogue/admissions.json": {"entries": []},
            }
            for name, value in records.items():
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(json.dumps(value), encoding="utf-8")
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            (root / "output" / "briefs").mkdir(parents=True)
            for slug in ("new-brief", "waiting"):
                (root / "output" / "briefs" / (slug + ".html")).write_text("page", encoding="utf-8")

            changed, unexpected = classify_output_changes(root)
            self.assertEqual(changed, {"output/briefs/new-brief.html",
                                       "output/briefs/waiting.html"})
            self.assertEqual(unexpected, {"output/briefs/waiting.html"})

    def test_the_documented_direct_command_runs(self):
        script = Path(__file__).resolve().parents[1] / "scripts/guard_briefs_render_scope.py"
        with tempfile.TemporaryDirectory() as temp:
            done = subprocess.run([sys.executable, str(script), "--help"], cwd=temp,
                                  capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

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
