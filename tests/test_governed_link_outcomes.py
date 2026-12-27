"""A Daily row counts the official links its own run admitted.

SIMULATED: synthetic signed link envelopes through the real admit commands and
the real governed dispatcher. No network, no model.
"""
import contextlib
import io
import json
import os
import unittest
from unittest.mock import patch

import pipeline
from core import daily_sources
from core.collection import status as st
from core.registry import SourceRegistry
from scripts import japan_jcg_links, singapore_mindef_links as links_cli, uscc_press_links
from tests.test_singapore_daily_completion import FAMILY, IDENT, policy
from tests.test_singapore_recurring_ready import KEY, Base

QUIET = {"records": 0, "admitted": 0, "holds": []}


class LinkOutcomes(Base):
    def setUp(self):
        super().setUp()
        self.intake = self.tmp / "intake"
        self.intake.mkdir()
        self.envelope_path = self.intake / (FAMILY + ".links.json")

    def admit(self, envelope=None, key=KEY, database=None):
        """The workflow's own link step, then whatever it left behind."""
        if envelope is not None:
            self.envelope_path.write_text(json.dumps(envelope))
        with patch.dict(os.environ, {"DAILY_SG_MINDEF_RELEASES_KEY": key}), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = links_cli.main(["admit", "--database", str(database or self.db),
                                   "--envelope", str(self.envelope_path)])
        return code, json.loads(out.getvalue())

    def row(self, receipt=QUIET, enabled=True, verdict=None):
        errors = []
        with patch.dict(os.environ, {"IPR_PRIVATE_DAILY_ENABLED": "true",
                                     "IPR_DAILY_INTAKE_DIR": str(self.intake)}), \
                patch.object(pipeline, "DB_PATH", self.db), \
                patch("processing.daily_intake.load_policy", return_value=policy(enabled)), \
                patch("core.collection.attempts.verdict", return_value=verdict), \
                patch("processing.daily_runner.intake_family", return_value=receipt):
            [result] = pipeline.run_governed_manual_sources(
                [FAMILY], 7, SourceRegistry(), errors)
        return (result.status, result.new_documents, result.duplicates,
                result.error_detail), errors

    def test_new_links_are_new_material_not_a_quiet_day(self):
        # Runs 216, 217, 218, 220 and 224: links admitted, row said quiet.
        self.assertEqual(self.admit(self.envelope)[1]["admitted"], 2)
        self.assertEqual(self.row(), ((st.OK, 2, 0, "official_links: 2 new"), []))

    def test_a_replayed_envelope_is_a_genuine_quiet_day(self):
        self.admit(self.envelope)
        self.assertEqual(self.admit()[1]["unchanged"], 2)
        self.assertEqual(self.row(), ((st.OK_NO_PUBLICATIONS, 0, 0, None), []))

    def test_no_link_step_leaves_the_record_lane_as_it_was(self):
        self.assertEqual(self.row()[0], (st.OK_NO_PUBLICATIONS, 0, 0, None))
        self.assertEqual(self.row({"records": 3, "admitted": 1, "holds": []})[0],
                         (st.OK, 1, 2, None))

    def test_a_release_linked_and_explained_in_one_run_counts_once(self):
        self.admit(self.envelope)
        with self.connect() as conn:
            columns = [r[1] for r in conn.execute("PRAGMA table_info(daily_machine_records)")]
            values = {"source_family": FAMILY, "source_identity": IDENT}
            conn.execute("PRAGMA ignore_check_constraints=ON")
            conn.execute("INSERT INTO daily_machine_records (%s) VALUES (%s)" % (
                ",".join(columns), ",".join("?" * len(columns))),
                [values.get(c, "synthetic") for c in columns])
        # Two releases: one link with its explanation, one link alone.
        self.assertEqual(self.row({"records": 1, "admitted": 1, "holds": []})[0],
                         (st.OK, 2, 0, "official_links: 2 new, 1 explained"))

    def test_links_admitted_while_the_record_lane_is_inactive(self):
        # Run 202.
        self.admit(self.envelope)
        self.assertEqual(self.row(enabled=False)[0], (
            st.OK, 2, 0, "source-use policy withholds unattended release; official_links: 2 new"))
        self.admit()
        self.assertEqual(self.row(enabled=False)[0], (
            st.SKIPPED_DISABLED, 0, 0, "source-use policy withholds unattended release"))

    def test_new_links_never_hide_a_stale_collector(self):
        self.admit(self.envelope)
        stale = (st.FETCH_FAILURE, "collection stale: last healthy target 2026-11-14")
        row, errors = self.row(verdict=stale)
        self.assertEqual(row, (st.FETCH_FAILURE, 2, 0, stale[1] + "; official_links: 2 new"))
        self.assertEqual(len(errors), 1)

    def test_a_refused_record_envelope_keeps_the_links_this_run_added(self):
        self.admit(self.envelope)
        for body, code in (('{"packet"', "JSONDecodeError"),
                           (json.dumps({"packet": {"schema": "x"}, "mac": "0" * 64}), None)):
            with self.subTest(code=code):
                (self.intake / (FAMILY + ".json")).write_text(body)
                errors = []
                with patch.dict(os.environ, {"IPR_PRIVATE_DAILY_ENABLED": "true",
                                             "IPR_DAILY_INTAKE_DIR": str(self.intake),
                                             "DAILY_SG_MINDEF_RELEASES_KEY": KEY}), \
                        patch.object(pipeline, "DB_PATH", self.db), \
                        patch("processing.daily_intake.load_policy", return_value=policy(True)):
                    [row] = pipeline.run_governed_manual_sources(
                        [FAMILY], 7, SourceRegistry(), errors)
                self.assertEqual((row.status, row.new_documents, len(errors)),
                                 (st.ADAPTER_ERROR, 2, 1))
                self.assertRegex(row.error_detail, r"\Adaily_intake: \w+; official_links: 2 new\Z")
                self.assertIn(code or "daily_intake: ", row.error_detail)

    def test_a_missing_link_envelope_is_missed_not_quiet(self):
        self.assertEqual(self.admit(), (0, {"status": "no_link_envelope_delivered"}))
        row, errors = self.row()
        self.assertEqual(row, (st.FETCH_FAILURE, 0, 0,
                               "official_links: no signed envelope delivered this run"))
        self.assertEqual(len(errors), 1)
        from scripts.check_source_liveness import PUBLICATION, failure_class
        self.assertEqual(failure_class(row[3]), PUBLICATION)

    def test_a_refused_link_envelope_is_a_failure(self):
        code, printed = self.admit(dict(self.envelope, mac="0" * 64))
        self.assertEqual((code, printed["status"]), (1, "held"))
        self.assertEqual(self.row()[0], (
            st.ADAPTER_ERROR, 0, 0, "official_links: singapore_link_envelope_mac_invalid"))
        self.assertEqual(self.parents(), [])

    def test_a_step_that_dies_is_not_read_as_quiet(self):
        with self.assertRaises(Exception):
            with patch.object(links_cli.links, "admit_signed_links",
                              side_effect=RuntimeError("synthetic")):
                self.admit(self.envelope)
        self.assertEqual(self.row()[0], (
            st.ADAPTER_ERROR, 0, 0, "official_links: link_admission_interrupted"))

    def test_a_changed_version_stays_held_and_is_named(self):
        self.admit(self.envelope)
        with self.connect() as conn:
            conn.execute("UPDATE singapore_mindef_source_records SET metadata_version_sha256=? "
                         "WHERE source_identity=?", ("0" * 64, IDENT))
        self.assertEqual(self.admit()[1]["held"], [IDENT])
        self.assertEqual(self.row()[0], (
            st.OK_ALL_FILTERED, 0, 0, "official_links: 1 held (source_version_changed)"))

    def test_the_receipt_is_public_safe_and_one_contract_for_three_families(self):
        self.admit(self.envelope)
        text = daily_sources.link_receipt_path(self.envelope_path).read_text()
        self.assertNotIn("content_sha256", text)
        self.assertNotIn(KEY, text)
        for module, name in ((links_cli, FAMILY), (japan_jcg_links, "jp_jcg_press_en"),
                             (uscc_press_links, "us_uscc_press_en")):
            with self.subTest(family=name), contextlib.redirect_stdout(io.StringIO()):
                path = self.intake / module.links.LINKS_NAME if hasattr(
                    module.links, "LINKS_NAME") else self.envelope_path
                path.unlink(missing_ok=True)
                self.assertEqual(module.main(["admit", "--database", str(self.db),
                                              "--envelope", str(path)]), 0)
                self.assertEqual(daily_sources.link_receipt(self.intake, name),
                                 {"status": "no_link_envelope_delivered"})


if __name__ == "__main__":
    unittest.main()
