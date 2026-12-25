"""Founder decision D3 (10 December 2026): metadata-first Daily Records.

An admitted, link-only Singapore MINDEF or Japan Coast Guard parent publishes
a metadata-only Record at the same address its machine explanation will use.
A held or stale explanation falls back to that page; a held or missing
parent, an excluded or withheld identity, or a source-wide release hold
removes it.
"""
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import daily_machine_records as dmr
from core.archive_research import projection
from core.daily_sources import source_for
from core.mindef_public_boundary import HELD_IDENTITIES

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "pla_watch.db"
JCG = "jp_jcg_press_en"
SG = "sg_mindef_releases"
EXPLAINED_JCG = "jcg-en:9465"


def _execute(path, sql, args=()):
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(sql, args)
        conn.commit()
    finally:
        conn.close()


def _by_path(records):
    return {r["record_path"]: r for r in records}


@unittest.skipUnless(DB.is_file(), "tracked production database required")
class MetadataFirstRecordTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "pla_watch.db"
        shutil.copyfile(DB, self.db)

    def test_parent_without_explanation_has_exactly_one_metadata_page(self):
        records = dmr.load_all(self.db)
        paths = [r["record_path"] for r in records]
        self.assertEqual(len(paths), len(set(paths)))
        metadata = [r for r in records if r.get("metadata_only")]
        self.assertTrue(metadata)
        for r in metadata:
            self.assertIn(r["source_family"], dmr.METADATA_FAMILIES)
            self.assertEqual(r["record_path"], dmr.record_path(r["source_family"], r["source_identity"]))
            self.assertFalse(r["machine_only"])
            self.assertTrue(r["metadata_label"].startswith("Source metadata — "))
            for prohibited in ("summary", "categories", "original_title", "original_text",
                               "title_original", "text_original"):
                self.assertNotIn(prohibited, r)

    def test_machine_records_are_unchanged(self):
        machine = dmr.load(self.db)
        explained = {r["record_path"] for r in machine}
        combined = _by_path(dmr.load_all(self.db))
        for path in explained:
            self.assertTrue(combined[path]["machine_only"])
            self.assertNotIn("metadata_only", combined[path])

    def test_enrichment_keeps_the_same_record_url(self):
        path = dmr.record_path(JCG, EXPLAINED_JCG)
        before = _by_path(dmr.load_all(self.db))[path]
        self.assertTrue(before["machine_only"])
        _execute(self.db, "UPDATE daily_machine_records SET publication_state='held' "
                          "WHERE source_family=? AND source_identity=?", (JCG, EXPLAINED_JCG))
        records = dmr.load_all(self.db)
        after = _by_path(records)[path]
        self.assertTrue(after["metadata_only"])
        self.assertEqual(after["url"], before["url"])
        self.assertEqual(after["published_date"], before["published_date"])
        self.assertEqual(1, sum(r["record_path"] == path for r in records))

    def test_held_or_missing_parent_publishes_nothing(self):
        conn = sqlite3.connect(str(self.db))
        ident = conn.execute("SELECT source_identity FROM japan_jcg_source_records "
                             "WHERE source_identity NOT IN (SELECT source_identity FROM "
                             "daily_machine_records WHERE source_family=?) "
                             "ORDER BY source_identity LIMIT 1", (JCG,)).fetchone()[0]
        conn.close()
        path = dmr.record_path(JCG, ident)
        self.assertIn(path, _by_path(dmr.load_all(self.db)))
        with mock.patch.object(type(source_for(JCG)), "parent_link", lambda self, c, i: None):
            self.assertNotIn(path, _by_path(dmr.load_all(self.db)))
        _execute(self.db, "DELETE FROM japan_jcg_source_records WHERE source_identity=?", (ident,))
        self.assertNotIn(path, _by_path(dmr.load_all(self.db)))

    def test_excluded_identity_publishes_nothing(self):
        target = next(r for r in dmr.load_metadata(self.db) if r["source_family"] == SG)
        policy = dmr.load_policy()
        policy["sources"][SG]["excluded_source_identities"] = (
            list(policy["sources"][SG]["excluded_source_identities"]) + [target["source_identity"]])
        with mock.patch.object(dmr, "load_policy", return_value=policy):
            self.assertNotIn(target["record_path"], _by_path(dmr.load_metadata(self.db)))

    def test_regional_metadata_survives_a_held_explanation_at_the_same_url(self):
        record = next(r for r in dmr.load(self.db) if r["source_family"] == "ph_afp_articles")
        identity = record["source_identity"]
        _execute(self.db, "UPDATE daily_machine_records SET publication_state='held' "
                          "WHERE source_family=? AND source_identity=?",
                 (record["source_family"], identity))
        parent = _by_path(dmr.load_all(self.db))[record["record_path"]]
        self.assertTrue(parent["metadata_only"])
        for field in ("source_family", "source_identity", "metadata_version_sha256", "url"):
            self.assertEqual(parent[field], record[field])
        self.assertNotIn("original_text", parent)
        self.assertNotIn("summary", parent)

    def test_afp_machine_exclusion_remains_link_only(self):
        path = dmr.record_path("ph_afp_articles", "afp:1418")
        self.assertTrue(_by_path(dmr.load_all(self.db))[path]["metadata_only"])

    def test_regional_integrity_failure_blocks_metadata(self):
        _execute(self.db, "UPDATE regional_official_source_links SET publisher_posted_date=? "
                          "WHERE source_identity=?", ("2026-02-30", "afp:1418"))
        with self.assertRaisesRegex(ValueError, "invalid_publisher_date"):
            dmr.load_metadata(self.db)

    def test_unapproved_mindef_link_publishes_nothing(self):
        with mock.patch("core.mindef_permissions.source_link_approved",
                        lambda slug, url: slug != SG):
            families = {r["source_family"] for r in dmr.load_metadata(self.db)}
        self.assertNotIn(SG, families)

    def test_release_hold_withdraws_the_family(self):
        with mock.patch.object(type(source_for(JCG)), "release_hold", lambda self: "held_for_test"):
            families = {r["source_family"] for r in dmr.load_metadata(self.db)}
        self.assertNotIn(JCG, families)

    def test_withheld_mindef_identities_never_render(self):
        paths = _by_path(dmr.load_all(self.db))
        for ident in HELD_IDENTITIES:
            self.assertNotIn(dmr.record_path(SG, ident), paths)

    def test_archive_entry_is_link_metadata_only(self):
        rows = list(dmr.archive_rows([r for r in dmr.load_all(self.db) if r.get("metadata_only")]))
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual(row["record_type"], "official_link")
            self.assertIsNone(row["summary"])
            self.assertIsNone(row.get("text"))
            self.assertIsNone(row["original_title"])
            self.assertIn("metadata only", row["processing"].lower())
            self.assertTrue(row["ipr_url"].endswith(".html"))
            self.assertNotIn("mindef.gov.sg", row["citation"])

    def test_singapore_link_only_row_does_not_promise_an_explanation(self):
        from scripts import publish_site
        records = [r for r in dmr.load_all(self.db) if r.get("metadata_only")]
        desk_of = {dmr.record_path(r["source_family"], r["source_identity"]): r["desk_id"] for r in records}
        rows = {True: [], False: []}
        for row in dmr.archive_rows(records):
            path = "record/" + row["ipr_url"].rsplit("/", 1)[1]
            rows[desk_of[path] == "singapore"].append(row["processing"])
        self.assertTrue(rows[True])
        self.assertTrue(rows[False])
        self.assertTrue(all(" yet" not in text for text in rows[True]))
        self.assertTrue(all("machine explanation yet." in text for text in rows[False]))
        # Rewording a gated desk's rows would drop them while that desk is held.
        self.assertNotIn("singapore", publish_site.DESK_GATES)

    def test_metadata_page_html_carries_no_source_expression(self):
        import jinja2
        env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(ROOT / "site/preview/templates")))
        partial = env.get_template("_official_metadata_record.html")
        for r in dmr.load_metadata(self.db):
            html = partial.render(record=r, display_title=r["metadata_label"])
            self.assertIn("no source title, text, media or machine explanation", html)
            self.assertNotIn("data-pdl-attribution", html)
            self.assertNotIn("Machine summary", html)
            self.assertIn('href="%s"' % r["url"], html)


class ExistingRegisterTests(unittest.TestCase):
    def test_same_source_and_date_retains_the_existing_metadata_citation(self):
        from core.archive_research import with_daily_records
        url = "https://www.kemhan.go.id/2026/10/15/fictional-notice.html"
        prior = projection(id="official:id-01", record_type="official_link", desks=["indonesia"],
                           source="Kemhan Berita", source_url=url, date="2026-10-15",
                           original_title="Separately approved register title", citation="Register citation")
        page = projection(id="metadata:id_kemhan_news:test", record_type="official_link",
                          desks=["indonesia"], source="Kemhan", source_url=url, date="2026-10-15",
                          ipr_url="https://indopacificrecord.org/record/source-test.html")
        self.assertEqual(list(with_daily_records([prior], [page], {})),
                         [dict(prior, ipr_url=page["ipr_url"])])
        for different in (dict(prior, source="Another publisher"),
                          dict(prior, date="2026-10-16"), dict(prior, desks=["japan"])):
            self.assertEqual(list(with_daily_records([different], [page], {})), [different, page])
        self.assertEqual(list(with_daily_records([prior], [page], {prior["id"]: "held"})),
                         [prior, page])


class JapanDeskMetadataSection(unittest.TestCase):
    """D3 on japan.html: a metadata desk section, reconciled by
    scripts/guard_japan_official_reference_release.py against admitted,
    unexplained JCG parents, with no link to the unfiltered Japan archive;
    every JCG metadata Record also publishes on its own Record page."""

    OUT = Path(__file__).resolve().parents[1] / "output"

    def test_japan_metadata_entries_are_jcg_metadata_records(self):
        # Committed output only: the committed page/database pair is reconciled
        # by tests/test_guard_japan_official_reference_release.py, and the
        # corpus-growth canary grows the tracked database under this module.
        # Committed output rendered before this section existed carries none.
        import json
        import re
        from urllib.parse import urlsplit
        japan = (self.OUT / "japan.html").read_text(encoding="utf-8")
        self.assertNotIn('href="archive.html?desk=japan"', japan)
        self.assertIn("data-official-metadata-records",
                      (self.OUT / "singapore.html").read_text(encoding="utf-8"))
        index = json.loads((self.OUT / "archive-research-index.json").read_text("utf-8"))
        jcg = {str(r["id"]).split(":", 2)[2]: r for r in index["records"]
               if str(r["id"]).startswith("metadata:jp_jcg_press_en:")}
        self.assertTrue(jcg)
        for r in jcg.values():
            page = self.OUT / urlsplit(r["ipr_url"]).path.lstrip("/")
            self.assertTrue(page.is_file(), r["ipr_url"])
        shown = re.findall(r'data-metadata-source="([^"]+)"', japan)
        self.assertLessEqual(len(shown), 10)
        for ident in shown:
            self.assertIn(ident, jcg)
            self.assertEqual(japan.count('href="%s"' % jcg[ident]["source_url"]), 1)

if __name__ == "__main__":
    unittest.main()
