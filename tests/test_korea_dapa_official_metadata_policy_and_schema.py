"""Synthetic Korea DAPA publication-scope and safe existing-MND-schema expansion."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.korea_dapa_official_metadata_policy import (
    DAPAPolicyHold, EXPECTED, read_policy,
)
from migrations.versions import (
    m0008_korea_official_source_metadata as old,
    m0011_korea_dapa_metadata_source_separation as new,
    m0027_korea_official_link_original_format as fmt,
)

CANONICAL = "https://www.korea.kr/briefing/pressReleaseView.do?newsId="
MND_ID = "korea-policy:156785286"
DAPA_ID = "korea-dapa-policy:156785254"


def sample(ident, issuer, *, scope="official_link_only"):
    suffix = ident.split(":")[1]
    return (ident, CANONICAL + suffix, "2026-10-15",
            "a" * 40, "b" * 64, "c" * 64, "d" * 64,
            "e" * 64, "f" * 64, "0" * 64,
            issuer, "kr_policy_briefing", "ko", "B", "syndicated",
            scope, "2026-10-17T20:00:00Z", "2026-10-17T20:00:00Z")


class DapaSourceSchemaTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        old.up(self.conn)
        self.conn.execute("INSERT INTO korea_official_source_records VALUES "
                          "(" + ",".join("?" for _ in range(18)) + ")",
                          sample(MND_ID, "kr_mnd"))
        self.mnd_before = self.conn.execute(
            "SELECT * FROM korea_official_source_records"
        ).fetchall()

    def test_existing_mnd_rows_and_index_survive_upgrade(self):
        new.up(self.conn)
        self.assertEqual(self.mnd_before, self.conn.execute(
            "SELECT * FROM korea_official_source_records"
        ).fetchall())
        self.assertTrue(new.is_already_applied(self.conn))
        new.up(self.conn)
        self.assertEqual(self.mnd_before, self.conn.execute(
            "SELECT * FROM korea_official_source_records"
        ).fetchall())
        self.assertIsNotNone(self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='index' AND name=?",
            ("idx_korea_official_source_date",)
        ).fetchone())
        self.assertEqual(self.conn.execute("PRAGMA quick_check").fetchone(), ("ok",))

    def test_dapa_distinct_issuer_and_source_identity_can_be_held(self):
        new.up(self.conn)
        row = sample(DAPA_ID, "kr_dapa", scope="held")
        self.conn.execute("INSERT INTO korea_official_source_records VALUES "
                          "(" + ",".join("?" for _ in range(18)) + ")", row)
        self.assertEqual(self.conn.execute(
            "SELECT official_issuer, public_scope FROM korea_official_source_records "
            "WHERE source_identity=?", (DAPA_ID,)
        ).fetchone(), ("kr_dapa", "held"))
        self.assertEqual(self.conn.execute(
            "SELECT official_issuer FROM korea_official_source_records "
            "WHERE source_identity=?", (MND_ID,)
        ).fetchone()[0], "kr_mnd")
        self.assertNotIn("text_original", old.EXPECTED_COLUMNS)
        self.assertNotIn("title_original", old.EXPECTED_COLUMNS)
        self.assertNotIn("document_bytes", old.EXPECTED_COLUMNS)

    def test_public_metadata_reader_keeps_issuers_and_originals_separate(self):
        from core.korea_official_live_links import load_live_korea_official_links
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / "korea.sqlite"
            with sqlite3.connect(database) as conn:
                old.up(conn)
                new.up(conn)
                for row in (sample(MND_ID, "kr_mnd"),
                            sample(DAPA_ID, "kr_dapa")):
                    conn.execute(
                        "INSERT INTO korea_official_source_records VALUES "
                        "(" + ",".join("?" for _ in range(18)) + ")", row)
                conn.commit()
            rows = load_live_korea_official_links(database)
            self.assertEqual(len(rows), 2)
            mnd = next(r for r in rows if r["source_identity"] == MND_ID)
            dapa = next(r for r in rows if r["source_identity"] == DAPA_ID)
            self.assertEqual(mnd["issuer_original_label"], "국방부")
            self.assertEqual(dapa["issuer_original_label"], "방위사업청")
            self.assertIn("MND", mnd["neutral_label"])
            self.assertIn("DAPA", dapa["neutral_label"])
            self.assertNotIn("title_original", dapa)
            self.assertNotIn("text_original", dapa)
            self.assertNotIn("document_url", dapa)
            self.assertEqual(dapa["source_url"], CANONICAL + "156785254")

    def test_wrong_dapa_as_mnd_and_invalid_cross_source_urls_refused(self):
        new.up(self.conn)
        good = sample(DAPA_ID, "kr_dapa", scope="held")
        variants = [
            tuple(list(good[:10]) + ["kr_mnd"] + list(good[11:])),
            tuple([MND_ID] + list(good[1:])),
            tuple([DAPA_ID, CANONICAL + "156785255"] + list(good[2:])),
            tuple([DAPA_ID, "http://www.korea.kr/briefing/pressReleaseView.do?newsId=156785254"] + list(good[2:])),
            tuple([DAPA_ID, CANONICAL + "156785254#fragment"] + list(good[2:])),
        ]
        for row in variants:
            with self.subTest(row=row[:2]), self.assertRaises(sqlite3.IntegrityError):
                self.conn.execute("INSERT INTO korea_official_source_records VALUES "
                                  "(" + ",".join("?" for _ in range(18)) + ")", row)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM korea_official_source_records"
        ).fetchone()[0], 1)

    def test_same_news_id_cannot_be_both_mnd_and_dapa(self):
        new.up(self.conn)
        collision = sample("korea-dapa-policy:156785286", "kr_dapa")
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO korea_official_source_records VALUES "
                              "(" + ",".join("?" for _ in range(18)) + ")", collision)

    def test_upgrading_empty_or_wrong_schema_fails_closed(self):
        with sqlite3.connect(":memory:") as conn:
            with self.assertRaisesRegex(ValueError, "must exist"):
                new.up(conn)
        with sqlite3.connect(":memory:") as conn:
            conn.execute("CREATE TABLE korea_official_source_records (id INTEGER)")
            with self.assertRaisesRegex(ValueError, "schema drift"):
                new.up(conn)


class OriginalFormatMigration(unittest.TestCase):
    """0027 names each original's format and changes nothing already stored."""

    NAMES = ("source_identity,canonical_official_url,publisher_posted_date,"
             "source_git_commit,source_db_sha256,candidate_version_sha256,"
             "original_title_sha256,original_text_sha256,publisher_html_sha256,"
             "original_hwpx_sha256,official_issuer,official_republisher,"
             "source_language,authority_tier,originality,public_scope,"
             "admitted_at_utc,released_at_utc")

    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        old.up(self.conn)
        new.up(self.conn)
        for row in (sample(MND_ID, "kr_mnd"), sample(DAPA_ID, "kr_dapa")):
            self.conn.execute("INSERT INTO korea_official_source_records VALUES ("
                              + ",".join("?" * 18) + ")", row)
        self.before = self.rows()

    def rows(self):
        return self.conn.execute(
            "SELECT %s FROM korea_official_source_records ORDER BY 1"
            % self.NAMES).fetchall()

    def test_stored_rows_are_unchanged_and_marked_hwpx(self):
        fmt.up(self.conn)
        self.assertTrue(fmt.is_already_applied(self.conn))
        fmt.up(self.conn)
        self.assertEqual(self.rows(), self.before)
        self.assertEqual(self.conn.execute(
            "SELECT DISTINCT original_document_format,original_pdf_sha256 "
            "FROM korea_official_source_records").fetchall(), [("hwpx", None)])
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='index' "
            "AND name='idx_korea_official_source_date'").fetchone()[0], 1)

    def test_a_hash_is_only_accepted_in_the_column_for_its_format(self):
        fmt.up(self.conn)
        bad = (
            (MND_ID, "pdf", "4" * 64, None),
            (MND_ID, "hwpx", None, "4" * 64),
            (MND_ID, "hwpx", "4" * 64, "4" * 64),
            (MND_ID, "pdf", None, None),
            (MND_ID, "pdf", None, "short"),
            (MND_ID, "docx", "4" * 64, None),
            # PDF originals are approved for MND only.
            (DAPA_ID, "pdf", None, "4" * 64),
        )
        for ident, kind, hwpx, pdf in bad:
            with self.subTest(ident=ident, kind=kind, hwpx=hwpx, pdf=pdf), \
                    self.assertRaises(sqlite3.IntegrityError):
                self.conn.execute(
                    "UPDATE korea_official_source_records SET "
                    "original_document_format=?,original_hwpx_sha256=?,"
                    "original_pdf_sha256=? WHERE source_identity=?",
                    (kind, hwpx, pdf, ident))
        self.conn.execute(
            "UPDATE korea_official_source_records SET "
            "original_document_format='pdf',original_hwpx_sha256=NULL,"
            "original_pdf_sha256=? WHERE source_identity=?", ("4" * 64, MND_ID))

    def test_the_migration_leaves_the_tracked_corpus_verifiable(self):
        from core.korea_reference_gate import ROOT
        from migrations.runner import apply_all, verify
        from scripts.reconcile_db import read_only
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        with read_only(ROOT / "pla_watch.db") as source:
            source.backup(conn)
        count = "SELECT COUNT(*) FROM korea_official_source_records"
        before = conn.execute(count).fetchone()[0]
        self.assertGreater(before, 0)
        apply_all(conn, sync_config=False)
        self.assertEqual(conn.execute(count).fetchone()[0], before)
        self.assertEqual(apply_all(conn, sync_config=False)["applied"], [])
        orphans = verify(conn)["orphans"]
        self.assertEqual({k: v for k, v in orphans.items()
                          if k.startswith("daily_machine") and v}, {})


class DapaPolicyTests(unittest.TestCase):
    def test_exact_owner_scope_and_mnd_separate(self):
        policy = read_policy()
        self.assertEqual(policy, EXPECTED)
        self.assertEqual(policy["issuer"], "kr_dapa")
        self.assertEqual(policy["government_portal_issuer_code"], "B00008")
        self.assertTrue(policy["automatic_admission_of_verified_link_metadata"])
        self.assertTrue(policy["private_original_custody_required"])
        for key in ("publish_original_korean_titles", "publish_original_text",
                    "publish_document_media", "publish_translations_or_analysis",
                    "publish_to_model_or_email", "rights_to_rehost_original_implied",
                    "retrospective_approval_of_unverified_articles",
                    "desk_launch_or_collector_schedule_authorized_by_policy"):
            self.assertIs(policy[key], False, key)
        self.assertEqual(len(policy["public_fields"]), 5)

    def test_untrusted_or_scope_expanding_policy_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            altered = Path(folder) / "policy.json"
            altered.write_text('{"source_family":"anything"}')
            with self.assertRaises(DAPAPolicyHold):
                read_policy(altered)
        with patch("core.korea_dapa_official_metadata_policy.POLICY_PATH", Path("/invalid/path")):
            with self.assertRaises(DAPAPolicyHold):
                read_policy()


if __name__ == "__main__":
    unittest.main()
