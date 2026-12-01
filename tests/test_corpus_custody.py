"""Growth-aware corpus custody: only authenticated tombstones explain shrinkage."""
import sqlite3
import tempfile
from pathlib import Path
import unittest

from core.corpus_custody import load_tombstones, reconcile
from tests.test_published_global_times_trail_integrity import actual as trail_actual
from scripts.audit_published_global_times_trail_integrity import audit as trail_audit
from tests.test_brief_claim_correction_proposals import actual as brief_actual
from scripts.audit_brief_claim_correction_proposals import audit as brief_audit

BASE = {"date": "2026-10-14", "records": 100}
ERR = "custody lost"


class ReconcileTest(unittest.TestCase):
    def test_growth_passes_without_tombstones(self):
        out = reconcile(BASE, {"date": "2026-12-01", "records": 140}, [1, 2], None, ERR)
        self.assertEqual(out["net_growth_since_baseline"], 40)
        self.assertEqual(out["retired_since_baseline"], 0)

    def test_tombstoned_shrink_passes_and_is_reported(self):
        stones = {500 + i: "2026-10-16T00:00:00Z" for i in range(30)}
        out = reconcile(BASE, {"date": "2026-12-01", "records": 80}, [1, 2], stones, ERR)
        self.assertEqual(out["retired_since_baseline"], 30)
        self.assertEqual(out["net_growth_since_baseline"], 10)

    def test_unexplained_shrink_fails(self):
        stones = {500: "2026-10-16"}
        with self.assertRaisesRegex(ValueError, ERR):
            reconcile(BASE, {"date": "2026-12-01", "records": 98}, [1], stones, ERR)

    def test_tombstone_on_or_before_baseline_does_not_explain_loss(self):
        stones = {500: "2026-10-14", 501: "2026-09-30"}
        with self.assertRaisesRegex(ValueError, ERR):
            reconcile(BASE, {"date": "2026-12-01", "records": 99}, [1], stones, ERR)

    def test_retired_id_reappearing_live_fails(self):
        with self.assertRaisesRegex(ValueError, "reappeared"):
            reconcile(BASE, {"date": "2026-12-01", "records": 200}, [1, 500],
                      {500: "2026-10-16"}, ERR)

    def test_corpus_date_cannot_move_backwards(self):
        with self.assertRaisesRegex(ValueError, ERR):
            reconcile(BASE, {"date": "2026-10-13", "records": 200}, [1], None, ERR)

    def test_load_tombstones_is_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "t.db"
            con = sqlite3.connect(str(db))
            con.execute("CREATE TABLE retired_article_urls (original_article_id INTEGER, retired_at TEXT)")
            con.execute("INSERT INTO retired_article_urls VALUES (7, '2026-10-16T00:00:00Z')")
            con.commit()
            con.close()
            before = db.read_bytes()
            self.assertEqual(load_tombstones(db), {7: "2026-10-16T00:00:00Z"})
            self.assertEqual(db.read_bytes(), before)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["t.db"])


class AuditWiringTest(unittest.TestCase):
    """Both dated audits accept tombstoned shrinkage and still refuse loss."""

    @staticmethod
    def _retire(args, count):
        """Drop ``count`` uncited rows from the index as a retirement would."""
        index = args[0]
        keep = set(index.get("trail_ids", ())) | {
            ident for page_ids in (args[2], args[3]) for ident in page_ids
            if isinstance(ident, int)}
        rows = index["records"]
        gone = [row for row in reversed(rows) if row[0] not in keep][:count]
        for row in gone:
            rows.remove(row)
        index["snapshot"]["records"] -= count
        return {row[0]: "2026-10-16T00:00:00Z" for row in gone}

    def _check(self, actual, audit, message):
        args = list(actual())
        stones = self._retire(args, 2)
        with self.assertRaisesRegex(ValueError, message):
            audit(*args)
        report = audit(*args, tombstones=stones)
        self.assertEqual(report["custody"]["retired_since_baseline"], 2)
        self.assertEqual(report["custody"]["net_growth_since_baseline"], 0)
        one = dict([next(iter(stones.items()))])
        with self.assertRaisesRegex(ValueError, message):
            audit(*args, tombstones=one)
        early = {k: "2026-10-01" for k in stones}
        with self.assertRaisesRegex(ValueError, message):
            audit(*args, tombstones=early)

    def test_trail_audit(self):
        self._check(trail_actual, trail_audit, "corpus moved backwards")

    def test_brief_claim_audit(self):
        self._check(brief_actual, brief_audit, "corpus snapshot custody regressed")


if __name__ == "__main__":
    unittest.main()
