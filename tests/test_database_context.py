"""The explicit database context in storage.db, and the pipeline's refusal
to execute inside one. Fictional data in temporary directories only."""
from datetime import date
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import pipeline
from core.evidence_snapshot import EvidenceContractError, require
from processing.metadata import normalize_article
from storage import db


class DatabaseContextTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="ipr-db-context-")
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name).resolve() / "selected.db"
        with patch.object(db, "DB_PATH", self.path):
            db.init_db()
        with sqlite3.connect(self.path) as connection:
            connection.execute(
                "INSERT INTO sources(slug,display_name,base_url,language,desk_id) "
                "VALUES('fictional_context','Fictional fixture institution',"
                "'https://fixture.invalid/','en','china')")
            connection.execute(
                "CREATE TABLE ipr_custody_execution (execution_id TEXT PRIMARY KEY, "
                "logical_date TEXT NOT NULL, native_run_id INTEGER NOT NULL)")
        # Any fallback to the default database would create this file.
        self.default = self.path.with_name("default.db")
        patcher = patch.object(db, "DB_PATH", self.default)
        patcher.start()
        self.addCleanup(patcher.stop)

    def context(self, **options):
        def validate():
            require(self.path.is_file(), "custody_working_database_missing")
        return db.use_database_context(db.DatabaseContext(
            self.path, validate, "fictional-execution", "2026-10-10", **options))

    def article(self):
        return normalize_article({
            "source_slug": "fictional_context",
            "url": "https://fixture.invalid/record/1",
            "title_original": "Fictional", "text_original": "FICTIONAL_BODY",
            "published_date": "2026-10-10"})

    def assert_code(self, code, call):
        with self.assertRaisesRegex(EvidenceContractError, "^%s$" % code):
            call()

    def test_reads_and_writes_use_the_selected_database_only(self):
        with self.context():
            native = db.start_scrape_run()
            self.assertEqual(db.start_scrape_run(), native)
            self.assertEqual(
                len(db.insert_articles_atomic([self.article()], [], native)), 1)
            with self.context(read_only=True):
                self.assert_code("custody_read_only", lambda:
                    db.insert_articles_atomic([self.article()], [], native))
                self.assertEqual(len(db.get_articles_unscored()), 1)
                with db.get_conn() as connection:
                    with self.assertRaises(sqlite3.OperationalError):
                        connection.execute("DELETE FROM articles")
        self.assertIsNone(db.current_database_context())
        self.assertFalse(self.default.exists())

    def test_migration_is_refused(self):
        with self.context():
            self.assert_code("custody_migration_disabled", db.init_db)
        self.assertFalse(self.default.exists())

    def test_missing_database_is_never_recreated_or_replaced(self):
        with self.context():
            self.path.unlink()
            self.assert_code("custody_working_database_missing",
                             db.start_scrape_run)
        self.assert_code("custody_working_database_missing",
                         lambda: self.context().__enter__())
        self.assertFalse(self.path.exists())
        self.assertFalse(self.default.exists())

    def test_pipeline_inspects_only_and_refuses_execution(self):
        with self.context(), patch.object(db, "init_db") as init, \
                patch.object(pipeline.CACHE_DIR.__class__, "mkdir") as mkdir:
            pipeline.run([], date(2026, 10, 10), dry_run=True)
            self.assert_code("custody_pipeline_not_integrated", lambda:
                pipeline.run(["fictional_context"], date(2026, 10, 10)))
            init.assert_not_called()
            mkdir.assert_not_called()


if __name__ == "__main__":
    unittest.main()
