#!/usr/bin/env python3
"""Read-only report: spend to date against the 5 December aggregates.

Usage:
  spend_aggregate_report.py --ledger PATH [--vpcp-spend PATH] [--month YYYY-MM] [--json]

``--ledger`` is the private shared Daily ledger (``spend/aggregates.json`` on
``state/shared-daily`` in the private evidence repository); ``--vpcp-spend`` is
the existing VPCP checkpoint (``state/vpcp-spend.json`` on
``archive/vietnam-vpcp``). Fetch them read-only, for example:

  gh api -H 'Accept: application/vnd.github.raw+json' \\
    'repos/VSSpowerlifting/ipr-source-evidence-private/contents/spend/aggregates.json?ref=state/shared-daily' > ledger.json

Writes nothing. Counts and identifiers only: no source text. Charges follow
processing/spend_aggregates.py: a settled run its recorded estimate, an
unsettled run its full reservation.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from processing import spend_aggregates as sa  # noqa: E402


def vpcp_month(path, month):
    """VPCP reserved spend this month from its own checkpoint (read only)."""
    state = json.loads(Path(path).read_text())
    if not (isinstance(state, dict) and state.get("schema") == "ipr-vpcp-spend/1"
            and isinstance(state.get("days"), dict)):
        raise ValueError("vpcp_spend_checkpoint_invalid")
    return round(sum(v for k, v in state["days"].items() if k.startswith(month)), 6)


def build(config, ledger, month, vpcp=None):
    totals, rows = sa.spent(config, ledger, month)
    runs = list(sa.charges(ledger).values())
    baseline = [(e, r) for e, _, r in runs if e["aggregate"] == "baseline"]
    unsettled = [e["id"] for e, _, r in runs if e["aggregate"] != "baseline" and r is None]
    report = {
        "month": month,
        "aggregates": {a: {"ceiling_usd": config["ceilings_usd"][a],
                           "charged_usd": round(totals[a], 6),
                           "remaining_usd": round(config["ceilings_usd"][a] - totals[a], 6),
                           "scope": "cumulative" if a == "one_time" else month}
                       for a in sa.AGGREGATES},
        "allocations": [{"id": r["id"], "aggregate": r["aggregate"], "usd": r["usd"],
                         "charged_usd": round(rows[r["id"]], 6),
                         "remaining_usd": round(r["usd"] - rows[r["id"]], 6),
                         "enforced": bool(r["uses"]),
                         **({"reported_only": r["reported_only"]} if "reported_only" in r else {})}
                        for r in config["allocations"]],
        "baseline_runs_this_month": {
            "runs": sum(1 for e, _ in baseline if e["month"] == month),
            "recorded_usd": round(sum(r or 0.0 for e, r in baseline if e["month"] == month), 6)},
        "unsettled_reservations": unsettled,
        "not_ledger_enforced": [
            "Vietnam MPS/VPCP recovery (bounded by the VPCP run/day/month checkpoint)",
            "dispatched public daily_update runs (llm_usage.jsonl lacks the trigger event)"],
    }
    if vpcp is not None:
        cap = config["baseline"]["vpcp"]["max_cost_usd_per_month"]
        report["vpcp_checkpoint"] = {"reserved_usd_this_month": vpcp, "month_cap_usd": cap}
    return report


def render(report):
    lines = ["Spend against the 5 December aggregates (" + report["month"] + ")"]
    for a, v in report["aggregates"].items():
        lines.append("  %-9s $%.2f of $%.2f charged (%s); $%.2f remaining"
                     % (a, v["charged_usd"], v["ceiling_usd"], v["scope"], v["remaining_usd"]))
    for r in report["allocations"]:
        lines.append("    %-30s %-8s $%5.2f of $%5.2f%s"
                     % (r["id"], r["aggregate"], r["charged_usd"], r["usd"],
                        "" if r["enforced"] else "  (not drawn by runs)"))
    b = report["baseline_runs_this_month"]
    lines.append("  baseline runs this month: %d, recorded $%.2f (draws nothing)"
                 % (b["runs"], b["recorded_usd"]))
    if report["unsettled_reservations"]:
        lines.append("  unsettled reservations charged in full: "
                     + ", ".join(report["unsettled_reservations"]))
    if "vpcp_checkpoint" in report:
        v = report["vpcp_checkpoint"]
        lines.append("  VPCP checkpoint this month: $%.2f of $%.2f month cap"
                     % (v["reserved_usd_this_month"], v["month_cap_usd"]))
    lines.append("  not ledger-enforced: " + "; ".join(report["not_ledger_enforced"]))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--ledger", required=True)
    parser.add_argument("--vpcp-spend")
    parser.add_argument("--month", help="UTC month, YYYY-MM (default: current)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    month = args.month or datetime.now(timezone.utc).strftime("%Y-%m")
    if not sa._MONTH.fullmatch(month):
        parser.error("--month must be YYYY-MM")
    try:
        config = sa.load_config()
        ledger = sa.load_ledger(args.ledger)
        vpcp = vpcp_month(args.vpcp_spend, month) if args.vpcp_spend else None
    except (sa.IntakeHold, OSError, ValueError) as exc:
        print("spend report unavailable: %s" % exc, file=sys.stderr)
        return 1
    report = build(config, ledger, month, vpcp)
    print(json.dumps(report, indent=1, sort_keys=True) if args.json else render(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
