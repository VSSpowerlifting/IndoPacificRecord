"""No-network contracts for the weekend post-collection trigger (adapted from #807)."""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from scripts.weekend_collection_trigger import (
    ALERT_JOB, ATTEMPT_STEP, CollectedByHand, CollectionTriggerRefused, NoNewCollection, REQUIRED_STEPS,
    SUNDAY_NOTICE_JOB, already_attempted, main, reservation_name, verify,
)

REPO = "VSSpowerlifting/IndoPacificRecord"
NY = ZoneInfo("America/New_York")
SATURDAY = datetime(2026, 10, 24, 12, 30, tzinfo=NY)
SUNDAY = datetime(2026, 10, 25, 12, 30, tzinfo=NY)
SATURDAY_GUARD = datetime(2026, 10, 24, 10, 5, tzinfo=NY)
SUNDAY_GUARD = datetime(2026, 10, 25, 10, 5, tzinfo=NY)


def stamp(moment):
    # The Actions API reports UTC instants with a trailing Z.
    return moment.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")


def parent(started=SATURDAY_GUARD):
    return {
        "repository": {"full_name": REPO},
        "workflow_run": {
            "name": "Daily PLA Watch Update",
            "path": ".github/workflows/daily_update.yml",
            "event": "schedule",
            "head_branch": "main",
            "status": "completed", "conclusion": "success",
            "run_attempt": 1, "head_repository": {"full_name": REPO},
            "id": 98765, "run_started_at": stamp(started - timedelta(minutes=1)),
        },
    }


def guard(started):
    return {"name": "Scheduling guard", "conclusion": "success",
            "started_at": stamp(started),
            "completed_at": stamp(started + timedelta(seconds=4))}


WEEK = "ipr-weekend-saturday-2026-10-24"


def attempt(run_id, week=WEEK, conclusion="success"):
    """One earlier handoff run whose marker step reached the given conclusion."""
    steps = [{"name": "Set up job", "conclusion": "success"},
             {"name": ATTEMPT_STEP + week, "conclusion": conclusion},
             {"name": "Generate source-cited Sunday manuscript and optionally email Dylan",
              "conclusion": "failure" if conclusion == "success" else "skipped"}]
    return {"id": run_id, "jobs": {"total_count": 1, "jobs": [
        {"name": "sunday-editor-handoff", "steps": steps}]}}


def history(*runs):
    return {"total_count": len(runs), "workflow_runs": list(runs)}


def unreserved(**_):
    return history()


def jobs(started=SATURDAY_GUARD):
    steps = [
        guard(started),
        *({"name": key, "conclusion": "success"} for key in REQUIRED_STEPS),
        {"name": "Health gate", "conclusion": "success"},
    ]
    return {"total_count": 1,
            "jobs": [{"name": "update", "conclusion": "success", "run_id": 98765,
                      "run_attempt": 1, "steps": steps}]}


# Step list of real scheduled Daily run 46866794836 (2026-12-02, attempt 1),
# whose only failed step was the notification-only Health gate.
REAL_DAILY_STEPS = (
    ("Set up job", "success"), ("Check out repository", "success"),
    ("Scheduling guard", "success"), ("Set up Python 3.13", "success"),
    ("Register DB merge driver", "success"), ("Install dependencies", "success"),
    ("Install Playwright browser", "success"), ("Verify Chromium launches", "success"),
    ("Measure qualification environment", "success"),
    ("Resolve trusted full qualification", "success"),
    ("Apply database migrations", "success"),
    ("Verify database schema and invariants", "success"),
    ("Record offline-test database baseline", "success"),
    ("Run offline test suite", "success"),
    ("Assert offline tests left the tracked database unchanged", "success"),
    ("Summarize qualification outcome", "success"),
    ("Reconciliation contract check", "success"),
    ("Admit Vietnam Daily handoff", "success"),
    ("Fetch permitted shared Daily machine outputs", "success"),
    ("Admit Singapore MINDEF official-link parents", "success"),
    ("Admit Japan Coast Guard official-link parents", "success"),
    ("Admit USCC press-release official-link parents", "success"),
    ("Collect Vietnam Government Office bibliographic records", "success"),
    ("Fetch Japan MOD collector branch for governed admission", "success"),
    ("Clone preserved U.S. official-listing histories for governed admission", "success"),
    ("Run pipeline", "success"), ("Validate rendered output", "success"),
    ("Check page delivery budgets on the fresh render", "success"),
    ("Persist scraped articles (if pipeline failed)", "skipped"),
    ("Commit billing-failure marker (if the account was blocked)", "success"),
    ("Commit updated database and site output", "success"),
    ("Deploy to GitHub Pages", "success"),
    ("Reconcile Vietnam SQLite, HTML and Pages", "success"),
    ("Reconcile Japan SQLite, HTML and Pages", "success"),
    ("Record successful run", "success"), ("Commit LLM usage telemetry", "success"),
    ("Health gate", "failure"), ("Post Set up Python 3.13", "skipped"),
    ("Post Check out repository", "success"), ("Complete job", "success"),
)


def health_failed_parent(started=SATURDAY_GUARD):
    data = parent(started)
    data["workflow_run"]["conclusion"] = "failure"
    return data


def health_failed_jobs(started=SATURDAY_GUARD):
    steps = [guard(started) if name == "Scheduling guard"
             else {"name": name, "conclusion": conclusion}
             for name, conclusion in REAL_DAILY_STEPS]
    return {"total_count": 1,
            "jobs": [{"name": "update", "conclusion": "failure", "run_id": 98765,
                      "run_attempt": 1, "steps": steps}]}


def step(entry, name):
    return next(x for x in entry["jobs"][0]["steps"] if x["name"] == name)


def alert_job(conclusion="failure"):
    """The Daily's separate source-health alert job (current workflow)."""
    steps = [{"name": "Set up job", "conclusion": "success"},
             {"name": "Source health alert",
              "conclusion": "failure" if conclusion == "failure" else conclusion},
             {"name": "Complete job", "conclusion": "success"}]
    return {"name": ALERT_JOB, "conclusion": conclusion, "run_id": 98765,
            "run_attempt": 1, "steps": [] if conclusion == "skipped" else steps}


def alert_failed_jobs(started=SATURDAY_GUARD):
    """Current shape: update succeeded (Health gate recorded and succeeded) and
    only the source-health alert job failed."""
    entry = health_failed_jobs(started)
    update = entry["jobs"][0]
    update["conclusion"] = "success"
    step(entry, "Health gate")["conclusion"] = "success"
    entry["jobs"].append(alert_job("failure"))
    entry["total_count"] = 2
    return entry


def green_with_skipped_alert(started=SATURDAY_GUARD):
    entry = jobs(started)
    entry["jobs"].append(alert_job("skipped"))
    entry["total_count"] = 2
    return entry


class WeekendCollectionTrigger(unittest.TestCase):
    def test_saturday_collection_unlocks_only_that_saturdays_provisional_draft(self):
        result = verify(parent(), jobs(), repo=REPO, marker="2026-10-24", now=SATURDAY)
        self.assertEqual(result, {"mode": "saturday", "week_ending": "2026-10-24",
                                  "collection_day": "2026-10-24", "upstream_id": 98765,
                                  "daily_outcome": "green"})

    def test_sunday_collection_unlocks_recheck_for_the_previous_saturday(self):
        result = verify(parent(SUNDAY_GUARD), jobs(SUNDAY_GUARD), repo=REPO,
                        marker="2026-10-25", now=SUNDAY)
        self.assertEqual(result["mode"], "sunday")
        self.assertEqual(result["week_ending"], "2026-10-24")
        self.assertEqual(result["collection_day"], "2026-10-25")

    def test_new_york_day_not_utc_day_decides_mode(self):
        # 01:30 UTC Sunday is still Saturday evening in New York (EDT).
        late = datetime(2026, 10, 25, 1, 30, tzinfo=ZoneInfo("UTC"))
        self.assertEqual(verify(parent(late), jobs(late), repo=REPO,
                                marker="2026-10-24", now=late)["mode"], "saturday")
        # After the November DST change the offset is five hours.
        winter = datetime(2026, 11, 8, 4, 30, tzinfo=ZoneInfo("UTC"))
        self.assertEqual(verify(parent(winter), jobs(winter), repo=REPO,
                                marker="2026-11-07", now=winter)["mode"], "saturday")

    def test_saturday_collection_delivered_after_midnight_stays_saturday(self):
        # The upstream guard ran late Saturday; the event arrives on Sunday.
        guard_at = datetime(2026, 10, 24, 23, 50, tzinfo=NY)
        delivered = datetime(2026, 10, 25, 0, 30, tzinfo=NY)
        result = verify(parent(guard_at), jobs(guard_at), repo=REPO,
                        marker="2026-10-24", now=delivered)
        self.assertEqual(result, {"mode": "saturday", "week_ending": "2026-10-24",
                                  "collection_day": "2026-10-24", "upstream_id": 98765,
                                  "daily_outcome": "green"})

    def test_sunday_collection_delivered_on_monday_stays_sunday(self):
        guard_at = datetime(2026, 10, 25, 23, 50, tzinfo=NY)
        delivered = datetime(2026, 10, 26, 0, 40, tzinfo=NY)
        result = verify(parent(guard_at), jobs(guard_at), repo=REPO,
                        marker="2026-10-25", now=delivered)
        self.assertEqual((result["mode"], result["week_ending"]), ("sunday", "2026-10-24"))

    def test_friday_collection_delivered_on_saturday_is_not_a_draft(self):
        guard_at = datetime(2026, 10, 23, 23, 50, tzinfo=NY)
        delivered = datetime(2026, 10, 24, 0, 30, tzinfo=NY)
        with self.assertRaises(NoNewCollection):
            verify(parent(guard_at), jobs(guard_at), repo=REPO,
                   marker="2026-10-23", now=delivered)

    def test_delayed_saturday_event_after_sunday_collection_is_refused(self):
        # A late Saturday guard is still inside the lag bound, but Sunday's run
        # already recorded its marker, so Saturday's corpus has moved on.
        guard_at = datetime(2026, 10, 24, 14, 20, tzinfo=NY)
        delivered = datetime(2026, 10, 25, 9, 0, tzinfo=NY)
        with self.assertRaisesRegex(CollectionTriggerRefused, "marker not fresh"):
            verify(parent(guard_at), jobs(guard_at), repo=REPO,
                   marker="2026-10-25", now=delivered)

    def test_event_older_than_the_lag_bound_or_from_the_future_is_refused(self):
        for now in (SATURDAY_GUARD + timedelta(hours=20, minutes=1),
                    SATURDAY_GUARD - timedelta(minutes=5)):
            with self.subTest(now=now), self.assertRaisesRegex(
                    CollectionTriggerRefused, "stale or from the future"):
                verify(parent(), jobs(), repo=REPO, marker="2026-10-24", now=now)

    def test_guard_timestamps_must_exist_and_not_straddle_midnight(self):
        straddle = jobs()
        straddle["jobs"][0]["steps"][0] = {
            "name": "Scheduling guard", "conclusion": "success",
            "started_at": stamp(datetime(2026, 10, 24, 23, 59, 59, tzinfo=NY)),
            "completed_at": stamp(datetime(2026, 10, 25, 0, 0, 2, tzinfo=NY))}
        missing = jobs()
        del missing["jobs"][0]["steps"][0]["started_at"]
        absent = jobs()
        absent["jobs"][0]["steps"] = absent["jobs"][0]["steps"][1:]
        for case in (straddle, missing, absent):
            with self.assertRaises(CollectionTriggerRefused):
                verify(parent(), case, repo=REPO, marker="2026-10-24", now=SATURDAY)

    def test_weekdays_are_silent_no_ops(self):
        friday = datetime(2026, 10, 23, 12, tzinfo=NY)
        guard_at = datetime(2026, 10, 23, 10, 5, tzinfo=NY)
        with self.assertRaises(NoNewCollection):
            verify(parent(guard_at), jobs(guard_at), repo=REPO,
                   marker="2026-10-23", now=friday)

    def test_stale_or_friday_marker_never_substitutes(self):
        for marker in ("", "2026-10-23", "2026-10-25"):
            with self.subTest(marker=marker), self.assertRaisesRegex(
                    CollectionTriggerRefused, "Saturday marker not fresh"):
                verify(parent(), jobs(), repo=REPO, marker=marker, now=SATURDAY)

    def test_guard_skipped_green_run_is_a_no_op_not_a_draft(self):
        entry = jobs()
        entry["jobs"][0]["steps"] = [
            guard(SATURDAY_GUARD),
            *({"name": key, "conclusion": "skipped"} for key in REQUIRED_STEPS),
        ]
        with self.assertRaises(NoNewCollection):
            verify(parent(), entry, repo=REPO, marker="2026-10-24", now=SATURDAY)

    def test_each_required_step_must_have_succeeded(self):
        for key in REQUIRED_STEPS:
            case = jobs()
            next(x for x in case["jobs"][0]["steps"] if x["name"] == key)["conclusion"] = "failure"
            with self.subTest(key=key), self.assertRaises(CollectionTriggerRefused):
                verify(parent(), case, repo=REPO, marker="2026-10-24", now=SATURDAY)

    def test_manual_runs_reruns_branches_and_failures_refused(self):
        for field, value in (("event", "push"), ("run_attempt", 2),
                             ("conclusion", "failure"), ("conclusion", "cancelled"),
                             ("conclusion", "timed_out"), ("head_branch", "candidate"),
                             ("path", ".github/workflows/other.yml")):
            data = parent()
            data["workflow_run"][field] = value
            with self.subTest(field=field, value=value), \
                    self.assertRaises(CollectionTriggerRefused) as refused:
                verify(data, jobs(), repo=REPO, marker="2026-10-24", now=SATURDAY)
            self.assertNotIsInstance(refused.exception, NoNewCollection)

    def test_a_manual_run_never_hands_over_but_a_weekend_it_recorded_is_named(self):
        for started, now, mode in ((SATURDAY_GUARD, SATURDAY, "saturday"),
                                   (SUNDAY_GUARD, SUNDAY, "sunday")):
            data = parent(started)
            data["workflow_run"]["event"] = "workflow_dispatch"
            with self.subTest(mode=mode), self.assertRaisesRegex(
                    CollectedByHand, "week ending 2026-10-24") as refused:
                verify(data, jobs(started), repo=REPO,
                       marker=started.date().isoformat(), now=now)
            self.assertEqual(refused.exception.mode, mode)
            text = str(refused.exception)
            self.assertIn({"saturday": "write it yourself and import it with --independent",
                           "sunday": "run the Sunday recheck yourself"}[mode], text)
            self.assertEqual("If this week has a Saturday draft" in text, mode == "sunday")
            self.assertNotIn({"saturday": "Sunday recheck",
                              "sunday": "--independent"}[mode], text)
            self.assertNotIsInstance(refused.exception, NoNewCollection)
        weekday = SATURDAY_GUARD - timedelta(days=1)
        data = parent(weekday)
        data["workflow_run"]["event"] = "workflow_dispatch"
        with self.assertRaises(NoNewCollection):
            verify(data, jobs(weekday), repo=REPO, marker="2026-10-23", now=SATURDAY)

    def test_runs_with_nothing_to_hand_over_end_normally_with_a_reason(self):
        import contextlib
        import io
        import json
        import os
        from unittest.mock import patch
        queued = {"total_count": 0, "jobs": []}     # as GitHub lists a run dropped in the queue

        def recorded_nothing(entry):
            for step in entry["jobs"][0]["steps"]:
                if step["name"] == "Record successful run":
                    step["conclusion"] = "skipped"
            return entry

        def handoff(data, entry, **changes):
            data["workflow_run"].update(changes)
            shown = io.StringIO()
            with tempfile.TemporaryDirectory() as tmp, \
                    patch.dict(os.environ, {"GITHUB_REPOSITORY": REPO}), \
                    contextlib.redirect_stdout(shown), contextlib.redirect_stderr(shown):
                paths = [Path(tmp) / name for name in ("e.json", "m.txt", "o.txt")]
                paths[0].write_text(json.dumps(data), encoding="utf-8")
                paths[1].write_text("2026-10-24\n", encoding="utf-8")
                paths[2].write_text("")
                try:
                    code = main(["--event", str(paths[0]), "--marker", str(paths[1]),
                                 "--github-output", str(paths[2])], now=SATURDAY,
                                jobs_reader=lambda **_: entry,
                                history_reader=lambda **_: self.fail("nothing to reserve"))
                except SystemExit as stop:
                    code = stop.code
                return code, paths[2].read_text(), shown.getvalue()

        for reason, data, entry, changes in (
                ("cancelled while waiting", parent(), queued, {"conclusion": "cancelled"}),
                ("started by hand", parent(), recorded_nothing(jobs()),
                 {"event": "workflow_dispatch"}),
                ("started by hand", health_failed_parent(), recorded_nothing(
                    health_failed_jobs()), {"event": "workflow_dispatch"})):
            with self.subTest(reason=reason, **changes):
                code, output, shown = handoff(data, entry, **changes)
                self.assertEqual((code, output), (0, "mode=none\n"))
                self.assertIn(reason, shown)
                # The Daily itself may have failed, so only this handoff is described.
                self.assertIn("No Brief job runs from this handoff.", shown)
                self.assertNotIn("repair", shown)
        # A job that began, an unread listing, and a run that failed with no
        # jobs are real failures.
        for data, entry, changes in (
                (parent(), jobs(), {"conclusion": "cancelled"}),
                (parent(), {}, {"conclusion": "cancelled"}),
                (parent(), {"total_count": 1, "jobs": []}, {"conclusion": "cancelled"}),
                (parent(), queued, {"conclusion": "failure"})):
            with self.subTest(entry=str(entry)[:30], **changes):
                code, output, shown = handoff(data, entry, **changes)
                self.assertEqual((code, output), (2, ""))
                self.assertIn("HELD", shown)

    def test_wrong_repository_or_ambiguous_jobs_refused(self):
        for event, entry in (
            ({"repository": {"full_name": "other/repo"},
              "workflow_run": parent()["workflow_run"]}, jobs()),
            (parent(), {"total_count": 0, "jobs": []}),
            (parent(), {"total_count": 2, "jobs": jobs()["jobs"]}),
        ):
            with self.assertRaises(CollectionTriggerRefused):
                verify(event, entry, repo=REPO, marker="2026-10-24", now=SATURDAY)

    def test_cli_writes_metadata_only_and_holds_on_refusal(self):
        import json
        import os
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            event, marker, out = (Path(tmp) / name for name in ("e.json", "m.txt", "o.txt"))
            event.write_text(json.dumps(parent()), encoding="utf-8")
            marker.write_text("2026-10-24\n", encoding="utf-8")
            argv = ["--event", str(event), "--marker", str(marker), "--github-output", str(out)]
            with patch.dict(os.environ, {"GITHUB_REPOSITORY": REPO, "GITHUB_RUN_ID": "700"}):
                self.assertEqual(main(argv, now=SATURDAY, jobs_reader=lambda **_: jobs(),
                                      history_reader=unreserved), 0)
            self.assertEqual(out.read_text(), "mode=saturday\nweek_ending=2026-10-24\n"
                                              "collection_day=2026-10-24\n"
                                              "reservation=ipr-weekend-saturday-2026-10-24\n"
                                              "daily_outcome=green\n")
            out.write_text("")
            # A Thursday collection skips on its own start, not on the clock,
            # even when the event is read on a Saturday.
            event.write_text(json.dumps(parent(datetime(2026, 10, 22, 10, tzinfo=NY))),
                             encoding="utf-8")
            reader = lambda **_: self.fail("weekday must not read the Actions API")
            self.assertEqual(main(argv, now=SATURDAY, jobs_reader=reader), 0)
            self.assertEqual(out.read_text(), "mode=none\n")
            # A Sunday collection delivered on Monday is still read, not skipped.
            out.write_text("")
            late = datetime(2026, 10, 25, 23, 50, tzinfo=NY)
            event.write_text(json.dumps(parent(late)), encoding="utf-8")
            marker.write_text("2026-10-25\n", encoding="utf-8")
            with patch.dict(os.environ, {"GITHUB_REPOSITORY": REPO}):
                # Sunday's free notice is not reserved, so no history is read.
                self.assertEqual(main(argv, now=datetime(2026, 10, 26, 0, 30, tzinfo=NY),
                                      jobs_reader=lambda **_: jobs(late),
                                      history_reader=lambda **_: self.fail("read")), 0)
            self.assertIn("mode=sunday\nweek_ending=2026-10-24\n", out.read_text())
            event.write_text(json.dumps(parent()), encoding="utf-8")
            marker.write_text("2026-10-23\n", encoding="utf-8")
            with patch.dict(os.environ, {"GITHUB_REPOSITORY": REPO}), \
                    self.assertRaises(SystemExit) as stop:
                main(argv, now=SATURDAY, jobs_reader=lambda **_: jobs())
            self.assertEqual(stop.exception.code, 2)


class HealthGateOnlyFailure(unittest.TestCase):
    """A red Daily whose sole failed step is the notification-only Health gate."""

    def check(self, event=None, entry=None, *, marker="2026-10-24", now=SATURDAY,
              billing="2026-11-11"):
        return verify(event or health_failed_parent(), entry or health_failed_jobs(),
                      repo=REPO, marker=marker, now=now, billing_marker=billing)

    def test_accepts_health_gate_only_failure(self):
        self.assertEqual(self.check(), {"mode": "saturday", "week_ending": "2026-10-24",
                                        "collection_day": "2026-10-24",
                                        "upstream_id": 98765,
                                        "daily_outcome": "health_gate_only"})
        sunday = self.check(health_failed_parent(SUNDAY_GUARD),
                            health_failed_jobs(SUNDAY_GUARD), marker="2026-10-25",
                            now=SUNDAY)
        self.assertEqual((sunday["mode"], sunday["week_ending"]), ("sunday", "2026-10-24"))

    def test_refuses_failed_commit_deploy_or_marker_step(self):
        for name in ("Commit updated database and site output", "Deploy to GitHub Pages",
                     "Record successful run", "Run pipeline", "Validate rendered output"):
            for conclusion in ("failure", "skipped", "cancelled"):
                entry = health_failed_jobs()
                step(entry, name)["conclusion"] = conclusion
                with self.subTest(name=name, conclusion=conclusion), \
                        self.assertRaises(CollectionTriggerRefused):
                    self.check(entry=entry)

    def test_refuses_missing_step(self):
        for name in ("Health gate", "Commit updated database and site output",
                     "Deploy to GitHub Pages", "Record successful run"):
            entry = health_failed_jobs()
            entry["jobs"][0]["steps"].remove(step(entry, name))
            with self.subTest(name=name), self.assertRaises(CollectionTriggerRefused):
                self.check(entry=entry)
        empty = health_failed_jobs()
        empty["jobs"][0]["steps"] = []
        with self.assertRaises(CollectionTriggerRefused):
            self.check(entry=empty)

    def test_refuses_unknown_extra_failure(self):
        for name in ("Admit Vietnam Daily handoff", "Commit LLM usage telemetry",
                     "Persist scraped articles (if pipeline failed)", "Complete job"):
            for conclusion in ("failure", "cancelled", "timed_out", None):
                entry = health_failed_jobs()
                step(entry, name)["conclusion"] = conclusion
                with self.subTest(name=name, conclusion=conclusion), \
                        self.assertRaises(CollectionTriggerRefused):
                    self.check(entry=entry)
        extra = health_failed_jobs()
        extra["jobs"][0]["steps"].append({"name": "Unlisted step", "conclusion": "failure"})
        duplicate = health_failed_jobs()
        duplicate["jobs"][0]["steps"].append({"name": "Health gate", "conclusion": "failure"})
        nameless = health_failed_jobs()
        nameless["jobs"][0]["steps"].append({"conclusion": "success"})
        for entry in (extra, duplicate, nameless):
            with self.assertRaises(CollectionTriggerRefused):
                self.check(entry=entry)

    def test_refuses_inconsistent_run_and_job_conclusions(self):
        # A red run with an all-green job, a green run with a red job, or a
        # Health gate that did not fail is not this case.
        passed = health_failed_jobs()
        step(passed, "Health gate")["conclusion"] = "success"
        for event, entry in ((health_failed_parent(), jobs()),
                             (parent(), health_failed_jobs()),
                             (health_failed_parent(), passed)):
            with self.assertRaises(CollectionTriggerRefused):
                self.check(event, entry)
        for conclusion in ("cancelled", "timed_out", "startup_failure", None):
            event = health_failed_parent()
            event["workflow_run"]["conclusion"] = conclusion
            with self.subTest(conclusion=conclusion), \
                    self.assertRaises(CollectionTriggerRefused):
                self.check(event)

    def test_refuses_attempt_above_one(self):
        for attempt_no in (2, 3, "1", None):
            event = health_failed_parent()
            event["workflow_run"]["run_attempt"] = attempt_no
            with self.subTest(attempt=attempt_no), \
                    self.assertRaises(CollectionTriggerRefused):
                self.check(event)
        # Evidence from a later rerun never validates the attempt-1 event.
        for field, value in (("run_attempt", 2), ("run_attempt", None),
                             ("run_id", 98766), ("run_id", None)):
            for fixture in (jobs, health_failed_jobs):
                entry = fixture()
                entry["jobs"][0][field] = value
                event = parent() if fixture is jobs else health_failed_parent()
                with self.subTest(field=field, value=value, fixture=fixture.__name__), \
                        self.assertRaisesRegex(CollectionTriggerRefused, "original attempt"):
                    self.check(event, entry)

    def test_never_accepts_a_manual_run_or_another_branch(self):
        for field, value, outcome in (("event", "workflow_dispatch", CollectedByHand),
                                      ("head_branch", "candidate", CollectionTriggerRefused)):
            event = health_failed_parent()
            event["workflow_run"][field] = value
            with self.subTest(field=field), self.assertRaises(outcome):
                self.check(event)

    def test_refuses_billing_block_or_unknown_billing_state(self):
        for billing in ("2026-10-24", None):
            with self.subTest(billing=billing), \
                    self.assertRaisesRegex(CollectionTriggerRefused, "billing"):
                self.check(billing=billing)

    def test_weekday_health_gate_only_failure_stays_a_silent_no_op(self):
        guard_at = datetime(2026, 10, 23, 10, 5, tzinfo=NY)
        with self.assertRaises(NoNewCollection):
            self.check(health_failed_parent(guard_at), health_failed_jobs(guard_at),
                       marker="2026-10-23", now=datetime(2026, 10, 23, 12, tzinfo=NY),
                       billing=None)

    def test_cli_accepts_current_alert_shape_as_health_gate_only(self):
        code, output = self.run_cli(jobs_reader=lambda **_: alert_failed_jobs())
        self.assertEqual(code, 0)
        self.assertTrue(output.endswith("daily_outcome=health_gate_only\n"), output)
        self.assertEqual(self.run_cli(jobs_reader=lambda **_: alert_failed_jobs(),
                                      billing="2026-10-24\n"), (2, ""))

    def run_cli(self, *, jobs_reader, billing="2026-11-11\n", event=None,
                billing_flag=False):
        import json
        import os
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            paths = {name: Path(tmp) / name for name in ("e.json", "m.txt", "b.txt", "o.txt")}
            paths["e.json"].write_text(json.dumps(event or health_failed_parent()),
                                       encoding="utf-8")
            paths["m.txt"].write_text("2026-10-24\n", encoding="utf-8")
            argv = ["--event", str(paths["e.json"]), "--marker", str(paths["m.txt"]),
                    "--github-output", str(paths["o.txt"])]
            if billing is not None:
                paths["b.txt"].write_text(billing, encoding="utf-8")
            if billing is not None or billing_flag:
                # billing_flag with billing=None passes a path that does not exist.
                argv += ["--billing-marker", str(paths["b.txt"])]
            env = {"GITHUB_REPOSITORY": REPO, "GITHUB_TOKEN": "t", "GITHUB_RUN_ID": "700"}
            with patch.dict(os.environ, env):
                try:
                    code = main(argv, now=SATURDAY, jobs_reader=jobs_reader,
                                history_reader=unreserved)
                except SystemExit as stop:
                    code = stop.code
            output = paths["o.txt"].read_text() if paths["o.txt"].exists() else ""
            return code, output

    def test_cli_accepts_health_gate_only_failure_with_billing_evidence(self):
        code, output = self.run_cli(jobs_reader=lambda **_: health_failed_jobs())
        self.assertEqual(code, 0)
        self.assertEqual(output, "mode=saturday\nweek_ending=2026-10-24\n"
                                 "collection_day=2026-10-24\n"
                                 "reservation=ipr-weekend-saturday-2026-10-24\n"
                                 "daily_outcome=health_gate_only\n")
        for billing, flag in ((None, False), (None, True), ("2026-10-24\n", True)):
            with self.subTest(billing=billing, flag=flag):
                self.assertEqual(self.run_cli(jobs_reader=lambda **_: health_failed_jobs(),
                                              billing=billing, billing_flag=flag), (2, ""))

    def test_cli_green_run_ignores_an_absent_billing_marker(self):
        # The Daily treats a missing billing marker as normal; a green run is
        # unaffected by it, exactly as before this path existed.
        code, output = self.run_cli(jobs_reader=lambda **_: jobs(), event=parent(),
                                    billing=None, billing_flag=True)
        self.assertEqual(code, 0)
        self.assertEqual(output, "mode=saturday\nweek_ending=2026-10-24\n"
                                 "collection_day=2026-10-24\n"
                                 "reservation=ipr-weekend-saturday-2026-10-24\n"
                                 "daily_outcome=green\n")

    def test_cli_refuses_when_the_evidence_fetch_fails(self):
        def broken(**_):
            raise CollectionTriggerRefused("GitHub upstream jobs read failed")
        for reader in (broken, lambda **_: None, lambda **_: {"jobs": "x"},
                       lambda **_: {"total_count": 2, "jobs": []}):
            with self.subTest(reader=reader):
                self.assertEqual(self.run_cli(jobs_reader=reader), (2, ""))

    def test_jobs_are_read_for_attempt_one_only(self):
        import io
        import json
        from unittest.mock import patch
        from scripts import weekend_collection_trigger as trigger
        urls = []

        def fake(request, timeout):
            urls.append(request.full_url)
            return io.BytesIO(json.dumps(health_failed_jobs()).encode())
        with patch.object(trigger, "urlopen", fake):
            trigger.fetch_jobs(repo=REPO, run_id=98765, token="t")
        self.assertEqual(urls, ["https://api.github.com/repos/" + REPO
                                + "/actions/runs/98765/attempts/1/jobs?per_page=100"])

        def failing(request, timeout):
            raise OSError("network down")
        with patch.object(trigger, "urlopen", failing), \
                self.assertRaisesRegex(CollectionTriggerRefused, "read failed"):
            trigger.fetch_jobs(repo=REPO, run_id=98765, token="t")
        with self.assertRaises(CollectionTriggerRefused):
            trigger.fetch_jobs(repo=REPO, run_id=98765, token="")


class OnceOnlyReservation(unittest.TestCase):
    def run_cli(self, reader, run_id="700", started_by="schedule"):
        import json
        import os
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            event, marker, out = (Path(tmp) / name for name in ("e.json", "m.txt", "o.txt"))
            data = parent()
            data["workflow_run"]["event"] = started_by
            event.write_text(json.dumps(data), encoding="utf-8")
            marker.write_text("2026-10-24\n", encoding="utf-8")
            argv = ["--event", str(event), "--marker", str(marker), "--github-output", str(out)]
            env = {"GITHUB_REPOSITORY": REPO, "GITHUB_TOKEN": "t", "GITHUB_RUN_ID": run_id}
            with patch.dict(os.environ, env):
                try:
                    code = main(argv, now=SATURDAY, jobs_reader=lambda **_: jobs(),
                                history_reader=reader)
                except SystemExit as stop:
                    self.assertEqual(out.read_text() if out.exists() else "", "")
                    return stop.code
            return code

    def test_second_saturday_collection_is_refused_after_a_failed_attempt(self):
        # A different upstream run for the same Saturday: the earlier run's
        # marker started, then its model step failed. It is never retried.
        seen = []

        def reader(**kwargs):
            seen.append(kwargs)
            return history(attempt(601, week="ipr-weekend-saturday-2026-10-17"), attempt(650))
        self.assertEqual(self.run_cli(reader), 2)
        self.assertEqual(seen, [{"repo": REPO, "since": datetime(2026, 10, 22).date(),
                                 "token": "t"}])
        for conclusion in ("failure", "cancelled", None):
            with self.subTest(conclusion=conclusion):
                self.assertEqual(self.run_cli(lambda **_: history(
                    attempt(650, conclusion=conclusion))), 2)

    def test_a_saturday_collected_by_hand_is_reported_unless_its_draft_already_began(self):
        last_week = attempt(601, week="ipr-weekend-saturday-2026-10-17")
        self.assertEqual(self.run_cli(lambda **_: history(last_week),
                                      started_by="workflow_dispatch"), 2)
        self.assertEqual(self.run_cli(lambda **_: history(last_week, attempt(650)),
                                      started_by="workflow_dispatch"), 0)

    def test_skipped_marker_other_weeks_and_this_run_do_not_reserve(self):
        for runs in ((), (attempt(650, conclusion="skipped"),),
                     (attempt(601, week="ipr-weekend-saturday-2026-10-17"),),
                     (attempt(700),)):
            with self.subTest(runs=runs):
                self.assertEqual(self.run_cli(lambda **_: history(*runs)), 0)

    def test_unreadable_or_unevaluated_history_fails_closed(self):
        def broken(**_):
            raise CollectionTriggerRefused("GitHub reservation history read failed")
        incomplete_jobs = attempt(650)
        incomplete_jobs["jobs"]["total_count"] = 2
        unevaluated = attempt(650, week="${{ needs.weekend-collection.outputs.reservation }}")
        for reader in (broken, lambda **_: {"workflow_runs": []},
                       lambda **_: {"total_count": 3, "workflow_runs": []},
                       lambda **_: history({"id": 650}),
                       lambda **_: history(incomplete_jobs),
                       lambda **_: history(unevaluated)):
            with self.subTest(reader=reader):
                self.assertEqual(self.run_cli(reader), 2)
        self.assertEqual(self.run_cli(unreserved, run_id=""), 2)

    def test_history_reads_this_workflows_event_runs_and_every_attempt(self):
        import io
        import json
        from unittest.mock import patch
        from scripts import weekend_collection_trigger as trigger
        urls = []
        bodies = [{"total_count": 1, "workflow_runs": [{"id": 650}]},
                  {"total_count": 0, "jobs": []}]

        def fake(request, timeout):
            urls.append(request.full_url)
            return io.BytesIO(json.dumps(bodies.pop(0)).encode())
        with patch.object(trigger, "urlopen", fake):
            result = trigger.fetch_history(repo=REPO, since=datetime(2026, 10, 22).date(),
                                           token="t")
        self.assertEqual(urls, [
            "https://api.github.com/repos/" + REPO + "/actions/workflows/"
            "sunday_briefs_editorial_handoff.yml/runs"
            "?event=workflow_run&per_page=100&created=%3E%3D2026-10-22",
            "https://api.github.com/repos/" + REPO + "/actions/runs/650/jobs"
            "?filter=all&per_page=100"])
        self.assertEqual(result["workflow_runs"][0]["jobs"], {"total_count": 0, "jobs": []})
        with self.assertRaises(CollectionTriggerRefused):
            trigger.fetch_history(repo=REPO, since=datetime(2026, 10, 22).date(), token="")

    def test_a_weekend_of_runs_is_read_in_full_but_answers_stay_bounded(self):
        import io
        import json
        from unittest.mock import patch
        from scripts import weekend_collection_trigger as trigger

        def read(runs, listing):
            def fake(request, timeout):
                body = runs if "/workflows/" in request.full_url else listing
                return io.BytesIO(json.dumps(body).encode())
            with patch.object(trigger, "urlopen", fake):
                return trigger.fetch_history(repo=REPO, since=datetime(2026, 10, 22).date(),
                                             token="t")

        def listed(count, size):
            return {"total_count": count, "workflow_runs": [
                {"id": 600 + i, "padding": "x" * size} for i in range(count)]}
        empty = {"total_count": 0, "jobs": []}
        self.assertEqual(len(read(listed(25, 14_000), empty)["workflow_runs"]), 25)
        with self.assertRaisesRegex(CollectionTriggerRefused, "oversized reservation history"):
            read(listed(1, 3_000_000), empty)
        # Only the run list has the larger limit.
        with self.assertRaisesRegex(CollectionTriggerRefused, "oversized reservation history"):
            read(listed(1, 10), dict(empty, padding="x" * 260_000))

    def test_only_the_exact_week_name_reserves(self):
        name = reservation_name("saturday", "2026-10-24")
        self.assertEqual(name, WEEK)
        other = attempt(601, week="ipr-weekend-saturday-2026-10-17")
        self.assertFalse(already_attempted(history(other), name, current_run_id=700))
        self.assertTrue(already_attempted(history(attempt(650)), name, current_run_id=700))
        prefixed = attempt(650, week=WEEK + "-x")
        self.assertFalse(already_attempted(history(prefixed), name, current_run_id=700))
        for bad in (("draft", "2026-10-24"), ("saturday", "2026-10-24/x")):
            with self.subTest(bad=bad), self.assertRaises(CollectionTriggerRefused):
                reservation_name(*bad)


def notice(run_id, conclusion="success"):
    """One earlier handoff run whose Sunday notice job reached the given conclusion."""
    return {"id": run_id, "jobs": {"total_count": 2, "jobs": [
        {"name": "weekend-collection", "conclusion": "success",
         "steps": [{"name": "Set up job", "conclusion": "success"}]},
        {"name": SUNDAY_NOTICE_JOB, "conclusion": conclusion, "steps": []}]}}


class SundayByHandAfterTheHandoff(unittest.TestCase):
    def run_cli(self, reader):
        import json
        import os
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            event, marker, out = (Path(tmp) / name for name in ("e.json", "m.txt", "o.txt"))
            data = parent(SUNDAY_GUARD)
            data["workflow_run"]["event"] = "workflow_dispatch"
            event.write_text(json.dumps(data), encoding="utf-8")
            marker.write_text("2026-10-25\n", encoding="utf-8")
            env = {"GITHUB_REPOSITORY": REPO, "GITHUB_TOKEN": "t", "GITHUB_RUN_ID": "700"}
            with patch.dict(os.environ, env):
                try:
                    code = main(["--event", str(event), "--marker", str(marker),
                                 "--github-output", str(out)], now=SUNDAY,
                                jobs_reader=lambda **_: jobs(SUNDAY_GUARD), history_reader=reader)
                except SystemExit as stop:
                    code = stop.code
            return code, out.read_text() if out.exists() else ""

    def test_it_ends_normally_when_a_scheduled_run_already_handed_the_week_over(self):
        seen = []

        def reader(**kwargs):
            seen.append(kwargs["since"])
            return history(notice(650, "skipped"), notice(651))
        self.assertEqual(self.run_cli(reader), (0, "mode=none\n"))
        self.assertEqual(seen, [datetime(2026, 10, 22).date()])

    def test_it_stays_held_without_an_earlier_successful_handoff(self):
        for runs in ((), (notice(650, "skipped"),), (notice(650, "failure"),),
                     (notice(650, None),), (notice(700),), (attempt(650),)):
            with self.subTest(runs=runs):
                self.assertEqual(self.run_cli(lambda **_: history(*runs)), (2, ""))
        self.assertEqual(self.run_cli(lambda **_: {"total_count": 3, "workflow_runs": []}), (2, ""))

    def test_the_notice_job_name_is_the_workflows(self):
        workflow = (Path(__file__).resolve().parents[1]
                    / ".github/workflows/sunday_briefs_editorial_handoff.yml").read_text()
        self.assertIn("\n  %s:\n" % SUNDAY_NOTICE_JOB, workflow)


class SourceHealthAlertJob(unittest.TestCase):
    """Current Daily shape: the update job succeeds and a separate alert job
    fails. It is the same notification-only case, never a failed deploy."""

    def check(self, event=None, entry=None, *, marker="2026-10-24", now=SATURDAY,
              billing="2026-11-11"):
        return verify(event or health_failed_parent(), entry or alert_failed_jobs(),
                      repo=REPO, marker=marker, now=now, billing_marker=billing)

    def test_alert_only_red_run_is_health_gate_only(self):
        self.assertEqual(self.check(), {"mode": "saturday", "week_ending": "2026-10-24",
                                        "collection_day": "2026-10-24",
                                        "upstream_id": 98765,
                                        "daily_outcome": "health_gate_only"})
        sunday = self.check(health_failed_parent(SUNDAY_GUARD),
                            alert_failed_jobs(SUNDAY_GUARD), marker="2026-10-25",
                            now=SUNDAY)
        self.assertEqual((sunday["mode"], sunday["daily_outcome"]),
                         ("sunday", "health_gate_only"))

    def test_job_order_does_not_matter(self):
        entry = alert_failed_jobs()
        entry["jobs"].reverse()
        self.assertEqual(self.check(entry=entry)["daily_outcome"], "health_gate_only")

    def test_green_run_with_skipped_or_unlisted_alert_is_green(self):
        for entry in (green_with_skipped_alert(), jobs()):
            with self.subTest(jobs=len(entry["jobs"])):
                result = verify(parent(), entry, repo=REPO, marker="2026-10-24",
                                now=SATURDAY)
                self.assertEqual(result["daily_outcome"], "green")

    def test_alert_still_requires_billing_evidence(self):
        for billing in ("2026-10-24", None):
            with self.subTest(billing=billing), \
                    self.assertRaisesRegex(CollectionTriggerRefused, "billing"):
                self.check(billing=billing)

    def test_refuses_any_publication_step_failure_beside_the_alert(self):
        for name in ("Commit updated database and site output", "Deploy to GitHub Pages",
                     "Record successful run", "Run pipeline", "Validate rendered output",
                     "Health gate", "Admit Vietnam Daily handoff"):
            for conclusion in ("failure", "cancelled", None):
                entry = alert_failed_jobs()
                step(entry, name)["conclusion"] = conclusion
                with self.subTest(name=name, conclusion=conclusion), \
                        self.assertRaises(CollectionTriggerRefused):
                    self.check(entry=entry)

    def test_refuses_failed_update_even_with_the_alert(self):
        entry = alert_failed_jobs()
        entry["jobs"][0]["conclusion"] = "failure"
        with self.assertRaises(CollectionTriggerRefused):
            self.check(entry=entry)

    def test_refuses_gate_malfunction_in_current_shape(self):
        # The current Health gate never fails by design; a red gate next to a
        # listed (skipped) alert job is not a recorded source-health alert.
        entry = health_failed_jobs()
        entry["jobs"].append(alert_job("skipped"))
        entry["total_count"] = 2
        with self.assertRaises(CollectionTriggerRefused):
            self.check(entry=entry)

    def test_refuses_inconsistent_alert_and_run_conclusions(self):
        cases = []
        for conclusion in ("success", "cancelled", "timed_out", None):
            entry = alert_failed_jobs()
            entry["jobs"][1]["conclusion"] = conclusion
            cases.append((health_failed_parent(), entry))
            green = green_with_skipped_alert()
            green["jobs"][1]["conclusion"] = conclusion
            cases.append((parent(), green))
        # A green run cannot carry a failed alert; a red run a skipped one with
        # a successful update.
        cases.append((parent(), alert_failed_jobs()))
        cases.append((health_failed_parent(), green_with_skipped_alert()))
        for event, entry in cases:
            with self.subTest(run=event["workflow_run"]["conclusion"],
                              alert=entry["jobs"][1]["conclusion"]), \
                    self.assertRaises(CollectionTriggerRefused):
                self.check(event, entry)

    def test_refuses_unknown_duplicate_or_miscounted_jobs(self):
        unknown = alert_failed_jobs()
        unknown["jobs"][1]["name"] = "something else"
        duplicate = alert_failed_jobs()
        duplicate["jobs"][1] = dict(duplicate["jobs"][0])
        third = alert_failed_jobs()
        third["jobs"].append(alert_job("failure"))
        third["total_count"] = 3
        miscounted = alert_failed_jobs()
        miscounted["total_count"] = 1
        no_update = alert_failed_jobs()
        del no_update["jobs"][0]
        no_update["total_count"] = 1
        for entry in (unknown, duplicate, third, miscounted, no_update):
            with self.assertRaisesRegex(CollectionTriggerRefused, "ambiguous"):
                self.check(entry=entry)

    def test_alert_job_evidence_must_be_the_original_attempts(self):
        for field, value in (("run_attempt", 2), ("run_attempt", None),
                             ("run_id", 98766), ("run_id", None)):
            entry = alert_failed_jobs()
            entry["jobs"][1][field] = value
            with self.subTest(field=field, value=value), \
                    self.assertRaisesRegex(CollectionTriggerRefused, "original attempt"):
                self.check(entry=entry)


if __name__ == "__main__":
    unittest.main()
