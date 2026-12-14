"""Owner-approved Record corrections: pinned, single-Record, fail-closed.

See core/record_corrections.py and DECISION_LOG.md (2026-12-14, Kendari).
"""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core import daily_machine_records as dmr  # noqa: E402
from core import record_corrections as rc  # noqa: E402
from processing.daily_intake import load_policy, policy_binding  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()
