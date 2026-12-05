"""5 December aggregate spend enforcement; synthetic only, no source access or paid calls."""
import contextlib
import copy
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from processing import daily_intake as intake, daily_runner as runner
from processing import spend_aggregates as sa
from tests.test_indonesia_shared_daily import FAMILY, KEY, analyzer, policy, record

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
DAPA = "kr_policy_dapa_releases"
USCC = "us_uscc_press_en"
SCHEDULED = {"run": "100-1", "use": "scheduled", "event": "workflow_run",
             "trigger": "schedule:1", "allocation": None}
DISPATCH = dict(SCHEDULED, run="101-1", use="dispatch", event="workflow_dispatch", trigger=None)
RERUN = dict(SCHEDULED, run="100-2", use="rerun")


def money(text):
    text = text.strip()
    return 0.0 if text in ("—", "") else float(text.strip("*").lstrip("$"))


class Config(unittest.TestCase):
    def setUp(self):
        self.c = sa.load_config()

    def test_rows_sum_exactly_to_each_ceiling(self):
        for aggregate in sa.AGGREGATES:
            self.assertEqual(self.c["ceilings_usd"][aggregate], 25.0)
            total = sum(r["usd"] for r in self.c["allocations"] if r["aggregate"] == aggregate)
            self.assertAlmostEqual(total, 25.0, places=6)

    def test_rows_match_the_decision_log_table_line_by_line(self):
        text = (ROOT / "DECISION_LOG.md").read_text()
        section = text.split("## 2026-12-05", 1)[1].split("\n## ", 1)[0]
        table = [line for line in section.splitlines()
                 if line.startswith("| ") and not line.startswith("| Use")
                 and not line.startswith("|---")]
        labels = set()
        for line in table:
            cells = [c.strip() for c in line.strip("|").split("|")]
            label = cells[0].strip("*")
            if label == "Total":
                self.assertEqual((money(cells[1]), money(cells[2])), (25.0, 25.0))
                continue
            labels.add(label)
            for i, aggregate in ((1, "one_time"), (2, "monthly")):
                configured = sum(r["usd"] for r in self.c["allocations"]
                                 if r["decision_row"] == label and r["aggregate"] == aggregate)
                self.assertAlmostEqual(configured, money(cells[i]), places=6, msg=label)
        self.assertEqual({r["decision_row"] for r in self.c["allocations"]} - labels, set())

    def test_baseline_is_the_4_december_shared_daily_caps_without_dapa(self):
        caps = self.c["baseline"]["shared_daily_max_cost_usd_per_run"]
        self.assertEqual(set(caps), {"ph_afp_articles", "ph_nsc_official_statements",
                                     "id_kemhan_news", "sg_mindef_releases",
                                     "jp_jcg_press_en", USCC})
        self.assertNotIn(DAPA, caps)
        self.assertEqual(set(caps.values()), {0.35})
        self.assertEqual(self.c["baseline"]["vpcp"], {"max_cost_usd_per_run": 0.5,
            "max_cost_usd_per_day": 1.0, "max_cost_usd_per_month": 10.0})
        # The current per-run caps stay within the baseline, so no scheduled
        # run of an active family draws on an aggregate today.
        live = intake.load_policy()["sources"]
        for family, cap in caps.items():
            self.assertLessEqual(live[family]["max_estimated_cost_usd_per_run"], cap)

    def test_reserve_rows_are_never_drawn_and_vietnam_is_reported_only(self):
        for row in self.c["allocations"]:
            if row["id"].startswith("reserve_") or row["id"] == "vietnam_recovery":
                self.assertEqual((row["families"], row["uses"]), ([], []))
        self.assertIn("reported_only", next(r for r in self.c["allocations"]
                                            if r["id"] == "vietnam_recovery"))

    def test_invalid_config_refuses(self):
        bad = copy.deepcopy(self.c)
        bad["allocations"][0]["usd"] += 0.01
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.json"
            path.write_text(json.dumps(bad))
            with self.assertRaisesRegex(intake.IntakeHold, "allocation_total_mismatch"):
                sa.load_config(path)
            bad = copy.deepcopy(self.c)
            bad["ceilings_usd"]["monthly"] = 30.0
            path.write_text(json.dumps(bad))
            with self.assertRaisesRegex(intake.IntakeHold, "config_invalid"):
                sa.load_config(path)


class Attribution(unittest.TestCase):
    def setUp(self):
        self.c = sa.load_config()

    def attr(self, family, context, cap=0.35):
        aggregate, row, draw = sa.attribute(self.c, family, cap, context)
        return aggregate, row and row["id"], draw

    def test_scheduled_baseline_run_draws_nothing(self):
        self.assertEqual(self.attr(USCC, SCHEDULED), ("baseline", None, 0.0))

    def test_scheduled_new_lane_draws_dapa_monthly(self):
        self.assertEqual(self.attr(DAPA, SCHEDULED), ("monthly", "dapa_lane", 0.35))

    def test_dispatch_draws_the_family_one_time_row_first(self):
        self.assertEqual(self.attr(USCC, DISPATCH), ("one_time", "uscc_r1", 0.35))
        self.assertEqual(self.attr("sg_mindef_releases", DISPATCH),
                         ("one_time", "mindef_backlog", 0.35))
        self.assertEqual(self.attr("id_kemhan_news", DISPATCH),
                         ("one_time", "afp_kemhan_nsc_repaired_holds", 0.35))
        self.assertEqual(self.attr(DAPA, DISPATCH), ("one_time", "dapa_stage1", 0.35))

    def test_rerun_of_a_scheduled_run_is_an_extra_unscheduled_run(self):
        self.assertEqual(self.attr(USCC, RERUN), ("monthly", "extra_unscheduled_runs", 0.35))

    def test_explicit_allocation_must_match_family_and_use(self):
        extra = dict(DISPATCH, allocation="extra_unscheduled_runs")
        self.assertEqual(self.attr(USCC, extra), ("monthly", "extra_unscheduled_runs", 0.35))
        for wrong in ("mindef_backlog", "reserve_one_time", "dapa_lane", "unknown"):
            with self.assertRaisesRegex(intake.IntakeHold, "spend_aggregate_no_allocation"):
                self.attr(USCC, dict(DISPATCH, allocation=wrong))

    def test_raised_cap_draws_the_difference_and_refuses_without_a_row(self):
        with self.assertRaisesRegex(intake.IntakeHold, "spend_aggregate_no_allocation"):
            self.attr(USCC, SCHEDULED, cap=0.50)
        c = copy.deepcopy(self.c)
        c["allocations"].append({"id": "uscc_cap", "decision_row": "x", "aggregate": "monthly",
                                 "usd": 1.0, "families": [USCC], "uses": ["cap_increase"]})
        aggregate, row, draw = sa.attribute(c, USCC, 0.50, SCHEDULED)
        self.assertEqual((aggregate, row["id"], draw), ("monthly", "uscc_cap", 0.15))

    def test_run_context_reads_what_the_run_records(self):
        base = {"GITHUB_RUN_ID": "7", "GITHUB_RUN_ATTEMPT": "1"}
        cases = [
            (dict(base, GITHUB_EVENT_NAME="workflow_run", IPR_RUN_TRIGGER="schedule:1"), "scheduled"),
            (dict(base, GITHUB_EVENT_NAME="workflow_run", IPR_RUN_TRIGGER="schedule:2"), "rerun"),
            (dict(base, GITHUB_EVENT_NAME="workflow_run", GITHUB_RUN_ATTEMPT="2",
                  IPR_RUN_TRIGGER="schedule:1"), "rerun"),
            (dict(base, GITHUB_EVENT_NAME="workflow_run",
                  IPR_RUN_TRIGGER="workflow_dispatch:1"), "dispatch"),
            # Before the private workflow passes the trigger.
            (dict(base, GITHUB_EVENT_NAME="workflow_run"), "scheduled"),
            (dict(base, GITHUB_EVENT_NAME="workflow_dispatch"), "dispatch"),
            (dict(base, GITHUB_EVENT_NAME="pull_request"), "dispatch"),
            ({}, "dispatch"),
        ]
        for env, use in cases:
            self.assertEqual(sa.run_context(env)["use"], use, env)
        self.assertEqual(sa.run_context({})["run"], "local")
        self.assertEqual(sa.run_context(dict(base, GITHUB_EVENT_NAME="x"))["run"], "7-1")
        self.assertEqual(sa.from_environ({"IPR_SPEND_LEDGER": "/x/l.json",
                                          "IPR_SPEND_ALLOCATION": "uscc_r1"})[1]["allocation"],
                         "uscc_r1")


class Ledger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "aggregates.json"
        self.path.write_text(json.dumps(sa.empty_ledger()))
        self.c = sa.load_config()

    def reserve(self, family=USCC, context=DISPATCH, now=NOW):
        return sa.reserve(self.path, family=family, cap=0.35, context=context,
                          config=self.c, now=now)

    def usage(self, cost, unpriced=()):
        return {"estimated_cost_usd": cost, "unpriced_models": list(unpriced), "calls": 2}

    def test_missing_or_invalid_ledger_refuses_and_is_never_created(self):
        self.path.unlink()
        with self.assertRaisesRegex(intake.IntakeHold, "spend_ledger_missing"):
            self.reserve()
        self.assertFalse(self.path.exists())
        self.path.write_text(json.dumps({"schema": "other", "entries": []}))
        with self.assertRaisesRegex(intake.IntakeHold, "spend_ledger_invalid"):
            self.reserve()

    def test_without_a_ledger_only_baseline_runs_proceed(self):
        self.assertIsNone(sa.reserve(None, family=USCC, cap=0.35, context=SCHEDULED,
                                     config=self.c))
        with self.assertRaisesRegex(intake.IntakeHold, "spend_ledger_required"):
            sa.reserve(None, family=USCC, cap=0.35, context=DISPATCH, config=self.c)
        with self.assertRaisesRegex(intake.IntakeHold, "spend_ledger_required"):
            sa.reserve(None, family=DAPA, cap=0.35, context=SCHEDULED, config=self.c)

    def test_allocation_refuses_when_it_cannot_cover_the_per_run_cap(self):
        # $1.40 is four runs at $0.35; the fifth unsettled reservation refuses.
        for _ in range(4):
            self.reserve()
        with self.assertRaisesRegex(intake.IntakeHold, "spend_allocation_exhausted"):
            self.reserve()
        # No spill into extra_unscheduled_runs or the reserve.
        entries = sa.load_ledger(self.path)["entries"]
        self.assertEqual({e["allocation"] for e in entries}, {"uscc_r1"})
        self.assertEqual(len(entries), 4)

    def test_settled_runs_charge_their_recorded_estimate(self):
        for _ in range(4):
            sa.settle(self.path, self.reserve(), self.usage(0.05), now=NOW)
        # 4 x $0.05 charged: the allocation still covers a full-cap run.
        self.reserve()
        totals, rows = sa.spent(self.c, sa.load_ledger(self.path), "2026-12")
        self.assertAlmostEqual(rows["uscc_r1"], 0.20 + 0.35)
        self.assertAlmostEqual(totals["one_time"], 0.55)

    def test_unpriced_or_missing_estimate_charges_the_full_reservation(self):
        sa.settle(self.path, self.reserve(), self.usage(0.01, ["unknown-model"]), now=NOW)
        sa.settle(self.path, self.reserve(), {"unpriced_models": []}, now=NOW)
        _, rows = sa.spent(self.c, sa.load_ledger(self.path), "2026-12")
        self.assertAlmostEqual(rows["uscc_r1"], 0.70)

    def test_run_without_an_analyzer_settles_at_zero(self):
        entry = sa.settle(self.path, self.reserve(), [], now=NOW)
        self.assertEqual((entry["recorded_usd"], entry["unpriced_models"]), (0.0, []))
        _, rows = sa.spent(self.c, sa.load_ledger(self.path), "2026-12")
        self.assertAlmostEqual(rows["uscc_r1"], 0.0)

    def test_monthly_rows_are_a_month_filter_and_one_time_is_cumulative(self):
        december = datetime(2026, 12, 31, 23, 0, tzinfo=timezone.utc)
        for _ in range(30):
            self.reserve(family=DAPA, context=SCHEDULED, now=december)
        with self.assertRaisesRegex(intake.IntakeHold, "spend_allocation_exhausted"):
            self.reserve(family=DAPA, context=SCHEDULED, now=december)
        january = datetime(2027, 1, 1, 1, 0, tzinfo=timezone.utc)
        self.reserve(family=DAPA, context=SCHEDULED, now=january)
        totals, rows = sa.spent(self.c, sa.load_ledger(self.path), "2027-01")
        self.assertAlmostEqual(rows["dapa_lane"], 0.35)
        self.assertAlmostEqual(totals["monthly"], 0.35)

    def test_aggregate_ceiling_binds_even_when_rows_have_room(self):
        c = copy.deepcopy(self.c)
        c["ceilings_usd"]["one_time"] = 0.5
        sa.reserve(self.path, family=USCC, cap=0.35, context=DISPATCH, config=c, now=NOW)
        with self.assertRaisesRegex(intake.IntakeHold, "spend_aggregate_exhausted"):
            sa.reserve(self.path, family=USCC, cap=0.35, context=DISPATCH, config=c, now=NOW)

    def test_baseline_runs_are_recorded_and_draw_nothing(self):
        entry = self.reserve(context=SCHEDULED)
        sa.settle(self.path, entry, self.usage(0.30), now=NOW)
        totals, rows = sa.spent(self.c, sa.load_ledger(self.path), "2026-12")
        self.assertEqual(totals, {"one_time": 0.0, "monthly": 0.0})
        self.assertEqual(entry["aggregate"], "baseline")

    def test_entries_are_append_only(self):
        first = self.reserve()
        before = self.path.read_text()
        prior = json.loads(before)["entries"]
        sa.settle(self.path, first, self.usage(0.02), now=NOW)
        after = json.loads(self.path.read_text())["entries"]
        self.assertEqual(after[:len(prior)], prior)
        with self.assertRaisesRegex(intake.IntakeHold, "spend_ledger_invalid"):
            # A second settle of the same reservation is not a valid ledger.
            ledger = json.loads(self.path.read_text())
            ledger["entries"].append(dict(after[-1]))
            self.path.write_text(json.dumps(ledger))
            sa.load_ledger(self.path)

    def test_not_effective_before_the_directive(self):
        with self.assertRaisesRegex(intake.IntakeHold, "spend_aggregate_not_effective"):
            self.reserve(now=datetime(2026, 12, 4, tzinfo=timezone.utc))


class PrivateRunGate(unittest.TestCase):
    """The refusal happens before the queue is read or any Analyzer exists."""

    def invoke(self, root, factory, *, context, ledger, no_analysis=False):
        db = root / "public.db"
        sqlite3.connect(db).close()

        def process(*args, **kwargs):
            return intake.process(*args, **kwargs, analyzer_factory=factory)
        with patch.object(runner, "verified_source", return_value=[record()]), \
             patch.object(runner, "bind_admitted_metadata", return_value=[record()]), \
             patch.object(runner, "load_policy", side_effect=policy), \
             patch.object(runner, "process", side_effect=process), \
             patch.dict(os.environ, {"DAILY_OUTPUT_KEY": KEY}):
            return runner.private_run(FAMILY + ",unused," + "c" * 40, public_db=db,
                state_path=root / "queues" / "q.json", out_dir=root / "envelopes",
                no_release=True, no_analysis=no_analysis, spend_ledger=ledger,
                run_context=context)

    def test_exhausted_allocation_refuses_with_no_analyzer_and_no_queue_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = root / "spend.json"
            entries = [{"kind": "reserve", "id": "9-1:%s:%d" % (FAMILY, i),
                        "recorded_at": "2026-12-05T00:00:00+00:00", "month": "2026-12",
                        "run": "9-1", "family": FAMILY, "use": "dispatch",
                        "event": "workflow_dispatch", "trigger": None, "aggregate": "one_time",
                        "allocation": "afp_kemhan_nsc_repaired_holds", "reserved_usd": 0.35,
                        "per_run_cap_usd": 0.35, "config_sha256": "0" * 64} for i in range(8)]
            ledger.write_text(json.dumps({"schema": sa.LEDGER_SCHEMA, "entries": entries}))
            before = ledger.read_bytes()
            factory = Mock(side_effect=AssertionError("no analyzer may be built"))
            with self.assertRaisesRegex(intake.IntakeHold, "spend_allocation_exhausted"):
                self.invoke(root, factory, context=DISPATCH, ledger=ledger)
            factory.assert_not_called()
            self.assertFalse((root / "queues" / "q.json").exists())
            self.assertEqual(ledger.read_bytes(), before)

    def test_dispatched_run_reserves_then_settles_its_recorded_estimate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = root / "spend.json"
            ledger.write_text(json.dumps(sa.empty_ledger()))
            fake = analyzer()
            self.invoke(root, lambda: fake, context=DISPATCH, ledger=ledger)
            fake.analyze_record.assert_called_once()
            reserve, settle = sa.load_ledger(ledger)["entries"]
            self.assertEqual((reserve["kind"], reserve["allocation"], reserve["reserved_usd"]),
                             ("reserve", "afp_kemhan_nsc_repaired_holds", 0.35))
            self.assertEqual((settle["kind"], settle["id"]), ("settle", reserve["id"]))
            self.assertEqual(settle["recorded_usd"], 0.0)

    def test_dispatched_run_without_a_ledger_refuses_before_any_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            factory = Mock(side_effect=AssertionError("no analyzer may be built"))
            with self.assertRaisesRegex(intake.IntakeHold, "spend_ledger_required"):
                self.invoke(Path(tmp), factory, context=DISPATCH, ledger=None)
            factory.assert_not_called()

    def test_no_analysis_run_needs_no_ledger_and_records_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            factory = Mock(side_effect=AssertionError("no analyzer may be built"))
            self.invoke(Path(tmp), factory, context=DISPATCH, ledger=None, no_analysis=True)
            factory.assert_not_called()

    def test_library_callers_without_context_are_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = analyzer()
            self.invoke(Path(tmp), lambda: fake, context=None, ledger=None)
            fake.analyze_record.assert_called_once()

    def test_cli_passes_the_environment_context(self):
        text = (ROOT / "pipeline.py").read_text()
        self.assertIn("spend_ledger, run_context = from_environ(os.environ)", text)
        self.assertIn("spend_ledger=spend_ledger, run_context=run_context", text)


class Report(unittest.TestCase):
    def test_report_reads_only_and_summarises(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = root / "ledger.json"
            ledger.write_text(json.dumps(sa.empty_ledger()))
            c = sa.load_config()
            entry = sa.reserve(ledger, family=USCC, cap=0.35, context=DISPATCH, config=c, now=NOW)
            sa.settle(ledger, entry, {"estimated_cost_usd": 0.12, "unpriced_models": [],
                                      "calls": 2}, now=NOW)
            sa.reserve(ledger, family=DAPA, cap=0.35, context=SCHEDULED, config=c, now=NOW)
            vpcp = root / "vpcp.json"
            vpcp.write_text(json.dumps({"schema": "ipr-vpcp-spend/1", "days": {
                "2026-12-01": 0.4, "2026-11-30": 0.9}, "runs": {}, "documents": {}}))
            before = {p.name: p.read_bytes() for p in root.iterdir()}
            from scripts import spend_aggregate_report as report
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = report.main(["--ledger", str(ledger), "--vpcp-spend", str(vpcp),
                                    "--month", "2026-12", "--json"])
            self.assertEqual(code, 0)
            data = json.loads(out.getvalue())
            self.assertEqual({p.name: p.read_bytes() for p in root.iterdir()}, before)
            self.assertAlmostEqual(data["aggregates"]["one_time"]["charged_usd"], 0.12)
            self.assertAlmostEqual(data["aggregates"]["monthly"]["charged_usd"], 0.35)
            rows = {r["id"]: r for r in data["allocations"]}
            self.assertAlmostEqual(rows["uscc_r1"]["remaining_usd"], 1.28)
            self.assertFalse(rows["vietnam_recovery"]["enforced"])
            self.assertEqual(data["unsettled_reservations"], [
                e["id"] for e in sa.load_ledger(ledger)["entries"]
                if e["kind"] == "reserve" and e["family"] == DAPA])
            self.assertEqual(data["vpcp_checkpoint"]["reserved_usd_this_month"], 0.4)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                report.main(["--ledger", str(ledger), "--month", "2026-12"])
            self.assertIn("one_time", out.getvalue())


if __name__ == "__main__":
    unittest.main()
