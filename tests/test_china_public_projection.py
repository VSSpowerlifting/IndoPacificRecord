"""
China publisher-restricted families: the public site does not reproduce the body.

Determination: docs/engineering/CHINA_SOURCE_USE_DETERMINATION_2026-12.md.

Offline only. The render runs against a scratch copy of the tracked database
with planted sentinel bodies; nothing in the working tree is written.
"""

from __future__ import annotations

import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "site" / "preview"))

import generate_preview as gp                                    # noqa: E402
from core import china_public_projection as cpp                  # noqa: E402

TRACKED_DB = REPO_ROOT / "pla_watch.db"

AFTER = "2026-12-02 03:00:00"     # first stored after the cutover
BEFORE = "2026-12-01 23:59:59"    # first stored before it


class NoticeRule(unittest.TestCase):

    def test_restricted_families_are_exactly_the_three_with_explicit_notices(self):
        self.assertEqual(set(cpp.RESTRICTED_FAMILIES),
                         {"mod_china", "pla_daily", "xinhua_mil"})

    def test_cutover_boundary(self):
        for slug in cpp.RESTRICTED_FAMILIES:
            with self.subTest(slug=slug):
                self.assertIsNone(cpp.body_withheld_notice(slug, BEFORE))
                self.assertTrue(cpp.body_withheld_notice(
                    slug, cpp.BODY_WITHHELD_FROM_UTC))
                self.assertTrue(cpp.body_withheld_notice(slug, AFTER))
                self.assertTrue(cpp.body_withheld_notice(
                    slug, "2026-12-02T00:00:00"))

    def test_unreadable_first_stored_time_fails_closed(self):
        for value in (None, "", "yesterday", "2026-13-45 99:99:99", 20261202):
            with self.subTest(value=value):
                self.assertTrue(cpp.body_withheld_notice("pla_daily", value))

    def test_other_families_are_never_withheld(self):
        for slug in ("global_times_mil", "china_mil_online", "sg_mindef_releases",
                     "kr_mnd_press", "vn_qdnd", "unknown"):
            for value in (AFTER, BEFORE, None):
                with self.subTest(slug=slug, value=value):
                    self.assertIsNone(cpp.body_withheld_notice(slug, value))

    def test_real_corpus_withholds_exactly_the_rows_stored_from_the_cutover(self):
        """Rows stored before the cutover are untouched; none after it leaks.

        Holds however the tracked database grows: it checks the loader's
        decision for every stored row rather than a point-in-time maximum.
        """
        tmp = Path(tempfile.mkdtemp(prefix="china-cutover-"))
        copy = tmp / "db.sqlite"
        shutil.copy(TRACKED_DB, copy)
        try:
            corpus = gp.load_corpus(copy)["corpus"]
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        checked = 0
        for rec in corpus:
            expected = cpp.body_withheld_notice(rec["source_slug"],
                                                rec.get("scraped_at"))
            if rec["source_slug"] in cpp.RESTRICTED_FAMILIES:
                checked += 1
            self.assertEqual(rec.get("china_text_withheld"), expected,
                             "record %s" % rec["id"])
            if expected:
                self.assertIsNone(rec["text_original"])
        self.assertGreater(checked, 1000)


class RenderedSite(unittest.TestCase):
    """One build of a scratch copy with planted sentinel bodies."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="china-projection-"))
        db = cls.tmp / "fixture.db"
        shutil.copy(TRACKED_DB, db)
        con = sqlite3.connect(db)

        def latest(slug, offset=0):
            return con.execute(
                "SELECT a.id, a.url, a.content_hash FROM articles a "
                "JOIN sources s ON s.id = a.source_id WHERE s.slug = ? "
                "ORDER BY a.id DESC LIMIT 1 OFFSET ?", (slug, offset)).fetchone()

        cls.withheld = {}
        for slug in sorted(cpp.RESTRICTED_FAMILIES):
            rec_id, url, digest = latest(slug)
            sentinel = "IPRSENTINELWITHHELD%s%d" % (slug.upper().replace("_", ""), rec_id)
            con.execute("UPDATE articles SET text_original=?, scraped_at=? "
                        "WHERE id=?", (sentinel + " body text.", AFTER, rec_id))
            cls.withheld[slug] = (rec_id, url, digest, sentinel)

        cls.kept = {}
        rec_id, url, digest = latest("pla_daily", offset=1)
        sentinel = "IPRSENTINELKEPTPLADAILYBEFORE%d" % rec_id
        con.execute("UPDATE articles SET text_original=?, scraped_at=? "
                    "WHERE id=?", (sentinel + " body text.", BEFORE, rec_id))
        cls.kept["pla_daily_before_cutover"] = (rec_id, sentinel)
        rec_id, url, digest = latest("global_times_mil")
        sentinel = "IPRSENTINELKEPTGLOBALTIMES%d" % rec_id
        con.execute("UPDATE articles SET text_original=?, scraped_at=? "
                    "WHERE id=?", (sentinel + " body text.", AFTER, rec_id))
        cls.kept["global_times_after_cutover"] = (rec_id, sentinel)
        rec_id, url, digest = latest("china_mil_online")
        sentinel = "IPRSENTINELKEPTCMO%d" % rec_id
        con.execute("UPDATE articles SET text_original=?, scraped_at=? "
                    "WHERE id=?", (sentinel + " body text.", AFTER, rec_id))
        cls.kept["china_mil_online_after_cutover"] = (rec_id, sentinel)
        con.commit()
        con.close()

        snapshot = dict(gp.snapshot_from_corpus(db))
        snapshot["logical_sha256"] = None
        cls.out = cls.tmp / "build"
        gp.build(cls.out, "Test Title", db, snapshot=snapshot)
        cls.db = db

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def page(self, rec_id):
        return (self.out / "record" / ("%d.html" % rec_id)).read_text(
            encoding="utf-8")

    def test_withheld_sentinel_appears_in_no_generated_file(self):
        files = [p for p in self.out.rglob("*") if p.is_file()]
        self.assertGreater(len(files), 100)
        for slug, (_, _, _, sentinel) in self.withheld.items():
            hits = [str(p.relative_to(self.out)) for p in files
                    if sentinel.encode() in p.read_bytes()]
            with self.subTest(slug=slug):
                self.assertEqual(hits, [])

    def test_withheld_record_page_keeps_its_url_link_and_notice(self):
        for slug, (rec_id, url, _, _) in self.withheld.items():
            with self.subTest(slug=slug):
                html = self.page(rec_id)
                self.assertIn("data-china-text-withheld", html)
                self.assertIn(cpp.RESTRICTED_FAMILIES[slug].split("'")[0][:40],
                              html.replace("&#39;", "'"))
                self.assertIn('href="%s"' % url.replace("&", "&amp;"), html)
                self.assertIn("Record %d" % rec_id, html)

    def test_stored_rows_ids_urls_and_hashes_are_unchanged(self):
        con = sqlite3.connect(self.db)
        try:
            for slug, (rec_id, url, digest, sentinel) in self.withheld.items():
                with self.subTest(slug=slug):
                    row = con.execute(
                        "SELECT url, content_hash, text_original FROM articles "
                        "WHERE id=?", (rec_id,)).fetchone()
                    self.assertEqual(row[0], url)
                    self.assertEqual(row[1], digest)
                    self.assertTrue(row[2].startswith(sentinel))
        finally:
            con.close()

    def test_unrestricted_and_pre_cutover_bodies_still_render(self):
        for label, (rec_id, sentinel) in self.kept.items():
            with self.subTest(label=label):
                html = self.page(rec_id)
                self.assertIn(sentinel, html)
                self.assertNotIn("data-china-text-withheld", html)


if __name__ == "__main__":
    unittest.main()
