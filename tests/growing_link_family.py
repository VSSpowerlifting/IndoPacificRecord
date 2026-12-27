"""Shared checks that a source with thousands of records keeps publishing.

Mixed into the Kemhan and AFP release validator tests, which supply the real
Git and SQLite fixtures. No network, and every record is made up.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import sqlite3
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from core.regional_official_link_render import read_daily_metadata_parents

DISAGREES = "signed_envelope_disagrees_with_public_records"
CHANGED = "previously_released_source_missing_or_changed"


class GrowingFamily:
    """Needs ``validator``, ``cli``, ``key_name``, ``envelope_name``,
    ``fixture_records(first, count)`` and the class's own fixtures."""

    KEY = b"k" * 32
    AT = "2026-10-20T20:00:00Z"

    def _private(self, run, *, new=()):
        return self.h.attempt(run, "2026-10-19", kind="private",
                              source="manual-utc-date", new=new)

    def _grown(self, count):
        """A public database and a private history that hold ``count`` records
        more than the public history, as daily runs would leave them."""
        self.allow_later_records()
        self.public_tip = self.h.attempt(self.public_run, "2026-10-16")
        self.main, self.main_ref = self._ipr_main()
        tip = self._private("39300000001-1", new=self.fixture_records(0, count))
        self.cli.admit_validated(self.db, [self.validate(self.public_tip), self.validate(tip)],
                                 frozen_first=True, as_of_utc=self.AT)
        return tip

    def _links(self):
        return self.cli.public_links(self.db, self.validator.FAMILY)

    def _sign(self, tip, run, links):
        validated = self.validator.validate_source_checkout(
            self.h.folder, tip, fetch_run=self.fetch, validator_ref=self.main_ref)
        return validated, self.validator.sign_envelope(
            validated, key=self.KEY, source_run_attempt=run,
            public_frozen_tip=self.public_tip, public_links=links)

    def _admit(self, signed, links=None):
        opened = self._open(*signed, self.public_tip, self.main,
                            public_links=self._links() if links is None else links)
        return opened, self.cli.admit_validated(
            self.db, [self.validate(self.public_tip), opened],
            frozen_first=True, as_of_utc=self.AT)

    def _digest(self):
        return hashlib.sha256(Path(self.db).read_bytes()).hexdigest()

    def test_two_thousand_records_are_signed_admitted_and_replayed(self):
        tip = self._grown(2000)
        before = len(self.rows())
        self.assertGreater(before, 2000)
        tip = self._private("39300000002-1", new=self.fixture_records(2000, 3))
        # The whole history no longer fits one envelope.
        self.assertHold("signed_envelope_too_large", self._sign, tip, "39300000002-1", [])
        validated, signed = self._sign(tip, "39300000002-1", self._links())
        self.assertLess(len(signed[0]), 4096)
        opened, (receipts, total) = self._admit(signed)
        self.assertEqual(opened["packet"], validated["packet"])
        self.assertEqual(opened["receipt"]["approved_source_identities"],
                         validated["receipt"]["approved_source_identities"])
        self.assertEqual((receipts[0]["new_official_links"], total), (3, before + 3))
        # The page reader still takes the whole family.
        with sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True) as cx:
            self.assertEqual(len(read_daily_metadata_parents(cx, self.cli.DESK)), before + 3)
        # The same envelope again, then a run that found nothing new.
        stored = self._digest()
        _, (receipts, total) = self._admit(signed)
        self.assertEqual((receipts[0]["new_official_links"], total), (0, before + 3))
        tip = self._private("39300000003-1")
        _, signed = self._sign(tip, "39300000003-1", self._links())
        _, (receipts, total) = self._admit(signed)
        self.assertEqual((receipts[0]["new_official_links"], total), (0, before + 3))
        self.assertEqual(self._digest(), stored)

    def test_an_envelope_with_nothing_left_out_is_unchanged(self):
        tip = self._grown(2)
        validated, (body, mac) = self._sign(tip, "39300000001-1", [])
        envelope = json.loads(gzip.decompress(body))
        self.assertEqual(envelope["packet"], validated["packet"])
        self.assertEqual(envelope["private_receipt"], validated["receipt"])
        self.assertEqual(self._admit((body, mac))[0]["packet"], validated["packet"])

    def test_a_shortened_envelope_that_lost_or_changed_a_public_record_holds(self):
        self._grown(2)
        stored, links = self._digest(), self._links()
        lost = self.h.records.pop()
        _, signed = self._sign(self._private("39300000002-1"), "39300000002-1", links)
        self.assertHold(DISAGREES, self._admit, signed)
        # The loss stays a hold when the same run found another record.
        tip = self._private("39300000003-1", new=self.fixture_records(5, 1))
        _, signed = self._sign(tip, "39300000003-1", links)
        self.assertHold(DISAGREES, self._admit, signed)
        self.h.records.insert(-1, lost)
        self.change_first_seen(lost)
        _, signed = self._sign(self._private("39300000004-1"), "39300000004-1", links)
        self.assertHold(CHANGED, self._admit, signed)
        self.assertEqual(self._digest(), stored)

    def test_the_two_databases_may_differ_only_safely(self):
        tip = self._grown(3)
        every, stored = self._links(), self._digest()
        _, signed = self._sign(tip, "39300000001-1", every)
        # Production lacks, or holds another version of, a record left out.
        self.assertHold(DISAGREES, self._admit, signed, every[:-1])
        self.assertHold(DISAGREES, self._admit, signed,
                        every[:-1] + [{**every[-1], "publisher_posted_date": "2026-10-01"}])
        self.assertHold(DISAGREES, self._admit, signed, [])
        # The private runner read an older public database.
        _, signed = self._sign(tip, "39300000001-1", every[:-2])
        _, (receipts, total) = self._admit(signed)
        self.assertEqual((receipts[0]["new_official_links"], total), (0, len(every)))
        self.assertEqual(self._digest(), stored)

    def test_a_shortened_envelope_still_cannot_be_forged(self):
        tip = self._grown(2)
        _, (body, mac) = self._sign(tip, "39300000001-1", self._links())
        envelope = json.loads(gzip.decompress(body))
        self.assertLess(len(envelope["packet"]["records"]),
                        envelope["packet"]["candidate_count"])
        envelope["packet"]["candidate_count"] -= 1
        forged = gzip.compress(json.dumps(envelope).encode(), mtime=0)
        self.assertHold("signed_envelope_mac_invalid", self._admit, (forged, mac))
        # Even with the key, the counts and records must agree.
        signed = self.validator._mac(self.KEY, forged)
        self.assertHold(DISAGREES, self._admit, (forged, signed))
        for bad in (len(envelope["packet"]["records"]) - 1, 5001, None, True):
            envelope["packet"]["candidate_count"] = bad
            forged = gzip.compress(json.dumps(envelope).encode(), mtime=0)
            self.assertHold("signed_envelope_records_invalid", self._admit,
                            (forged, self.validator._mac(self.KEY, forged)))

    def test_commands_sign_against_the_public_database_and_admit(self):
        tip = self._grown(2)
        tip = self._private("39300000002-1", new=self.fixture_records(2, 1))
        before, out = len(self.rows()), self.root / "signed"

        def run(*args, public_db):
            buf = io.StringIO()
            with redirect_stdout(buf), \
                    patch.object(self.cli, "github_fetcher", lambda *a, **k: self.fetch), \
                    patch.object(self.cli, "PRODUCTION_DB", public_db), \
                    patch.dict("os.environ", {self.key_name: self.KEY.decode()}):
                code = self.cli.main(list(args))
            return code, json.loads(buf.getvalue())

        def sign(public_db):
            return run("sign-private", "--source-checkout", str(self.h.folder),
                       "--source-commit", tip, "--source-run-attempt", "39300000002-1",
                       "--public-frozen-tip", self.public_tip, "--output-dir", str(out),
                       public_db=public_db)

        # A private runner without the database sends the whole history.
        code, whole = sign(self.root / "absent.db")
        self.assertEqual((code, whole["public_records_seen"]), (0, 0))
        stored = self._digest()
        code, short = sign(self.db)
        self.assertEqual((code, short["public_records_seen"]), (0, before))
        self.assertLess(short["envelope_bytes"], whole["envelope_bytes"])
        self.assertEqual(self._digest(), stored)
        self._checkout(self.public_tip)
        code, report = run(
            "admit", "--rehearsal", "--validator-ref", self.ref,
            "--source-checkout", str(self.h.folder), "--source-commit", self.public_tip,
            "--production-db", str(self.db),
            "--signed-envelope", str(out / (self.envelope_name + ".json.gz")),
            "--signed-mac", str(out / (self.envelope_name + ".mac")),
            public_db=self.root / "other.db")
        self.assertEqual((code, report["status"]), (0, "ADMITTED"), report)
        self.assertEqual(report["admission_receipts"][0]["new_official_links"], 1)
        self.assertEqual(len(self.rows()), before + 1)
