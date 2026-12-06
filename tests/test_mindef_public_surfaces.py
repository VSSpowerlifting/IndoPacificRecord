"""Synthetic-only contracts for the read-only Singapore MINDEF exposure audit."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from scripts.audit_mindef_public_surfaces import audit, main


class PublicMINDEFExposureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "synthetic.db"
        self.output = self.root / "output"
        (self.output / "record").mkdir(parents=True)
        with sqlite3.connect(self.db) as db:
            db.executescript("""
                CREATE TABLE sources (id INTEGER PRIMARY KEY, slug TEXT UNIQUE);
                CREATE TABLE articles (
                    id INTEGER PRIMARY KEY, source_id INTEGER, url TEXT,
                    title_original TEXT, title_english TEXT, text_original TEXT,
                    summary_english TEXT, text_english TEXT,
                    relevance_reasoning TEXT, significance_reasoning TEXT
                );
                INSERT INTO sources VALUES (1, 'sg_mindef_releases');
                INSERT INTO sources VALUES (2, 'unrelated');
                INSERT INTO articles (id,source_id,url,title_original,title_english,text_original,summary_english) VALUES
                    (101, 1, 'https://www.mindef.gov.sg/news-and-events/latest-releases/23oct26-nr2/',
                     'SYNTHETIC TITLE', NULL, 'SYNTHETIC SOURCE BODY', 'SYNTHETIC SUMMARY');
                INSERT INTO articles (id,source_id,url,title_original,title_english,text_original,summary_english) VALUES
                    (102, 1, 'https://www.mindef.gov.sg/other/',
                     NULL, NULL, NULL, NULL);
                INSERT INTO articles (id,source_id,url,title_original,title_english,text_original,summary_english) VALUES
                    (200, 2, 'https://example.org/',
                     'UNRELATED TITLE', NULL, 'UNRELATED BODY', NULL);
            """)
        (self.output / "record/101.html").write_text(
            '<a href="https://www.mindef.gov.sg/news-and-events/latest-releases/23oct26-nr2/">'
            'Approved</a><div class="original-text"><p>SYNTHETIC SOURCE BODY</p></div>',
            encoding="utf-8")
        (self.output / "record/102.html").write_text(
            '<a href="http://www.mindef.gov.sg/other/">Invalid scheme</a>',
            encoding="utf-8")

    def test_census_separates_body_database_and_links(self):
        r = audit(self.db, self.output)
        self.assertEqual(r["source_records"], 2)
        self.assertEqual(r["nonempty_db_fields"], {
            "title_original": 1, "title_english": 0,
            "text_original": 1, "summary_english": 1,
            "text_english": 0, "relevance_reasoning": 0,
            "significance_reasoning": 0,
        })
        self.assertEqual(r["rendered_source_body_pages"], 1)
        self.assertEqual(r["approved_outbound_link_count"], 1)
        self.assertEqual(r["unapproved_outbound_link_count"], 1)
        self.assertEqual(r["unapproved_link_routes"], ["record/102.html"])
        self.assertFalse(r["release_eligible_from_this_scan"])

    def test_clean_projection_enforce_succeeds(self):
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE articles SET title_original=NULL, title_english=NULL, "
                       "text_original=NULL, summary_english=NULL, "
                       "text_english=NULL, relevance_reasoning=NULL, "
                       "significance_reasoning=NULL WHERE source_id=1")
        (self.output / "record/101.html").write_text(
            '<a href="https://www.mindef.gov.sg/news-and-events/latest-releases/23oct26-nr2/">'
            'Approved</a>', encoding="utf-8")
        (self.output / "record/102.html").write_text(
            "<p>Unlinked, publisher URL recorded privately</p>", encoding="utf-8")
        r = audit(self.db, self.output)
        self.assertTrue(r["release_eligible_from_this_scan"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--db", str(self.db), "--output", str(self.output),
                                   "--enforce"]), 0)

    def test_enforce_fails_and_report_only_does_not_claim_clearance(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(main(["--db", str(self.db), "--output", str(self.output)]), 0)
        self.assertFalse(json.loads(stdout.getvalue())["release_eligible_from_this_scan"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--db", str(self.db), "--output", str(self.output),
                                   "--enforce"]), 2)

    def test_json_urls_are_counted_as_potential_client_links(self):
        (self.output / "archive-research-index.json").write_text(
            json.dumps({"links": [
                "https://www.mindef.gov.sg/other/",
                "https://www.mindef.gov.sg/news-and-events/latest-releases/31may25_nr3/",
                "a citation containing https://www.mindef.gov.sg/other/",
            ]}), encoding="utf-8")
        result = audit(self.db, self.output)
        self.assertEqual(result["potential_unapproved_json_url_occurrences"], 1)
        self.assertEqual(result["json_routes_with_potential_unapproved_urls"],
                         ["archive-research-index.json"])
        self.assertFalse(result["release_eligible_from_this_scan"])

    def test_released_machine_explanation_projects_its_url_only_as_a_link_value(self):
        # 2026-12-06 Daily: the first released MINDEF machine explanation was
        # blocked because its archive citation embedded the approved URL in
        # prose. The projection, not the audit, must change.
        from core.daily_machine_records import archive_rows
        url = "https://www.mindef.gov.sg/news-and-events/latest-releases/20nov26-nr2/"
        base = dict(source_identity="20nov26-nr2", url=url, published_date="2026-11-20",
                    record_path="record/source-synthetic.html", summary="MINDEF said SYNTHETIC.",
                    source_label="MINDEF", publisher="Ministry of Defence, Singapore",
                    desk_id="singapore")
        mindef, = archive_rows([dict(base, source_family="sg_mindef_releases")])
        other, = archive_rows([dict(base, source_family="ph_afp_articles")])
        self.assertEqual(mindef["source_url"], url)
        self.assertNotIn("mindef.gov.sg", mindef["citation"])
        self.assertIn("indopacificrecord.org/record/source-synthetic.html", mindef["citation"])
        self.assertIn(url, other["citation"])  # other families keep their format
        (self.output / "archive-research-index.json").write_text(
            json.dumps({"records": [mindef]}), encoding="utf-8")
        result = audit(self.db, self.output)
        self.assertEqual(result["potential_unapproved_json_url_occurrences"], 0)

    def test_validator_failure_names_counters_and_routes_without_text(self):
        from scripts.validate_output import mindef_failure_detail
        detail = mindef_failure_detail(audit(self.db, self.output))
        self.assertIn("rendered_source_body_pages=1", detail)
        self.assertIn("unapproved_outbound_link_count=1", detail)
        self.assertIn("text_original:1", detail)
        self.assertIn("record/102.html", detail)
        for private in ("SYNTHETIC SOURCE BODY", "SYNTHETIC TITLE", "SYNTHETIC SUMMARY"):
            self.assertNotIn(private, detail)

    def test_standing_valid_links_and_invalid_lookalikes(self):
        (self.output / "record/102.html").write_text(
            '<a href="https://www.mindef.gov.sg/other/">Valid official page</a>'
            '<a href="https://mindef.gov.sg/other/">Unapproved different host</a>',
            encoding="utf-8")
        r = audit(self.db, self.output)
        self.assertEqual(r["approved_outbound_link_count"], 2)
        self.assertEqual(r["unapproved_outbound_link_count"], 1)
        self.assertEqual(r["unapproved_link_routes"], ["record/102.html"])

    def test_no_original_text_or_titles_logged_and_no_mutation(self):
        h1 = hashlib.sha256(self.db.read_bytes()).hexdigest()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            main(["--db", str(self.db), "--output", str(self.output)])
        self.assertNotIn("SYNTHETIC SOURCE BODY", output.getvalue())
        self.assertNotIn("SYNTHETIC TITLE", output.getvalue())
        self.assertNotIn("SYNTHETIC SUMMARY", output.getvalue())
        self.assertEqual(h1, hashlib.sha256(self.db.read_bytes()).hexdigest())
        self.assertFalse(Path(str(self.db) + "-wal").exists())
        self.assertFalse(Path(str(self.db) + "-shm").exists())

    def test_missing_output_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "output directory missing"):
            audit(self.db, self.root / "missing")


if __name__ == "__main__":
    unittest.main()
