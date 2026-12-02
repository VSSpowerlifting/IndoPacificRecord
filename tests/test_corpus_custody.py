"""Growth-aware corpus custody: only authenticated tombstones explain shrinkage."""
import sqlite3
import tempfile
from pathlib import Path
import unittest

from core.corpus_custody import BASELINE_INDEX, load_baseline_ids, load_tombstones, reconcile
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

    def test_growth_cannot_mask_a_dropped_baseline_record(self):
        ids = frozenset(range(1, 101))
        live = (ids - {7}) | set(range(1000, 1050))  # +50 new, one silently lost
        with self.assertRaisesRegex(ValueError, "1 baseline record.*e.g. \\[7\\]"):
            reconcile(BASE, {"date": "2026-12-01", "records": len(live)}, live,
                      None, ERR, baseline_ids=ids)

    def test_only_tombstones_of_baseline_ids_explain_baseline_loss(self):
        ids = frozenset(range(1, 101))
        live = ids - {7}
        later_record = {5000: "2026-10-16"}  # collected after baseline, retired
        with self.assertRaisesRegex(ValueError, ERR):
            reconcile(BASE, {"date": "2026-12-01", "records": 99}, live,
                      later_record, ERR, baseline_ids=ids)
        out = reconcile(BASE, {"date": "2026-12-01", "records": 99}, live,
                        {7: "2026-10-16", 5000: "2026-10-16"}, ERR,
                        baseline_ids=ids)
        self.assertEqual(out["baseline_records_live"], 99)
        self.assertEqual(out["baseline_records_retired"], 1)
        self.assertEqual(out["records_added_since_baseline"], 0)

    def test_baseline_tombstone_dated_at_or_before_baseline_does_not_count(self):
        ids = frozenset(range(1, 101))
        with self.assertRaisesRegex(ValueError, ERR):
            reconcile(BASE, {"date": "2026-12-01", "records": 99}, ids - {7},
                      {7: "2026-10-14"}, ERR, baseline_ids=ids)

    def test_pinned_baseline_index_matches_both_dockets(self):
        snap = {"date": "2026-10-14", "records": 5230}
        self.assertEqual(len(load_baseline_ids(snap)), 5230)
        with self.assertRaisesRegex(ValueError, "does not match"):
            load_baseline_ids({"date": "2026-10-14", "records": 5231})
        self.assertTrue(BASELINE_INDEX.is_file())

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
        ids = load_baseline_ids(args[1].get("source_snapshot")
                                or args[1]["baseline_snapshot"])
        report = audit(*args, tombstones=stones, baseline_ids=ids)
        self.assertEqual(report["custody"]["baseline_records_retired"], 2)
        self.assertEqual(report["custody"]["baseline_records_live"], 5228)
        one = dict([next(iter(stones.items()))])
        with self.assertRaisesRegex(ValueError, "neither live nor retired"):
            audit(*args, tombstones=one, baseline_ids=ids)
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
