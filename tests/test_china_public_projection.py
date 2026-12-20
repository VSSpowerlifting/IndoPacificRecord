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

AFTER = "2026-12-02 03:00:00"     # first stored after the #1135 cutover
BEFORE = "2026-12-01 23:59:59"    # first stored before it (D7 extension)


def _stored_bodies(db):
    """Record id -> the body as stored in SQLite, read independently of the loader."""
    con = sqlite3.connect(db)
    try:
        return dict(con.execute("SELECT id, text_original FROM articles"))
    finally:
        con.close()


class NoticeRule(unittest.TestCase):

    def test_restricted_families_are_exactly_the_three_with_explicit_notices(self):
        self.assertEqual(set(cpp.RESTRICTED_FAMILIES),
                         {"mod_china", "pla_daily", "xinhua_mil"})

    def test_every_stored_row_is_in_scope_whenever_it_was_stored(self):
        """D7: rows stored before 2 December are withheld like newer ones."""
        for slug in cpp.RESTRICTED_FAMILIES:
            for value in (BEFORE, "2026-05-08 06:00:00",
                          cpp.NEW_ROWS_WITHHELD_FROM_UTC, AFTER,
                          "2026-12-02T00:00:00", None, "", "yesterday",
                          "2026-13-45 99:99:99", 20261202):
                with self.subTest(slug=slug, value=value):
                    self.assertEqual(cpp.body_withheld_notice(slug, value),
                                     cpp.RESTRICTED_FAMILIES[slug])
            with self.subTest(slug=slug, value="omitted"):
                self.assertEqual(cpp.body_withheld_notice(slug),
                                 cpp.RESTRICTED_FAMILIES[slug])

    def test_other_families_are_never_withheld(self):
        for slug in ("global_times_mil", "china_mil_online", "sg_mindef_releases",
                     "kr_mnd_press", "vn_qdnd", "unknown"):
            for value in (AFTER, BEFORE, None):
                with self.subTest(slug=slug, value=value):
                    self.assertIsNone(cpp.body_withheld_notice(slug, value))

    def test_real_corpus_withholds_every_non_blank_restricted_body(self):
        """Every restricted row with a stored body is withheld; no other is.

        Holds however the tracked database grows: it checks the loader's
        decision for every stored row rather than a point-in-time maximum,
        and it covers the rows stored before 2 December (D7).
        """
        tmp = Path(tempfile.mkdtemp(prefix="china-cutover-"))
        copy = tmp / "db.sqlite"
        shutil.copy(TRACKED_DB, copy)
        try:
            corpus = gp.load_corpus(copy)["corpus"]
            stored = _stored_bodies(copy)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        checked = pre_cutover = 0
        for rec in corpus:
            expected = cpp.body_withheld_notice(rec["source_slug"],
                                                rec.get("scraped_at"))
            if not (stored[rec["id"]] or "").strip():
                expected = None   # a blank capture has no body to withhold
            if rec["source_slug"] in cpp.RESTRICTED_FAMILIES:
                checked += 1
            self.assertEqual(rec.get("china_text_withheld"), expected,
                             "record %s" % rec["id"])
            if expected:
                self.assertIsNone(rec["text_original"])
                if (rec.get("scraped_at") or "") < cpp.NEW_ROWS_WITHHELD_FROM_UTC:
                    pre_cutover += 1
        self.assertGreater(checked, 1000)
        self.assertGreater(pre_cutover, 1000)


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

        # Each restricted family gets one planted row stored after the #1135
        # cutover and one stored before it (D7). Both must be withheld.
        cls.withheld = {}
        for slug in sorted(cpp.RESTRICTED_FAMILIES):
            for offset, (when, stored_at) in enumerate(
                    (("after", AFTER), ("before", BEFORE))):
                rec_id, url, digest = latest(slug, offset)
                sentinel = "IPRSENTINELWITHHELD%s%s%d" % (
                    slug.upper().replace("_", ""), when.upper(), rec_id)
                con.execute("UPDATE articles SET text_original=?, scraped_at=? "
                            "WHERE id=?", (sentinel + " body text.", stored_at,
                                           rec_id))
                cls.withheld["%s_%s_cutover" % (slug, when)] = (
                    rec_id, url, digest, sentinel)

        # Unrestricted China families keep their body at both dates.
        cls.kept = {}
        for slug, tag in (("global_times_mil", "GLOBALTIMES"),
                          ("china_mil_online", "CMO")):
            for offset, (when, stored_at) in enumerate(
                    (("after", AFTER), ("before", BEFORE))):
                rec_id, url, digest = latest(slug, offset)
                sentinel = "IPRSENTINELKEPT%s%s%d" % (tag, when.upper(), rec_id)
                con.execute("UPDATE articles SET text_original=?, scraped_at=? "
                            "WHERE id=?", (sentinel + " body text.", stored_at,
                                           rec_id))
                cls.kept["%s_%s_cutover" % (slug, when)] = (rec_id, sentinel)
        # A restricted-family capture stored before the cutover with an empty
        # body: nothing to withhold, so it must stay a disclosed, counted
        # empty capture rather than read as a publisher hold.
        rec_id, url, digest = latest("mod_china", offset=2)
        con.execute("UPDATE articles SET text_original='', scraped_at=? "
                    "WHERE id=?", (BEFORE, rec_id))
        cls.blank_restricted = rec_id
        con.commit()
        con.close()

        snapshot = dict(gp.snapshot_from_corpus(db))
        snapshot["logical_sha256"] = None
        cls.out = cls.tmp / "build"
        gp.build(cls.out, "Test Title", db, snapshot=snapshot)
        cls.db = db
        cls.data = gp.load_corpus(db)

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
        for label, (rec_id, url, _, _) in self.withheld.items():
            slug = label.rsplit("_", 2)[0]
            with self.subTest(label=label):
                html = self.page(rec_id)
                self.assertIn("data-china-text-withheld", html)
                self.assertIn(cpp.RESTRICTED_FAMILIES[slug].split("'")[0][:40],
                              html.replace("&#39;", "'"))
                self.assertIn('href="%s"' % url.replace("&", "&amp;"), html)
                self.assertIn("Record %d" % rec_id, html)
                # A held body is not presented as an empty or stored capture.
                self.assertNotIn("Original text is unavailable", html)
                self.assertNotIn("Stored source text", html)
                self.assertNotIn('class="original-text"', html)

    def test_blank_restricted_capture_stays_a_disclosed_empty_capture(self):
        rec_id = self.blank_restricted
        rec = next(r for r in self.data["corpus"] if r["id"] == rec_id)
        self.assertIsNone(rec.get("china_text_withheld"))
        self.assertFalse(rec["has_text"])
        html = self.page(rec_id)
        self.assertNotIn("data-china-text-withheld", html)
        self.assertIn('<h2 id="record-text">Stored source text</h2>', html)
        self.assertIn("Original text is unavailable in this stored record.",
                      html)

    def test_empty_capture_count_follows_the_stored_bodies(self):
        """Restricted rows count as empty exactly when SQLite holds no body.

        Derived from the stored bodies, not from the projected
        ``text_original`` the generator itself counts.
        """
        stored = _stored_bodies(self.db)
        restricted = [r for r in self.data["corpus"]
                      if r["source_slug"] in cpp.RESTRICTED_FAMILIES]
        self.assertTrue(any(r.get("china_text_withheld") for r in restricted))
        for rec in restricted:
            counted = (not (rec.get("text_original") or "").strip()
                       and not rec.get("china_text_withheld"))
            with self.subTest(id=rec["id"]):
                self.assertEqual(counted,
                                 not (stored[rec["id"]] or "").strip())
        stats = gp.corpus_guide_stats(self.data["corpus"],
                                      self.data["run_days"])
        others = sum(1 for r in self.data["corpus"]
                     if r["source_slug"] not in cpp.RESTRICTED_FAMILIES
                     and not (r.get("text_original") or "").strip()
                     and not gp.source_text_withheld(r))
        blank_restricted = sum(1 for r in restricted
                               if not (stored[r["id"]] or "").strip())
        self.assertGreaterEqual(blank_restricted, 1)
        self.assertEqual(stats["empty_text"], others + blank_restricted)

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
