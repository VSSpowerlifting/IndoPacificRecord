"""Source-liveness deficiencies reach the writer and the owner/editor packet.

A Health-gate-only red Daily may trigger the weekend Brief, but never as a
complete week: deficient sources are named with their last good date, an
unexplained red or undeterminable liveness is disclosed as UNKNOWN, and any
other Daily failure still holds at the trigger.

Offline only: fake liveness findings, a mocked model client and a simulated
SMTP. No network, paid call, email or dispatch.
"""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from core.brief_story_discovery import NoQualifyingStory
from scripts.check_source_liveness import NO_GOVERNED_RUNS, GovernedRuns, Verdict
from scripts import weekend_source_liveness as wsl
from scripts.sunday_briefs_auto_writer import (
    ARTICLE_PROSE_FIELDS, AUDIT_TEXT_FIELDS, compose,
)
from scripts.sunday_editorial_handoff import (
    health_disclosure, is_saturday_provisional, main, render_packet,
)
from scripts.validate_editorial_return import _split as split_worksheet
from scripts.weekend_collection_trigger import CollectionTriggerRefused, verify
from tests.test_briefs_editorial_evidence import SAT, manuscript, scaffold
from tests.test_sunday_story_discovery import source
from tests.sunday_offer_fixtures import sidecar
from tests.test_sunday_story_discovery import SAT as DISCOVERY_SAT
from tests.test_weekend_collection_trigger import (
    REPO, SATURDAY, alert_failed_jobs, health_failed_jobs, health_failed_parent, step,
)

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "sunday_briefs_editorial_handoff.yml"


def finding(slug, name, state, *, cls=None, last_seen="2026-11-09", total=6,
            runs=NO_GOVERNED_RUNS):
    return SimpleNamespace(slug=slug, name=name, total=total, last_seen=last_seen,
                           verdict=Verdict(state, None, "run-log detail never copied", cls),
                           runs=runs)


HEALTHY = finding("pla_daily", "PLA Daily", "HEALTHY", last_seen="2026-10-10")
STALE = finding("vn_mps_foreign_affairs_vi", "Ministry of Public Security — Foreign Affairs",
                "UNHEALTHY", cls="publication",
                runs=GovernedRuns(last_healthy="2026-11-08", collected=True))
GAP = finding("ph_nsc_official_statements", "NSC website — official statements",
              "ACCEPTED_ACCESS_GAP", last_seen=None, total=0)
# A shared-output family whose envelope was not delivered on the collection
# day: still HEALTHY inside its threshold, but its latest governed run failed.
FETCH_FAILED = finding(
    "ph_afp_articles", "AFP", "HEALTHY", last_seen="2026-10-09",
    runs=GovernedRuns(last_healthy="2026-10-09", collected=True, latest_date="2026-10-10",
                      latest_status="fetch_failure", latest_failure=True,
                      latest_detail="no signed envelope delivered this run"))
DESKS = {"pla_daily": ["china"], "vn_mps_foreign_affairs_vi": ["vietnam"],
         "ph_nsc_official_statements": ["philippines"], "ph_afp_articles": ["philippines"]}
ALL_DESKS = ("china", "philippines", "vietnam")
STALE_REASON = ("source Ministry of Public Security — Foreign Affairs "
                "[vn_mps_foreign_affairs_vi] UNHEALTHY (stage publication); "
                "last good date: stored item observed 2026-11-09, successful run 2026-11-08: "
                "absence of items is not evidence of a quiet week")
FETCH_REASON = ("source AFP [ph_afp_articles] latest run 2026-10-10 failed (fetch_failure), "
                "within its silence threshold; last good date: stored item observed "
                "2026-10-09, successful run 2026-10-09: that run's items may be missing; "
                "absence of items is not evidence of a quiet week")


def registry():
    return [SimpleNamespace(slug=desk, sources=[SimpleNamespace(slug=slug)
                                                for slug, desks in DESKS.items()
                                                if desk in desks])
            for desk in ALL_DESKS]


def payload(findings, as_of=SAT, problem=None):
    def evaluate(db, today, max_silent):
        return findings, problem
    with tempfile.NamedTemporaryFile(suffix=".db") as db:
        return wsl.compute(db.name, date.fromisoformat(as_of), evaluate=evaluate,
                           registry=registry())


def liveness(findings, as_of=SAT):
    with tempfile.TemporaryDirectory() as tmp:
        return wsl.load(write(tmp, payload(findings, as_of)), as_of=as_of)


def unknown(code="checker_error", as_of=SAT):
    with tempfile.TemporaryDirectory() as tmp:
        return wsl.load(write(tmp, wsl.unknown_payload(as_of, code)), as_of=as_of)


def write(tmp, data):
    path = Path(tmp) / "liveness.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


class LivenessRecord(unittest.TestCase):
    def test_every_deficient_source_is_a_fixed_reason_on_its_desk(self):
        data = payload([HEALTHY, STALE, GAP, FETCH_FAILED,
                        finding("orphan_source", "Unclaimed", "QUIET_VERIFIED")])
        self.assertEqual([(g["desk"], g["slug"], g["state"]) for g in data["gaps"]],
                         [("philippines", "ph_afp_articles", "LATEST_RUN_FAILED"),
                          ("philippines", "ph_nsc_official_statements", "ACCEPTED_ACCESS_GAP"),
                          ("unassigned", "orphan_source", "QUIET_VERIFIED"),
                          ("vietnam", "vn_mps_foreign_affairs_vi", "UNHEALTHY")])
        self.assertEqual(data["gaps"][-1]["reason"], STALE_REASON)
        # A failed shared-output fetch is named with its last good date.
        self.assertEqual(data["gaps"][0]["reason"], FETCH_REASON)
        self.assertNotIn("run-log detail", json.dumps(data))
        self.assertNotIn("no signed envelope", json.dumps(data))
        # Verified quiet is disclosed but never called stale or unhealthy.
        self.assertIn("verified quiet", data["gaps"][2]["reason"])
        self.assertNotIn("UNHEALTHY", data["gaps"][2]["reason"])
        self.assertIn("stored item observed never", data["gaps"][1]["reason"])

    def test_record_round_trips(self):
        data = payload([HEALTHY, STALE, GAP])
        with tempfile.TemporaryDirectory() as tmp:
            loaded = wsl.load(write(tmp, data), as_of=SAT)
        self.assertEqual(loaded["status"], "determined")
        self.assertEqual(loaded["gaps"], data["gaps"])

    def test_bad_record_loads_as_unknown_never_as_complete(self):
        data = payload([HEALTHY, STALE, GAP])
        bad = [dict(data, as_of="2026-10-03"), dict(data, schema="other"),
               dict(data, sources_judged=0), dict(data, gaps=[]) | {"status": "maybe"},
               dict(data, gaps=list(reversed(data["gaps"]))),
               dict(data, gaps=[dict(data["gaps"][0], reason="quiet week")]),
               dict(data, gaps=[dict(data["gaps"][0], state="HEALTHY")]),
               dict(data, gaps=[dict(data["gaps"][0], extra="x")]),
               dict(data, acceptance_problem="free text"),
               wsl.unknown_payload(SAT, "checker_error") | {"unknown_code": "made_up"}]
        with tempfile.TemporaryDirectory() as tmp:
            for item in bad:
                with self.subTest(item=item):
                    loaded = wsl.load(write(tmp, item), as_of=SAT)
                    self.assertEqual((loaded["status"], loaded["unknown_code"], loaded["gaps"]),
                                     ("unknown", "payload_invalid", []))
            missing = wsl.load(Path(tmp) / "missing.json", as_of=SAT)
            self.assertEqual(missing["unknown_code"], "payload_unreadable")

    def test_checker_error_records_unknown_and_discloses_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "p.db"
            db.write_bytes(b"")
            out = Path(tmp) / "out.json"
            printed = io.StringIO()
            with patch("scripts.check_source_liveness.evaluate",
                       side_effect=RuntimeError("secret detail")), redirect_stdout(printed):
                code = wsl.main(["--db", str(db), "--today", SAT, "--out", str(out),
                                 "--daily-outcome", "health_gate_only"])
            self.assertEqual(code, 0)
            record = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(record, wsl.unknown_payload(SAT, "checker_error"))
            self.assertIn("liveness UNKNOWN", printed.getvalue())
            self.assertIn("RESEARCH READINESS: NOT established", printed.getvalue())
            self.assertNotIn("secret detail", printed.getvalue() + out.read_text())
            out.unlink()
            with redirect_stdout(io.StringIO()):
                self.assertEqual(wsl.main(["--db", str(Path(tmp) / "none.db"), "--today", SAT,
                                           "--out", str(out), "--daily-outcome", "green"]), 0)
            self.assertEqual(json.loads(out.read_text())["unknown_code"], "database_missing")

    def test_only_an_unwritable_record_holds(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.json"
            out.write_text("{}", encoding="utf-8")   # O_EXCL: never overwritten
            err = io.StringIO()
            with redirect_stderr(err), redirect_stdout(io.StringIO()):
                code = wsl.main(["--db", str(Path(tmp) / "none.db"), "--today", SAT,
                                 "--out", str(out), "--daily-outcome", "green"])
            self.assertEqual(code, 2)
            self.assertTrue(err.getvalue().startswith("HELD source_liveness_unavailable:"))
            self.assertEqual(out.read_text(), "{}")


class UnknownLiveness(unittest.TestCase):
    def test_unknown_record_gives_every_desk_an_unknown_gap(self):
        entries = wsl.coverage_entries(unknown(), daily_outcome="green", desks=ALL_DESKS)
        self.assertEqual([e["desk"] for e in entries], list(ALL_DESKS))
        self.assertTrue(all(e["status"] == "source liveness_unknown" for e in entries))
        self.assertIn("completeness of this desk's sources is not established",
                      entries[0]["reason"])

    def test_red_health_gate_without_an_explaining_source_is_unknown(self):
        # Only an accepted gap: it cannot have turned the Health gate red.
        live = liveness([HEALTHY, GAP])
        self.assertIsNone(wsl.unknown_code(live, "green"))
        self.assertEqual(wsl.unknown_code(live, "health_gate_only"), "health_gate_unexplained")
        entries = wsl.coverage_entries(live, daily_outcome="health_gate_only", desks=ALL_DESKS)
        self.assertEqual(sum(e["status"] == "source liveness_unknown" for e in entries), 3)
        # A failed shared fetch or an UNHEALTHY source explains it.
        for explaining in (FETCH_FAILED, STALE):
            with self.subTest(source=explaining.slug):
                self.assertIsNone(wsl.unknown_code(liveness([HEALTHY, explaining]),
                                                   "health_gate_only"))

    def test_unrelated_failed_run_never_explains_a_red_health_gate(self):
        # A scraper's adapter_error inside its threshold, or a fetch failure of
        # a source the shared-output step does not deliver, cannot turn the
        # Health gate red: the red stays unexplained, so every desk is UNKNOWN.
        for slug, status in (("uscc_press_official_metadata", "adapter_error"),
                             ("vn_vpcp_official_documents_vi", "fetch_failure"),
                             ("ph_afp_articles", "adapter_error")):
            with self.subTest(slug=slug, status=status):
                other = finding(slug, "Other", "HEALTHY", runs=GovernedRuns(
                    last_healthy="2026-10-09", collected=True, latest_date=SAT,
                    latest_status=status, latest_failure=True))
                live = liveness([HEALTHY, other])
                self.assertEqual(live["gaps"][0]["state"], "LATEST_RUN_FAILED")
                self.assertEqual(wsl.unknown_code(live, "health_gate_only"),
                                 "health_gate_unexplained")
                entries = wsl.coverage_entries(live, daily_outcome="health_gate_only",
                                               desks=ALL_DESKS)
                self.assertEqual({e["desk"] for e in entries
                                  if e["status"] == "source liveness_unknown"}, set(ALL_DESKS))
        self.assertIn("global_times_mil", wsl.shared_fetch_slugs())
        self.assertIn("ph_afp_articles", wsl.shared_fetch_slugs())

    def test_all_healthy_green_adds_nothing(self):
        self.assertEqual(wsl.coverage_entries(liveness([HEALTHY]), daily_outcome="green",
                                              desks=ALL_DESKS), [])


def abstaining_client(captured):
    def stream(**kwargs):
        captured.update(kwargs)
        return nullcontext(SimpleNamespace(get_final_message=lambda: SimpleNamespace(
            stop_reason="tool_use", content=[SimpleNamespace(
                type="tool_use", name="compose_editorial_draft", input={
                    **dict.fromkeys(ARTICLE_PROSE_FIELDS, ""), "article": [],
                    "audit": {**dict.fromkeys(AUDIT_TEXT_FIELDS, ""), "citations": []},
                    "story_selection": {
                        "candidates": [], "selected_slug": None,
                        "selection_rationale": "No candidate meets every documented floor this week.",
                        "omission_rationale": "The Vietnam desk has a stale source this week."}})])))
    return SimpleNamespace(messages=SimpleNamespace(stream=stream))


class WriterCoverage(unittest.TestCase):
    def run_compose(self, **kwargs):
        rows = [source(1), source(2, "singapore")]
        chosen = [(r, r["text_original"]) for r in rows]
        captured = {}
        with patch("scripts.sunday_briefs_auto_writer.choose_evidence", return_value=chosen), \
                patch("core.daily_machine_records.editorial_candidates", return_value=[]), \
                self.assertRaises(NoQualifyingStory) as caught:
            compose(sidecar(rows), DISCOVERY_SAT, client=abstaining_client(captured),
                    automatic_story_selection=True, **kwargs)
        return json.dumps(captured, ensure_ascii=False, default=str), caught.exception.receipt

    def test_stale_source_reaches_writer_coverage_verbatim(self):
        live = liveness([HEALTHY, STALE, GAP], as_of=DISCOVERY_SAT)
        entries = wsl.coverage_entries(live, daily_outcome="health_gate_only",
                                       desks=ALL_DESKS)
        prompt, receipt = self.run_compose(source_coverage=entries)
        self.assertIn(STALE_REASON, prompt)
        self.assertIn("names a deficient source or unknown source liveness", prompt)
        self.assertIn({"desk": "vietnam", "status": "source unhealthy",
                       "reason": STALE_REASON}, receipt["coverage"])
        self.assertIn("philippines", {c["desk"] for c in receipt["coverage"]
                                      if c["status"] == "source accepted_access_gap"})

    def test_unknown_liveness_reaches_writer_for_every_desk(self):
        entries = wsl.coverage_entries(unknown(as_of=DISCOVERY_SAT), daily_outcome="green",
                                       desks=ALL_DESKS)
        prompt, receipt = self.run_compose(source_coverage=entries)
        unknown_desks = {c["desk"] for c in receipt["coverage"]
                         if c["status"] == "source liveness_unknown"}
        self.assertEqual(unknown_desks, set(ALL_DESKS))
        self.assertIn("source liveness UNKNOWN as of " + DISCOVERY_SAT, prompt)

    def test_all_healthy_run_leaves_writer_input_unchanged(self):
        baseline_prompt, baseline = self.run_compose()
        healthy_prompt, healthy = self.run_compose(source_coverage=wsl.coverage_entries(
            liveness([HEALTHY], as_of=DISCOVERY_SAT), daily_outcome="green", desks=ALL_DESKS))
        self.assertEqual(healthy["coverage"], baseline["coverage"])
        self.assertEqual(healthy["input_sha256"], baseline["input_sha256"])
        self.assertEqual(healthy_prompt, baseline_prompt)
        self.assertFalse(any(c["status"].startswith("source ") for c in baseline["coverage"]))

    def test_free_text_coverage_is_refused(self):
        with self.assertRaisesRegex(ValueError, "weekend_source_liveness only"):
            self.run_compose_raw([{"desk": "china", "status": "quiet", "reason": "routine"}])

    def run_compose_raw(self, entries):
        rows = [source(1), source(2, "singapore")]
        chosen = [(r, r["text_original"]) for r in rows]
        with patch("scripts.sunday_briefs_auto_writer.choose_evidence", return_value=chosen), \
                patch("core.daily_machine_records.editorial_candidates", return_value=[]):
            compose(sidecar(rows), DISCOVERY_SAT, client=abstaining_client({}),
                    automatic_story_selection=True, source_coverage=entries)


def packet(live, outcome, *, saturday_provisional=True):
    from core.brief_editorial_evidence import load_editorial_evidence
    return render_packet(scaffold(), manuscript=manuscript(), as_of=SAT,
                         research_evidence=load_editorial_evidence(SAT, SAT),
                         saturday_provisional=saturday_provisional,
                         source_liveness=live, daily_outcome=outcome)


class OwnerAndEditorPacket(unittest.TestCase):
    def test_health_gate_only_trigger_carries_named_deficiencies(self):
        # The trigger's own output for a Health-gate-only red Saturday Daily.
        outcome = verify(health_failed_parent(), health_failed_jobs(), repo=REPO,
                         marker="2026-10-24", now=SATURDAY,
                         billing_marker="2026-11-11")["daily_outcome"]
        self.assertEqual(outcome, "health_gate_only")
        live = liveness([HEALTHY, STALE, GAP, FETCH_FAILED])
        text = packet(live, outcome)
        header, _manuscript, _appendix = split_worksheet(text)
        self.assertIn("COLLECTION AND PUBLICATION: TRIGGERING DAILY: source-health "
                      "alert only (collection, commit and deploy succeeded", header)
        self.assertIn("- vietnam: " + STALE_REASON, header)
        self.assertIn("- philippines: " + FETCH_REASON, header)
        self.assertIn("(offline at the corpus commit; 3 source(s) deficient)", header)
        self.assertIn("RESEARCH READINESS: NOT established", header)
        self.assertIn("any other Health gate cause is not reconstructed here", header)
        self.assertTrue(is_saturday_provisional(text))
        block = health_disclosure(text)
        self.assertEqual(block.splitlines(),
                         wsl.disclosure_lines(live, daily_outcome="health_gate_only"))
        owner = simulated_mail(text, preview_to_owner=True)
        self.assertIn(block, owner.get_body(("plain",)).get_content())
        editor = simulated_mail(text, preview_to_owner=False)
        self.assertIn(block, editor.get_body(("plain",)).get_content())
        self.assertIn("UNHEALTHY (stage publication)", editor.get_body(("html",)).get_content())

    def test_current_alert_job_shape_discloses_exactly_like_the_historical_one(self):
        # The source-health alert now fails its own job while `update` succeeds;
        # liveness information and its disclosure are unchanged.
        outcome = verify(health_failed_parent(), alert_failed_jobs(), repo=REPO,
                         marker="2026-10-24", now=SATURDAY,
                         billing_marker="2026-11-11")["daily_outcome"]
        self.assertEqual(outcome, "health_gate_only")
        live = liveness([HEALTHY, STALE, GAP, FETCH_FAILED])
        self.assertEqual(health_disclosure(packet(live, outcome)).splitlines(),
                         wsl.disclosure_lines(live, daily_outcome="health_gate_only"))
        self.assertEqual(wsl.unknown_code(liveness([HEALTHY]), outcome),
                         "health_gate_unexplained")

    def test_non_health_failure_still_holds_at_the_trigger(self):
        for name in ("Run pipeline", "Deploy to GitHub Pages",
                     "Commit updated database and site output"):
            with self.subTest(step=name):
                entry = health_failed_jobs()
                step(entry, name)["conclusion"] = "failure"
                with self.assertRaises(CollectionTriggerRefused):
                    verify(health_failed_parent(), entry, repo=REPO, marker="2026-10-24",
                           now=SATURDAY, billing_marker="2026-11-11")

    def test_unknown_liveness_is_disclosed_not_passed(self):
        text = packet(unknown(), "health_gate_only")
        block = health_disclosure(text)
        self.assertIn("SOURCE DEFICIENCIES: liveness UNKNOWN as of " + SAT, block)
        self.assertIn("completeness is NOT established for any desk", block)
        self.assertIn("RESEARCH READINESS: NOT established", block)
        self.assertNotIn("every active source HEALTHY", block)
        self.assertNotIn("none found", block)

    def test_unexplained_red_health_gate_is_unknown(self):
        block = health_disclosure(packet(liveness([HEALTHY]), "health_gate_only"))
        self.assertIn("- liveness UNKNOWN: the triggering Daily's source-health alert has "
                      "a cause", block)
        self.assertIn("read the Daily run log before approval", block)
        self.assertIn("RESEARCH READINESS: NOT established", block)

    def test_green_run_discloses_green_and_all_healthy(self):
        block = health_disclosure(packet(liveness([HEALTHY]), "green"))
        self.assertIn("TRIGGERING DAILY: green", block)
        self.assertIn("- none found: every active source HEALTHY, no failed latest run", block)
        self.assertIn("RESEARCH READINESS: not assessed by automation", block)
        self.assertNotIn("UNKNOWN", block)
        # A green run with a deficient source still discloses it.
        self.assertIn(STALE_REASON, packet(liveness([STALE]), "green"))

    def test_packet_without_disclosure_is_unchanged(self):
        from core.brief_editorial_evidence import load_editorial_evidence
        legacy = render_packet(scaffold(), manuscript=manuscript(), as_of=SAT,
                               research_evidence=load_editorial_evidence(SAT, SAT))
        self.assertEqual(health_disclosure(legacy), "")
        self.assertNotIn(wsl.DISCLOSURE_HEADING, legacy)
        with self.assertRaisesRegex(ValueError, "travel together"):
            packet(liveness([HEALTHY]), None)
        with self.assertRaisesRegex(ValueError, "exactly the reporting cutoff"):
            packet(unknown(as_of="2026-10-03"), "green")


def simulated_mail(text, *, preview_to_owner):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "IPR-Briefs-{}.txt".format(SAT)
        path.write_text(text, encoding="utf-8")
        fake_mail = MagicMock()
        fake_mail.__enter__.return_value = fake_mail
        env = {"IPR_EDITOR_TO": "editor@example.org", "IPR_PREVIEW_TO": "owner@example.org",
               "IPR_SMTP_USER": "sender@example.org",
               "IPR_SMTP_APP_PASSWORD": "abcdefghijklmnop"}
        from scripts import sunday_editorial_handoff as handoff
        with patch.dict("os.environ", env), \
                patch.object(handoff, "quality_hold", return_value=False), \
                patch.object(handoff, "require_owner_review"), \
                patch.object(handoff, "require_exact_reviewed_manuscript"), \
                patch("scripts.sunday_editorial_handoff.smtplib.SMTP_SSL") as smtp:
            smtp.return_value.__enter__.return_value = fake_mail
            handoff.send_packet(path, SAT, full_week=True, preview_to_owner=preview_to_owner,
                                saturday_provisional=True)
            return fake_mail.send_message.call_args.args[0]


class HandoffMain(unittest.TestCase):
    def run_main(self, tmp, extra, *, expect_exit=False):
        src = Path(tmp) / "scaffold.json"
        src.write_text(json.dumps(scaffold()), encoding="utf-8")
        out = Path(tmp) / "draft.txt"
        argv = ["--sidecar", str(src), "--out", str(out), "--write-automatic",
                "--full-week", "--as-of", SAT, "--saturday-provisional", *extra]
        err = io.StringIO()
        stop = RuntimeError("stop before the model")
        with patch("scripts.sunday_briefs_auto_writer.compose", side_effect=stop) as compose_mock, \
                patch("scripts.weekend_source_liveness.registry_desks",
                      return_value=list(ALL_DESKS)), \
                patch("scripts.sunday_editorial_handoff.send_packet") as send, \
                redirect_stderr(err):
            if expect_exit:
                with self.assertRaises(SystemExit) as caught:
                    main(argv)
                compose_mock.assert_not_called()
                result = caught.exception.code
            else:
                with self.assertRaises(RuntimeError):
                    main(argv)
                compose_mock.assert_called_once()
                result = compose_mock.call_args.kwargs
        send.assert_not_called()
        self.assertFalse(out.exists())
        return result

    def test_invalid_or_missing_record_reaches_the_writer_as_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = write(tmp, dict(payload([STALE]), as_of="2026-10-03"))
            for path in (bad, Path(tmp) / "absent.json"):
                with self.subTest(path=path.name):
                    kwargs = self.run_main(tmp, ["--source-liveness", str(path),
                                                 "--daily-outcome", "health_gate_only"])
                    self.assertEqual({e["desk"] for e in kwargs["source_coverage"]
                                      if e["status"] == "source liveness_unknown"},
                                     set(ALL_DESKS))

    def test_all_healthy_green_passes_no_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = write(tmp, payload([HEALTHY]))
            kwargs = self.run_main(tmp, ["--source-liveness", str(good),
                                         "--daily-outcome", "green"])
            self.assertNotIn("source_coverage", kwargs)

    def test_saturday_draft_requires_the_record_and_outcome(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = write(tmp, payload([STALE]))
            for extra in ([], ["--source-liveness", str(good)],
                          ["--source-liveness", str(good), "--daily-outcome", "none"]):
                with self.subTest(extra=extra):
                    self.assertEqual(self.run_main(tmp, extra, expect_exit=True), 2)


class WorkflowContract(unittest.TestCase):
    def test_liveness_is_computed_before_the_reservation_and_passed_to_the_draft(self):
        src = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("daily_outcome: ${{ steps.verify.outputs.daily_outcome }}", src)
        handoff = src[src.index("  sunday-editor-handoff:"):]
        live = handoff.index("- name: Compute source liveness for the draft (offline, no model)")
        reserve = handoff.index("- name: Model attempt ")
        draft = handoff.index("- name: Generate source-cited Sunday manuscript")
        self.assertLess(live, reserve)
        self.assertLess(reserve, draft)
        live_step = handoff[live:reserve]
        self.assertIn("python -m scripts.weekend_source_liveness", live_step)
        self.assertIn("HELD source_liveness_unavailable", live_step)
        self.assertIn("set -euo pipefail", live_step)
        self.assertNotIn("ANTHROPIC_API_KEY", live_step)
        self.assertNotIn("secrets.", live_step)
        draft_step = handoff[draft:]
        self.assertIn('--source-liveness "$RUNNER_TEMP/ipr-source-liveness.json"', draft_step)
        self.assertIn('--daily-outcome "$IPR_DAILY_OUTCOME"', draft_step)

    def test_sunday_recheck_notice_states_the_daily_outcome(self):
        src = WORKFLOW.read_text(encoding="utf-8")
        notice = src[src.index("  weekend-sunday-recheck-notice:"):
                     src.index("  sunday-editor-handoff:")]
        self.assertIn("DAILY_OUTCOME: ${{ needs.weekend-collection.outputs.daily_outcome }}",
                      notice)
        self.assertIn("source-health alert only (site published)", notice)
        self.assertNotIn("red at the Health gate", notice)


if __name__ == "__main__":
    unittest.main()
