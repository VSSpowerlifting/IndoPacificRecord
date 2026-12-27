"""Aggregate spend enforcement for the 5 December 2026 budgets (shared Daily lane).

The founder's directive (DECISION_LOG 2026-12-05) adds two ceilings above the
per-run caps: $25 one-time and $25 a month above the 4 December baseline, split
by the allocation table in ``config/spend_aggregates.json``. The per-run caps in
``config/philippines_daily_policy.json`` and ``processing.daily_intake`` are
unchanged and still bound every call. This module only decides, before a paid
shared Daily run, which aggregate the run draws on, refuses the run when that
row or aggregate cannot cover the run's configured per-run cap, and records the
run in a small append-only private ledger.

Ledger. ``IPR_SPEND_LEDGER`` names a JSON file the private processing workflow
reads from and commits back to ``state/shared-daily`` (``spend/aggregates.json``)
together with the family's queue. It is the first durable cost receipt of the
shared Daily lane: the per-run ``.usage.json`` record has so far lived only in
30-day workflow artifacts. Entries are appended, never edited or removed:

* ``reserve``: written before ``process()`` runs, for the full draw;
* ``settle``: written after the queue write, carrying the run's own
  ``analysis.usage.build_run_record`` estimate (never recomputed here).

A run that crashes between the two keeps its full reservation (conservative).
The processor never creates a ledger: the workflow initialises an empty one only
when the state tree proves the file absent, so a failed read cannot reset spend.

Attribution (documented in the PR and the config; one row per run, no spill):

* scheduled run (collector fired by ``schedule``, first attempt) of a family
  active on 4 December: baseline, draws nothing. A per-run cap raised above its
  baseline value draws the difference from a ``cap_increase`` row; there is
  none, so such a run refuses until a reviewed PR allocates one;
* scheduled run of a family not in the baseline (Korea DAPA): ``new_lane``;
* dispatched run (``workflow_dispatch``, a manually dispatched collector, a
  local or unknown invocation): ``dispatch``;
* re-run of a scheduled run (any attempt after the first): ``rerun``.

For ``dispatch`` and ``rerun`` the row is the first configured row that names
the family and the use (the family's one-time recovery/backlog row comes before
``extra_unscheduled_runs``). ``IPR_SPEND_ALLOCATION`` may name another matching
row explicitly. If the chosen row cannot cover the run, the run refuses; it never
falls through to another row, and the unallocated reserve is never drawn
automatically. Attempt-grant retries processed inside a scheduled run stay
baseline (the run's cap is unchanged); their identities are recorded on the
settle entry for audit, and a grant retry in a dispatched run draws as that run.

Charge. A settled run is charged its recorded estimate above the part of its cap
that the baseline covers; an unsettled run, or one with unpriced models, is
charged its full reservation. Monthly totals are a UTC-month filter over the
entries; nothing is reset.

Not enforced here (reported only): Vietnam MPS/VPCP recovery, whose VPCP calls
stay bounded by the durable VPCP run/day/month checkpoint, and dispatched public
``daily_update`` runs, whose ``llm_usage.jsonl`` records lack the trigger event.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path

from core.daily_sources import SOURCES
from processing.daily_intake import IntakeHold, need

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config/spend_aggregates.json"
CONFIG_SCHEMA = "ipr-spend-aggregates/1"
LEDGER_SCHEMA = "ipr-spend-aggregate-ledger/1"
DECISION = ("DECISION_LOG.md#2026-12-05--founder-5-december-directive--approvals-"
            "spending-retries-and-staged-activation")
AGGREGATES = ("one_time", "monthly")
# Founder-reserved: the aggregates themselves can only be lowered by code review.
MAX_CEILING_USD = 25.0
USES = ("dispatch", "rerun", "new_lane", "cap_increase")
EPS = 1e-9
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
_MONTH = re.compile(r"\d{4}-\d{2}\Z")
_RUN = re.compile(r"(?:\d+-\d+|local)\Z")
_ALLOCATION_FIELDS = {"id", "decision_row", "aggregate", "usd", "families", "uses"}


def _usd(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def config_digest(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True, separators=(",", ":"))
                          .encode()).hexdigest()


def load_config(path=CONFIG_PATH):
    """The reviewed aggregates, baseline and allocation rows, validated."""
    try:
        c = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        raise IntakeHold("spend_aggregates_config_invalid")
    need(type(c) is dict and set(c) == {"schema", "decision", "effective_from",
                                        "ceilings_usd", "baseline", "allocations"}
         and c["schema"] == CONFIG_SCHEMA and c["decision"] == DECISION
         and type(c["effective_from"]) is str and bool(_DATE.fullmatch(c["effective_from"])),
         "spend_aggregates_config_invalid")
    ceilings = c["ceilings_usd"]
    need(type(ceilings) is dict and set(ceilings) == set(AGGREGATES)
         and all(_usd(ceilings[a]) and 0 < ceilings[a] <= MAX_CEILING_USD for a in AGGREGATES),
         "spend_aggregates_config_invalid")
    b = c["baseline"]
    caps = b.get("shared_daily_max_cost_usd_per_run") if type(b) is dict else None
    need(type(b) is dict and set(b) == {"as_of", "policy_commit",
                                        "shared_daily_max_cost_usd_per_run", "vpcp"}
         and type(b["as_of"]) is str and bool(_DATE.fullmatch(b["as_of"]))
         and type(b["policy_commit"]) is str and bool(re.fullmatch(r"[a-f0-9]{40}", b["policy_commit"]))
         and type(caps) is dict and caps and all(f in SOURCES and _usd(v) and v > 0
                                                for f, v in caps.items())
         and type(b["vpcp"]) is dict and set(b["vpcp"]) == {
             "max_cost_usd_per_run", "max_cost_usd_per_day", "max_cost_usd_per_month"}
         and all(_usd(v) for v in b["vpcp"].values()), "spend_aggregates_config_invalid")
    rows = c["allocations"]
    need(type(rows) is list and rows, "spend_aggregates_config_invalid")
    seen = set()
    totals = dict.fromkeys(AGGREGATES, 0.0)
    for row in rows:
        need(type(row) is dict and _ALLOCATION_FIELDS <= set(row) <= _ALLOCATION_FIELDS | {"reported_only"}
             and type(row["id"]) is str and bool(re.fullmatch(r"[a-z0-9_]{1,64}", row["id"]))
             and row["id"] not in seen
             and type(row["decision_row"]) is str and bool(row["decision_row"].strip())
             and row["aggregate"] in AGGREGATES and _usd(row["usd"])
             and type(row["families"]) is list
             and all(f == "*" or f in SOURCES for f in row["families"])
             and len(set(row["families"])) == len(row["families"])
             and type(row["uses"]) is list and all(u in USES for u in row["uses"])
             and len(set(row["uses"])) == len(row["uses"])
             and bool(row["families"]) == bool(row["uses"])
             and ("reported_only" not in row
                  or (type(row["reported_only"]) is str and not row["uses"])),
             "spend_aggregates_config_invalid")
        seen.add(row["id"])
        totals[row["aggregate"]] += row["usd"]
    # Every dollar of each aggregate is declared: the rows (reserve included)
    # sum exactly to the ceiling.
    need(all(abs(totals[a] - ceilings[a]) < 1e-6 for a in AGGREGATES),
         "spend_aggregates_allocation_total_mismatch")
    return c


def run_context(environ):
    """What the run itself records about how it was started.

    ``IPR_RUN_TRIGGER`` is ``<collector event>:<collector run attempt>``, set by
    the private processing workflow from ``github.event.workflow_run``. Before
    that workflow sets it, a first-attempt ``workflow_run`` is read as scheduled.
    Anything unknown is read as dispatched: it is never free.
    """
    event = environ.get("GITHUB_EVENT_NAME") or ""
    attempt = environ.get("GITHUB_RUN_ATTEMPT") or ""
    run_id = environ.get("GITHUB_RUN_ID") or ""
    trigger = environ.get("IPR_RUN_TRIGGER") or ""
    if event == "workflow_run":
        if trigger:
            if trigger == "schedule:1" and attempt == "1":
                use = "scheduled"
            elif trigger.startswith("schedule:") or attempt != "1":
                use = "rerun"
            else:
                use = "dispatch"
        else:
            use = "scheduled" if attempt == "1" else "rerun"
    else:
        use = "dispatch"
    run = run_id + "-" + attempt if run_id.isdigit() and attempt.isdigit() else "local"
    return {"run": run, "use": use, "event": event or "local", "trigger": trigger or None,
            "allocation": environ.get("IPR_SPEND_ALLOCATION") or None}


def from_environ(environ):
    """(ledger path or None, run context) for the pipeline CLI."""
    return environ.get("IPR_SPEND_LEDGER") or None, run_context(environ)


def attribute(config, family, cap, context):
    """(aggregate, allocation row or None, draw) for one run of ``family``.

    Raises before any model call when no row may pay for the run.
    """
    need(_usd(cap) and cap > 0 and context.get("use") in ("scheduled", "dispatch", "rerun"),
         "spend_aggregate_context_invalid")
    baseline = config["baseline"]["shared_daily_max_cost_usd_per_run"]
    use, draw = context["use"], float(cap)
    if use == "scheduled":
        if family in baseline:
            draw = cap - baseline[family]
            if draw <= EPS:
                return "baseline", None, 0.0
            use = "cap_increase"
        else:
            use = "new_lane"
    rows = [r for r in config["allocations"]
            if use in r["uses"] and ("*" in r["families"] or family in r["families"])]
    if context.get("allocation"):
        rows = [r for r in rows if r["id"] == context["allocation"]]
    need(bool(rows), "spend_aggregate_no_allocation")
    row = rows[0]
    return row["aggregate"], row, round(draw, 6)


def load_ledger(path):
    """The private ledger, validated. A missing file refuses; nothing is created."""
    p = Path(path)
    need(p.is_file(), "spend_ledger_missing")
    try:
        ledger = json.loads(p.read_text())
    except (OSError, ValueError):
        raise IntakeHold("spend_ledger_invalid")
    need(type(ledger) is dict and set(ledger) == {"schema", "entries"}
         and ledger["schema"] == LEDGER_SCHEMA and type(ledger["entries"]) is list,
         "spend_ledger_invalid")
    reserves, settled = {}, set()
    for e in ledger["entries"]:
        need(type(e) is dict and e.get("kind") in ("reserve", "settle")
             and type(e.get("id")) is str and bool(e["id"])
             and type(e.get("recorded_at")) is str, "spend_ledger_invalid")
        if e["kind"] == "reserve":
            need(set(e) == {"kind", "id", "recorded_at", "month", "run", "family", "use",
                            "event", "trigger", "aggregate", "allocation", "reserved_usd",
                            "per_run_cap_usd", "config_sha256"}
                 and e["id"] not in reserves and bool(_MONTH.fullmatch(str(e["month"])))
                 and bool(_RUN.fullmatch(str(e["run"])))
                 and e["use"] in ("scheduled", "dispatch", "rerun")
                 and type(e["event"]) is str and (e["trigger"] is None or type(e["trigger"]) is str)
                 and e["family"] in SOURCES
                 and e["aggregate"] in AGGREGATES + ("baseline",)
                 and (e["allocation"] is None) == (e["aggregate"] == "baseline")
                 and _usd(e["reserved_usd"]) and _usd(e["per_run_cap_usd"])
                 and e["reserved_usd"] <= e["per_run_cap_usd"] + EPS, "spend_ledger_invalid")
            reserves[e["id"]] = e
        else:
            need(set(e) == {"kind", "id", "recorded_at", "recorded_usd", "unpriced_models",
                            "model_calls", "grant_identities"}
                 and e["id"] in reserves and e["id"] not in settled
                 and _usd(e["recorded_usd"]) and type(e["unpriced_models"]) is list
                 and type(e["model_calls"]) is int and e["model_calls"] >= 0
                 and type(e["grant_identities"]) is list, "spend_ledger_invalid")
            settled.add(e["id"])
    return ledger


def charges(ledger):
    """reservation id -> (reserve entry, charged USD, recorded USD or None)."""
    settles = {e["id"]: e for e in ledger["entries"] if e["kind"] == "settle"}
    out = {}
    for e in ledger["entries"]:
        if e["kind"] != "reserve":
            continue
        s = settles.get(e["id"])
        recorded = s["recorded_usd"] if s else None
        if e["aggregate"] == "baseline":
            charged = 0.0
        elif s is None or s["unpriced_models"]:
            charged = e["reserved_usd"]
        else:
            # The part of the cap the baseline already covers is not drawn.
            covered = e["per_run_cap_usd"] - e["reserved_usd"]
            charged = max(0.0, s["recorded_usd"] - covered)
        out[e["id"]] = (e, charged, recorded)
    return out


def spent(config, ledger, month):
    """Charged USD per aggregate and per allocation row; monthly rows for ``month``."""
    totals = dict.fromkeys(AGGREGATES, 0.0)
    rows = {r["id"]: 0.0 for r in config["allocations"]}
    for e, charged, _ in charges(ledger).values():
        if e["aggregate"] == "baseline" or (e["aggregate"] == "monthly" and e["month"] != month):
            continue
        totals[e["aggregate"]] += charged
        if e["allocation"] in rows:
            rows[e["allocation"]] += charged
    return totals, rows


def _write(path, before, ledger):
    # Append-only by construction: every earlier entry is kept byte-equal.
    raw_before = [json.dumps(e, sort_keys=True) for e in before]
    need([json.dumps(e, sort_keys=True) for e in ledger["entries"][:len(before)]] == raw_before,
         "spend_ledger_append_only")
    p = Path(path)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(ledger, sort_keys=True, indent=1) + "\n")
    tmp.replace(p)


def _now(now):
    return now or datetime.now(timezone.utc)


def reserve(ledger_path, *, family, cap, context, config=None, now=None):
    """Before any model call: refuse, or append a reservation and return it.

    A baseline run with no ledger configured proceeds unrecorded (the private
    workflow before it passes ``IPR_SPEND_LEDGER``); any run that draws on an
    aggregate refuses without a ledger.
    """
    config = config or load_config()
    aggregate, row, draw = attribute(config, family, cap, context)
    if ledger_path is None:
        need(aggregate == "baseline", "spend_ledger_required")
        return None
    ledger = load_ledger(ledger_path)
    before = list(ledger["entries"])
    t = _now(now)
    month = t.strftime("%Y-%m")
    if aggregate != "baseline":
        need(t.date().isoformat() >= config["effective_from"], "spend_aggregate_not_effective")
        totals, rows = spent(config, ledger, month)
        need(row["usd"] - rows[row["id"]] + EPS >= draw, "spend_allocation_exhausted")
        need(config["ceilings_usd"][aggregate] - totals[aggregate] + EPS >= draw,
             "spend_aggregate_exhausted")
    entry = {"kind": "reserve", "id": "%s:%s:%d" % (context["run"], family, len(before)),
             "recorded_at": t.isoformat(), "month": month, "run": context["run"],
             "family": family, "use": context["use"], "event": context["event"],
             "trigger": context["trigger"], "aggregate": aggregate,
             "allocation": row["id"] if row else None, "reserved_usd": draw,
             "per_run_cap_usd": float(cap), "config_sha256": config_digest(config)}
    ledger["entries"].append(entry)
    _write(ledger_path, before, ledger)
    return entry


def settle(ledger_path, reservation, usage, *, grant_identities=(), now=None):
    """Append the run's recorded estimate. ``usage`` is build_run_record's output,
    or [] when no Analyzer was constructed (no model call was possible)."""
    if reservation is None:
        return None
    ledger = load_ledger(ledger_path)
    before = list(ledger["entries"])
    need(any(e["kind"] == "reserve" and e["id"] == reservation["id"] for e in before),
         "spend_ledger_reservation_missing")
    if type(usage) is dict:
        # A usage record without a usable estimate is charged in full.
        recorded = usage.get("estimated_cost_usd")
    else:
        need(not usage, "spend_usage_record_invalid")
        usage, recorded = {}, 0.0
    entry = {"kind": "settle", "id": reservation["id"], "recorded_at": _now(now).isoformat(),
             "recorded_usd": float(recorded) if _usd(recorded) else 0.0,
             "unpriced_models": sorted(usage.get("unpriced_models") or [])
                                or ([] if _usd(recorded) else ["estimate_missing"]),
             "model_calls": int(usage.get("calls", 0) or 0),
             "grant_identities": sorted(grant_identities)}
    ledger["entries"].append(entry)
    _write(ledger_path, before, ledger)
    return entry


def empty_ledger():
    return {"schema": LEDGER_SCHEMA, "entries": []}
