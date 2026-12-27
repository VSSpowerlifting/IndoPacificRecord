"""Carry source-liveness deficiencies into the weekend Brief, never conceal them.

A Daily can collect, commit and deploy successfully while one of its sources
has gone quiet or failed; the weekend trigger accepts such a run when its only
failure is the source-health alert (the Daily's separate alert job, or in
historical runs the Health gate step). Three things stay distinct:

  * collection and publication succeeded (the triggering Daily's outcome);
  * a specific source is deficient (this module's findings);
  * the week is research-ready (the editor's and owner's judgement).

``evaluate`` in ``scripts.check_source_liveness`` is the one implementation of
the liveness rules; this module only maps its findings to desks and renders
each deficient source as a fixed machine reason. A reason is built from the
source's name, slug, state, failure class and dates only (its last stored item
observation, its last successful governed run, and a failed latest run), never
from run-log detail, so the same list can enter the model's coverage gaps and
the owner packet verbatim.

Deficient means: any verdict other than HEALTHY, or a HEALTHY verdict whose
latest governed run failed. The latter is how a failed shared-output fetch
appears in the corpus (pipeline records ``fetch_failure`` with "no signed
envelope delivered this run" for that family), so the family is named even
though one missed day is still inside its silence threshold.

Fail closed means never implying completeness. When liveness cannot be
determined (checker error, missing database, unreadable or invalid record, or
a source-health alert this offline check cannot explain) the record says
``unknown`` and every desk receives a fixed "liveness UNKNOWN" coverage gap and
packet disclosure. Offline: a scratch read of the checked-out database plus
tracked configuration; no network, no model, no email. Only a failure to write
the record at all exits 2 with ``HOLD_CODE``.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date
from pathlib import Path

SCHEMA = "ipr-weekend-source-liveness/2"
HOLD_CODE = "source_liveness_unavailable"
UNASSIGNED = "unassigned"
NOT_EVIDENCE = "absence of items is not evidence of a quiet week"

DAILY_OUTCOMES = {
    "green": ("TRIGGERING DAILY: green (every step succeeded; the Health gate found no "
              "source-health problem)"),
    "health_gate_only": (
        "TRIGGERING DAILY: source-health alert only (collection, commit and deploy "
        "succeeded; the Health gate found a source-health problem)"),
    "none": "TRIGGERING DAILY: none (scheduled or manual Sunday run; no Daily trigger verified)",
}

DISCLOSURE_HEADING = (
    "COLLECTION AND SOURCE HEALTH (collection success is not research readiness):")

#: Why liveness is unknown. Fixed text only; no exception message is copied.
UNKNOWN_CODES = {
    "checker_error": "the liveness check could not run at the corpus commit",
    "database_missing": "the corpus database was not found",
    "no_sources_judged": "no active source was judged",
    "invalid_finding": "a liveness finding failed validation",
    "payload_unreadable": "the liveness record was missing or unreadable at drafting",
    "payload_invalid": "the liveness record failed validation at drafting",
    "health_gate_unexplained": (
        "the triggering Daily's source-health alert has a cause this offline check "
        "does not reconstruct"),
}

#: The only problems ``check_source_liveness.load_acceptances`` reports.
ACCEPTANCE_PROBLEMS = (
    "acceptances unreadable; nothing accepted",
    "acceptances malformed; nothing accepted",
)

LATEST_RUN_FAILED = "LATEST_RUN_FAILED"
_STATES = ("UNHEALTHY", "ACCEPTED_ACCESS_GAP", "PAUSED", "INERT", "QUIET_VERIFIED",
           LATEST_RUN_FAILED)
#: The governed status a missing shared-output envelope records (pipeline.py).
_FETCH_FAILURE = "fetch_failure"

_SLUG = re.compile(r"[a-z0-9_]{1,80}\Z")
_DESK = re.compile(r"[a-z0-9-]{1,40}\Z")
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
_CLASS = re.compile(r"[a-z_]{1,40}\Z")
_KEYS = {"desk", "slug", "name", "state", "failure_class", "last_seen",
         "last_good_run", "latest_failed_run", "latest_failed_status", "reason"}
_FIELDS = ("slug", "state", "failure_class", "last_seen", "last_good_run",
           "latest_failed_run", "latest_failed_status")


class SourceLivenessUnavailable(ValueError):
    """The liveness record cannot be established; ``code`` says why."""

    def __init__(self, code, detail=""):
        if code not in UNKNOWN_CODES:
            code = "invalid_finding"
        super().__init__(detail or UNKNOWN_CODES[code])
        self.code = code


def _name(value):
    text = " ".join(str(value or "").split())[:120]
    if not text:
        raise SourceLivenessUnavailable("invalid_finding", "source without a display name")
    return text


def _day_or_none(value):
    """A stored date as YYYY-MM-DD, or None; anything else is invalid."""
    if value is None:
        return None
    text = str(value)[:10]
    if not _DAY.fullmatch(text):
        raise SourceLivenessUnavailable("invalid_finding", "invalid date")
    return text


def reason(*, name, slug, state, failure_class, last_seen, last_good_run,
           latest_failed_run, latest_failed_status):
    """The fixed machine reason for one deficient source."""
    who = "source {} [{}]".format(name, slug)
    good = "last good date: stored item observed {}, successful run {}".format(
        last_seen or "never", last_good_run or "none recorded")
    failed = ("latest run {} failed ({})".format(latest_failed_run, latest_failed_status)
              if latest_failed_run else "")
    if state == "UNHEALTHY":
        return "{} UNHEALTHY (stage {}){}; {}: {}".format(
            who, failure_class or "unclassified", "; " + failed if failed else "",
            good, NOT_EVIDENCE)
    if state == LATEST_RUN_FAILED:
        if not failed:
            raise SourceLivenessUnavailable("invalid_finding", "failed run without a date")
        return "{} {}, within its silence threshold; {}: that run's items may be missing; {}".format(
            who, failed, good, NOT_EVIDENCE)
    if state == "ACCEPTED_ACCESS_GAP":
        return "{} has an owner-accepted access gap; {}: {}".format(who, good, NOT_EVIDENCE)
    if state == "PAUSED":
        return "{} is paused by owner decision; {}: {}".format(who, good, NOT_EVIDENCE)
    if state == "INERT":
        return "{} is not collecting (inert); {}: {}".format(who, good, NOT_EVIDENCE)
    if state == "QUIET_VERIFIED":
        return ("{} is verified quiet upstream from listing evidence; {}: quiet is "
                "listing-verified, not reviewed content").format(who, good)
    raise SourceLivenessUnavailable("invalid_finding", "unrecognized liveness state")


def desks_by_source(registry=None):
    from scripts.check_source_liveness import UNLISTED_SOURCE_DESKS
    if registry is None:
        from core.desk_registry import load_registry
        registry = load_registry()
    mapping = {}
    for desk in registry:
        for source in desk.sources:
            mapping.setdefault(source.slug, []).append(desk.slug)
    for slug, desk in UNLISTED_SOURCE_DESKS.items():
        mapping.setdefault(slug, [desk])
    return mapping


def registry_desks(registry=None):
    if registry is None:
        from core.desk_registry import load_registry
        registry = load_registry()
    return sorted({desk.slug for desk in registry})


def _entry(finding):
    """The disclosed fields of one finding, or None when it is not deficient."""
    verdict = finding.verdict
    runs = getattr(finding, "runs", None)
    failed_run = bool(runs is not None and runs.latest_failure)
    state = verdict.state
    if state == "HEALTHY":
        if not failed_run:
            return None
        state = LATEST_RUN_FAILED
    entry = {"slug": finding.slug, "name": _name(finding.name), "state": state,
             "failure_class": verdict.failure_class if state == "UNHEALTHY" else None,
             "last_seen": _day_or_none(finding.last_seen),
             "last_good_run": _day_or_none(runs.last_healthy) if runs is not None else None,
             "latest_failed_run": _day_or_none(runs.latest_date) if failed_run else None,
             "latest_failed_status": runs.latest_status if failed_run else None}
    if failed_run and entry["latest_failed_run"] is None:
        raise SourceLivenessUnavailable("invalid_finding", "failed run without a date")
    _check_fields(entry)
    entry["reason"] = reason(**entry)
    return entry


def gaps(findings, desk_map):
    """Every deficient finding, one entry per desk, in a stable order."""
    out = []
    for finding in findings:
        entry = _entry(finding)
        if entry is None:
            continue
        # A source no desk claims is disclosed, never dropped.
        for desk in desk_map.get(finding.slug) or [UNASSIGNED]:
            out.append({"desk": desk, **entry})
    return sorted(out, key=lambda e: (e["desk"], e["slug"]))


def _check_fields(entry):
    if not isinstance(entry["slug"], str) or not _SLUG.fullmatch(entry["slug"]):
        raise SourceLivenessUnavailable("invalid_finding", "invalid source slug")
    if entry["state"] not in _STATES:
        raise SourceLivenessUnavailable("invalid_finding", "unrecognized liveness state")
    cls = entry["failure_class"]
    if cls is not None and (not isinstance(cls, str) or not _CLASS.fullmatch(cls)):
        raise SourceLivenessUnavailable("invalid_finding", "invalid failure class")
    if cls is not None and entry["state"] != "UNHEALTHY":
        raise SourceLivenessUnavailable("invalid_finding", "failure class outside UNHEALTHY")
    for key in ("last_seen", "last_good_run", "latest_failed_run"):
        value = entry[key]
        if value is not None and (not isinstance(value, str) or not _DAY.fullmatch(value)):
            raise SourceLivenessUnavailable("invalid_finding", "invalid " + key)
    status = entry["latest_failed_status"]
    if (status is None) != (entry["latest_failed_run"] is None):
        raise SourceLivenessUnavailable("invalid_finding", "failed run without a status")
    if status is not None and (not isinstance(status, str) or not _CLASS.fullmatch(status)):
        raise SourceLivenessUnavailable("invalid_finding", "invalid failed run status")
    if entry["state"] == LATEST_RUN_FAILED and status is None:
        raise SourceLivenessUnavailable("invalid_finding", "failed run without a status")


def compute(db_path, today, *, max_silent=7, registry=None, evaluate=None):
    """The determined payload as of ``today``; raises SourceLivenessUnavailable."""
    if evaluate is None:
        from scripts.check_source_liveness import evaluate
    if not Path(db_path).is_file():
        raise SourceLivenessUnavailable("database_missing")
    try:
        findings, problem = evaluate(Path(db_path), today, max_silent)
    except SourceLivenessUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001 - disclosed as unknown, never silent
        raise SourceLivenessUnavailable("checker_error", type(exc).__name__)
    if not findings:
        raise SourceLivenessUnavailable("no_sources_judged")
    if problem is not None and problem not in ACCEPTANCE_PROBLEMS:
        raise SourceLivenessUnavailable("invalid_finding", "unrecognized acceptance problem")
    return {"schema": SCHEMA, "as_of": today.isoformat(), "status": "determined",
            "max_silent_days": max_silent,
            "sources_judged": len(findings),
            "acceptance_problem": problem,
            "gaps": gaps(findings, desks_by_source(registry))}


def unknown_payload(as_of, code):
    if code not in UNKNOWN_CODES:
        code = "checker_error"
    return {"schema": SCHEMA, "as_of": as_of, "status": "unknown", "unknown_code": code}


def _unknown(as_of, code):
    return {"as_of": as_of, "status": "unknown", "unknown_code": code,
            "acceptance_problem": None, "gaps": []}


def load(path, *, as_of):
    """The liveness record for exactly ``as_of``; never raises.

    Each reason is rebuilt from its fields and must match, so a tampered or
    free-text reason cannot reach the model or the owner packet. A missing,
    unreadable, wrong-day or invalid record becomes ``unknown`` and is
    disclosed as such: it never passes as complete.
    """
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _unknown(as_of, "payload_unreadable")
    try:
        return _validated(payload, as_of)
    except SourceLivenessUnavailable:
        return _unknown(as_of, "payload_invalid")


def _validated(payload, as_of):
    if (not isinstance(payload, dict) or payload.get("schema") != SCHEMA
            or payload.get("as_of") != as_of):
        raise SourceLivenessUnavailable("payload_invalid")
    if payload.get("status") == "unknown":
        if set(payload) != {"schema", "as_of", "status", "unknown_code"} \
                or payload["unknown_code"] not in UNKNOWN_CODES:
            raise SourceLivenessUnavailable("payload_invalid")
        return _unknown(as_of, payload["unknown_code"])
    if (payload.get("status") != "determined"
            or set(payload) != {"schema", "as_of", "status", "max_silent_days",
                                "sources_judged", "acceptance_problem", "gaps"}
            or type(payload["sources_judged"]) is not int
            or payload["sources_judged"] < 1
            or (payload["acceptance_problem"] is not None
                and payload["acceptance_problem"] not in ACCEPTANCE_PROBLEMS)
            or not isinstance(payload["gaps"], list)):
        raise SourceLivenessUnavailable("payload_invalid")
    out = []
    for entry in payload["gaps"]:
        if not isinstance(entry, dict) or set(entry) != _KEYS:
            raise SourceLivenessUnavailable("payload_invalid")
        if not isinstance(entry["desk"], str) or not _DESK.fullmatch(entry["desk"]):
            raise SourceLivenessUnavailable("payload_invalid")
        _check_fields(entry)
        if not isinstance(entry["name"], str) or entry["name"] != _name(entry["name"]):
            raise SourceLivenessUnavailable("payload_invalid")
        if entry["reason"] != reason(name=entry["name"], **{k: entry[k] for k in _FIELDS}):
            raise SourceLivenessUnavailable("payload_invalid")
        out.append(dict(entry))
    if out != sorted(out, key=lambda e: (e["desk"], e["slug"])):
        raise SourceLivenessUnavailable("payload_invalid")
    return {"as_of": as_of, "status": "determined", "unknown_code": None,
            "acceptance_problem": payload["acceptance_problem"], "gaps": out}


def shared_fetch_slugs():
    """Source slugs whose envelope the Daily's shared-output fetch delivers.

    A failed fetch of one of these is counted by the Health gate; a failed
    run of any other source inside its threshold never turns the gate red.
    """
    from core.collection.global_times_handoff import SOURCE_SLUG as GLOBAL_TIMES
    from core.daily_sources import SOURCES
    return frozenset(SOURCES) | {GLOBAL_TIMES}


def explains_red(entry, fetched):
    """True when this finding alone would turn the Daily's Health gate red."""
    return entry["state"] == "UNHEALTHY" or (
        entry["state"] == LATEST_RUN_FAILED
        and entry["latest_failed_status"] == _FETCH_FAILURE
        and entry["slug"] in fetched)


def unknown_code(liveness, daily_outcome, *, fetched=None):
    """Why completeness cannot be established, or None when it was determined.

    A red Health gate with no UNHEALTHY source and no failed shared-output
    fetch has a cause this check does not reconstruct (for example a checker
    error, a links-file fetch, or a threshold judged on a different calendar
    day), so it is unknown too. An unrelated failed run (say a scraper's
    adapter_error inside its threshold) cannot have caused the red and never
    explains it away.
    """
    if liveness["status"] != "determined":
        return liveness["unknown_code"]
    if daily_outcome == "health_gate_only":
        fetched = shared_fetch_slugs() if fetched is None else fetched
        if not any(explains_red(e, fetched) for e in liveness["gaps"]):
            return "health_gate_unexplained"
    return None


def unknown_reason(as_of, code):
    return ("source liveness UNKNOWN as of {} ({}): completeness of this desk's sources "
            "is not established; {}").format(as_of, UNKNOWN_CODES[code], NOT_EVIDENCE)


def coverage_entries(liveness, *, daily_outcome, desks=None):
    """Per-desk writer coverage gaps carrying the packet's fixed reasons.

    Empty only when liveness was determined and no source is deficient.
    """
    entries = [{"desk": e["desk"], "status": "source " + e["state"].lower(),
                "reason": e["reason"]} for e in liveness["gaps"]]
    code = unknown_code(liveness, daily_outcome)
    if code is not None:
        text = unknown_reason(liveness["as_of"], code)
        entries.extend({"desk": desk, "status": "source liveness_unknown", "reason": text}
                       for desk in (registry_desks() if desks is None else desks))
    return entries


def disclosure_lines(liveness, *, daily_outcome):
    """The owner/editor block; the reasons are the writer's, verbatim.

    No blank line inside: the owner preview copies the block up to the first.
    """
    if daily_outcome not in DAILY_OUTCOMES:
        raise SourceLivenessUnavailable("invalid_finding", "unknown triggering Daily outcome")
    as_of = liveness["as_of"]
    code = unknown_code(liveness, daily_outcome)
    lines = [DISCLOSURE_HEADING,
             "COLLECTION AND PUBLICATION: " + DAILY_OUTCOMES[daily_outcome]]
    if liveness["status"] != "determined":
        lines.append("SOURCE DEFICIENCIES: liveness UNKNOWN as of {} ({}); completeness is "
                     "NOT established for any desk".format(as_of, UNKNOWN_CODES[code]))
    else:
        gaps_ = liveness["gaps"]
        lines.append("SOURCE DEFICIENCIES AS OF {} (offline at the corpus commit; {} "
                     "source(s) deficient):".format(as_of, len({e["slug"] for e in gaps_})))
        if gaps_:
            lines.extend("- {}: {}".format(e["desk"], e["reason"]) for e in gaps_)
        else:
            lines.append("- none found: every active source HEALTHY, no failed latest run")
        if liveness["acceptance_problem"]:
            lines.append("- access-gap acceptances: " + liveness["acceptance_problem"])
        if code is not None:
            lines.append("- liveness UNKNOWN: {}; completeness is NOT established for any "
                         "desk; read the Daily run log before approval".format(
                             UNKNOWN_CODES[code]))
        elif daily_outcome == "health_gate_only":
            lines.append("- any other Health gate cause is not reconstructed here; read the "
                         "Daily run log before approval")
    deficient = code is not None or bool(liveness["gaps"])
    lines.append("RESEARCH READINESS: " + (
        "NOT established: source evidence is incomplete or its completeness unknown "
        "(above); the editor decides whether this week supports a Brief" if deficient else
        "not assessed by automation; the editor decides whether this week supports a Brief"))
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path)
    parser.add_argument("--today", required=True,
                        help="the verified collection day (YYYY-MM-DD)")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--daily-outcome", required=True, choices=sorted(DAILY_OUTCOMES))
    args = parser.parse_args(argv)
    if not _DAY.fullmatch(args.today):
        parser.exit(2, "HELD {}: invalid collection day\n".format(HOLD_CODE))
    try:
        today = date.fromisoformat(args.today)
    except ValueError:
        parser.exit(2, "HELD {}: invalid collection day\n".format(HOLD_CODE))
    try:
        if args.db is None:
            from config import DB_PATH
            from core.corpus_store import ensure
            args.db = Path(DB_PATH)
            ensure(args.db)
        payload = compute(args.db, today)
        _validated(payload, args.today)
    except SourceLivenessUnavailable as exc:
        payload = unknown_payload(args.today, "invalid_finding"
                                  if exc.code == "payload_invalid" else exc.code)
    except Exception:  # noqa: BLE001 - disclosed as unknown, never silent
        payload = unknown_payload(args.today, "checker_error")
    try:
        lines = disclosure_lines(_validated(payload, args.today),
                                 daily_outcome=args.daily_outcome)
        with os.fdopen(os.open(str(args.out), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
                       "w", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    except Exception as exc:  # noqa: BLE001 - no record at all is the only hold
        print("HELD {}: {}".format(HOLD_CODE, type(exc).__name__), file=sys.stderr)
        return 2
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
