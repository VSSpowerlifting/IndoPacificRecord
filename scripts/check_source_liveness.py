#!/usr/bin/env python3
"""Report sources that have gone quiet.

Background (2026-08-09). MOD China (国防部) last produced an article on
2026-07-10 and nothing noticed for four weeks: PLA Daily supplies ~87% of all
articles, so a dead secondary source does not dent the daily totals and the
pipeline stays green. This check makes that visible.

A source is UNHEALTHY when it is expected to collect and its most recent
article is older than its own silence threshold. Sources that have never
produced anything are unhealthy immediately unless they are not expected to
collect at all.

Where the expectations come from (2026-09-20)
---------------------------------------------
Nowhere in this file. Both the "this source is allowed to be silent" list and
the per-source thresholds used to be hand-maintained dictionaries here, and
both drifted: Xinhua Military was rewritten into a working adapter on
2026-09-16 and delivered four new articles on 2026-09-20, while this script
still carried the stub's obituary and reported it INERT. An INERT source is
exempt from every recency threshold, so Xinhua could have died the next day and
this gate would have said nothing.

A second copy of a fact is a second chance to be wrong about it. Both
dictionaries are gone. Expectations are now derived:

  * whether a source can collect at all — from the adapter's own offline
    `healthcheck()`, which reports NOT_IMPLEMENTED for a class declaring
    `IS_STUB` and SKIPPED_DISABLED for one the desk manifest disables. A
    source becomes exempt by being a declared stub, not by being named here.
  * how long it may stay quiet — from `silence_threshold_days` in the desk
    manifest.

A source whose adapter will not even import is UNHEALTHY, not INERT. That is
the failure this gate exists for, and it must never be reachable by accident.

Governed sources are judged by their recorded runs (2026-11-21)
---------------------------------------------------------------
A manual source stores what it admits in its own family tables, not in
`articles`, so judging it by article count left every governed family INERT
("nothing admitted yet") however many records it held and however long its
admission had been failing. INERT is exempt from every threshold. The
pipeline already records one `source_run_results` row per governed source per
Daily; that is now the signal. A run is healthy when its stored `is_failure`
is 0 AND its status is a collection success (`st.SUCCESS_STATUSES`, which
includes `ok_all_filtered` for an admission that reached its source but held
what it found). `skipped_disabled` and `not_implemented` are stored with
`is_failure` 0 yet collected nothing, so they never count as a healthy run.
The run date is `scrape_runs.started_at`; governed rows leave their own
`started_at` NULL.

A manual source with no articles and no run that attempted collection (no
rows at all, or only skipped/not-implemented rows awaiting activation) stays
INERT; one with articles but no such run is judged by its articles alone.
Otherwise it is UNHEALTHY when its last healthy run is older than its
threshold. When it also holds articles, the article-recency verdict is still
applied and the worse of the two wins: the signal can turn an INERT source
into a judged one, or a HEALTHY one UNHEALTHY when its admission has stopped,
but it never turns an UNHEALTHY verdict HEALTHY. The one exception is a
shared-Daily family (``articles_closed``): once any run has attempted
collection, its closed pre-cutover article rows are ignored and its runs alone
decide, so stale pre-cutover articles do not keep it UNHEALTHY. A latest failed run is shown
in the detail even when the state is HEALTHY. A run whose Daily has no
parseable date is ignored. A database without the run tables is judged
exactly as before.

Additions of 2026-12-24, for faults that rule could not see:

  * Delivery is dated by everything a source releases, not by articles alone:
    see `rows`. Links released yesterday are a delivery.
  * A governed source whose runs failed on UNREAD_RUNS daily runs in a row is
    UNHEALTHY at once. It used to wait for its last healthy run to pass the
    silence threshold, which hid a week of failures. A refused read of the
    private repository counts from its first day. One that left finished
    items undelivered on as many runs is UNHEALTHY too, because its links can
    keep it fresh meanwhile. Items the owner withholds never count.
  * Some admissions replay a preserved capture and succeed however old it is.
    Their run detail names the newest capture day ("as of 2026-12-24"), and
    one older than CAPTURE_LIMIT_DAYS is UNHEALTHY[collection]. BIS has no
    governed run; its stored observations are judged the same way.
  * A run detail that names verified originals still waiting for their upstream
    release ("originals_waiting: 5, oldest waiting since 2026-12-11") is
    UNHEALTHY[publication] once the oldest has waited past
    ORIGINALS_LIMIT_DAYS, whatever else the source delivers meanwhile.
  * Official links go out in place of a held explanation, so they cannot stand
    for one: a source whose newest article is past its threshold, and whose
    runs have held items back since, is UNHEALTHY[processing]. So is one whose
    links are current while its newest article is older than
    ARTICLE_LIMIT_FACTOR thresholds, whatever its runs report.
  * A shared-Daily family writes no articles. It is UNHEALTHY[processing] when
    its `signed_held` count has grown since its last admitted record and that
    record is older than its threshold.
  * What cannot be read is not health: a latest healthy run that says its
    capture date or bridge outcomes are unreadable is UNHEALTHY. A row that
    says nothing about them, as every older row does, is not judged.

A scraped source is judged by its newest article, and since 2026-12-19 also by
its runs: one that failed on UNREAD_RUNS daily runs in a row, or that left the
same listing page unread on as many, is UNHEALTHY and the page is named. Its
other sections' articles would otherwise hide a dead section for ever.

Exit codes:
    0  all sources healthy (or only inert ones are quiet)
    1  at least one source is unhealthy

Usage:
    .venv/bin/python scripts/check_source_liveness.py
    .venv/bin/python scripts/check_source_liveness.py --max-silent-days 14
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.collection import status as st                       # noqa: E402
from core.collection.unread_pages import LISTINGS, named       # noqa: E402
from core.registry import get_registry                         # noqa: E402
from core.corpus_store import ensure                            # noqa: E402
from scripts.reconcile_db import read_only                     # noqa: E402

DEFAULT_DB = REPO_ROOT / "pla_watch.db"

#: Configuration states in which a source is not expected to produce anything,
#: and its silence is therefore not a defect. Both are declarations made
#: elsewhere and merely read here: `IS_STUB` on the adapter class, `enabled`
#: in the desk manifest. Neither is a failure, and neither is a judgement this
#: file is entitled to make on its own.
INERT_STATUSES = {
    st.NOT_IMPLEMENTED: "declared stub — no working collection path",
    st.SKIPPED_DISABLED: "disabled in its desk manifest",
}


@dataclass(frozen=True)
class Expectation:
    """What configuration says this source should be doing.

    `threshold` of None means the manifest states no cadence for this source
    and the run-wide `--max-silent-days` applies.
    """

    inert: bool = False
    broken: bool = False
    reason: Optional[str] = None
    threshold: Optional[int] = None
    #: Never fetched: records arrive only through a governed admission step
    #: (pipeline.run_governed_manual_sources). Until that step has admitted
    #: anything there is no collection to be silent; after it has, the source
    #: is judged by its threshold like any other.
    manual: bool = False
    #: Set when the shared Daily policy has this governed source's recurring
    #: release switched off. Its silence is then a recorded owner decision, not
    #: a fault: it is reported as PAUSED on every run and never fails the gate.
    #: Turning the switch back on restores the ordinary threshold at once.
    paused: Optional[str] = None
    #: A shared-Daily family (core.daily_sources.SOURCES) admits into its own
    #: family tables and never writes `articles`. Any article rows it has are a
    #: closed pre-cutover corpus (MINDEF: public scraper, 2026-08-19..10-29), so
    #: their age says nothing about collection; it is judged on governed runs.
    articles_closed: bool = False
    #: (cron UTC, grace hours) of the private collector, from the shared
    #: Daily source table. It fixes which target date a fresh attempt must
    #: have reached; None means freshness cannot be proven, so no verdict that
    #: depends on it (an accepted access gap, a verified quiet listing) is given.
    collection: Optional[Tuple[str, int]] = None


def _collection_expectation(slug) -> Optional[Tuple[str, int]]:
    try:
        from core.daily_sources import source_for
        source = source_for(slug)
        cron, grace = source.collection_expectation() if source is not None else (None, 0)
    except Exception:
        return None
    return (cron, grace) if cron else None


def _daily_families() -> frozenset:
    try:
        from core.daily_sources import SOURCES
    except Exception:
        return frozenset()
    return frozenset(SOURCES)


@dataclass(frozen=True)
class GovernedRuns:
    """What `source_run_results` records for one governed source.

    `collected` is True once any run attempted collection (a success or a
    failure); skipped and not-implemented rows alone leave it False.
    """

    last_healthy: Optional[str] = None
    collected: bool = False
    latest_date: Optional[str] = None
    latest_status: Optional[str] = None
    latest_failure: bool = False
    latest_detail: Optional[str] = None
    #: The latest run's Daily start, "YYYY-MM-DD HH:MM:SS" UTC (SQLite
    #: datetime('now')); used only to place a collection target on its slot.
    latest_started: Optional[str] = None
    #: What the latest daily runs in a row did not read, as (listing address,
    #: number of days, first day). The address is None when every run failed,
    #: and WAITING when each left finished items undelivered.
    unread: Tuple[Tuple[Optional[str], int, str], ...] = ()
    #: The newest capture day any run says it read; None if none says. A later
    #: run that names no day does not make the capture younger.
    captured: Optional[str] = None
    #: The latest run that attempted anything was refused the private repository.
    refused: bool = False
    #: The newest day a run held items back (`held_*`); None if none did.
    held: Optional[str] = None
    #: The latest healthy run says it cannot read its capture day, or names one
    #: after its own day; or that its bridge outcomes are unreadable or missing.
    capture_unreadable: bool = False
    outcomes_unreadable: bool = False
    #: (originals waiting upstream, day the oldest one not passed over by a
    #: release was verified or None) from the latest healthy run; None if it names none. A
    #: failed run after it releases nothing.
    originals: Optional[Tuple[int, Optional[str]]] = None
    #: The newest day a run admitted a record (not links alone); the first
    #: `signed_held` count stored from that run on; and the latest run's count.
    #: None when no row says.
    last_record: Optional[str] = None
    held_then: Optional[int] = None
    signed_held: Optional[int] = None


#: Run tables present, nothing recorded for this slug.
NO_GOVERNED_RUNS = GovernedRuns()

#: Longest error_detail quoted in a report line.
DETAIL_LIMIT = 160

#: Days a replayed capture may age before its collector counts as stopped. The
#: USCC, Treasury and Japan MOD collectors run every day, weekends included,
#: and capture the listing whether or not it changed. From 30 October to 24
#: December 2026 no two captures were more than 2 days apart, and none was
#: more than 2 days old at the Daily. The one longer gap, 22 to 30 October,
#: was a stopped collector.
CAPTURE_LIMIT_DAYS = 3
#: BIS admits only a capture its own release workflow could authenticate, so
#: days are missed: up to 5 between captures from 17 November to 24 December,
#: and 19 and then 8 days in the two intervals just before, which this limit
#: would have reported.
BIS_CAPTURE_LIMIT_DAYS = 7
#: DAPA publishes on working days. From 18 October to 24 December 2026 no two
#: release days were more than 10 days apart, and none more than 7 after the
#: first of those gaps.
DAPA_RELEASE_LIMIT_DAYS = 10

# Sources judged here that no desk manifest lists, and the desk they belong to.
UNLISTED_SOURCE_DESKS = {"us_bis_official_links": "us-indopacific",
                         "kr_policy_dapa_releases": "korea"}
#: Days a verified original may wait for its upstream release. Of those
#: released by 24 December 2026, none waited more than 7 after verification.
ORIGINALS_LIMIT_DAYS = 7
#: Silence thresholds a source's newest article may age while official links
#: keep its delivery current.
ARTICLE_LIMIT_FACTOR = 3
_ARTICLES_STOPPED = "links are current, but no new explanation or article has been published"

#: The expectation for a slug no desk manifest declares. Deliberately not
#: inert: a source in the database that configuration has forgotten is still
#: expected to produce, and the generic threshold applies. Exemption is
#: something a manifest grants, never something absence produces.
UNDECLARED = Expectation()


def paused_by_policy() -> Dict[str, str]:
    """Governed families that no scheduled run may release: the Daily policy has
    recurring release off, or the attended-pilot gate still holds the family.

    Read from the policy file and the gate, never listed here. An unreadable policy pauses
    nothing, so a broken file cannot hide a silent source.
    """
    try:
        from core.daily_sources import attended_only
        from processing.daily_intake import POLICY_PATH, load_policy
        sources = load_policy()["sources"]
    except Exception:
        return {}
    paused = {}
    for family, policy in sources.items():
        if not policy["unattended_release"]:
            paused[family] = "recurring release switched off in %s" % Path(POLICY_PATH).name
        elif attended_only(family):
            # Switches on, but no scheduled run may handle the family until the
            # attended-pilot gate is removed (core/daily_sources.ATTENDED_PILOT_ENV).
            paused[family] = "attended-pilot gate: no scheduled runs"
    return paused


def expectations(registry=None, paused=None) -> Dict[str, Expectation]:
    """Derive per-source expectations from adapters and desk manifests.

    Offline: `healthcheck()` is specified to perform no network I/O, which is
    what lets this run inside the test suite and on a fresh clone.
    """
    registry = registry or get_registry()
    paused = paused_by_policy() if paused is None else paused
    daily = _daily_families()
    out: Dict[str, Expectation] = {}
    for result in registry.healthcheck_all():
        source = registry.get_source(result.source_slug)
        threshold = getattr(source, "silence_threshold_days", None)
        if result.status in INERT_STATUSES:
            out[result.source_slug] = Expectation(
                inert=True,
                reason=result.detail or INERT_STATUSES[result.status],
                threshold=threshold,
            )
        elif st.is_failure(result.status):
            # An adapter that cannot be imported or resolved. Silence from it
            # is guaranteed and meaningless, so recency would report HEALTHY
            # for as long as the corpus stayed warm.
            out[result.source_slug] = Expectation(
                broken=True,
                reason="adapter unusable (%s): %s"
                % (result.status, result.detail or "no detail"),
                threshold=threshold,
            )
        else:
            out[result.source_slug] = Expectation(
                threshold=threshold,
                manual=getattr(source, "access_method", None) == "manual",
                paused=(paused.get(result.source_slug)
                        if getattr(source, "access_method", None) == "manual" else None),
                articles_closed=(getattr(source, "access_method", None) == "manual"
                                 and result.source_slug in daily),
                collection=(_collection_expectation(result.source_slug)
                            if getattr(source, "access_method", None) == "manual" else None))
    return out


def rows(db_path: Path, today: date, article_days: Optional[dict] = None):
    """(slug, name, article count, newest delivery day) per active source.

    `article_days`, when given, is filled with {slug: newest article or
    document-version day} for sources that have articles: the same date without
    the releases that can stand in for a held explanation.
    """
    # Reads a scratch copy, not the tracked file. A direct `mode=ro` URI on a
    # sidecar-less WAL database is not portable: depending on SQLite, the VFS
    # and the filesystem it either fails to open or creates the sidecars beside
    # the input (DECISION_LOG 2026-08-17). Where it failed, running this on a
    # fresh clone died with an unhandled OperationalError — the health gate is
    # the last step of the daily run, and it survived there only because an
    # earlier step had already created the sidecars.
    #
    # Last-seen is the newest date anything of the source was admitted or
    # released here: its articles, or any component in `_deliveries`. Reading
    # `articles` alone called a source silent while its versions (VPCP,
    # November) or official links (MPS and Korea MND, December) kept arriving.
    # All are IPR's own times, never publication dates. `total` stays the
    # article count, so the reported number keeps one meaning.
    with read_only(db_path) as conn:
        found = conn.execute(
            """
            SELECT s.slug,
                   s.display_name,
                   COUNT(a.id)             AS total,
                   MAX(date(a.scraped_at)) AS last_seen
              FROM sources s
              LEFT JOIN articles a ON a.source_id = s.id
             WHERE s.is_active = 1
             GROUP BY s.id
             ORDER BY total DESC
            """
        ).fetchall()
        delivered = _deliveries(conn)
        if article_days is not None:
            versions = _newest(conn, [_VERSIONS])
            for slug, _name, total, last_seen in found:
                if total and last_seen:
                    article_days[slug] = max(last_seen, versions.get(slug, last_seen))
    out = []
    for slug, name, total, last_seen in found:
        seen = [d for d in (last_seen, delivered.get(slug)) if d is not None]
        out.append((slug, name, total, max(seen) if seen else None))
    return out


#: (table, slug or its column, time column)
_VERSIONS = ("official_document_versions", "source_family", "first_observed_utc")


def _deliveries(conn) -> Dict[str, str]:
    """{slug: newest day} over the stores that are not `articles`.

    A store this database does not have dates nothing. The USCC and Treasury
    listing tables are not here: no shared constant ties them to a slug, and
    those two sources hold no articles, so their runs and captures decide.
    """
    from core import korea_corpus_bridge, korea_official_metadata_admission as korea
    from core.daily_machine_records import _PARENT_TABLES
    from core.regional_official_link_release import TABLE as LINKS
    return _newest(conn, [
        _VERSIONS,
        (LINKS, "source_family", "released_at_utc"),
        *((table, repr(slug), "admitted_at_utc") for slug, table in _PARENT_TABLES.items()),
        (korea.TABLE, "CASE official_issuer WHEN 'kr_mnd' THEN %r END"
         % korea_corpus_bridge.SOURCE_SLUG, "released_at_utc"),
    ])


def _newest(conn, stores) -> Dict[str, str]:
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    newest: Dict[str, str] = {}
    for table, slug, at in stores:
        if table not in tables:
            continue
        for source, day in conn.execute(
                f"SELECT {slug} AS source, MAX(date({at})) FROM {table} GROUP BY source"):
            if source and day:
                newest[source] = max(day, newest.get(source, day))
    return newest


def governed_runs(db_path: Path) -> Optional[Dict[str, GovernedRuns]]:
    """Per-slug run history, or None when the database predates run tables.

    Read through the same scratch copy as `rows()`. Runs are dated and
    ordered by their Daily (`scrape_runs.started_at`, then id).
    """
    with read_only(db_path) as conn:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        if not {"source_run_results", "scrape_runs"} <= tables:
            return None
        counted = any(r[1] == "new_documents" for r in conn.execute(
            "PRAGMA table_info(source_run_results)"))
        try:
            found = conn.execute(
                f"""
                SELECT r.source_slug, date(s.started_at), r.status,
                       r.is_failure, r.error_detail, s.started_at,
                       {"r.new_documents" if counted else "NULL"}
                  FROM source_run_results r
                  JOIN scrape_runs s ON s.id = r.scrape_run_id
                 WHERE date(s.started_at) IS NOT NULL
                 ORDER BY r.source_slug, s.started_at, s.id, r.id
                """
            ).fetchall()
        except sqlite3.OperationalError:
            return None
    out: Dict[str, GovernedRuns] = {}
    days: Dict[str, Dict[str, list]] = {}
    for slug, day, status, is_failure, detail, started, new in found:
        if not day:                     # an undated run cannot be judged
            continue
        prior = out.get(slug, NO_GOVERNED_RUNS)
        succeeded = not is_failure and status in st.SUCCESS_STATUSES
        captured, capture_unreadable = _captured(detail, day)
        if is_failure or succeeded:     # a skipped run says nothing
            days.setdefault(slug, {}).setdefault(day, []).append(
                None if is_failure else set(named(detail, LISTINGS)) | (
                    {WAITING} if _bridge_counts(detail)[1] else set()))
        count = _signed_held(detail)
        last_record, held_then = prior.last_record, prior.held_then
        if _admitted_record(new, detail):
            last_record, held_then = day, count
        elif last_record and held_then is None:
            held_then = count
        out[slug] = GovernedRuns(
            last_healthy=day if succeeded else prior.last_healthy,
            collected=prior.collected or bool(is_failure) or succeeded,
            latest_date=day,
            latest_status=status,
            latest_failure=bool(is_failure),
            latest_detail=detail,
            latest_started=started,
            captured=max(filter(None, (prior.captured, captured)), default=None),
            refused=(bool(is_failure) and "private_repository_unreadable" in (detail or ""))
            if is_failure or succeeded else prior.refused,
            held=day if _held_items(detail) else prior.held,
            capture_unreadable=capture_unreadable if succeeded else prior.capture_unreadable,
            outcomes_unreadable=_outcomes_unreadable(detail) if succeeded
            else prior.outcomes_unreadable,
            originals=_originals_waiting(detail) if succeeded else prior.originals,
            last_record=last_record,
            held_then=held_then,
            signed_held=count if is_failure or succeeded else prior.signed_held,
        )
    return {slug: replace(runs, unread=_unread(days.get(slug, {})))
            for slug, runs in out.items()}


def _unread(days: Dict[str, list]) -> Tuple[Tuple[Optional[str], int, str], ...]:
    """`GovernedRuns.unread` from {day: [None for a failed run, or the listings
    that run could not read]}, in day order. One run that read a page settles
    its day."""
    missed = []                         # newest first
    for day in reversed(list(days)):
        read = [names for names in days[day] if names is not None]
        missed.append((day, set.intersection(*read) if read else None))

    def streak(address):
        line = []
        for day, names in missed:
            if names is not None and address not in names:
                break
            line.append(day)
        return line

    out = []
    for address in [None, *sorted(set().union(*(n for _, n in missed if n)))]:
        line = streak(address)
        # Failed runs alone are the whole source's outage, not one page's.
        if line and (address is None or any(
                names for day, names in missed[:len(line)])):
            out.append((address, len(line), line[-1]))
    return tuple(out)


#: "as of <day>" ends a clause in which an admission that replays a preserved
#: capture names the newest one it read (pipeline.py: `_with_not_retrieved`,
#: `_us_metadata_admission`).
_AS_OF = re.compile(r"\bas of ([0-9]{4}-[0-9]{2}-[0-9]{2})(?:, stale)?\Z")
#: The clauses that must name one.
_CAPTURE_CLAUSES = ("capture ", "not_retrieved:")


#: pipeline.py: `_korea_originals_waiting`.
_ORIGINALS = re.compile(r"originals_waiting: ([0-9]{1,7})"
                        r"(?:, oldest waiting since ([0-9]{4}-[0-9]{2}-[0-9]{2}))?\Z")


def _originals_waiting(detail: Optional[str]) -> Optional[Tuple[int, Optional[str]]]:
    for m in filter(None, map(_ORIGINALS.fullmatch, _clauses(detail))):
        return int(m.group(1)), m.group(2) if _day(m.group(2)) else None
    return None


#: pipeline.py: `_daily_admission` and `_with_links`.
_SIGNED = re.compile(r"signed_held: ([0-9]{1,7})\Z")
_NEW_LINKS = re.compile(r"official_links: ([0-9]{1,7}) new(, [0-9]{1,7} explained)?(?:, |\Z)")


def _signed_held(detail: Optional[str]) -> Optional[int]:
    for m in filter(None, map(_SIGNED.fullmatch, _clauses(detail))):
        return int(m.group(1))
    return None


def _admitted_record(new: Optional[int], detail: Optional[str]) -> bool:
    """`new_documents` counts new links too; only more than those, or a link
    step that says it explained some, shows a record."""
    links = next(filter(None, map(_NEW_LINKS.match, _clauses(detail))), None)
    if links is None:
        return bool(new)
    return bool(links.group(2)) or (new or 0) > int(links.group(1))


def _captured(detail: Optional[str], run_day: str) -> Tuple[Optional[str], bool]:
    """(newest capture day the run names, whether it failed to name a real one).
    A day after the run's own cannot have been captured."""
    days, unreadable = [], False
    for clause in _clauses(detail):
        if clause.startswith(_CAPTURE_CLAUSES):
            m = _AS_OF.search(clause)
            if m and _day(m.group(1)) and m.group(1) <= run_day:
                days.append(m.group(1))
            else:
                unreadable = True
    return max(days, default=None), unreadable


def _held_items(detail: Optional[str]) -> bool:
    counts = _bridge_counts(detail)[0] or {}
    return any(n and code.startswith("held_") for code, n in counts.items())


def _outcomes_unreadable(detail: Optional[str]) -> bool:
    return any(m and m.group(1) in ("dispositions_invalid", "dispositions_missing")
               for m in map(_BRIDGE.fullmatch, _clauses(detail)))


def _originals_overdue(runs: "GovernedRuns", today: date) -> bool:
    first = runs.originals[1] if runs.originals else None
    return bool(first) and (today - _day(first)).days > ORIGINALS_LIMIT_DAYS


def _explanations_held(article_day: Optional[str], today: date, threshold: int,
                       runs: "GovernedRuns") -> bool:
    """No article for longer than the threshold, and items held back since the
    newest one. A held item is reported once and then `settled`, so any run
    since counts, not only the latest."""
    return bool(article_day and runs.held and runs.held > article_day
                and (today - _day(article_day)).days > threshold)


def _holds_grew(runs: "GovernedRuns", today: date, threshold: int) -> bool:
    """More items held by the signer than at the last admitted record, which is
    older than the threshold."""
    return (runs.signed_held is not None and runs.held_then is not None
            and runs.signed_held > runs.held_then
            and (today - _day(runs.last_record)).days > threshold)


def _capture_age(captured: str, today: date, limit: int) -> Tuple[bool, int, str]:
    """(too old, days, detail) for the newest capture a source holds."""
    days = (today - _day(captured)).days
    return days > limit, days, "newest capture %s (%dd ago, limit %dd)" % (captured, days, limit)


def _quote(detail: Optional[str]) -> str:
    text = " ".join((detail or "").split())
    if len(text) > DETAIL_LIMIT:
        text = text[:DETAIL_LIMIT - 1] + "…"
    return text


def _failed_days_allowed(runs: GovernedRuns) -> int:
    """Failed days that make a source unhealthy: one when the private repository
    refused the read, because an expired credential does not recover by waiting."""
    return 1 if runs.refused else UNREAD_RUNS


def _latest(runs: GovernedRuns) -> str:
    out = "latest %s %s" % (runs.latest_date, runs.latest_status)
    # Quoted on success too: a held admission (e.g. "held: ...; signed_held: N")
    # is reported here without changing the verdict.
    if runs.latest_detail:
        out += ": " + _quote(runs.latest_detail)
    return out


def _classify_governed(total, last_seen, today, max_silent, expectation, runs,
                       article_day=None, accepted=False):
    """A manual source with run evidence: the worst of its deliveries, its runs
    and the capture they replay."""
    has_articles = bool(total) and last_seen is not None
    if expectation.articles_closed and runs.collected:
        has_articles = False
    if not has_articles and not runs.collected:
        detail = "manual source — nothing admitted yet; no governed run recorded"
        if runs.latest_status:
            detail += " (%s)" % _latest(runs)
        return "INERT", None, detail

    threshold = expectation.threshold or max_silent
    verdicts = []                       # (unhealthy, days, detail)
    if has_articles:
        days = (today - datetime.strptime(last_seen, "%Y-%m-%d").date()).days
        verdicts.append((days > threshold, days,
                         f"last delivery {last_seen} ({days}d ago, threshold {threshold}d)"))
    if has_articles and article_day and not accepted:
        days = (today - _day(article_day)).days
        limit = ARTICLE_LIMIT_FACTOR * threshold
        if (days > limit and article_day < last_seen
                and (today - _day(last_seen)).days <= threshold):
            verdicts.append((True, days, "%s since %s (%dd ago, limit %dd)"
                             % (_ARTICLES_STOPPED, article_day, days, limit)))
    if runs.collected:
        if runs.last_healthy:
            days = (today - datetime.strptime(runs.last_healthy, "%Y-%m-%d").date()).days
            verdicts.append((days > threshold, days,
                             "governed: last healthy run %s (%dd ago, threshold %dd); %s"
                             % (runs.last_healthy, days, threshold, _latest(runs))))
        else:
            verdicts.append((True, None, "governed: no healthy run recorded; %s"
                             % _latest(runs)))
        if runs.captured:
            verdicts.append(_capture_age(runs.captured, today, CAPTURE_LIMIT_DAYS))
        if runs.originals and runs.originals[1]:
            n, first = runs.originals
            days = (today - _day(first)).days
            verdicts.append((_originals_overdue(runs, today), days,
                             "%d verified originals wait for release, the oldest since "
                             "%s (%dd ago, limit %dd)"
                             % (n, first, days, ORIGINALS_LIMIT_DAYS)))
        if has_articles and _explanations_held(article_day, today, threshold, runs):
            days = (today - _day(article_day)).days
            links = article_day < last_seen and (today - _day(last_seen)).days <= threshold
            verdicts.append((True, days, "%sexplanations are held: no article since %s "
                             "(%dd ago, threshold %dd)"
                             % ("official links are current, " if links else "",
                                article_day, days, threshold)))
        if _holds_grew(runs, today, threshold):
            days = (today - _day(runs.last_record)).days
            verdicts.append((True, days, "explanations are held: the signer holds %d, up "
                             "from %d, and no record has been admitted since %s (%dd ago, "
                             "threshold %dd)" % (runs.signed_held, runs.held_then,
                                                 runs.last_record, days, threshold)))
        if runs.capture_unreadable:
            verdicts.append((True, None, "capture date unreadable in the latest run"))
        if runs.outcomes_unreadable:
            verdicts.append((True, None, "private bridge outcomes unreadable in the "
                             "latest run"))
        for address, n, first in runs.unread:
            if address is None and n >= _failed_days_allowed(runs):
                verdicts.append((True, None, "every daily run failed on %d day%s, since %s"
                                 % (n, "" if n == 1 else "s in a row", first)))
            elif address == WAITING and n >= UNREAD_RUNS:
                verdicts.append((True, None, "finished items undelivered by %d daily runs "
                                 "in a row, since %s" % (n, first)))
        if runs.refused:
            verdicts.append((True, None, "the latest read of the private repository "
                             "was refused"))

    detail = "; ".join(v[2] for v in verdicts)
    failing = [v for v in verdicts if v[0]]
    deciding = failing or verdicts
    days = max((v[1] for v in deciding if v[1] is not None), default=None)
    if failing:
        if expectation.paused:
            return "PAUSED", days, "%s; %s" % (detail, expectation.paused)
        return "UNHEALTHY", days, detail
    return "HEALTHY", days, detail


def classify(slug: str, total: int, last_seen: str | None,
             today: date, max_silent: int,
             expectation: Expectation = UNDECLARED,
             runs: Optional[GovernedRuns] = None,
             article_day: Optional[str] = None,
             accepted: bool = False):
    """Return (state, days_silent, detail).

    `runs` is consulted only for a manual source; None (no run tables, or no
    caller evidence) keeps the article-only judgement.
    """
    if expectation.broken:
        return "UNHEALTHY", None, expectation.reason

    if expectation.inert:
        return "INERT", None, expectation.reason

    if expectation.manual and runs is not None:
        return _classify_governed(total, last_seen, today, max_silent,
                                  expectation, runs, article_day, accepted)

    if total == 0 or last_seen is None:
        if expectation.manual:
            return "INERT", None, "manual source — nothing admitted yet"
        return "UNHEALTHY", None, "no articles have ever been collected"

    threshold = expectation.threshold or max_silent
    days = (today - datetime.strptime(last_seen, "%Y-%m-%d").date()).days
    detail = f"last article {last_seen} ({days}d ago, threshold {threshold}d)"
    if days > threshold:
        if expectation.paused:
            return "PAUSED", days, "%s; %s" % (detail, expectation.paused)
        return "UNHEALTHY", days, detail
    return "HEALTHY", days, detail


# ── Failure classes, accepted gaps and verified quiet (2026-12-01) ────────────
#
# UNHEALTHY used to say only that something was wrong. A stale source can be
# failing at collection (the publisher could not be read), at processing (the
# source was read and its items held or screened before delivery) or at
# publication (items were ready but never reached the public database), and
# the founder's 1 December direction asks that verified upstream silence be
# told apart from all three. `assess` refines a `classify` verdict without
# changing it: `classify` and its tuple are untouched, and every refinement
# below starts from an UNHEALTHY governed verdict and needs positive evidence
# in the latest run's stored detail. Absent that evidence the verdict is
# exactly today's.
#
# A settled bridge proves nothing about silence. "settled" and "duplicate"
# dispositions count items the bridge saw before; they never satisfy
# QUIET_VERIFIED and never, on their own, name a class.

COLLECTION, PROCESSING, PUBLICATION = "collection", "processing", "publication"
#: A scraped source that works except for a listing page it cannot read.
PARTIAL_LISTING = "partial_listing"

#: Daily runs in a row after which a source that failed on all of them, a
#: scraped source that left one page unread on all of them, or a governed one
#: that left finished items undelivered on all of them, is UNHEALTHY.
UNREAD_RUNS = 3

#: States that are reported as a notice and never fail the gate.
NOTICE_STATES = ("ACCEPTED_ACCESS_GAP", "QUIET_VERIFIED")

ACCEPTANCES_PATH = REPO_ROOT / "config" / "source_health_acceptances.json"
ACCEPTANCES_SCHEMA = "ipr-source-health-acceptances/1"
_ACCEPTANCE_KEYS = {"source_slug", "accepted_statuses", "decision", "accepted_on"}
#: Only a publisher-side access gap can be accepted. Every other failure is
#: IPR's own to fix, so no acceptance may name it.
ACCEPTABLE_STATUSES = frozenset({st.ACCESS_CHALLENGED})
_SLUG = re.compile(r"[a-z0-9_]{1,80}\Z")
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")


@dataclass(frozen=True)
class Acceptance:
    statuses: frozenset
    decision: str
    accepted_on: str


def _acceptance(entry) -> Optional[Acceptance]:
    if not (isinstance(entry, dict) and set(entry) == _ACCEPTANCE_KEYS):
        return None
    slug, statuses = entry["source_slug"], entry["accepted_statuses"]
    decision, on = entry["decision"], entry["accepted_on"]
    if not (isinstance(slug, str) and _SLUG.fullmatch(slug)
            and isinstance(statuses, list) and statuses
            and all(isinstance(x, str) and x in ACCEPTABLE_STATUSES for x in statuses)
            and isinstance(decision, str) and decision.strip()
            and isinstance(on, str) and _ISO_DATE.fullmatch(on)):
        return None
    try:
        datetime.strptime(on, "%Y-%m-%d")
    except ValueError:
        return None
    return Acceptance(frozenset(statuses), " ".join(decision.split()), on)


def load_acceptances(path: Path = ACCEPTANCES_PATH):
    """({slug: Acceptance}, problem): exactly well formed, or nothing.

    A missing file accepts nothing. A malformed one accepts nothing and says
    so: a broken file must never widen what the gate tolerates.
    """
    try:
        obj = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}, None
    except (OSError, ValueError):
        return {}, "acceptances unreadable; nothing accepted"
    if not (isinstance(obj, dict) and set(obj) == {"schema", "acceptances"}
            and obj["schema"] == ACCEPTANCES_SCHEMA
            and isinstance(obj["acceptances"], list)):
        return {}, "acceptances malformed; nothing accepted"
    out = {}
    for entry in obj["acceptances"]:
        accepted = _acceptance(entry)
        if accepted is None or entry["source_slug"] in out:
            return {}, "acceptances malformed; nothing accepted"
        out[entry["source_slug"]] = accepted
    return out, None


# The fixed details the pipeline writes (pipeline.py, core/collection/attempts.py),
# mapped to the stage that failed. Matched per "; "-separated clause after an
# optional lane prefix; the first clause that matches decides, which is the
# clause that set the status (`_with_collection` puts a collection verdict
# first). An unmatched failure keeps the plain UNHEALTHY label.
_LANE = re.compile(r"[a-z0-9_]{1,80}: ")
_CLASS_PATTERNS = (
    (COLLECTION, re.compile(r"(collection\b|collection_not_attested\b|collector exited "
                            r"|Vietnam bridge: private_source_unavailable\b)")),
    (PROCESSING, re.compile(r"Vietnam bridge: (bridge_failed|held_source|"
                            r"bridge_result_invalid)\b")),
    (PUBLICATION, re.compile(r"(no handoff receipt recorded this run"
                             r"|no Vietnam handoff receipt path configured"
                             r"|receipt_unreadable\Z|signed handoff not refreshed since "
                             r"|signed handoff \(run [A-Za-z0-9_.-]{1,80}\) carried no report"
                             r"|no signed envelope delivered this run)")),
)
#: A handoff receipt that was not OK: "vietnam_daily_handoff: <fixed code>".
_HANDOFF_RECEIPT = re.compile(r"vietnam_daily_handoff: [a-z0-9_]{1,80}\Z")


def _clauses(detail: Optional[str]):
    return [c.strip() for c in (detail or "").split(";") if c.strip()]


def failure_class(detail: Optional[str]) -> Optional[str]:
    """The stage a failed run's stored detail names, or None."""
    for clause in _clauses(detail):
        if _HANDOFF_RECEIPT.fullmatch(clause):
            return PUBLICATION
        lane = _LANE.match(clause)
        for text in (clause, clause[lane.end():] if lane else None):
            for cls, pattern in _CLASS_PATTERNS:
                if text and pattern.match(text):
                    return cls
    return None


#: Written by core.collection.attempts.verdict only from attested facts whose
#: latest attempt failed; nothing else produces this exact clause.
_ATTEMPT = re.compile(r"collection ([a-z_]{1,80}) \(run [A-Za-z0-9_.-]{1,80}, "
                      r"target ([0-9]{4}-[0-9]{2}-[0-9]{2})\)\Z")
#: Listing-level evidence a later signer change may supply (see
#: docs/COLLECTION_HEALTH.md). Nothing writes it yet, so QUIET_VERIFIED is
#: unreachable on today's data by design.
_LISTING = re.compile(r"listing: newest ([0-9]{4}-[0-9]{2}-[0-9]{2}), coverage complete "
                      r"\(run [A-Za-z0-9_.-]{1,80}, target ([0-9]{4}-[0-9]{2}-[0-9]{2})\)\Z")
_BRIDGE = re.compile(r"(?:[a-z0-9_]{1,80}: )?private bridge: (.+)\Z")
_COUNT = re.compile(r"([0-9]{1,7}) ([a-z_]{1,40})\Z")
#: Finished items that wait for a later envelope. The longer form, written
#: until 24 December 2026, also counted items the owner withholds, which have
#: had their own code (`owner_withheld`) since; it cannot say that any waits.
_NOT_DELIVERED = re.compile(r"([0-9]{1,7}) published not delivered"
                            r"( \(owner-withheld or deferred\))?\Z")
#: The `GovernedRuns.unread` entry for finished items a run did not deliver.
WAITING = "published not delivered"


def _day(value) -> Optional[date]:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _expected_slot(runs: GovernedRuns, expectation: Expectation) -> Optional[date]:
    """The collector slot a fresh attempt must have reached at the latest Daily,
    by the same rule as core.collection.attempts.verdict; None if unknowable."""
    if expectation.collection is None or not runs.latest_started:
        return None
    from core.shadow_schedule import ScheduleError, scheduled_slot_date
    cron, grace = expectation.collection
    try:
        started = datetime.strptime(runs.latest_started, "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=timezone.utc)
        return scheduled_slot_date(started - timedelta(hours=grace), cron)
    except (TypeError, ValueError, ScheduleError):
        return None


def _fresh_target(target: Optional[date], runs: GovernedRuns,
                  expectation: Expectation) -> bool:
    """True when `target` has reached the slot expected at the latest Daily."""
    expected = _expected_slot(runs, expectation)
    return target is not None and expected is not None and target >= expected


def _bridge_counts(detail: Optional[str]):
    """({code: count}, waiting, waiting or withheld) from the private bridge
    clause; (None, 0, 0) when there is none or it is not exactly fixed codes.
    The last is a stored count from before the two were told apart."""
    found = [m for m in (_BRIDGE.fullmatch(c) for c in _clauses(detail)) if m]
    if len(found) != 1:
        return None, 0, 0
    counts, waiting, unsplit = {}, 0, 0
    for part in (p.strip() for p in found[0].group(1).split(",")):
        nd, n = _NOT_DELIVERED.fullmatch(part), _COUNT.fullmatch(part)
        if nd and nd.group(2):
            unsplit += int(nd.group(1))
        elif nd:
            waiting += int(nd.group(1))
        elif n and n.group(2) not in counts:
            counts[n.group(2)] = int(n.group(1))
        else:
            return None, 0, 0
    return counts, waiting, unsplit


@dataclass(frozen=True)
class Verdict:
    state: str
    days: Optional[int]
    detail: str
    failure_class: Optional[str] = None

    @property
    def label(self) -> str:
        return "%s[%s]" % (self.state, self.failure_class) if self.failure_class else self.state


def _scraped(verdict: Verdict, runs: GovernedRuns) -> Verdict:
    """A scraped source's article verdict, or UNHEALTHY when its latest
    UNREAD_RUNS daily runs all failed or all left one listing page unread."""
    lasting = [u for u in runs.unread if u[1] >= UNREAD_RUNS]
    if not lasting:
        return verdict
    if lasting[0][0] is None:
        cls, what = COLLECTION, "every daily run failed on %d days in a row, since %s; %s" % (
            lasting[0][1], lasting[0][2], _latest(runs))
    else:
        cls, what = PARTIAL_LISTING, "; ".join(
            "listing page unread by %d daily runs in a row, since %s: %s" % (n, first, address)
            for address, n, first in lasting)
    return Verdict("UNHEALTHY", verdict.days, "%s; %s" % (verdict.detail, what), cls)


def assess(slug: str, total: int, last_seen: Optional[str], today: date,
           max_silent: int, expectation: Expectation = UNDECLARED,
           runs: Optional[GovernedRuns] = None,
           acceptance: Optional[Acceptance] = None,
           article_day: Optional[str] = None) -> Verdict:
    """`classify`, then the class or notice state its UNHEALTHY verdict earns.

    A scraped source is refined by `_scraped` alone. For a governed one the
    order is: broken adapter, INERT and PAUSED come straight from `classify`;
    then a failed latest run (ACCEPTED_ACCESS_GAP only for exactly an accepted,
    attested, fresh access gap that was already open on the acceptance date;
    otherwise UNHEALTHY[class]); then, for a healthy latest run, a capture that
    is too old (UNHEALTHY[collection]), QUIET_VERIFIED on listing evidence, then
    upstream activity left undelivered (UNHEALTHY[processing] or [publication]).
    """
    state, days, detail = classify(slug, total, last_seen, today, max_silent,
                                   expectation, runs=runs, article_day=article_day,
                                   accepted=acceptance is not None)
    if runs is not None and not (expectation.manual or expectation.inert
                                 or expectation.broken):
        return _scraped(Verdict(state, days, detail), runs)
    latest = _day(runs.latest_date) if runs is not None else None
    if (state != "UNHEALTHY" or expectation.broken or not expectation.manual
            or runs is None or not runs.collected or latest is None):
        return Verdict(state, days, detail)
    threshold = expectation.threshold or max_silent
    run_age = (today - latest).days
    clauses = _clauses(runs.latest_detail)

    if runs.latest_failure:
        attempt = _ATTEMPT.fullmatch(clauses[0]) if clauses else None
        # An acceptance covers only the gap that was open when it was decided:
        # the source's last healthy run must predate `accepted_on`. A source
        # that recovers after the decision and fails again has a new,
        # unreviewed gap, and one never seen healthy has no provable start.
        covers_gap = (acceptance is not None and runs.last_healthy is not None
                      and runs.last_healthy < acceptance.accepted_on)
        if (acceptance is not None and runs.latest_status in acceptance.statuses
                and attempt is not None and attempt.group(1) == runs.latest_status
                and covers_gap
                and 0 <= run_age <= threshold
                and _fresh_target(_day(attempt.group(2)), runs, expectation)):
            return Verdict("ACCEPTED_ACCESS_GAP", days,
                           "%s; accepted access gap (%s: %s)"
                           % (detail, acceptance.accepted_on, acceptance.decision))
        if acceptance is not None and runs.latest_status in acceptance.statuses:
            # Say why an accepted gap was not applied, from fixed values only.
            expected = _expected_slot(runs, expectation)
            if attempt is None or attempt.group(1) != runs.latest_status:
                why = "attempt not attested"
            elif runs.last_healthy is None:
                why = "gap start unknown (no healthy run recorded)"
            elif not covers_gap:
                why = "gap began after acceptance (last healthy %s, accepted %s)" % (
                    runs.last_healthy, acceptance.accepted_on)
            elif not 0 <= run_age <= threshold:
                why = "run %dd old" % run_age
            elif expected is None:
                why = "collector slot unknown"
            else:
                why = "attempt target %s before expected slot %s" % (
                    attempt.group(2), expected.isoformat())
            detail += "; acceptance not applied: " + why
        return Verdict(state, days, detail, failure_class(runs.latest_detail))

    if not (runs.latest_status in st.SUCCESS_STATUSES
            and runs.last_healthy == runs.latest_date and 0 <= run_age <= threshold):
        return Verdict(state, days, detail)
    if runs.capture_unreadable or (
            runs.captured
            and _capture_age(runs.captured, today, CAPTURE_LIMIT_DAYS)[0]):
        return Verdict(state, days, detail, COLLECTION)
    counts, waiting, unsplit = _bridge_counts(runs.latest_detail)
    not_delivered = waiting + unsplit
    # `owner_withheld` is a decision, not a fault: it is quoted, never a class.
    undelivered = {code: n for code, n in (counts or {}).items()
                   if n and (code.startswith("held_") or code == "screened_out")}
    stuck = any(what == WAITING and n >= UNREAD_RUNS for what, n, _first in runs.unread)
    if _originals_overdue(runs, today):
        return Verdict(state, days, detail, PUBLICATION)
    if runs.outcomes_unreadable:
        return Verdict(state, days, detail)
    held = (_explanations_held(article_day, today, threshold, runs)
            or _holds_grew(runs, today, threshold))

    listing = [m for m in (_LISTING.fullmatch(c) for c in clauses) if m]
    if len(listing) == 1 and not undelivered and not not_delivered and not held:
        newest, target = _day(listing[0].group(1)), _day(listing[0].group(2))
        delivered = _day(last_seen)
        if (newest is not None and delivered is not None
                and (today - newest).days > threshold and newest <= delivered
                and _fresh_target(target, runs, expectation)):
            return Verdict("QUIET_VERIFIED", days,
                           "%s; quiet verified: newest listed %s, coverage complete"
                           % (detail, newest.isoformat()))

    if undelivered and not stuck:
        return Verdict(state, days, "%s; upstream active, undelivered: %s" % (
            detail, ", ".join("%d %s" % (undelivered[c], c) for c in sorted(undelivered))),
            PROCESSING)
    # Before the older stored count, which cannot say that anything waits.
    if held and not stuck and not waiting:
        return Verdict(state, days, detail, PROCESSING)
    if not_delivered:
        return Verdict(state, days, "%s; upstream active, %d published not delivered"
                       % (detail, not_delivered), PUBLICATION)
    return Verdict(state, days, detail,
                   PROCESSING if _ARTICLES_STOPPED in detail else None)


@dataclass(frozen=True)
class Finding:
    """One active source's verdict, exactly as `main` judges it."""
    slug: str
    name: str
    total: int
    last_seen: Optional[str]
    verdict: Verdict
    #: The source's governed run history (``NO_GOVERNED_RUNS`` when the
    #: database has no run tables or no run for it). Read-only context for
    #: the weekend disclosure; ``assess`` already judged it.
    runs: Optional[GovernedRuns] = None


def evaluate(db_path: Path, today: date, max_silent: int = 7):
    """Judge every active source as of `today`: ``(findings, acceptance_problem)``.

    The single implementation behind `main` (the Daily's Health gate) and the
    weekend Brief's source-liveness disclosure, so the two can never disagree
    about a source. Offline: a scratch read of the database plus the tracked
    registry and acceptances; no network and no model.
    """
    expected = expectations()
    runs = governed_runs(db_path)
    accepted, acceptance_problem = load_acceptances()
    found = []
    article_days: dict = {}
    for slug, name, total, last_seen in rows(db_path, today, article_days):
        history = None if runs is None else runs.get(slug, NO_GOVERNED_RUNS)
        verdict = assess(
            slug, total, last_seen, today, max_silent,
            expected.get(slug, UNDECLARED),
            runs=history,
            acceptance=accepted.get(slug),
            article_day=article_days.get(slug),
        )
        found.append(Finding(slug, name, total, last_seen, verdict,
                             history if history is not None else NO_GOVERNED_RUNS))
    return found + _bis_capture(db_path, today) + _dapa_release(db_path, today), \
        acceptance_problem


def _bis_capture(db_path: Path, today: date) -> list:
    """BIS as a finding of its own. Its links are released by their own workflow,
    so it has no `sources` row and no governed run that could go stale. An empty
    table is a source whose captures are gone, not a source that is gone."""
    from core.us_bis_authenticated_metadata import OBS
    with read_only(db_path) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                            (OBS,)).fetchone():
            return []
        [newest] = conn.execute(f"SELECT MAX(date(observed_on_utc)) FROM {OBS}").fetchone()
    if newest is None:
        verdict = Verdict("UNHEALTHY", None, "no readable capture is stored", COLLECTION)
    else:
        old, days, detail = _capture_age(newest, today, BIS_CAPTURE_LIMIT_DAYS)
        # One day ahead is a local clock behind UTC; more is not a capture.
        verdict = Verdict("UNHEALTHY", days, detail, COLLECTION) if old or days < -1 \
            else Verdict("HEALTHY", days, detail)
    return [Finding("us_bis_official_links", "BIS website — official links", 0, newest,
                    verdict, NO_GOVERNED_RUNS)]


def _dapa_release(db_path: Path, today: date) -> list:
    """DAPA's official links as a finding of their own. The private collector
    dispatches their release, so a stopped collector sends nothing: no `sources`
    row, no run and no failed workflow would show it. Only the newest release
    date can, and it cannot say which stage stopped, so no failure class is given."""
    from core.korea_official_metadata_admission import TABLE
    with read_only(db_path) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                            (TABLE,)).fetchone():
            return []
        [newest] = conn.execute(f"SELECT MAX(date(released_at_utc)) FROM {TABLE} "
                                "WHERE official_issuer='kr_dapa'").fetchone()
    if newest is None:
        return []
    days = (today - _day(newest)).days
    detail = "newest official link released %s (%dd ago, limit %dd)" % (
        newest, days, DAPA_RELEASE_LIMIT_DAYS)
    # One day ahead is a local clock behind UTC; more is not a release date.
    late = days > DAPA_RELEASE_LIMIT_DAYS or days < -1
    return [Finding("kr_policy_dapa_releases", "DAPA releases — official links", 0, newest,
                    Verdict("UNHEALTHY" if late else "HEALTHY", days, detail),
                    NO_GOVERNED_RUNS)]


def other_faults(finding: "Finding", today: date) -> Tuple[str, ...]:
    """The stages with a fault of their own beside a refused latest run. A failed
    run's class names only that run, so these show in the verdict's detail alone."""
    detail, runs = finding.verdict.detail, finding.runs
    out = []
    if "explanations are held" in detail or _ARTICLES_STOPPED in detail:
        out.append(PROCESSING)
    if "finished items undelivered by" in detail or _originals_overdue(runs, today):
        out.append(PUBLICATION)
    if "listing page unread by" in detail:
        out.append(PARTIAL_LISTING)
    return tuple(out)


def emit_github(unhealthy: list, lines: list[str], paused: list = (),
                notices: list = ()) -> None:
    """Annotate the Actions run and write a step summary, when running in CI.

    `unhealthy` holds (name, detail) or (name, detail, failure class) tuples;
    `notices` holds (state, name, detail) for the notice-only states.
    """
    if not os.environ.get("GITHUB_ACTIONS"):
        return

    for item in unhealthy:
        name, detail = item[0], item[1]
        cls = item[2] if len(item) > 2 else None
        title = "Source liveness (%s failure)" % cls if cls else "Source liveness"
        print(f"::warning title={title}::{name}: {detail}")
    for name, detail in paused:
        print(f"::notice title=Source paused by owner decision::{name}: {detail}")
    for state, name, detail in notices:
        title = ("Source access gap accepted by owner decision"
                 if state == "ACCEPTED_ACCESS_GAP" else "Source quiet upstream (verified)")
        print(f"::notice title={title}::{name}: {detail}")

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        classes = {}
        for item in unhealthy:
            cls = (item[2] if len(item) > 2 else None) or "unclassified"
            classes[cls] = classes.get(cls, 0) + 1
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write("### Source liveness\n\n")
            if classes:
                fh.write("Unhealthy by failure class: %s\n\n" % ", ".join(
                    "%s %d" % (c, classes[c]) for c in sorted(classes)))
            fh.write("```\n")
            fh.write("\n".join(lines))
            fh.write("\n```\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--max-silent-days", type=int, default=7)
    parser.add_argument(
        "--today", type=lambda s: datetime.strptime(s, "%Y-%m-%d").date(),
        default=date.today(), help="override today's date (testing)",
    )
    args = parser.parse_args()

    ensure(args.db)
    if not args.db.exists():
        sys.exit(f"ERROR: database not found: {args.db}")

    found, acceptance_problem = evaluate(args.db, args.today, args.max_silent_days)
    unhealthy: list = []
    paused: list[tuple[str, str]] = []
    notices: list = []
    lines: list[str] = []

    for finding in found:
        name, total, verdict = finding.name, finding.total, finding.verdict
        lines.append(f"{verdict.label:<10} {name:<28} {total:>5} article(s)  {verdict.detail}")
        if verdict.state == "UNHEALTHY":
            unhealthy.append((name, verdict.detail, verdict.failure_class))
        elif verdict.state == "PAUSED":
            paused.append((name, verdict.detail))
        elif verdict.state in NOTICE_STATES:
            notices.append((verdict.state, name, verdict.detail))

    # One line of display names for the Daily's alert; see its Health gate step.
    names_file = os.environ.get("UNHEALTHY_SOURCES_FILE")
    if names_file:
        Path(names_file).write_text(
            ", ".join(" ".join(item[0].split()) for item in unhealthy),
            encoding="utf-8")

    print(f"Source liveness — threshold {args.max_silent_days}d, as of {args.today}")
    print("-" * 78)
    for line in lines:
        print(line)
    print("-" * 78)
    if acceptance_problem:
        print(f"Note: {acceptance_problem} ({ACCEPTANCES_PATH.name}).")

    emit_github(unhealthy, lines, paused, notices)

    if unhealthy:
        print(f"\n{len(unhealthy)} source(s) need attention.")
        return 1

    if paused:
        print(f"\n{len(paused)} source(s) paused by owner decision; not a fault.")
    if notices:
        print(f"\n{len(notices)} source(s) accepted or verified quiet; not a fault.")
    print("\nAll applicable source liveness thresholds passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
