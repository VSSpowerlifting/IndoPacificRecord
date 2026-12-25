"""Fail-closed Sunday production-corpus preflight before LLM and SMTP.

The full independent audit already exists in sunday_corpus_readiness. This
small adapter makes its result an ACTUAL gate in the Sunday editorial workflow,
rather than a separately visible informational report.

For current-week Sunday, require the complete Saturday window, exact Sunday
successful daily marker, and usable full text from at least two real production
desks. A historical replay can assess the archive snapshot, but CANNOT attest
that the old Sunday collection completed: keep that distinction explicit.

``--saturday-provisional`` is the one Saturday exception: it runs only on the
reporting Saturday itself, requires that Saturday's own Daily success marker,
and reports a provisional scope. It never claims a Sunday collection.

A weekend with usable source text on only one desk is not a fault. With
``--github-output``, a Saturday draft whose sole unmet gate is that shortfall,
with no typed research note from a second desk, ends successfully with
``draft=false`` and a summary that says why, and the workflow skips the draft.
Every other refusal still fails, including a week with no usable source text on
any desk.
"""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from config import DB_PATH
from scripts.sunday_corpus_readiness import ReadinessError, inspect, iso_day

NY = ZoneInfo("America/New_York")
MARKER = Path(".github/state/last_daily_run_date.txt")
CURRENT_READY = "candidate_for_no_send_model_preview_not_approved"
IGNORABLE_HISTORICAL_ISSUE = "same_sunday_success_marker_missing_or_stale"
SHORTFALL_ISSUE = "fewer_than_two_desks_with_usable_source_text"


class BeforeModelRefused(ValueError):
    """An archive-only audit cannot safely support this drafting attempt."""


class NothingToDraft(BeforeModelRefused):
    """Saturday's collection checks out, but only one desk has usable text."""

    def __init__(self, message, report):
        super().__init__(message)
        self.report = report


def gate(*, week_ending, as_of, review_local_day, database=DB_PATH,
         marker_path=MARKER, research_packet=None, saturday_provisional=False):
    saturday = iso_day(week_ending)
    observed = iso_day(review_local_day)
    if saturday.weekday() != 5:
        raise BeforeModelRefused("reporting end must be Saturday")
    sunday = saturday + timedelta(days=1)
    if saturday_provisional:
        # No Friday substitution and no later catch-up: the provisional
        # draft belongs to the Saturday whose own collection just finished.
        if observed != saturday or as_of != week_ending:
            raise BeforeModelRefused(
                "Saturday provisional draft runs only on the reporting Saturday "
                "with a Saturday cut-off")
    elif observed < sunday:
        raise BeforeModelRefused(
            "reporting Saturday has not ended and Sunday's update has not completed"
        )

    report = inspect(
        week_ending=week_ending, as_of=as_of, review_day=review_local_day,
        database=database, marker_path=marker_path,
        provisional=saturday_provisional,
    )
    unmet = list(report["unmet_gates"])
    research_support = False
    offered_research_count = 0
    if research_packet is not None:
        # Use only the existing exact-week publisher-family-validated private
        # notes. Typed research may support a DRAFT, never production admission.
        from core.brief_editorial_evidence import load_editorial_evidence
        packet = Path(research_packet)
        if (packet.name != week_ending + ".json" or not packet.is_file()
                or packet.is_symlink() or packet.parent.is_symlink()):
            raise BeforeModelRefused("invalid exact-week private research packet")
        notes = load_editorial_evidence(week_ending, as_of, directory=packet.parent)
        offered_research_count = len(notes)
        production = set(report["desks_with_usable_text"])
        research_support = (len(production) == 1 and any(
            note["desk"] not in production for note in notes))
        if research_support:
            unmet = [issue for issue in unmet if
                     issue != SHORTFALL_ISSUE]
    if saturday_provisional:
        if unmet or (report["machine_preflight_verdict"] != CURRENT_READY
                     and not research_support):
            message = ("Saturday provisional corpus is not model-ready: " +
                       ", ".join(unmet or ["audit_not_ready"]))
            # Only the shortfall, and at least one desk with text: a corpus
            # with none anywhere points to a fault and stays a refusal.
            if unmet == [SHORTFALL_ISSUE] and report["desks_with_usable_text"]:
                raise NothingToDraft(message, report)
            raise BeforeModelRefused(message)
        scope = "saturday_provisional_collection_marker_and_corpus_checked"
    elif observed == sunday:
        # Sunday must have an actual same-Sunday successful collection marker.
        # Two stored desk names do not suffice without full text from BOTH.
        if unmet or (report["machine_preflight_verdict"] != CURRENT_READY
                     and not research_support):
            raise BeforeModelRefused(
                "current Sunday corpus is not model-ready: " +
                ", ".join(unmet or ["audit_not_ready"])
            )
        scope = "current_sunday_collection_marker_and_corpus_checked"
    else:
        # A later workflow_dispatch may preview a historical week. The
        # repository's current success marker does not reconstruct the old
        # day's collection receipt, and must never be presented as proof.
        # Still reject missing/ineligible full-text sources from that week.
        blockers = [x for x in unmet if x != IGNORABLE_HISTORICAL_ISSUE]
        if blockers:
            raise BeforeModelRefused(
                "historical archive lacks usable model inputs: " +
                ", ".join(blockers)
            )
        scope = "historical_snapshot_only_sunday_collection_unattested"

    # Do not print article texts, titles, URLs or complete source rosters.
    return {
        "reporting_saturday": week_ending,
        "pre_model_scope": scope,
        "production_desks_with_usable_text": report["desks_with_usable_text"],
        "usable_text_records": report["usable_text_records"],
        "sunday_collection_verified_for_this_execution": (
            observed == sunday and not saturday_provisional),
        "saturday_collection_verified_for_this_execution": saturday_provisional,
        "research_supported_editorial_draft_only": research_support,
        "typed_research_candidates": offered_research_count,
        "model_output_reviewed": False,
        "external_research_reviewed": False,
        "editor_delivery_authorized": False,
        "publication_authorized": False,
    }


def no_draft_summary(report):
    """Operator summary for a quiet weekend: desk names and counts only."""
    counts = ", ".join(
        "{} {} of {}".format(desk, stats["usable_text"], stats["stored"])
        for desk, stats in sorted(report["production_desk_counts"].items()))
    return "\n".join((
        "### No automatic draft this week",
        "",
        "No Saturday draft was made for the week ending {}. A draft needs usable "
        "source text from two desks, or from one desk and a typed research note from a "
        "second. Only {} has usable source text, and this run has no research note "
        "from another desk.".format(
            report["reporting_saturday"],
            ", ".join(report["desks_with_usable_text"])),
        "",
        "Full-text archive records for the week with usable text, by desk: {}. "
        "Records screened as not selected are not counted as usable. Official link "
        "records are not counted.".format(counts),
        "",
        "No model was called and no email was sent. This does not show that the other "
        "desks had a quiet week. Check the source liveness findings below and the "
        "Daily run for collection faults.",
        "",
    ))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--week-ending", required=True)
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--review-local-day", default=None,
                        help="NY-local review date; omitted on production runner")
    parser.add_argument("--db", type=Path, default=DB_PATH)
    parser.add_argument("--marker", type=Path, default=MARKER)
    parser.add_argument("--research-packet", type=Path,
                        help="validated exact-week private editor-safe research notes")
    parser.add_argument("--saturday-provisional", action="store_true",
                        help="Saturday draft after Saturday's own Daily collection")
    parser.add_argument("--github-output", type=Path,
                        help="set draft=true|false for the workflow")
    parser.add_argument("--summary", type=Path,
                        help="job summary file for a week with no draft")
    args = parser.parse_args(argv)
    today = (args.review_local_day or
             datetime.now(NY).date().isoformat())
    try:
        result = gate(week_ending=args.week_ending, as_of=args.as_of,
                      review_local_day=today, database=args.db,
                      marker_path=args.marker, research_packet=args.research_packet,
                      saturday_provisional=args.saturday_provisional)
    except NothingToDraft as exc:
        if args.github_output is None:
            parser.error(str(exc))
        if args.summary is not None:
            with args.summary.open("a", encoding="utf-8") as out:
                out.write(no_draft_summary(exc.report))
        with args.github_output.open("a", encoding="utf-8") as out:
            out.write("draft=false\n")
        print("::notice title=No automatic draft::Only one desk has usable source text "
              "for the week ending {}. No model call and no email.".format(args.week_ending))
        return 0
    except (BeforeModelRefused, ReadinessError, OSError, ValueError) as exc:
        parser.error(str(exc))
    if args.github_output is not None:
        with args.github_output.open("a", encoding="utf-8") as out:
            out.write("draft=true\n")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
