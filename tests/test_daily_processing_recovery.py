"""Synthetic private processing recovery; no source access or paid calls."""
import copy
import json
import os
import sqlite3
import tempfile
import traceback
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from processing import daily_intake as intake, daily_runner as runner
from processing import spend_aggregates as sa
from tests.test_indonesia_shared_daily import FAMILY, KEY, analyzer, policy, reading, record

DISPATCH = {"run": "101-1", "use": "dispatch", "event": "workflow_dispatch",
            "trigger": None, "allocation": None}


# Stands for private text inside an exception; it must never leave the run.
SECRET = "SYNTHETIC PRIVATE TEXT"


class ProcessingRecovery(unittest.TestCase):
    def test_deferred_retry_retains_diagnostic_and_history_without_another_call(self):
        older = dict(record(), source_identity="kemhan:/synthetic-older.html")
        key = FAMILY + ":" + older["source_identity"]
        version = intake.digest({k: older[k] for k in (
            "metadata_version_sha256", "content_sha256", "capture_sha256")})
        prior = dict(version=version, status="retriable", attempts=3,
                     reason="analysis_or_quality_failed",
                     quality_hold="daily_name_or_office_unsupported")
        state = {key: prior}
        before = copy.deepcopy(state)
        fake = analyzer()
        # Pin a one-record run so the older retry is the deferred overflow.
        one = policy()
        one["sources"][FAMILY]["max_records_per_run"] = 1
        result, _ = intake.process([record(), older], state, family=FAMILY,
            policy=one, analyzer_factory=lambda: fake)
        self.assertEqual(result[key], prior)
        self.assertEqual(state, before)
        fake.analyze_record.assert_called_once()
        # On a quiet cycle the same retry can use its remaining budget.
        fake = analyzer(dict(reading(), summary_english="Invalid."))
        result, _ = intake.process([record(), older], result, family=FAMILY,
            policy=policy(), analyzer_factory=lambda: fake)
        self.assertEqual((result[key]["status"], result[key]["attempts"]), ("retriable", 4))
        self.assertEqual(result[key]["quality_hold"], "daily_summary_invalid")

    def invoke(self, root, fake, *, no_release=False, key=KEY, spend_ledger=None,
               run_context=None, records=None):
        records = records or [record()]
        db = root / "public.db"
        sqlite3.connect(db).close()
        def process(*args, **kwargs):
            return intake.process(*args, **kwargs, analyzer_factory=lambda: fake)
        with patch.object(runner, "verified_source", return_value=records), \
             patch.object(runner, "bind_admitted_metadata", return_value=records), \
             patch.object(runner, "load_policy", side_effect=policy), \
             patch.object(runner, "process", side_effect=process), \
             patch.dict(os.environ, {"DAILY_OUTPUT_KEY": key}):
            return runner.private_run(FAMILY + ",unused," + "c" * 40,
                public_db=db, state_path=root / "queue.json", out_dir=root / "envelopes",
                no_release=no_release, spend_ledger=spend_ledger, run_context=run_context)

    def dispatch(self, root, fake, **kwargs):
        """One aggregate-drawing run against the spend ledger in ``root``."""
        ledger = root / "aggregates.json"
        if not ledger.exists():
            ledger.write_text(json.dumps(sa.empty_ledger()))
        return self.invoke(root, fake, spend_ledger=ledger, run_context=DISPATCH, **kwargs)

    def spend(self, root):
        """(entry kinds, charged USD per run) as the next run would read them."""
        ledger = sa.load_ledger(root / "aggregates.json")
        return ([e["kind"] for e in ledger["entries"]],
                [charged for _, charged, _ in sa.charges(ledger).values()])

    def queue(self, root):
        """Queue entries by the last path segment of their identity."""
        entries = json.loads((root / "queue.json").read_text())
        return {key.rsplit("/", 1)[1]: entry for key, entry in entries.items()}

    def published(self, root):
        packet = json.loads((root / "envelopes" / (FAMILY + ".json")).read_text())["packet"]
        return [r["source_identity"].rsplit("/", 1)[1] for r in packet["records"]]

    def pair(self):
        """A record that always crashes, queued before a good one."""
        return (dict(record(), source_identity="kemhan:/bad.html"),
                dict(record(), source_identity="kemhan:/good.html"))

    def crash_on(self, name):
        real = intake.quality_check
        def quality(r, value):
            if r["source_identity"].endswith(name):
                raise KeyError(SECRET)
            return real(r, value)
        return patch.object(intake, "quality_check", side_effect=quality)

    def test_crash_after_the_paid_call_counts_one_attempt_and_publishes_once(self):
        # An unexpected exception between the returned reading and acceptance.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paid = analyzer()
            with patch.object(intake, "quality_check", side_effect=RuntimeError(SECRET)), \
                 self.assertRaises(intake.UnexpectedRecordFailure) as raised:
                self.dispatch(root, paid)
            paid.analyze_record.assert_called_once()
            # The failed job names the code and place, never the exception text.
            message = "".join(traceback.format_exception(
                type(raised.exception), raised.exception, raised.exception.__traceback__))
            self.assertIn(intake.UNEXPECTED_ERROR + ": RuntimeError at processing/daily_intake.py:",
                          message)
            self.assertNotIn(SECRET, message)
            entry = next(iter(self.queue(root).values()))
            self.assertEqual((entry["status"], entry["attempts"], entry["quality_hold"]),
                             ("retriable", 1, intake.UNEXPECTED_ERROR))
            self.assertNotIn(SECRET, (root / "queue.json").read_text())
            self.assertEqual(self.published(root), [])
            # The paid reading is retained privately. Its call returned, so the
            # run settles at its recorded estimate.
            retained = list((root / "readings" / FAMILY).glob("*.json"))
            self.assertEqual([json.loads(p.read_text())["reading"] for p in retained], [reading()])
            self.assertEqual(self.spend(root), (["reserve", "settle"], [0.0]))
            # The next run retries once and keeps the counted attempt.
            replay = analyzer()
            self.dispatch(root, replay)
            replay.analyze_record.assert_called_once()
            entry = next(iter(self.queue(root).values()))
            self.assertEqual((entry["status"], entry["attempts"]), ("complete", 1))
            self.assertEqual(len(self.published(root)), 1)

    def test_one_record_crashing_every_run_pauses_and_the_other_publishes_once(self):
        bad, good = self.pair()
        with tempfile.TemporaryDirectory() as tmp, self.crash_on("bad.html"):
            root = Path(tmp)
            calls, seen = [], []
            for _ in range(7):
                fake = analyzer()
                try:
                    self.dispatch(root, fake, records=[bad, good])
                    red = False
                except intake.UnexpectedRecordFailure:
                    red = True
                entry = self.queue(root)["bad.html"]
                calls.append(fake.analyze_record.call_count)
                seen.append((red, entry["status"], entry["attempts"], self.published(root)))
            # Run 1 stops paying after the crash. From run 2 the good record
            # goes first, is accepted once and stays published.
            self.assertEqual(calls, [1, 2, 1, 1, 1, 0, 0])
            self.assertEqual(seen, [
                (True, "retriable", 1, []),
                (True, "retriable", 2, ["good.html"]),
                (True, "retriable", 3, ["good.html"]),
                (True, "retriable", 4, ["good.html"]),
                (True, "paused", 5, ["good.html"]),
                (False, "paused", 5, ["good.html"]),
                (False, "paused", 5, ["good.html"])])
            self.assertEqual(self.queue(root)["good.html"]["attempts"], 0)

    def test_crashing_record_does_not_hold_up_one_that_is_already_being_retried(self):
        # Both have counted attempts, so trying new records first does not help.
        bad, good = self.pair()
        with tempfile.TemporaryDirectory() as tmp, self.crash_on("bad.html"):
            root = Path(tmp)
            self.dispatch(root, analyzer(dict(reading(), summary_english="Invalid.")),
                          records=[good])
            published = []
            for _ in range(2):
                with self.assertRaises(intake.UnexpectedRecordFailure):
                    self.dispatch(root, analyzer(), records=[bad, good])
                published.append(self.published(root))
            self.assertEqual(published, [[], ["good.html"]])
            self.assertEqual({k: v["attempts"] for k, v in self.queue(root).items()},
                             {"good.html": 1, "bad.html": 2})

    def test_output_accepted_before_the_crash_is_saved_and_signed_in_that_run(self):
        bad, good = self.pair()
        with tempfile.TemporaryDirectory() as tmp, self.crash_on("bad.html"):
            root = Path(tmp)
            with self.assertRaises(intake.UnexpectedRecordFailure):
                self.dispatch(root, analyzer(), records=[good, bad])
            self.assertEqual({k: (v["status"], v["attempts"]) for k, v in self.queue(root).items()},
                             {"good.html": ("complete", 0), "bad.html": ("retriable", 1)})
            self.assertEqual(self.published(root), ["good.html"])

    def test_call_that_did_not_return_keeps_the_full_charge(self):
        # The provider may have billed a call whose reply never arrived.
        cap = policy()["sources"][FAMILY]["max_estimated_cost_usd_per_run"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake = analyzer()
            fake.analyze_record.side_effect = OSError(SECRET)
            with self.assertRaises(intake.UnexpectedRecordFailure):
                self.dispatch(root, fake)
            self.assertEqual(next(iter(self.queue(root).values()))["attempts"], 1)
            self.assertEqual(self.spend(root), (["reserve", "settle"], [cap]))
            last = sa.load_ledger(root / "aggregates.json")["entries"][-1]
            self.assertEqual(last["unpriced_models"], ["call_cost_unknown"])

    def test_interrupt_keeps_accepted_output_and_counts_no_attempt(self):
        cap = policy()["sources"][FAMILY]["max_estimated_cost_usd_per_run"]
        bad, good = self.pair()
        for stop in (KeyboardInterrupt, SystemExit):
            with self.subTest(stop=stop.__name__), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                # One earlier counted failure of the record that is interrupted.
                with self.crash_on("bad.html"), self.assertRaises(intake.UnexpectedRecordFailure):
                    self.dispatch(root, analyzer(), records=[bad])
                before = self.queue(root)["bad.html"]
                fake = analyzer()
                fake.analyze_record.side_effect = [reading(), stop()]
                with self.assertRaises(stop):
                    self.dispatch(root, fake, records=[good, bad])
                queue = self.queue(root)
                self.assertEqual((queue["good.html"]["status"], queue["bad.html"]),
                                 ("complete", before))
                self.assertEqual(self.published(root), [])
                self.assertEqual(self.spend(root), (["reserve", "settle", "reserve"], [0.0, cap]))
                # The next run pays only for the interrupted record.
                replay = analyzer()
                self.dispatch(root, replay, records=[good, bad])
                replay.analyze_record.assert_called_once()
                self.assertEqual(sorted(self.published(root)), ["bad.html", "good.html"])

    def test_crash_in_a_free_check_counts_nothing_and_the_others_progress(self):
        bad, good = self.pair()
        real = type(runner.source_for(FAMILY)).held_source_reason
        def check(source, r):
            if r["source_identity"].endswith("bad.html"):
                raise KeyError(SECRET)
            return real(source, r)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.dispatch(root, analyzer(), records=[bad])
            accepted = self.queue(root)["bad.html"]
            with patch.object(type(runner.source_for(FAMILY)), "held_source_reason", check):
                for calls in (1, 0):
                    fake = analyzer()
                    with self.assertRaises(intake.UnexpectedRecordFailure) as raised:
                        self.dispatch(root, fake, records=[bad, good])
                    self.assertNotIn(SECRET, str(raised.exception))
                    self.assertEqual(fake.analyze_record.call_count, calls)
                    self.assertEqual(self.queue(root)["bad.html"], accepted)
                    # Unchecked: neither released again nor withdrawn.
                    packet = json.loads((root / "envelopes" / (FAMILY + ".json")).read_text())["packet"]
                    self.assertEqual((self.published(root), packet["held"]), (["good.html"], []))
            self.dispatch(root, analyzer(), records=[bad, good])
            self.assertEqual(sorted(self.published(root)), ["bad.html", "good.html"])

    def test_crash_in_a_free_check_keeps_a_withdrawal_not_yet_delivered(self):
        bad, good = self.pair()
        source = type(runner.source_for(FAMILY))
        def holds(_source, r):
            return "source_semantic_anomaly" if r["source_identity"].endswith("bad.html") else None
        def crashes(_source, r):
            raise KeyError(SECRET)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            envelope = root / "envelopes" / (FAMILY + ".json")
            self.dispatch(root, analyzer(), records=[bad, good])
            with patch.object(source, "held_source_reason", holds):
                self.dispatch(root, analyzer(), records=[bad, good])
            with patch.object(source, "held_source_reason", crashes), \
                 self.assertRaises(intake.UnexpectedRecordFailure):
                self.dispatch(root, analyzer(), records=[bad, good])
            # The new envelope replaces the last one, so it repeats the hold.
            packet = json.loads(envelope.read_text())["packet"]
            self.assertEqual((packet["records"], packet["held"]), ([], [bad["source_identity"]]))

    def test_failed_queue_write_keeps_the_old_queue_and_the_reservation(self):
        cap = policy()["sources"][FAMILY]["max_estimated_cost_usd_per_run"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad, good = self.pair()
            self.dispatch(root, analyzer(), records=[good])
            before = (root / "queue.json").read_bytes()
            envelope = (root / "envelopes" / (FAMILY + ".json")).read_bytes()
            (root / "queue.tmp").mkdir()  # every queue write now fails
            for quality in (intake.quality_check, RuntimeError(SECRET)):
                with patch.object(intake, "quality_check", side_effect=quality), \
                     self.assertRaises(OSError):
                    self.dispatch(root, analyzer(), records=[good, bad])
            self.assertEqual((root / "queue.json").read_bytes(), before)
            self.assertEqual((root / "envelopes" / (FAMILY + ".json")).read_bytes(), envelope)
            self.assertEqual(self.spend(root)[1], [0.0, cap, cap])

    def test_signing_failure_after_acceptance_is_signed_on_replay_without_a_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            envelope = root / "envelopes" / (FAMILY + ".json")
            paid = analyzer()
            with self.assertRaisesRegex(intake.IntakeHold, "daily_bridge_key_invalid"):
                self.dispatch(root, paid, key="")
            paid.analyze_record.assert_called_once()
            self.assertFalse(envelope.exists())
            queue = (root / "queue.json").read_bytes()
            accepted = next(iter(json.loads(queue).values()))
            self.assertEqual((accepted["status"], accepted["attempts"]), ("complete", 0))
            self.assertEqual(self.spend(root)[0], ["reserve", "settle"])
            # Replay: no call, the accepted output is signed unchanged.
            replay = analyzer()
            self.dispatch(root, replay)
            replay.analyze_record.assert_not_called()
            self.assertEqual((root / "queue.json").read_bytes(), queue)
            self.assertEqual(json.loads(envelope.read_text())["packet"]["records"],
                             [accepted["output"]])
            last = sa.load_ledger(root / "aggregates.json")["entries"][-1]
            self.assertEqual((last["kind"], last["model_calls"], last["recorded_usd"]),
                             ("settle", 0, 0.0))

    def test_routine_rejected_readings_remain_private_and_version_bound(self):
        rejected = dict(reading(), summary_english="Invalid.")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for attempt in range(2):
                self.invoke(root, analyzer(rejected))
            snapshots = [json.loads(p.read_text()) for p in (root / "readings" / FAMILY).glob("*.json")]
            self.assertEqual(sorted(s["attempts_before"] for s in snapshots), [0, 1])
            for snapshot in snapshots:
                self.assertEqual(snapshot["reading"], rejected)
                self.assertEqual(snapshot["version"], intake.digest({k: record()[k] for k in (
                    "metadata_version_sha256", "content_sha256", "capture_sha256")}))
                self.assertEqual(snapshot["source_git_commit"], "c" * 40)
                self.assertEqual(snapshot["policy_sha256"], intake.policy_binding(policy()["sources"][FAMILY]))
                self.assertEqual(len(snapshot["processor_commit"]), 40)
            queue = json.loads((root / "queue.json").read_text())
            entry = next(iter(queue.values()))
            self.assertEqual((entry["status"], entry["attempts"]), ("retriable", 2))
            self.assertEqual(entry["quality_hold"], "daily_summary_invalid")
            envelope = json.loads((root / "envelopes" / (FAMILY + ".json")).read_text())
            self.assertEqual(envelope["packet"]["records"], [])
            for path in (root / "queue.json", root / "envelopes" / (FAMILY + ".json")):
                self.assertNotIn(rejected["facts"][0]["evidence_translation"], path.read_text())
            self.assertFalse((root / "queue.reading.json").exists())

    def test_no_release_compatibility_and_completed_output_never_reprocessed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.invoke(root, analyzer(), no_release=True)
            self.assertEqual(json.loads((root / "queue.reading.json").read_text()),
                             {record()["source_identity"]: reading()})
            before = (root / "queue.json").read_bytes()
            self.assertFalse((root / "envelopes").exists())
            fake = analyzer()
            self.invoke(root, fake)
            fake.analyze_record.assert_not_called()
            self.assertEqual((root / "queue.json").read_bytes(), before)
            self.assertEqual(len(list((root / "readings" / FAMILY).glob("*.json"))), 1)
            envelope = json.loads((root / "envelopes" / (FAMILY + ".json")).read_text())
            self.assertEqual(len(envelope["packet"]["records"]), 1)

    def test_downloaded_private_archive_recovers_reading_and_attempt_binding(self):
        rejected = dict(reading(), summary_english="Invalid.")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "handoff"
            root.mkdir()
            self.invoke(root, analyzer(rejected))
            original = next((root / "readings" / FAMILY).glob("*.json"))
            retained_bytes = original.read_bytes()
            archive_path = Path(tmp) / "private-artifact.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                for path in root.rglob("*"):
                    if path.is_file():
                        archive.write(path, path.relative_to(root))
            original.unlink()  # Recovery must use the downloaded archive.
            recovered = Path(tmp) / "downloaded"
            with zipfile.ZipFile(archive_path) as archive:
                archive.extractall(recovered)
            snapshots = list((recovered / "readings" / FAMILY).glob("*.json"))
            self.assertEqual(len(snapshots), 1)
            self.assertEqual(snapshots[0].read_bytes(), retained_bytes)
            saved = json.loads(snapshots[0].read_text())
            self.assertEqual(saved["reading"], rejected)
            self.assertEqual(saved["source_family"], FAMILY)
            self.assertEqual(saved["source_identity"], record()["source_identity"])
            self.assertEqual(saved["source_git_commit"], "c" * 40)
            for field in ("metadata_version_sha256", "content_sha256", "capture_sha256"):
                self.assertEqual(saved[field], record()[field])
            self.assertEqual(saved["version"], intake.digest({k: saved[k] for k in (
                "metadata_version_sha256", "content_sha256", "capture_sha256")}))
            queue = json.loads((recovered / "queue.json").read_text())
            entry = queue[FAMILY + ":" + saved["source_identity"]]
            self.assertEqual(entry["version"], saved["version"])
            self.assertEqual(entry["attempts"], saved["attempts_before"] + 1)
            self.assertEqual(entry["quality_hold"], "daily_summary_invalid")
            envelope = (recovered / "envelopes" / (FAMILY + ".json")).read_text()
            self.assertEqual(json.loads(envelope)["packet"]["records"], [])
            for private_field in ("evidence", "evidence_translation", "reading", "prior_disposition"):
                self.assertNotIn('"' + private_field + '"', envelope)
            self.assertNotIn(rejected["facts"][0]["evidence_translation"], envelope)
            accepted, _ = intake.process([record()], {}, family=FAMILY,
                policy=policy(), analyzer_factory=analyzer)
            output = next(iter(accepted.values()))["output"]
            for private_field in ("evidence", "evidence_translation", "reading", "prior_disposition"):
                with self.subTest(private_field=private_field), self.assertRaises(intake.IntakeHold):
                    intake.validate_output(dict(output, **{private_field: saved}),
                                           FAMILY, policy()["sources"][FAMILY])

    def test_retention_failure_accounts_for_attempt_and_holds_before_signing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.invoke(root, analyzer(dict(reading(), summary_english="Invalid.")))
            envelope_path = root / "envelopes" / (FAMILY + ".json")
            with patch("tempfile.NamedTemporaryFile", side_effect=OSError("synthetic disk failure")):
                result = self.invoke(root, analyzer(dict(reading(), summary_english="Invalid.")))
            self.assertEqual(result["holds"], {record()["source_identity"]: "private_reading_preservation_failed"})
            entry = next(iter(json.loads((root / "queue.json").read_text()).values()))
            self.assertEqual(entry["attempts"], 2)
            self.assertEqual((entry["status"], entry["reason"]),
                             ("held", "private_reading_preservation_failed"))
            self.assertEqual(json.loads(envelope_path.read_text())["packet"]["records"], [])
            fake = analyzer()
            self.invoke(root, fake)
            fake.analyze_record.assert_not_called()

    def test_qa_pass_with_failed_retention_keeps_output_private_and_held(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch("tempfile.NamedTemporaryFile", side_effect=OSError("synthetic disk failure")):
                self.invoke(root, analyzer())
            entry = next(iter(json.loads((root / "queue.json").read_text()).values()))
            self.assertEqual(entry["status"], "held")
            self.assertEqual(entry["output"]["summary"], reading()["summary_english"])
            self.assertEqual(entry["attempts"], 0)
            envelope = json.loads((root / "envelopes" / (FAMILY + ".json")).read_text())
            self.assertEqual(envelope["packet"]["records"], [])


if __name__ == "__main__":
    unittest.main()
