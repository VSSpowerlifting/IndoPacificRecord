"""Owner-approved Record corrections: pinned, single-Record, fail-closed.

See core/record_corrections.py and DECISION_LOG.md (2026-12-14, Kendari).
"""
import hashlib
import importlib.util
import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "site" / "preview"))

import generate_preview as gp  # noqa: E402
from core import daily_machine_records as dmr  # noqa: E402
from core import record_corrections as rc  # noqa: E402
from processing.daily_intake import load_policy, policy_binding  # noqa: E402
from scripts.reconcile_db import _read_only  # noqa: E402

TRACKED_DB = REPO_ROOT / "pla_watch.db"
OUTPUT = REPO_ROOT / "output"
KENDARI = ("id_kemhan_news",
           "kemhan:/2026/11/25/wamenhan-jenderal-tni-richard-bahas-pemanfaatan-lahan-"
           "lanud-haluoleo-kendari-untuk-mendukung-penguatan-pertahanan.html")
KENDARI_PATH = "record/source-ccf043a7dc8be4b09cc6c91a.html"
SUPERSEDED_PHRASE = "are working to formulate"


def _entry(**changes):
    entry = json.loads(json.dumps(rc.load_corrections()[KENDARI]))
    entry.update(changes)
    return entry


def _write(entries):
    handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    with handle:
        json.dump({"corrections": entries}, handle)
    return Path(handle.name)


class ConfiguredCorrections(unittest.TestCase):
    def test_kendari_is_the_only_configured_correction(self):
        self.assertEqual(set(rc.load_corrections()), {KENDARI})

    def test_record_path_is_unchanged(self):
        self.assertEqual(dmr.record_path(*KENDARI), KENDARI_PATH)

    def test_no_source_family_rebind(self):
        policy = load_policy()["sources"]["id_kemhan_news"]
        entry = rc.load_corrections()[KENDARI]
        self.assertEqual(policy_binding(policy), entry["pins"]["policy_sha256"])
        self.assertNotIn(KENDARI[1], policy["excluded_source_identities"])

    def test_every_configured_correction_applies_to_the_tracked_db(self):
        published = {(r["source_family"], r["source_identity"]): r for r in dmr.load(TRACKED_DB)}
        for key, entry in rc.load_corrections().items():
            with self.subTest(identity=key[1]):
                self.assertIn(key, published, "correction withheld: pins or contract failed")
                row = published[key]
                self.assertEqual(row["summary"], entry["summary"])
                self.assertEqual(row["correction"]["date"], entry["corrected_on"])
                self.assertEqual(row["correction"]["notice"], entry["notice"])

    def test_only_the_corrected_rows_change(self):
        with mock.patch.object(dmr, "load_corrections", return_value={}):
            baseline = dmr.load(TRACKED_DB)
        corrected = dmr.load(TRACKED_DB)
        self.assertEqual(len(baseline), len(corrected))
        changed = {(b["source_family"], b["source_identity"])
                   for b, c in zip(baseline, corrected) if b != c}
        self.assertEqual(changed, set(rc.load_corrections()))
        before = next(r for r in baseline if (r["source_family"], r["source_identity"]) == KENDARI)
        self.assertEqual(hashlib.sha256(before["summary"].encode()).hexdigest(),
                         rc.load_corrections()[KENDARI]["superseded_summary_sha256"])


class FailClosed(unittest.TestCase):
    def _metadata_fallback(self, entry):
        path = _write([entry])
        self.addCleanup(path.unlink)
        corrections = rc.load_corrections(path)
        with mock.patch.object(dmr, "load_corrections", return_value=corrections):
            explained = {(r["source_family"], r["source_identity"]) for r in dmr.load(TRACKED_DB)}
            pages = {r["record_path"]: r for r in dmr.load_all(TRACKED_DB)}
        self.assertNotIn(KENDARI, explained)
        self.assertTrue(pages[KENDARI_PATH].get("metadata_only"))
        self.assertNotIn("summary", pages[KENDARI_PATH])

    def test_pin_drift_falls_back_to_metadata_at_the_same_url(self):
        entry = _entry()
        entry["pins"]["quality_sha256"] = "0" * 64
        self._metadata_fallback(entry)

    def test_superseded_text_mismatch_falls_back(self):
        self._metadata_fallback(_entry(superseded_summary_sha256="f" * 64))

    def test_text_failing_the_kemhan_contract_is_withheld_without_crashing(self):
        # Kemhan explanations must name Kemhan (owner grant: precise attribution).
        self._metadata_fallback(_entry(summary="The ministry held a meeting about land use."))

    def test_over_long_text_is_withheld(self):
        self._metadata_fallback(_entry(summary="Kemhan reported " + "word " * 95))


class Schema(unittest.TestCase):
    def _rejects(self, entries):
        path = _write(entries)
        self.addCleanup(path.unlink)
        with self.assertRaises(ValueError):
            rc.load_corrections(path)

    def test_unknown_field(self):
        self._rejects([_entry(extra="x")])

    def test_missing_decision_reference(self):
        self._rejects([_entry(decision="owner said so")])

    def test_bad_date(self):
        self._rejects([_entry(corrected_on="14 December")])

    def test_duplicate_identity(self):
        self._rejects([_entry(), _entry()])

    def test_incomplete_pins(self):
        entry = _entry()
        del entry["pins"]["policy_sha256"]
        self._rejects([entry])


class RenderedSurfaces(unittest.TestCase):
    """The committed render shows the correction and never the superseded text."""

    def test_record_page(self):
        page = (OUTPUT / KENDARI_PATH).read_text(encoding="utf-8")
        entry = rc.load_corrections()[KENDARI]
        self.assertIn(entry["summary"].replace("'", "&#39;"), page)
        self.assertIn(entry["notice"], page)
        self.assertIn("data-record-correction", page)
        self.assertIn("AI-assisted, human-approved", page)
        self.assertNotIn("Not reviewed by a human", page)
        self.assertIn(entry["superseded_summary_sha256"], page)
        self.assertNotIn(SUPERSEDED_PHRASE, page)

    def test_no_public_surface_republishes_the_superseded_text(self):
        hits = [str(p.relative_to(OUTPUT)) for p in OUTPUT.rglob("*")
                if p.is_file() and p.suffix in {".html", ".json", ".xml", ".txt"}
                and SUPERSEDED_PHRASE in p.read_text(encoding="utf-8", errors="ignore")]
        self.assertEqual(hits, [])

    def test_archive_row(self):
        rows = json.loads((OUTPUT / "archive-research-index.json").read_text(encoding="utf-8"))["records"]
        row = next(r for r in rows if r["id"] == "machine:" + KENDARI[1])
        self.assertEqual(row["summary"], rc.load_corrections()[KENDARI]["summary"])
        self.assertIn("corrected", row["processing"])
        self.assertIn("corrected explanation", row["title"])


CONTENT_HASH = "a" * 64
STORED = "Cutters patrolled the territorial waters of Huangyan Dao."
CORRECTED = "The coast guard said cutters patrolled the territorial waters of Huangyan Dao."


def _article_entry(**changes):
    entry = {
        "article_id": 7, "corrected_on": "2026-01-02",
        "decision": "DECISION_LOG.md: synthetic test entry",
        "pins": {"content_hash": CONTENT_HASH},
        "superseded_summary_sha256": hashlib.sha256(STORED.encode()).hexdigest(),
        "summary": CORRECTED, "notice": "Synthetic notice for the test."}
    entry.update(changes)
    return entry


def _article(**changes):
    rec = {"id": 7, "content_hash": CONTENT_HASH, "summary_english": STORED}
    rec.update(changes)
    return rec


class ArticleCorrections(unittest.TestCase):
    def _load(self, entries):
        path = _write(entries)
        self.addCleanup(path.unlink)
        return rc.load_article_corrections(path)

    def test_matching_pins_apply(self):
        rec = _article()
        rc.apply_to_article(rec, self._load([_article_entry()]))
        self.assertEqual(rec["summary_english"], CORRECTED)
        self.assertEqual(rec["correction"]["date"], "2026-01-02")
        self.assertNotIn("correction_withheld", rec)

    def test_another_article_is_untouched(self):
        rec = _article(id=8)
        rc.apply_to_article(rec, self._load([_article_entry()]))
        self.assertEqual(rec, _article(id=8))

    def test_each_mismatch_is_withheld_and_said(self):
        cases = {
            "content hash": (_article(content_hash="b" * 64), _article_entry()),
            "stored summary": (_article(summary_english=STORED + " Changed."), _article_entry()),
            "unattributed": (_article(), _article_entry(summary=STORED)),
        }
        for reason, (rec, entry) in cases.items():
            with self.subTest(reason=reason):
                with self.assertLogs(rc.logger, "WARNING") as logs:
                    rc.apply_to_article(rec, self._load([entry]))
                self.assertIn(reason, logs.output[0])
                self.assertIsNone(rec["summary_english"])
                self.assertTrue(rec["correction_withheld"])
                self.assertNotIn("correction", rec)

    def test_the_two_kinds_of_entry_are_read_separately(self):
        path = _write([_entry(), _article_entry()])
        self.addCleanup(path.unlink)
        self.assertEqual(set(rc.load_corrections(path)), {KENDARI})
        self.assertEqual(set(rc.load_article_corrections(path)), {7})

    def test_malformed_entries_are_errors(self):
        for entry in (_article_entry(article_id="7"), _article_entry(article_id=True),
                      _article_entry(pins={}), _article_entry(extra="x"),
                      _article_entry(decision="owner said so"),
                      _article_entry(source_family="id_kemhan_news")):
            with self.subTest(entry=sorted(entry)):
                with self.assertRaises(ValueError):
                    self._load([entry])
        with self.assertRaises(ValueError):
            self._load([_article_entry(), _article_entry()])

    def test_every_configured_article_correction_applies_to_the_tracked_db(self):
        with _read_only(str(TRACKED_DB)) as con:
            stored = {ident: con.execute("SELECT content_hash, summary_english FROM articles "
                                         "WHERE id=?", (ident,)).fetchone()
                      for ident in rc.load_article_corrections()}
        for ident, entry in rc.load_article_corrections().items():
            with self.subTest(article=ident):
                row = stored[ident]
                rec = _article(id=ident, content_hash=row[0], summary_english=row[1])
                rc.apply_to_article(rec, {ident: entry})
                self.assertEqual(rec["summary_english"], entry["summary"])


class CarriedExport(unittest.TestCase):
    """``data/articles.json`` is carried forward, so corrections are written into it."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="carried-export-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.db = self.tmp / "fixture.db"
        self.export = self.tmp / "data" / "articles.json"
        self.export.parent.mkdir()
        self.other = {"id": 8, "title": "\u8b66\u544a", "summary": STORED, "score": 0.85}
        self._export(self.other, {"id": 7, "summary": STORED, "score": 0.8})
        self._store((7, CONTENT_HASH, STORED))

    def _export(self, *entries):
        self.export.write_text(json.dumps(entries, ensure_ascii=False, separators=(",", ":")),
                               encoding="utf-8")

    def _store(self, *rows):
        con = sqlite3.connect(self.db)
        con.execute("DROP TABLE IF EXISTS articles")
        con.execute("CREATE TABLE articles (id INTEGER, content_hash TEXT, summary_english TEXT)")
        con.executemany("INSERT INTO articles VALUES (?, ?, ?)", rows)
        con.commit()
        con.close()

    def _corrections(self):
        path = _write([_article_entry()])
        self.addCleanup(path.unlink)
        return rc.load_article_corrections(path)

    def test_a_withheld_summary_still_passes_the_deployment_validator(self):
        from scripts.validate_output import validate
        self._export({"id": 7, "summary": STORED})
        self._store((7, "b" * 64, STORED))
        with self.assertLogs(rc.logger, "WARNING"):
            rc.correct_carried_export(self.export, self.db, self._corrections())
        self.assertFalse([e for e in validate(self.tmp)[0] if "blank summary" in e])
        self._export({"id": 7, "summary": ""})
        self.assertTrue([e for e in validate(self.tmp)[0] if "blank summary" in e])

    def test_the_corrected_summary_replaces_the_carried_one_once(self):
        before = self.export.read_text(encoding="utf-8")
        self.assertEqual(rc.correct_carried_export(self.export, self.db, self._corrections()), [7])
        after = self.export.read_text(encoding="utf-8")
        head, _, tail = before.rpartition(STORED)
        self.assertEqual(after, head + CORRECTED + tail)
        self.assertEqual(rc.correct_carried_export(self.export, self.db, self._corrections()), [])
        self.assertEqual(self.export.read_text(encoding="utf-8"), after)

    def test_the_carried_note_is_emptied_once_and_the_stored_one_is_not_read(self):
        note = "Fictional note."
        neighbour = {"id": 8, "summary": STORED, "significance_reason": note}
        # The summary is already corrected, as in an export an earlier run wrote.
        for summary in (STORED, CORRECTED):
            with self.subTest(summary=summary):
                self._export(neighbour, {"id": 7, "summary": summary, "significance_reason": note})
                self.assertEqual(rc.correct_carried_export(
                    self.export, self.db, self._corrections()), [7])
                once = self.export.read_bytes()
                self.assertEqual(json.loads(once), [neighbour, {
                    "id": 7, "summary": CORRECTED, "significance_reason": ""}])
                self.assertEqual(rc.correct_carried_export(
                    self.export, self.db, self._corrections()), [])
                self.assertEqual(self.export.read_bytes(), once)

    def test_a_drifted_or_missing_article_loses_its_carried_note(self):
        note = "Fictional note."
        neighbour = {"id": 8, "summary": STORED, "significance_reason": note}
        for reason, rows in (("drifted", [(7, "b" * 64, STORED)]), ("missing", [])):
            # The summary is already withheld, as in an export an earlier run wrote.
            for summary in (STORED, rc.WITHHELD_SUMMARY):
                with self.subTest(reason=reason, summary=summary):
                    self._export(neighbour, {"id": 7, "summary": summary,
                                             "significance_reason": note})
                    self._store(*rows)
                    with self.assertLogs(rc.logger, "WARNING"):
                        self.assertEqual(rc.correct_carried_export(
                            self.export, self.db, self._corrections()), [7])
                    self.assertEqual(json.loads(self.export.read_text(encoding="utf-8")), [
                        neighbour, {"id": 7, "summary": rc.WITHHELD_SUMMARY,
                                    "significance_reason": ""}])

    def test_a_drifted_or_missing_article_leaves_no_superseded_summary(self):
        for reason, rows in (("content hash", [(7, "b" * 64, STORED)]),
                             ("stored summary", [(7, CONTENT_HASH, STORED + " Changed.")]),
                             ("missing", [])):
            with self.subTest(reason=reason):
                self._export(self.other, {"id": 7, "summary": STORED})
                self._store(*rows)
                with self.assertLogs(rc.logger, "WARNING"):
                    rc.correct_carried_export(self.export, self.db, self._corrections())
                self.assertEqual(json.loads(self.export.read_text(encoding="utf-8")),
                                 [self.other, {"id": 7, "summary": rc.WITHHELD_SUMMARY}])
                self.assertTrue(rc.WITHHELD_SUMMARY.strip())

    def test_without_corrections_or_an_export_nothing_is_written(self):
        before = self.export.read_bytes()
        self.assertEqual(rc.correct_carried_export(self.export, self.tmp / "absent.db", {}), [])
        self.assertEqual(self.export.read_bytes(), before)
        self.export.unlink()
        self.assertEqual(rc.correct_carried_export(self.export, self.db, self._corrections()), [])
        self.assertFalse(self.export.exists())

    def test_the_production_render_corrects_the_file_it_carried_forward(self):
        spec = importlib.util.spec_from_file_location("carried_renderer",
                                                      REPO_ROOT / "site" / "render.py")
        renderer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(renderer)
        order = []
        with mock.patch.dict(sys.modules), \
                mock.patch.object(renderer, "OUTPUT_DIR", self.tmp), \
                mock.patch.object(renderer, "publish",
                                  side_effect=lambda *a: order.append("publish") or ([], [], [])), \
                mock.patch.object(renderer, "correct_carried_export",
                                  side_effect=lambda *a: order.append(a) or [7]), \
                mock.patch("importlib.util.module_from_spec", return_value=mock.MagicMock()), \
                mock.patch("importlib.util.spec_from_file_location"):
            report = renderer.render_site(renderer.INDO_PACIFIC_RECORD, db_path=self.db,
                                          environ={}, snapshot={})
        self.assertEqual(order, ["publish", (self.export.resolve(), self.db)])
        self.assertEqual(report["corrected_in_data_export"], [7])


class SecondMachineNote(unittest.TestCase):
    """A corrected record publishes no second machine note about the same text."""

    NOTE = "Fictional note repeating the replaced wording."

    def _rows(self):
        row = {key: "a" for key in rc.PINS}
        row.update(source_family="fictional_family", source_identity="one",
                   summary=STORED, model_flagged=True, flag_reason=self.NOTE)
        entry = {"pins": {key: "a" for key in rc.PINS}, "summary": CORRECTED,
                 "superseded_summary_sha256": hashlib.sha256(STORED.encode()).hexdigest(),
                 "corrected_on": "2026-01-02", "notice": "Synthetic notice.",
                 "decision": "DECISION_LOG.md: synthetic test entry"}
        return row, {("fictional_family", "one"): entry}

    def test_a_signed_row_loses_the_note_after_the_note_was_checked(self):
        row, corrections = self._rows()
        checked, before = [], dict(row)
        result = rc.apply(row, corrections, lambda r: checked.append(r["flag_reason"]))
        self.assertIsNone(result["flag_reason"])
        self.assertEqual(checked, [self.NOTE])
        self.assertEqual(row, before)

    def test_a_neighbour_and_a_drifted_row_behave_as_before(self):
        row, corrections = self._rows()
        other = {**row, "source_identity": "two"}
        self.assertIs(rc.apply(other, corrections, lambda r: None), other)
        self.assertEqual(other["flag_reason"], self.NOTE)
        self.assertIsNone(rc.apply({**row, "summary": "Changed."}, corrections, lambda r: None))

    def test_a_configured_article_loses_the_note_and_a_neighbour_keeps_it(self):
        corrections = {7: _article_entry()}
        rec = _article(significance_reasoning=self.NOTE)
        rc.apply_to_article(rec, corrections)
        self.assertIsNone(rec["significance_reasoning"])
        drifted = _article(content_hash="b" * 64, significance_reasoning=self.NOTE)
        with self.assertLogs(rc.logger, "WARNING"):
            rc.apply_to_article(drifted, corrections)
        self.assertIsNone(drifted["significance_reasoning"])
        other = _article(id=8, significance_reasoning=self.NOTE)
        rc.apply_to_article(other, corrections)
        self.assertEqual(other["significance_reasoning"], self.NOTE)


class ArticleCorrectionRender(unittest.TestCase):
    """A scratch copy of the tracked database, two planted summaries, one build."""

    MARK = "IPRSYNTHETICSTORED"

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="article-correction-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        db = cls.tmp / "fixture.db"
        shutil.copy(TRACKED_DB, db)
        con = sqlite3.connect(db)
        rows = con.execute(
            "SELECT a.id, a.content_hash FROM articles a JOIN sources s "
            "ON s.id = a.source_id WHERE s.slug = 'china_mil_online' "
            "AND a.analyzed_at IS NOT NULL ORDER BY a.published_date DESC, a.id DESC "
            "LIMIT 2").fetchall()
        entries = []
        for (ident, digest), pinned in zip(rows, (None, "0" * 64)):
            stored = "%s%d cutters patrolled the waters." % (cls.MARK, ident)
            con.execute("UPDATE articles SET summary_english=? WHERE id=?", (stored, ident))
            entries.append(_article_entry(
                article_id=ident, pins={"content_hash": pinned or digest},
                superseded_summary_sha256=hashlib.sha256(stored.encode()).hexdigest(),
                summary="IPRSYNTHETICFIXED%d the coast guard said." % ident))
        con.commit()
        con.close()
        cls.applied, cls.drifted = rows[0][0], rows[1][0]
        path = _write(entries)
        cls.addClassCleanup(path.unlink)
        snapshot = dict(gp.snapshot_from_corpus(db))
        snapshot["logical_sha256"] = None
        cls.out = cls.tmp / "build"
        real = rc.load_article_corrections
        with mock.patch.object(gp, "load_article_corrections", lambda: real(path)):
            gp.build(cls.out, "Test Title", db, snapshot=snapshot)

    def page(self, ident):
        return (self.out / "record" / ("%d.html" % ident)).read_text(encoding="utf-8")

    def test_the_record_page_shows_the_correction_and_its_date(self):
        page = self.page(self.applied)
        self.assertIn("IPRSYNTHETICFIXED%d" % self.applied, page)
        self.assertIn("data-record-correction", page)
        self.assertIn('datetime="2026-01-02"', page)
        self.assertIn("Synthetic notice for the test.", page)
        self.assertNotIn("Not reviewed by a human. It is a reading", page)

    def test_a_list_row_marks_the_corrected_summary(self):
        pages = b"".join(p.read_bytes() for p in self.out.rglob("*.html"))
        self.assertIn(b"Corrected summary of what ", pages)

    def test_a_drifted_entry_prints_neither_summary(self):
        page = self.page(self.drifted)
        self.assertIn("could not be applied", page)
        self.assertNotIn("IPRSYNTHETICFIXED%d" % self.drifted, page)

    def test_no_generated_file_prints_a_replaced_summary(self):
        hits = [str(p.relative_to(self.out)) for p in self.out.rglob("*")
                if p.is_file() and self.MARK.encode() in p.read_bytes()]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
