"""Public Korea bibliography is deliberately not a live source or corpus."""
import tempfile
import unittest
from pathlib import Path

from core.desk_registry import load_registry
from core.reviewed_source_links import load_public_desk_references
from core.korea_public_bibliography import load_public_korea_links
from core.brief_contract import eligible_desks


class KoreaInternalRegistry(unittest.TestCase):
    def test_the_live_desk_collects_through_its_two_manual_sources_only(self):
        # The public bibliography is still not a collector: the activated desk
        # has exactly two manual sources. MND is admitted only through the
        # bridge; DAPA (founder directive 2026-12-05, stage 2) is registered
        # but must not release unattended until the separate stage 3.
        reg = load_registry()
        k = reg.get("korea")
        self.assertIsNotNone(k)
        self.assertEqual(k.route, "korea.html")
        self.assertTrue(k.public)
        self.assertEqual(k.status, "live")
        self.assertTrue(k.is_collecting)
        self.assertTrue(k.has_production_records)
        self.assertEqual(k.manifest_path, "desks/korea/manifest.json")
        self.assertEqual(k.configured_source_count, 2)
        self.assertEqual(k.enabled_source_count, 2)
        self.assertEqual([(s.slug, s.access_method) for s in k.sources],
                         [("kr_policy_mnd_releases", "manual"),
                          ("kr_policy_dapa_releases", "manual")])
        import json
        policy = json.loads((Path(__file__).resolve().parents[1] / "config" /
                             "philippines_daily_policy.json").read_text(encoding="utf-8"))
        self.assertIs(policy["sources"]["kr_policy_dapa_releases"]["unattended_release"], False)
        self.assertIn("korea", [x.slug for x in reg.public_entries])
        self.assertIn("korea", eligible_desks(reg))
        self.assertEqual(load_public_desk_references("korea"), [])
        self.assertEqual(len(load_public_korea_links()), 5)
        self.assertTrue((Path(__file__).resolve().parents[1] /
                         "desks/korea/manifest.json").exists())

    def test_actual_public_site_includes_five_links_and_no_archive_record(self):
        import sys
        root = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(root / "site/preview"))
        import generate_preview as gp
        db = root / "pla_watch.db"
        if not db.exists():
            self.skipTest("tracked original corpus fixture missing")
        with tempfile.TemporaryDirectory(prefix="ipr-korea-public-directory-") as tmp:
            dest = Path(tmp) / "site"
            gp.build(dest, "Korea Public Link Test", db,
                     snapshot=gp.snapshot_from_corpus(db),
                     site_origin="https://indopacificrecord.org")
            page = (dest / "korea.html").read_text(encoding="utf-8")
            directory = (dest / "desks.html").read_text(encoding="utf-8")
            sitemap = (dest / "sitemap.xml").read_text(encoding="utf-8")
            self.assertIn('href="korea.html"', directory)
            self.assertIn("https://indopacificrecord.org/korea.html", sitemap)
            self.assertEqual(page.count("data-korea-public-link="), 5)
            self.assertIn("not IPR archived records", page)
            self.assertIn("Original titles are presented in Korean", page)
            self.assertNotIn("noindex, nofollow", page)
            for forbidden in ("text_original", "body_original",
                              "download.do?fileId=", "data-review-status=",
                              "english_description"):
                self.assertNotIn(forbidden, page)
            for route in ("china.html", "singapore.html", "japan.html",
                          "philippines.html", "vietnam.html"):
                self.assertTrue((dest / route).is_file(), route)


if __name__ == "__main__":
    unittest.main()
