"""Fail-closed check that a weekend Daily run really collected, before Briefs.

Adapted from the unmerged PR #807 Sunday-only verifier, generalised to the
Saturday provisional draft and the Sunday recheck notice. A Daily Update run
can be green because its guard SKIPPED collection, and a manual dispatch skips
the guards altogether. Only the original scheduled, successfully deployed main
run that wrote its own success marker may unlock the weekend editorial job.

That run may be red for exactly one reason: a source-health alert (a stale
source, a failed shared-output fetch) raised AFTER commit, deploy and the
success marker to notify a human. It is not a publish failure. The Daily's
last step, "Health gate", records the problems; since December 2026 the
"update" job then succeeds and a separate "Source health alert (site
published)" job fails to send the notification. Earlier runs had one job whose
Health gate step itself failed. Attempt-1 job evidence must show one of those
two shapes exactly: in the current one "update" succeeded with every step
succeeded or skipped and the alert job is the only failure; in the historical
one the Health gate is the only failed step of the single "update" job. In both,
no API billing block may be recorded for that day (a partial block publishes an
incompletely analysed corpus, so it still holds the paid draft). Any other
failure is refused. A green run is "update" alone or with the alert skipped.

The reporting day is the New York date on which the upstream run's
"Scheduling guard" step ran, because that is the date the Daily run records in
its success marker. It is never the time this event happens to be delivered:
a Saturday collection that finishes after midnight is still Saturday's, and a
delayed event is refused once a later collection has moved the marker on.
A run that never could hand a collection over is a normal outcome (mode=none)
with its reason printed: a weekday run, a green run whose guard skipped, a
manual run that recorded no weekend day, or a run that GitHub cancelled in the
queue before any job started. A scheduled run cancelled after a job started is
refused. So is a manual run that recorded a weekend day: later scheduled runs
that day skip, so nothing would hand the weekend over. It is a normal outcome
only when this week's Saturday draft had already been started, or, for Sunday,
an earlier run's Sunday notice had succeeded.
No manuscript generation, mail or publication occurs here; output is metadata.

The Saturday draft is paid and emailed, so it runs at most once per reporting
week (ported from #957's once-only model reservation). The workflow's own run
history is the reservation: the draft job runs a step named for the week
immediately before the model call, and any later run for the same week that
finds that step started in an earlier run is refused, whether the first attempt
succeeded or failed. A failed attempt is never retried automatically, and no
artifact or repository write is needed. Reading the history fails closed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
MAX_JSON_BYTES = 250_000
# The handoff run list is the one large answer: about 14 KB a run, up to 100 runs
# on a page, and every Daily since Thursday adds one.
MAX_RUN_LIST_BYTES = 3_000_000
UPSTREAM_NAME = "Daily PLA Watch Update"
UPSTREAM_PATH = ".github/workflows/daily_update.yml"
GUARD_STEP = "Scheduling guard"
RECORD_STEP = "Record successful run"
REQUIRED_STEPS = (
    "Run pipeline",
    "Validate rendered output",
    "Commit updated database and site output",
    "Deploy to GitHub Pages",
    RECORD_STEP,
)
# The Daily's final, notification-only step. Its failure alone does not
# disqualify an otherwise complete collection (see the module docstring).
HEALTH_STEP = "Health gate"
UPDATE_JOB = "update"
# The Daily's notification-only job; it runs only after a successful update
# whose Health gate found a problem, and its failure is the alert.
ALERT_JOB = "Source health alert (site published)"
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")
MODES = {5: "saturday", 6: "sunday"}
# Daily cron windows open about 08:00-10:30 New York time. Twenty hours from
# the guard still ends before the next day's first window, so a later run
# cannot have collected; the marker check below enforces that independently.
MAX_TRIGGER_LAG = timedelta(hours=20)
# Prefilter: only runs started Friday-Sunday (New York) can be weekend
# collections; Friday covers a guard that crossed midnight into Saturday.
CANDIDATE_START_DAYS = (4, 5, 6)

RESERVED_MODES = ("saturday",)
HANDOFF_WORKFLOW = "sunday_briefs_editorial_handoff.yml"
# Must equal the draft job's marker step name in that workflow, which appends
# the evaluated reservation name.
ATTEMPT_STEP = "Model attempt "
# That workflow's Sunday job: its success is the record that Sunday was handed over.
SUNDAY_NOTICE_JOB = "weekend-sunday-recheck-notice"
# A run can draft week W only after W's Saturday guard (lag bound above), so
# runs created before the preceding Thursday cannot hold that week's attempt.
HISTORY_LOOKBACK = timedelta(days=2)


class CollectionTriggerRefused(ValueError):
    pass


class NoNewCollection(CollectionTriggerRefused):
    """The run is healthy or never began, and has no weekend collection to hand over."""


class CollectedByHand(CollectionTriggerRefused):
    """A manual run recorded this weekend day, so no scheduled run will collect it again."""

    def __init__(self, mode, week_ending):
        self.mode, self.week_ending = mode, week_ending
        # No Brief job can be started afterwards: reruns are refused and a later
        # scheduled Daily skips, so the next step is the owner's own.
        step = {"saturday": "No automatic draft will be made for this week, so if you want a "
                            "Brief, write it yourself and import it with --independent",
                "sunday": "If this week has a Saturday draft, update your checkout to the "
                          "current main and run the Sunday recheck yourself, as described in "
                          "docs/IPR_SUNDAY_EDITORIAL_HANDOFF.md; otherwise there is nothing to "
                          "recheck"}[mode]
        super().__init__(
            "{} was collected by a Daily run started by hand, so the scheduled runs that day "
            "skip and none of them hands the week ending {} over. No Brief job starts from a "
            "manual run. {}".format(mode.capitalize(), week_ending, step))


def _instant(value, label):
    if not isinstance(value, str) or not value:
        raise CollectionTriggerRefused(label + " timestamp missing")
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CollectionTriggerRefused(label + " timestamp invalid") from exc
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise CollectionTriggerRefused(label + " timestamp lacks a timezone")
    return moment


def collection_day_of(job):
    """New York date the upstream guard computed for its success marker."""
    guard = [step for step in job["steps"] if isinstance(step, dict)
             and step.get("name") == GUARD_STEP]
    if len(guard) != 1 or guard[0].get("conclusion") != "success":
        raise CollectionTriggerRefused("upstream scheduling guard evidence unavailable")
    started = _instant(guard[0].get("started_at"), "guard start")
    completed = _instant(guard[0].get("completed_at"), "guard completion")
    first, last = started.astimezone(NY).date(), completed.astimezone(NY).date()
    if first != last or completed < started:
        # The guard straddled New York midnight: its marker date is ambiguous.
        raise CollectionTriggerRefused("upstream guard crossed New York midnight")
    return first, started


def _settled_except_gate(job, gate):
    """Every step succeeded or was skipped, and the Health gate concluded ``gate``.

    Anything else (failure, cancelled, missing or null) refuses. Step names
    must be unique and the Health gate must be present exactly once.
    """
    steps = job["steps"]
    if not steps or not all(isinstance(step, dict) and isinstance(step.get("name"), str)
                            for step in steps):
        return False
    names = [step["name"] for step in steps]
    if len(set(names)) != len(names) or names.count(HEALTH_STEP) != 1:
        return False
    for step in steps:
        expected = (gate,) if step["name"] == HEALTH_STEP else ("success", "skipped")
        if step.get("conclusion") not in expected:
            return False
    return True


def health_gate_only_failure(job):
    """Historical shape: the sole failed step of a failed job is the Health gate."""
    return _settled_except_gate(job, "failure")


def health_alert_only(job):
    """Current shape: the Health gate recorded the problems and succeeded, every
    other step succeeded or was skipped; the separate alert job failed."""
    return _settled_except_gate(job, "success")


def daily_jobs(run, jobs):
    """(update job, alert job or None) from attempt-1 evidence; refuses anything else."""
    if not isinstance(jobs, dict) or not isinstance(jobs.get("jobs"), list):
        raise CollectionTriggerRefused("upstream job evidence unavailable")
    listed = jobs["jobs"]
    if (jobs.get("total_count") != len(listed) or not 1 <= len(listed) <= 2
            or not all(isinstance(job, dict) for job in listed)):
        raise CollectionTriggerRefused("ambiguous upstream jobs")
    names = [job.get("name") for job in listed]
    if (names.count(UPDATE_JOB) != 1
            or any(name not in (UPDATE_JOB, ALERT_JOB) for name in names)
            or len(set(names)) != len(names)):
        raise CollectionTriggerRefused("ambiguous upstream jobs")
    for job in listed:
        # Evidence must be the original attempt's, never a later rerun's.
        if (type(job.get("run_id")) is not int or job["run_id"] != run["id"]
                or type(job.get("run_attempt")) is not int or job["run_attempt"] != 1):
            raise CollectionTriggerRefused("upstream job evidence is not the original attempt's")
    update = listed[names.index(UPDATE_JOB)]
    alert = listed[names.index(ALERT_JOB)] if ALERT_JOB in names else None
    if not isinstance(update.get("steps"), list):
        raise CollectionTriggerRefused("upstream daily job not successful")
    return update, alert


def daily_outcome(run, update, alert):
    """``green`` or ``health_gate_only``; refuses every other run/job combination."""
    conclusion = run["conclusion"]
    if alert is not None and alert.get("conclusion") not in ("failure", "skipped"):
        raise CollectionTriggerRefused("upstream source-health alert job did not conclude")
    if conclusion == "success":
        if update.get("conclusion") != "success" or alert is not None and \
                alert.get("conclusion") != "skipped":
            raise CollectionTriggerRefused("upstream daily job not successful")
        return "green"
    if alert is not None and alert.get("conclusion") == "failure":
        # Current shape: the site published; only the alert job failed.
        if update.get("conclusion") != "success" or not health_alert_only(update):
            raise CollectionTriggerRefused(
                "not the original successful main scheduled collection: "
                "the update job failed beside the source-health alert")
        return "health_gate_only"
    # Historical single-job shape only. A listed (skipped) alert job means the
    # current workflow, whose Health gate never fails by design: a red gate
    # there is a malfunction, not a recorded source-health alert.
    if (alert is not None or update.get("conclusion") != "failure"
            or not health_gate_only_failure(update)):
        raise CollectionTriggerRefused(
            "not the original successful main scheduled collection: "
            "a step other than the Health gate failed")
    return "health_gate_only"


def week_ending_of(mode, day):
    """ISO date of the Saturday that closes the week a weekend collection covers."""
    return (day if mode == "saturday" else day - timedelta(days=1)).isoformat()


def verify(event, jobs, *, repo, marker, now, billing_marker=None):
    """Reconfirm one original, live, scheduled weekend collection.

    The reporting day comes from the upstream run itself. Saturday unlocks the
    provisional draft for the week ending that Saturday; Sunday unlocks only
    the recheck notice for the week ending the day before. A failed run counts
    only when its sole failure is the source-health alert (the alert job, or
    historically the Health gate step) and ``billing_marker`` (the Daily's
    billing-failure date) does not name the collection day.
    """
    if not REPO.fullmatch(repo):
        raise CollectionTriggerRefused("invalid repository")
    if now.tzinfo is None or now.utcoffset() is None:
        raise CollectionTriggerRefused("timezone-aware clock required")
    if not isinstance(event, dict) or not isinstance(event.get("workflow_run"), dict):
        raise CollectionTriggerRefused("missing upstream workflow event")
    run = event["workflow_run"]
    if (run.get("name") != UPSTREAM_NAME
            or run.get("path") != UPSTREAM_PATH
            or run.get("event") not in ("schedule", "workflow_dispatch")
            or run.get("head_branch") != "main"
            or run.get("conclusion") not in ("success", "failure", "cancelled")
            or run.get("status") != "completed"
            or type(run.get("run_attempt")) is not int
            or run["run_attempt"] != 1
            or not isinstance(run.get("head_repository"), dict)
            or run["head_repository"].get("full_name") != repo
            or not isinstance(event.get("repository"), dict)
            or event["repository"].get("full_name") != repo):
        raise CollectionTriggerRefused("not the original successful main scheduled collection")
    if type(run.get("id")) is not int or run["id"] <= 0:
        raise CollectionTriggerRefused("missing upstream run id")
    if run["conclusion"] == "cancelled":
        # Five cron windows share one queue; GitHub drops a waiting run when a
        # newer one arrives, and such a run has no jobs at all.
        if (isinstance(jobs, dict) and jobs.get("jobs") == []
                and type(jobs.get("total_count")) is int and jobs["total_count"] == 0):
            raise NoNewCollection("the Daily run was cancelled while waiting in the queue and "
                                  "never started, usually because a newer run took its place")
        if run["event"] == "schedule":
            raise CollectionTriggerRefused(
                "the scheduled Daily run was cancelled after it started")
    job, alert = daily_jobs(run, jobs)
    if run["event"] == "workflow_dispatch":
        # A manual run never unlocks a draft. Once it writes the day's success
        # marker, though, every later scheduled run that day skips, so a weekend
        # collected by hand is reported instead of passing as nothing to do.
        recorded = any(isinstance(step, dict) and step.get("name") == RECORD_STEP
                       and step.get("conclusion") == "success" for step in job["steps"])
        if recorded:
            day, _ = collection_day_of(job)
            mode = MODES.get(day.weekday())
            if mode is not None:
                raise CollectedByHand(mode, week_ending_of(mode, day))
        raise NoNewCollection("the Daily run was started by hand and recorded no weekend "
                              "collection, so the scheduled runs still decide the weekend")
    outcome = daily_outcome(run, job, alert)
    health_only = outcome == "health_gate_only"
    day, guard_started = collection_day_of(job)
    mode = MODES.get(day.weekday())
    if mode is None:
        # workflow_run subscribes to the daily workflow across all weekdays.
        # Weekday collections are expected silent no-ops, NOT failed Briefs runs.
        raise NoNewCollection("upstream collection was not on a New York weekend day")
    state = {step["name"]: step.get("conclusion")
             for step in job["steps"] if isinstance(step, dict)
             and isinstance(step.get("name"), str)}
    if (state.get("Run pipeline") == "skipped"
            and state.get("Record successful run") == "skipped"):
        raise NoNewCollection("green run skipped production collection")
    if any(state.get(step) != "success" for step in REQUIRED_STEPS):
        raise CollectionTriggerRefused("upstream full collection/deployment was skipped or failed")
    if health_only and (not isinstance(billing_marker, str)
                        or billing_marker == day.isoformat()):
        raise CollectionTriggerRefused(
            "source-health alert raised and the collection day's API billing status is "
            "blocked or unknown")
    lag = now - guard_started
    if lag < timedelta(0) or lag > MAX_TRIGGER_LAG:
        raise CollectionTriggerRefused(mode.capitalize() + " collection event is stale or from the future")
    if marker != day.isoformat():
        # No Friday substitution, and no draft from a corpus that a later
        # collection has already extended: the marker must still be this run's.
        raise CollectionTriggerRefused(mode.capitalize() + " marker not fresh and complete")
    return {"mode": mode, "week_ending": week_ending_of(mode, day),
            "collection_day": day.isoformat(), "upstream_id": run["id"],
            # Disclosed in the draft with the source-liveness findings; a
            # source-health alert never reaches the editor as a green run.
            "daily_outcome": outcome}


def candidate(event):
    """Cheap no-API prefilter on the upstream run's own start, never on now."""
    run = event.get("workflow_run") if isinstance(event, dict) else None
    if not isinstance(run, dict):
        return True  # Let verify() refuse malformed events loudly.
    try:
        started = _instant(run.get("run_started_at"), "upstream start")
    except CollectionTriggerRefused:
        return True
    return started.astimezone(NY).weekday() in CANDIDATE_START_DAYS


def _read_json(url, *, token, what, limit=MAX_JSON_BYTES):
    request = Request(url, headers={"Accept": "application/vnd.github+json",
                                    "Authorization": "Bearer " + token,
                                    "User-Agent": "ipr-weekend-editorial-collector-gate"},
                      method="GET")
    try:
        with urlopen(request, timeout=15) as response:
            raw = response.read(limit + 1)
    except Exception as exc:
        raise CollectionTriggerRefused("GitHub {} read failed".format(what)) from exc
    if len(raw) > limit:
        raise CollectionTriggerRefused("oversized {}".format(what))
    try:
        return json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CollectionTriggerRefused("invalid {} JSON".format(what)) from exc


def fetch_jobs(*, repo, run_id, token):
    """The upstream run's attempt-1 jobs, never those of a later rerun."""
    if not REPO.fullmatch(repo) or type(run_id) is not int or run_id <= 0 or not token:
        raise CollectionTriggerRefused("upstream jobs cannot be authenticated")
    return _read_json(
        "https://api.github.com/repos/{}/actions/runs/{}/attempts/1/jobs?per_page=100".format(
            repo, run_id),
        token=token, what="upstream jobs")


def reservation_name(mode, week_ending):
    if mode not in MODES.values() or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(week_ending)):
        raise CollectionTriggerRefused("invalid reservation identity")
    return "ipr-weekend-{}-{}".format(mode, week_ending)


def _earlier_jobs(history, current_run_id):
    """Every job of every earlier run; an incomplete listing is refused."""
    if (not isinstance(history, dict) or not isinstance(history.get("workflow_runs"), list)
            or type(history.get("total_count")) is not int):
        raise CollectionTriggerRefused("reservation history unavailable")
    if history["total_count"] > len(history["workflow_runs"]):
        raise CollectionTriggerRefused("reservation history incomplete")
    for run in history["workflow_runs"]:
        if not isinstance(run, dict) or type(run.get("id")) is not int:
            raise CollectionTriggerRefused("reservation history unavailable")
        if run["id"] == current_run_id:
            continue
        listing = run.get("jobs")
        if (not isinstance(listing, dict) or not isinstance(listing.get("jobs"), list)
                or type(listing.get("total_count")) is not int
                or listing["total_count"] > len(listing["jobs"])):
            raise CollectionTriggerRefused("reservation history incomplete")
        yield from listing["jobs"]


def already_attempted(history, name, *, current_run_id):
    """True when an earlier run of this workflow started this week's model step.

    Any marker step that was not skipped counts, whatever its outcome, so a
    failed or cancelled attempt still reserves the week. An unevaluated or
    incomplete listing is refused rather than read as "no attempt".
    """
    for job in _earlier_jobs(history, current_run_id):
        steps = job.get("steps") if isinstance(job, dict) else None
        if not isinstance(steps, list):
            raise CollectionTriggerRefused("reservation history incomplete")
        for step in steps:
            label = step.get("name") if isinstance(step, dict) else None
            if not isinstance(label, str) or not label.startswith(ATTEMPT_STEP):
                continue
            if "${{" in label:
                raise CollectionTriggerRefused("reservation step name was not evaluated")
            if label[len(ATTEMPT_STEP):] == name and step.get("conclusion") != "skipped":
                return True
    return False


def handed_over(history, *, current_run_id):
    """True when an earlier run's Sunday notice succeeded in the history read."""
    return any(isinstance(job, dict) and job.get("name") == SUNDAY_NOTICE_JOB
               and job.get("conclusion") == "success"
               for job in _earlier_jobs(history, current_run_id))


def fetch_history(*, repo, since, token):
    """This workflow's workflow_run-event runs since a date, with every attempt's jobs."""
    if not REPO.fullmatch(repo) or not token:
        raise CollectionTriggerRefused("reservation history cannot be authenticated")
    runs = _read_json(
        "https://api.github.com/repos/{}/actions/workflows/{}/runs"
        "?event=workflow_run&per_page=100&created=%3E%3D{}".format(
            repo, HANDOFF_WORKFLOW, since.isoformat()),
        token=token, what="reservation history", limit=MAX_RUN_LIST_BYTES)
    if isinstance(runs, dict) and isinstance(runs.get("workflow_runs"), list):
        for run in runs["workflow_runs"]:
            if isinstance(run, dict) and type(run.get("id")) is int and run["id"] > 0:
                run["jobs"] = _read_json(
                    "https://api.github.com/repos/{}/actions/runs/{}/jobs"
                    "?filter=all&per_page=100".format(repo, run["id"]),
                    token=token, what="reservation history")
    return runs


def _write(path, **values):
    if path is None:
        return
    with path.open("a", encoding="utf-8") as out:
        for key, value in values.items():
            out.write("{}={}\n".format(key, value))


def main(argv=None, *, now=None, jobs_reader=fetch_jobs, history_reader=fetch_history):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--event", required=True, type=Path)
    parser.add_argument("--marker", required=True, type=Path)
    parser.add_argument("--billing-marker", type=Path,
                        help="The Daily's billing-failure date file; required to accept "
                             "a run whose only failure is the source-health alert")
    parser.add_argument("--github-output", type=Path,
                        help="Set mode=saturday|sunday|none, week_ending, collection_day, "
                             "reservation and daily_outcome=green|health_gate_only")
    args = parser.parse_args(argv)
    now = now or datetime.now(NY)
    try:
        event = json.loads(args.event.read_text(encoding="utf-8"))
        if not candidate(event):
            # Skip weekday collections without reading the Actions API.
            _write(args.github_output, mode="none")
            print("Upstream collection was not a weekend run; skipping editorial job.")
            return 0
        run = event.get("workflow_run", {}) if isinstance(event, dict) else {}
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        marker = args.marker.read_text(encoding="utf-8").strip()
        # The Daily treats an absent billing marker as normal; absent or
        # unreadable here only means "unknown", which verify() refuses for a
        # failed run and ignores for a green one.
        try:
            billing = (args.billing_marker.read_text(encoding="utf-8").strip()
                       if args.billing_marker is not None else None)
        except FileNotFoundError:
            billing = None
        jobs = jobs_reader(repo=repo, run_id=run.get("id"),
                           token=os.environ.get("GITHUB_TOKEN", ""))
        def earlier_runs(week_ending):
            """This run's id and the handoff history that can hold that week."""
            current = os.environ.get("GITHUB_RUN_ID", "")
            if not current.isdigit():
                raise CollectionTriggerRefused("current run id unavailable")
            since = datetime.fromisoformat(week_ending).date() - HISTORY_LOOKBACK
            history = history_reader(repo=repo, since=since,
                                     token=os.environ.get("GITHUB_TOKEN", ""))
            return int(current), history

        def attempted(mode, week_ending):
            """True when this week's Saturday draft step already ran."""
            current, history = earlier_runs(week_ending)
            return already_attempted(history, reservation_name(mode, week_ending),
                                     current_run_id=current)

        try:
            try:
                report = verify(event, jobs, repo=repo, marker=marker, now=now,
                                billing_marker=billing)
            except CollectedByHand as exc:
                # Saturday leaves its draft step in the history, Sunday its notice job.
                if exc.mode in RESERVED_MODES:
                    if attempted(exc.mode, exc.week_ending):
                        raise NoNewCollection(
                            "a scheduled run already started this week's draft, and the later "
                            "run by hand changes nothing") from exc
                else:
                    current, history = earlier_runs(exc.week_ending)
                    if handed_over(history, current_run_id=current):
                        raise NoNewCollection(
                            "a scheduled run already handed this Sunday over, and the later run "
                            "by hand changes nothing") from exc
                raise
        except NoNewCollection as exc:
            _write(args.github_output, mode="none")
            print("::notice title=No new weekend collection::Nothing to hand over: {}. No Brief "
                  "job runs from this handoff.".format(exc))
            return 0
        name = reservation_name(report["mode"], report["week_ending"])
        if report["mode"] in RESERVED_MODES and attempted(
                report["mode"], report["week_ending"]):
            raise CollectionTriggerRefused(
                "this week's Saturday draft was already attempted; it is never "
                "regenerated automatically")
    except (OSError, ValueError, TypeError) as exc:
        parser.exit(2, "Weekend collector handoff HELD: {}\n".format(exc))
    _write(args.github_output, mode=report["mode"], week_ending=report["week_ending"],
           collection_day=report["collection_day"], reservation=name,
           daily_outcome=report["daily_outcome"])
    print("Validated {} production collection for {} (week ending {}).".format(
        report["mode"], report["collection_day"], report["week_ending"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
