"""Adversarial standing Korea text autopublication contracts.

Only fake Korean bodies used, no live source downloads and no site writes.
"""
from __future__ import annotations
import hashlib
import io
import json
import os
import re
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stderr, redirect_stdout

from core import korea_published_originals as registry
from core.korea_published_originals import SCHEMA, read_release_index
from core.standing_source_rights import StandingLicenseHold, POLICIES
from scripts import admit_korea_standing_original_texts as sut

OLD_ID = "korea-policy:156784297"
NEW = "korea-policy:156990001"
SECOND = "korea-policy:156990002"
HELD = "korea-policy:156990003"
RAW = ("국방부의 공식 자료 원문입니다. 이 문서는 테스트 자료입니다.\n" * 12).encode()
BASE_IDS = {OLD_ID} | {"korea-policy:" + str(160000000 + i) for i in range(13)}
FROZEN_SHA = "0595f0fd29b769cbab5dd57c2ef57af174237a67"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def entry(identity, *, git=FROZEN_SHA, body=RAW, capture="c"*64, date="2026-10-16"):
    return {
        "source_identity": identity,
        "official_url": ("https://www.korea.kr/briefing/pressReleaseView.do?newsId="
                         + identity.split(":")[1]),
        "publisher_posted_date": date,
        "source_git_commit": git,
        "original_text_sha256": sha(body),
        "source_html_sha256": capture,
        "policy_sha256": "b"*64,
        "release_decision_sha256": "d"*64,
        "released_at_utc": "2026-10-16T02:15:00Z",
    }


class Adapter:
    def __init__(self, checkout, identity):
        self.source = {
            "desk": "korea", "source_family": "kr_policy_mnd_releases",
            "source_identity": identity,
            "official_url": entry(identity)["official_url"],
            "source_git_commit": "e"*40,
            "source_capture_sha256": "c"*64,
            "publisher_posted_date": "2026-10-06" if identity == OLD_ID else "2026-10-16",
            "language": "ko",
        }

    def read_original_text_private(self):
        return RAW

    def source_replay(self, source):
        return {
            "source_git_commit": source["source_git_commit"],
            "source_capture_sha256": source["source_capture_sha256"],
            "entire_clean_original_text_sha256": sha(RAW),
            "source_text_complete": True, "original_custody_authenticated": True,
        }

    def item_license_replay(self, source, license_kind):
        return license_kind == "KOGL_TYPE_1_TEXT"


class Exceptions:
    def __init__(self, adapter):
        self.adapter = adapter
        self.last_screen = None

    def __call__(self, source, policy):
        self.last_screen = {"third_party_indicators_present": source["source_identity"] == HELD}
        return {
            "first_party_official_text": True,
            "third_party_text_present": source["source_identity"] == HELD,
            "separate_terms_apply": False,
            "privacy_or_secrecy_exception": False,
            "released_artifact_embeds_media": False,
            "entire_source_text_version_sha256": sha(RAW),
        }


def policy(_):
    return {
        "publisher_policy_sha256": "b"*64,
        "observed_at_utc": "2026-10-16T02:15:00Z",
    }


def qualify(source, **kwargs):
    item = kwargs["exception_replay"](source, POLICIES["kr_policy_mnd_releases"])
    if item["third_party_text_present"]:
        raise StandingLicenseHold("source_item_excluded_by_rights_or_scope")
    if kwargs["proposed_sha256"] != sha(RAW):
        raise StandingLicenseHold("proposed_original_text_does_not_match_source")
    return {"original_text_matches_authenticated_capture": True}


class KoreaStandingAutoTextsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.index = self.root / "published.json"
        self.texts = self.root / "published"
        self.texts.mkdir()
        existing = entry(OLD_ID, date="2026-10-06")
        (self.texts / "156784297.txt").write_bytes(RAW)
        self.index.write_text(json.dumps({"schema": SCHEMA, "records": [existing]}))
        self.context = {"scope": sut.SCOPE, "run_id": "38830631398"}
        self.packet = {
            "source_git_commit": "e"*40,
            "source_original_count": 14,
            "records": [{"source_identity": ident, "publisher_posted_date": "2026-10-06",
                         "original_text_sha256": sha(RAW),
                         "editorial_exception": None} for ident in sorted(BASE_IDS)]
        }

    def run_admit(self, max_new=4):
        with patch.object(sut, "qualify_standing_text", side_effect=qualify):
            return sut.admit_eligible(
                self.root, index=self.index, original_dir=self.texts,
                context=self.context, max_new=max_new,
                adapter_type=Adapter, exception_type=Exceptions,
                policy_replay=policy, packet=self.packet,
                historical_ids=BASE_IDS, ancestor=lambda *_: True)

    def add(self, identity, hold=False):
        self.packet["records"].append({
            "source_identity": identity,
            "publisher_posted_date": "2026-10-16",
            "original_text_sha256": sha(RAW),
            "editorial_exception": "requires_editor" if hold else None})
        self.packet["source_original_count"] = len(self.packet["records"])

    def read(self):
        return read_release_index(self.index, self.texts)

    def test_frozen_fourteen_are_not_retroactively_published(self):
        result = self.run_admit()
        self.assertEqual(result["status"], "NO_NEW_FUTURE_KOREA_ORIGINALS")
        self.assertEqual(len(self.read()), 1)
        self.assertFalse((self.texts / "160000000.txt").exists())

    def test_first_future_record_auto_added_and_retry_idempotent(self):
        self.add(NEW)
        result = self.run_admit()
        self.assertEqual(result["new_original_texts"], 1)
        self.assertEqual({x["source_identity"] for x in self.read()}, {OLD_ID, NEW})
        self.assertEqual((self.texts / "156990001.txt").read_bytes(), RAW)
        again = self.run_admit()
        self.assertEqual(again["new_original_texts"], 0)
        self.assertEqual(len(self.read()), 2)
        self.assertFalse((self.root / "pla_watch.db").exists())

    def test_specific_editorial_hold_skips_without_stopping_other_new_source(self):
        self.add(SECOND, hold=True)
        self.add(NEW)
        result = self.run_admit()
        self.assertEqual(result["new_original_texts"], 1)
        self.assertEqual(result["held_candidates"], 1)
        self.assertFalse((self.texts / "156990002.txt").exists())

    def test_third_party_flag_blocks_one_record_only(self):
        self.add(HELD)
        self.add(NEW)
        result = self.run_admit()
        self.assertEqual(result["new_original_texts"], 1)
        self.assertEqual(result["held_candidates"], 1)
        self.assertFalse((self.texts / "156990003.txt").exists())

    def test_moving_previously_published_original_blocks_everything(self):
        self.add(NEW)
        with self.assertRaisesRegex(sut.AutoTextHold,
                                    "previously_published_korea_original_changed"):
            sut.admit_eligible(
                self.root, index=self.index, original_dir=self.texts,
                context=self.context, historical_ids=BASE_IDS,
                adapter_type=Adapter, packet=self.packet,
                ancestor=lambda *_: False)
        self.assertFalse((self.texts / "156990001.txt").exists())

    def test_source_archive_missing_frozen_baseline_fails_closed(self):
        self.packet["records"] = self.packet["records"][:-1]
        self.packet["source_original_count"] = 13
        with self.assertRaises(sut.AutoTextHold):
            self.run_admit()
        self.assertEqual(len(self.read()), 1)

    def test_missing_license_policy_blocks_new_source(self):
        self.add(NEW)
        with self.assertRaisesRegex(sut.AutoTextHold, "korea_current_policy_unverified"):
            sut.admit_eligible(
                self.root, index=self.index, original_dir=self.texts,
                context=self.context, adapter_type=Adapter,
                packet=self.packet, historical_ids=BASE_IDS,
                ancestor=lambda *_: True,
                policy_replay=lambda _: {})
        self.assertEqual(len(self.read()), 1)

    def test_batch_maximum_and_scope_enforced(self):
        self.add(NEW)
        self.add(SECOND)
        with self.assertRaisesRegex(sut.AutoTextHold,
                                    "automatic_korea_standing_context_invalid"):
            sut.admit_eligible(self.root, index=self.index, original_dir=self.texts,
                               context={"scope": "all_contents", "run_id": "123"},
                               packet=self.packet, historical_ids=BASE_IDS)
        result = self.run_admit(max_new=1)
        self.assertEqual(result["new_original_texts"], 1)
        self.assertEqual(len(self.read()), 2)

    def seed_published(self, count):
        """Grow the registry to `count` already-published originals."""
        rows = [entry(OLD_ID, date="2026-10-06")]
        for i in range(count - 1):
            ident = "korea-policy:%d" % (156800000 + i)
            (self.texts / (ident.split(":")[1] + ".txt")).write_bytes(RAW)
            rows.append(entry(ident))
        self.index.write_bytes(registry.index_payload(rows))
        self.assertEqual(len(self.read()), count)

    def add_many(self, count, start=156990100):
        idents = ["korea-policy:%d" % (start + i) for i in range(count)]
        for ident in idents:
            self.add(ident)
        return idents

    def snapshot(self):
        return self.index.read_bytes(), sorted(p.name for p in self.texts.iterdir())

    def test_no_cumulative_ceiling_candidates_past_fifty_admit(self):
        self.assertFalse(hasattr(sut, "MAX_PUBLISHED"))
        self.seed_published(50)
        self.add_many(2)
        result = self.run_admit()
        self.assertEqual(result["status"],
                         "STANDING_LICENSE_TEXT_READY_FOR_KOREA_PUBLIC_RELEASE")
        self.assertEqual(result["new_original_texts"], 2)
        self.assertEqual(result["index_capacity_waiting"], 0)
        self.assertNotIn("roster_cap_waiting", result)
        self.assertEqual(len(self.read()), 52)

    def test_per_run_cap_of_four_still_holds_past_fifty(self):
        self.seed_published(50)
        idents = self.add_many(6)
        result = self.run_admit()
        self.assertEqual(result["new_original_texts"], 4)
        self.assertEqual(result["index_capacity_waiting"], 0)
        self.assertEqual(result["source_identities"], idents[:4])
        self.assertEqual(len(self.read()), 54)
        again = self.run_admit()
        self.assertEqual(again["new_original_texts"], 2)
        self.assertEqual(len(self.read()), 56)

    def test_per_item_holds_still_hold_past_fifty(self):
        self.seed_published(50)
        self.add(SECOND, hold=True)
        self.add(HELD)
        self.add(NEW)
        result = self.run_admit()
        self.assertEqual(result["new_original_texts"], 1)
        self.assertEqual(result["held_candidates"], 2)
        self.assertEqual(result["source_identities"], [NEW])
        self.assertFalse((self.texts / "156990002.txt").exists())
        self.assertFalse((self.texts / "156990003.txt").exists())

    def test_text_outside_registry_bounds_is_an_item_hold(self):
        self.add(NEW)
        with patch.object(sut, "TEXT_MAX_BYTES", len(RAW) - 1):
            result = self.run_admit()
        self.assertEqual(result["status"], "FUTURE_KOREA_CANDIDATES_HELD")
        self.assertEqual(result["held_candidates"], 1)
        self.assertFalse((self.texts / "156990001.txt").exists())

    def test_index_record_bound_holds_and_writes_nothing(self):
        self.seed_published(50)
        self.add_many(3)
        before = self.snapshot()
        with patch.object(registry, "INDEX_MAX_RECORDS", 50):
            result = self.run_admit()
        self.assertEqual(result["status"], sut.CAPACITY_HOLD)
        self.assertEqual(result["new_original_texts"], 0)
        self.assertEqual(result["index_capacity_waiting"], 3)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.texts / ".." / "published.json.auto-new").exists())

    def test_index_byte_bound_holds_and_writes_nothing(self):
        self.seed_published(50)
        self.add_many(2)
        before = self.snapshot()
        current = [{k: r[k] for k in sorted(sut.FIELDS)} for r in self.read()]
        with patch.object(registry, "INDEX_MAX_BYTES", len(registry.index_payload(current)) + 10):
            result = self.run_admit()
        self.assertEqual(result["status"], sut.CAPACITY_HOLD)
        self.assertEqual(result["index_capacity_waiting"], 2)
        self.assertEqual(self.snapshot(), before)

    def test_index_bound_mid_batch_writes_only_what_fits(self):
        self.seed_published(50)
        idents = self.add_many(3)
        with patch.object(registry, "INDEX_MAX_RECORDS", 51):
            result = self.run_admit()
        self.assertEqual(result["status"],
                         "STANDING_LICENSE_TEXT_READY_FOR_KOREA_PUBLIC_RELEASE")
        self.assertEqual(result["new_original_texts"], 1)
        self.assertEqual(result["index_capacity_waiting"], 2)
        self.assertEqual(result["source_identities"], idents[:1])
        self.assertEqual(len(self.read()), 51)
        self.assertFalse((self.texts / (idents[1].split(":")[1] + ".txt")).exists())

    def test_cli_capacity_hold_exits_nonzero_with_receipt(self):
        receipt = {"schema": sut.RECEIPT, "status": sut.CAPACITY_HOLD,
                   "new_original_texts": 0, "index_capacity_waiting": 2,
                   "production_db_changed": False}
        partial = {**receipt, "status": "STANDING_LICENSE_TEXT_READY_FOR_KOREA_PUBLIC_RELEASE",
                   "new_original_texts": 1}
        for returned, code, notice in (
                (receipt, sut.CAPACITY_EXIT, "::error::"),
                (partial, 0, "::warning::"),
                ({**receipt, "status": "NO_NEW_FUTURE_KOREA_ORIGINALS",
                  "index_capacity_waiting": 0}, 0, "")):
            with self.subTest(status=returned["status"]), \
                    patch.object(sut, "validate_standing_context", return_value=self.context), \
                    patch.object(sut, "admit_eligible", return_value=returned):
                output, errors = io.StringIO(), io.StringIO()
                with redirect_stdout(output), redirect_stderr(errors):
                    result = sut.main(["--source-checkout", str(self.root),
                                       "--standing-owner-approval-original-text-only"])
                self.assertEqual(result, code)
                self.assertEqual(json.loads(output.getvalue())["status"], returned["status"])
                if notice:
                    self.assertEqual(errors.getvalue(),
                                     notice + sut.CAPACITY_NOTICE + "\n")
                else:
                    self.assertEqual(errors.getvalue(), "")
        held = {"korea-policy:156990009": "korea_original_hwpx_replay_failed"}
        for returned, code, proceeds in (
                (dict(receipt, held=held), sut.CAPACITY_EXIT, False),
                (dict(partial, held=held), 0, False),
                (dict(partial, held=held, index_capacity_waiting=0), 0, True)):
            with self.subTest(status=returned["status"], proceeds=proceeds), \
                    patch.object(sut, "validate_standing_context", return_value=self.context), \
                    patch.object(sut, "admit_eligible", return_value=returned):
                errors = io.StringIO()
                with redirect_stdout(io.StringIO()), redirect_stderr(errors):
                    self.assertEqual(sut.main([
                        "--source-checkout", str(self.root),
                        "--standing-owner-approval-original-text-only"]), code)
                self.assertIn("published pages stay live".lower(),
                              errors.getvalue().lower())
                self.assertEqual("release proceeds" in errors.getvalue(), proceeds)
        self.assertNotEqual(sut.CAPACITY_EXIT, 0)
        self.assertNotEqual(sut.CAPACITY_EXIT, 2)

    def run_with_archive(self, policy_replay=policy, reverify=lambda: None):
        """The production path: no injected packet and no injected adapter."""
        built, read = [], []

        class Archive:
            def __init__(inner, checkout):
                built.append(checkout)
                inner.packet = self.packet
                inner.reverify = reverify
                inner.adapter = lambda checkout, ident: (
                    read.append(ident), Adapter(checkout, ident))[1]
        with patch.object(sut, "qualify_standing_text", side_effect=qualify), \
                patch.object(sut, "AuthenticatedKoreaArchive", Archive), \
                patch.object(sut.stage, "build",
                             side_effect=AssertionError("archive rebuilt")):
            result = sut.admit_eligible(
                self.root, index=self.index, original_dir=self.texts,
                context=self.context, exception_type=Exceptions,
                policy_replay=policy_replay, historical_ids=BASE_IDS,
                ancestor=lambda *_: True)
        return result, built, read

    def test_the_archive_is_authenticated_once_however_many_are_published(self):
        self.seed_published(30)
        self.add_many(2)
        calls = []
        result, built, read = self.run_with_archive(
            policy_replay=lambda p: (calls.append(p), policy(p))[1])
        self.assertEqual(result["new_original_texts"], 2)
        self.assertEqual(len(built), 1)
        self.assertEqual(len(read), 32)
        self.assertEqual(len(calls), 1)

    def test_an_archive_that_moved_during_the_run_writes_nothing(self):
        self.add(NEW)
        before = self.snapshot()

        def moved():
            raise sut.MarkHold("original_git_capture_changed")
        with self.assertRaisesRegex(sut.MarkHold, "original_git_capture_changed"):
            self.run_with_archive(reverify=moved)
        self.assertEqual(self.snapshot(), before)

    def test_an_unavailable_policy_publishes_nothing_and_the_next_run_recovers(self):
        self.add(NEW)
        before = self.snapshot()

        def down(_):
            raise sut.PolicyHold("official_policy_unavailable_www_kogl_or_kr_read_timeout")
        with self.assertRaises(sut.PolicyHold):
            self.run_with_archive(policy_replay=down)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.run_with_archive()[0]["new_original_texts"], 1)
        self.assertEqual(self.run_with_archive()[0]["status"],
                         "NO_NEW_FUTURE_KOREA_ORIGINALS")

    def move_to_unverified(self, identity):
        """What the archive packet looks like when one original fails."""
        self.packet["records"] = [r for r in self.packet["records"]
                                  if r["source_identity"] != identity]
        self.packet["source_original_count"] = len(self.packet["records"])
        self.packet["held_originals"] = [{
            "source_identity": identity,
            "reason": "korea_original_pdf_replay_failed"}]

    def test_a_failed_original_is_named_and_the_others_are_published(self):
        # One of them is in the frozen baseline: still preserved, never released.
        for bad in (SECOND, "korea-policy:160000003"):
            with self.subTest(bad=bad):
                self.setUp()
                self.add(NEW)
                if bad == SECOND:
                    self.add(SECOND)
                self.add(HELD)
                self.move_to_unverified(bad)
                result = self.run_admit()
                self.assertEqual(result["source_identities"], [NEW])
                self.assertEqual(result["held"], {
                    bad: "korea_original_pdf_replay_failed",
                    HELD: "source_item_excluded_by_rights_or_scope"})

    def test_a_published_original_that_fails_still_holds_the_run(self):
        self.add(NEW)
        self.packet["records"].append(dict(self.packet["records"][0],
                                           source_identity=SECOND))
        self.move_to_unverified(SECOND)
        rows = [entry(OLD_ID, date="2026-10-06"), entry(SECOND)]
        (self.texts / "156990002.txt").write_bytes(RAW)
        self.index.write_bytes(registry.index_payload(rows))
        before = self.snapshot()
        with self.assertRaisesRegex(sut.AutoTextHold,
                                    "previously_published_korea_original_changed"):
            self.run_admit()
        self.assertEqual(self.snapshot(), before)

    def cli(self, **admit):
        output, errors = io.StringIO(), io.StringIO()
        with patch.object(sut, "validate_standing_context", return_value=self.context), \
                patch.object(sut, "admit_eligible", **admit), \
                redirect_stdout(output), redirect_stderr(errors):
            code = sut.main(["--source-checkout", str(self.root),
                             "--standing-owner-approval-original-text-only"])
        lines = errors.getvalue().splitlines()
        self.assertEqual(len(lines), 1, lines)
        return code, lines[0]

    def test_a_held_run_says_why_in_one_annotation(self):
        unread = "could not be read"
        changed = "changed: it answered without"
        for reason, says, never, host in (
                ("official_policy_unavailable_www_korea_kr_connect_timeout",
                 unread, changed, "www.korea.kr"),
                ("official_policy_http_identity_failed_www_kogl_or_kr_status_503",
                 unread, changed, "www.kogl.or.kr"),
                ("official_policy_terms_changed_or_incomplete_www_kogl_or_kr",
                 changed, unread, "www.kogl.or.kr"),
                ("official_policy_contains_conflicting_restriction",
                 changed, unread, "an official licence page")):
            with self.subTest(reason=reason):
                code, line = self.cli(side_effect=sut.PolicyHold(reason))
                self.assertEqual(code, 2)
                self.assertTrue(line.startswith("::error::"))
                for expected in (reason, says, host, "stay live", "publish"):
                    self.assertIn(expected, line)
                self.assertNotIn(never, line)
        code, line = self.cli(side_effect=OSError("PRIVATE SOURCE CONTENT"))
        self.assertIn("korea_original_publication_check_failed", line)
        self.assertNotIn("licence", line)
        self.assertNotIn("PRIVATE SOURCE CONTENT", line)

        def held_then_refused(*args, **kwargs):
            sut.stage._report_held([{"source_identity": NEW,
                                     "reason": "korea_original_hwpx_replay_failed"}])
            raise sut.PolicyHold("official_policy_unavailable_www_korea_kr_dns")
        code, line = self.cli(side_effect=held_then_refused)
        self.assertIn(NEW + " (korea_original_hwpx_replay_failed)", line)

    def test_a_partial_run_warns_once_and_stays_green(self):
        code, line = self.cli(return_value={
            "status": "STANDING_LICENSE_TEXT_READY_FOR_KOREA_PUBLIC_RELEASE",
            "held": {SECOND: "korea_original_pdf_replay_failed"}})
        self.assertEqual(code, 0)
        self.assertTrue(line.startswith("::warning::"))
        self.assertIn(SECOND + " (korea_original_pdf_replay_failed)", line)
        self.assertIn("proceeds", line)

    def test_untrusted_context_not_authorized(self):
        env = {"GITHUB_REPOSITORY": "VSSpowerlifting/IndoPacificRecord",
               "GITHUB_REF": "refs/heads/main",
               "GITHUB_EVENT_NAME": "pull_request", "GITHUB_RUN_ID": "38830631398"}
        with self.assertRaisesRegex(sut.AutoTextHold, "automatic_korea_release_context_invalid"):
            sut.validate_standing_context(env)
        env["GITHUB_EVENT_NAME"] = "schedule"
        self.assertEqual(sut.validate_standing_context(env)["scope"], sut.SCOPE)

    def test_cli_reports_safe_gate_reason_without_private_exception_text(self):
        for error, expected in (
            (sut.PolicyHold("official_policy_unavailable_www_kogl_or_kr_read_timeout"),
             "official_policy_unavailable_www_kogl_or_kr_read_timeout"),
            (OSError("PRIVATE SOURCE CONTENT"), "korea_original_publication_check_failed"),
            (sut.MarkHold("PRIVATE SOURCE CONTENT"), "korea_original_publication_check_failed"),
        ):
            with self.subTest(error=type(error).__name__), \
                    patch.object(sut, "validate_standing_context", return_value=self.context), \
                    patch.object(sut, "admit_eligible", side_effect=error):
                output = io.StringIO()
                with redirect_stdout(output):
                    result = sut.main(["--source-checkout", str(self.root),
                                       "--standing-owner-approval-original-text-only"])
                self.assertEqual(result, 2)
                receipt = json.loads(output.getvalue())
                self.assertEqual(receipt["reason"], expected)
                self.assertFalse(receipt["production_db_changed"])
                self.assertFalse(receipt["source_bodies_logged"])
                self.assertNotIn("PRIVATE SOURCE CONTENT", output.getvalue())

    def test_frozen_public_frontier_does_not_claim_later_private_custody(self):
        flow = (Path(__file__).resolve().parents[1] / ".github/workflows/"
                "korea_standing_original_text_production.yml").read_text()
        blocks = re.findall(r"          python - <<'PY'\n(.*?)          PY", flow, re.S)
        code = textwrap.dedent(next(block for block in blocks if "proof=build(" in block))
        releases = [entry(OLD_ID), entry(NEW)]
        with patch.object(sut.stage, "build", return_value=self.packet), \
                patch.object(sut, "baseline", return_value=BASE_IDS), \
                patch("core.korea_published_originals.read_release_index", return_value=releases), \
                patch.dict(os.environ, {"RUNNER_TEMP": str(self.root)}):
            # Newer licensed originals live only in private custody. A frozen
            # public snapshot must still prove its complete 14-source baseline.
            output = io.StringIO()
            with redirect_stdout(output):
                exec(compile(code, "historical-frontier", "exec"), {})
            self.assertIn("outside legacy snapshot (not replayed here): 1", output.getvalue())
            releases[0]["original_text_sha256"] = "0" * 64
            with self.assertRaises(AssertionError), redirect_stdout(io.StringIO()):
                exec(compile(code, "historical-frontier", "exec"), {})
            releases[0] = entry(OLD_ID)
            self.packet["records"].pop()
            with self.assertRaises(AssertionError), redirect_stdout(io.StringIO()):
                exec(compile(code, "historical-frontier", "exec"), {})


if __name__ == "__main__":
    unittest.main()
