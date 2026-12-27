"""
PLA Watch — daily pipeline runner.

Execution stages:
  1.  Initialize DB (create tables and seed data if absent)
  2.  Open a scrape_run record
  3.  Scrape source(s) for the target date
  4.  Normalize metadata and compute content hashes
  5.  Deduplicate against the DB
  6.  Keyword relevance pre-filter (free, fast)
  7.  Store all keyword-passing articles to DB
  8.  Store keyword-rejected articles with passed_relevance=0 (audit trail)
  9.  LLM relevance scoring on stored candidates (Analyzer.score_relevance)
  10. Update DB with relevance scores; skip fully analyzed articles
  11. Full analysis on passing articles: translate → (summary ∥ categorize)
  12. Update DB with analysis results
  13. Complete the scrape_run record with summary stats

The pipeline is resumable: re-running with the same --date will skip
articles already in the DB (dedup) and articles with analyzed_at already
set (pending-analysis query), so a crashed mid-analysis run picks up where
it left off.

Usage:
    python pipeline.py                        # All sources, today
    python pipeline.py --source pla_daily     # Single source
    python pipeline.py --date 2026-05-06      # Specific date
    python pipeline.py --dry-run              # No DB writes, no API calls
"""

import argparse
import json
import logging
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from dataclasses import dataclass
from typing import Callable, NamedTuple, Optional

from config import (
    ANTHROPIC_API_KEY, BACKLOG_RESERVE_FRACTION, CACHE_DIR, DAILY_ANALYSIS_CAP,
    DAILY_ANALYSIS_WORKERS,
    DB_PATH, LIVE_BACKLOG_DAYS, OUTPUT_DIR, ANALYSIS_MODEL, RELEVANCE_MODEL,
    TRANSLATION_MODEL, SUMMARY_MODEL, CATEGORIZATION_MODEL, FALLBACK_MODEL,
)
from processing.dedup import (authority_priority, catchup_title_key,
                              dedup_articles, dedup_articles_detailed, title_hash)
from processing.deduplicator import (CHINA_LEGACY_CROSS_RUN_SLUGS,
                                     STUB_BODY_CHARS,
                                     apply_stub_supersessions, deduplicate,
                                     set_aside_stored_duplicates)
from processing.metadata import normalize_article
from processing.relevance import (
    apply_relevance_threshold,
    keyword_filter,
    llm_relevance_check,
)
from processing.screening import desk_for_source, profile_for_desk
from core.collection import status as collection_status
from core.collection.contract import CollectionWindow
from core.collection.health import aggregate_status, human_report
from core.collection.unread_pages import CATCHUP_MAX_LOOKBACK_DAYS
from core.corpus_store import ensure
from core.registry import get_registry
from core import processing_state
from storage import db

# ── Logging ───────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("pipeline")

# ── Source registry ───────────────────────────────────────────────────────────

# Sources come from desk manifests (`desks/*/manifest.json`), not from a list of
# imported classes. This module no longer names a single China scraper: adding,
# disabling or re-pointing a source is a configuration edit, and a second desk
# needs no change here at all.
#
# `SCRAPERS` survives only as a name lookup, for the CLI's `--source` choices.
#
# It used to also expose `SCRAPERS[slug](target_date=…)`, mimicking the old
# slug -> scraper-class mapping. Review found that interface was a lie: it
# returned an *adapter* (which has no `.scrape()`) and silently discarded
# `target_date`. Nothing in the repository called it — so rather than
# implementing a legacy contract with no consumers, the shim was narrowed to
# the operations it can honour truthfully. Anything needing to collect goes
# through `get_registry().get_adapter(slug).collect(window)`.

def available_slugs() -> list:
    """Every source slug any desk manifest declares."""
    return get_registry().slugs


class _SourceSlugView:
    """
    Read-only view of the configured source slugs.

    Supports exactly `slug in SCRAPERS`, `.keys()`, iteration and `len()`.
    Subscripting deliberately raises with an explanatory message rather than
    returning something that looks like a scraper and is not.
    """

    def __contains__(self, slug: str) -> bool:
        return slug in get_registry()

    def keys(self):
        return available_slugs()

    def __iter__(self):
        return iter(available_slugs())

    def __len__(self) -> int:
        return len(available_slugs())

    def __getitem__(self, slug):
        raise TypeError(
            "SCRAPERS is a slug view, not a scraper-class mapping. "
            "Use get_registry().get_adapter(%r).collect(window) instead." % (slug,)
        )


SCRAPERS = _SourceSlugView()


def hold_blank_original_bodies(candidates: list) -> tuple[list, int]:
    """Remove unextractable *stored inputs* from this run's model candidate list.

    A blank body is an extraction/recovery question, NEVER proof that the
    publisher issued no prose. Preserve those article rows and processing
    metadata unchanged; exclude them only from paid API dispatch so they
    cannot occupy fresh/backlog cap slots or repeatedly buy empty responses.

    Items are (article_id, title, original_body, url). Return a new list;
    callers keep their initial source data and all stored records intact.
    """
    ready = []
    withheld = 0
    for item in candidates:
        body = item[2]
        if isinstance(body, str) and body.strip():
            ready.append(item)
        else:
            withheld += 1
    return ready, withheld


def prior_processing_attempts(*stored_queue_lanes) -> dict[int, int]:
    """Carry recorded failure counts into every stored Daily retry lane.

    Previously only passed-relevance pending articles retained their counter.
    Never-scored backlog entries started again from attempt 1 on every run,
    so repeated model-format failures could not exhaust the five-attempt
    human-review pause budget. Do not invent history for newly scraped rows.
    """
    return {
        row["id"]: row["processing_attempts"]
        for lane in stored_queue_lanes
        for row in lane
        if row["processing_attempts"] is not None
    }


# ── Atomic-batch sources ─────────────────────────────────────────────────────
#
# Every source defaults to insert_article()'s per-article-own-commit design:
# a bad record costs only itself, and the other 340 PLA Daily articles from
# the same run are not held hostage by one. That default is deliberate and
# stays in place for every source not named here.
#
# Singapore is named here instead, following a bounded review of PR #69
# (2026-09-22): the corpus already holds two records a silent extraction
# defect damaged badly enough to need a governed, human-reviewed exclusion
# (DECISION_LOG.md, 2026-09-21) that SGMindefAdapter.extract()'s checks did
# not catch when it happened. A live scheduled run gets no such review before
# publishing, so for this source specifically, a batch commits completely or
# not at all -- see storage.db.insert_articles_atomic() and
# SGMindefAdapter.collect()'s own matching all-or-nothing gate.
ATOMIC_BATCH_SLUGS = frozenset({"sg_mindef_releases"})


def _catchup_max_days(adapter) -> int:
    """One bound for the window and for how long an unread page is owed."""
    return getattr(adapter, "production_catchup_max_days",
                   CATCHUP_MAX_LOOKBACK_DAYS)


def production_window(adapter, target_date: date,
                      last_success_lookup: Optional[Callable] = None,
                      ) -> CollectionWindow:
    """
    The window a scheduled run hands one adapter: its target date plus the
    adapter's own `production_lookback_days` (zero unless it declares more).

    One window for every source used to be built here with no lookback. For
    Singapore, whose adapter discovers strictly by the window it is given,
    that meant a release was collectable on its slug date and never again, so
    the first week of production lost three releases the shadow collector
    still holds (see `SGMindefAdapter.production_lookback_days`).

    An adapter that sets `production_catchup = True` (and only such an
    adapter) is handed more once its last successful collection is further
    back than its base: the days since then plus the base, capped at its own
    `production_catchup_max_days`. Matching one exact listing date lost every
    item listed on a day the scheduled run did not collect the source. No
    history, a lookup error, or a target date at or before the last success
    (e.g. an explicit `--date` earlier than the last success) keeps the base. A page a run could not read holds the last
    success at the run before it, so the page is listed again until it is read
    or has been owed for the cap. A past `--date` later than the last success is
    widened like any other run.

    A source that posts items under an earlier date also declares
    `production_late_days`. Its window stays as above, and `late_from` lets its
    scraper accept older dates on the listing pages; what is stored already is
    not requested. The reach never passes the latest retirement date, because the
    duplicate rules hold everything dated on or before it. A `--date` before the
    last success has no late reach.
    """
    base = getattr(adapter, "production_lookback_days", 0)
    if getattr(adapter, "production_catchup", False) is not True:
        return CollectionWindow(target_date=target_date, lookback_days=base)

    slug = getattr(adapter, "slug", None)
    cap = _catchup_max_days(adapter)
    lookup = last_success_lookup or (
        lambda name: db.get_last_successful_collection_date(name, cap))
    try:
        last_success = lookup(slug)
    except Exception as exc:
        logger.warning("%s: last successful collection unreadable (%s); "
                       "using the base window", slug, exc)
        last_success = None
    if last_success is None:
        return CollectionWindow(target_date=target_date, lookback_days=base)

    gap = (target_date - last_success).days
    # A base window is the source's margin for items stamped before they were
    # posted, so it is kept on top of the gap. The cap bounds the catch-up and
    # never shrinks a declared base window.
    lookback = max(base, min(cap, gap + base)) if gap > base else base
    if lookback > base:
        logger.info(
            "%s: catch-up window %s..%s (last successful collection %s)",
            slug, (target_date - timedelta(days=lookback)).isoformat(),
            target_date.isoformat(), last_success.isoformat())
    if lookback > base and cap > CATCHUP_MAX_LOOKBACK_DAYS:
        # Under a longer bound the added dates cost only what is not stored,
        # however long one of the source's pages stays owed.
        return CollectionWindow(
            target_date=target_date, lookback_days=lookback,
            skip_url=_stored_article_url,
            ordinary_from=target_date - timedelta(days=base))
    first = target_date - timedelta(days=lookback)
    late_from = _late_from(adapter, target_date) if gap >= 0 else None
    if late_from is not None and late_from < first:
        return CollectionWindow(
            target_date=target_date, lookback_days=lookback,
            skip_url=_stored_article_url, skip_copy=_stored_copy,
            ordinary_from=first, late_from=late_from)
    return CollectionWindow(target_date=target_date, lookback_days=lookback)


#: Listing pages an explicit recovery may read per section (the scraper's own
#: hard ceiling is the same value).
RECOVERY_MAX_LISTING_PAGES = 10


def explicit_window(adapter, target_date: date, lookback_days: int,
                    max_listing_pages: Optional[int] = None,
                    skip_url: Optional[Callable] = None) -> CollectionWindow:
    """
    The window of an explicit recovery run (`--lookback-days`): exactly the
    requested days, never widened or narrowed by the source's history. Only
    a catch-up adapter takes one, because only its dedup knows how to treat
    items dated before the target day.
    """
    if getattr(adapter, "production_catchup", False) is not True:
        raise ValueError("%s does not support a recovery window"
                         % getattr(adapter, "slug", "source"))
    cap = _catchup_max_days(adapter)
    if not 0 <= lookback_days <= cap:
        raise ValueError("lookback must be 0-%d" % cap)
    if max_listing_pages is not None and not (
            1 <= max_listing_pages <= RECOVERY_MAX_LISTING_PAGES):
        raise ValueError("listing pages must be 1-%d"
                         % RECOVERY_MAX_LISTING_PAGES)
    return CollectionWindow(target_date=target_date,
                            lookback_days=lookback_days,
                            max_listing_pages=max_listing_pages,
                            skip_url=skip_url)


def recovery_date_problem(slug: str, target_date: date) -> Optional[str]:
    """Why a recovery may not end on this date, or None.

    Days after the last successful collection belong to the ordinary catch-up.
    Recovering only some of them would move the last-success marker past the
    others, and the next ordinary window would skip them.
    """
    last = db.get_last_successful_collection_date(
        slug, _catchup_max_days(get_registry().get_adapter(slug)))
    if last is not None and target_date > last:
        return ("--date %s is after the last successful collection (%s); run "
                "the ordinary collection first" % (target_date, last))
    return None


def _stored_article_url(url: str) -> bool:
    """True when `articles` already holds this exact URL. Retired URLs are
    not skipped: they are fetched and refused by the usual dedup."""
    with db.get_conn() as conn:
        return conn.execute("SELECT 1 FROM articles WHERE url = ?",
                            (url,)).fetchone() is not None


def _late_from(adapter, target_date: date) -> Optional[date]:
    """The first date a late-posted item may carry, or None when the source
    declares no `production_late_days` or the retirement ledger is unreadable."""
    late = getattr(adapter, "production_late_days", 0)
    if not late:
        return None
    try:
        retired = db.get_latest_retirement_date()
    except Exception as exc:
        logger.warning("%s: retirement ledger unreadable (%s); late-posted items "
                       "are not requested", getattr(adapter, "slug", None), exc)
        return None
    late_from = target_date - timedelta(days=late)
    return late_from if retired is None else max(
        late_from, retired + timedelta(days=1))


def _stored_copy(slug: str, titles, listed: date) -> bool:
    """True when an article of that date is stored under one of the texts the
    listing shows for an item, and no fuller text could replace it.
    `set_aside_stored_duplicates` would set the item aside on every run, so it is
    not fetched. That rule lets a fuller text replace a stub, and any short
    article of the same source tier that is not analyzed, so those are no reason
    to skip."""
    wanted = {title_hash(title) for title in titles} - {None, ""}
    own = authority_priority({"source_slug": slug})
    return any(
        title_hash(row["title"]) in wanted
        and row["body_len"] >= STUB_BODY_CHARS
        and (authority_priority({"source_slug": row["slug"]}) > own
             or (authority_priority({"source_slug": row["slug"]}) == own
                 and row["analyzed_at"] is not None))
        for row in db.get_stored_title_rows_for_dates([listed.isoformat()]))


def _note_unread_before(adapter, target_date: date, explicit: bool) -> None:
    """Tell a catch-up adapter what its earlier runs could not read, and
    whether this run is a recovery or backfill of other dates."""
    slug, cap = adapter.slug, _catchup_max_days(adapter)
    try:
        adapter.unread_before = tuple(db.get_unread_pages(slug, cap))
        if adapter.unread_before:
            last = db.get_last_successful_collection_date(slug, cap)
            adapter.other_dates = explicit or (
                last is not None and target_date <= last)
    except Exception as exc:
        logger.warning("%s: earlier unread pages unknown (%s)", slug, exc)


def _store_atomic_batches(kw_passed: list, kw_rejected: list, run_id,
                          atomic_slugs=ATOMIC_BATCH_SLUGS):
    """
    Insert every atomic-batch source's articles as one all-or-nothing
    transaction per source, grouped from the combined (cross-source)
    kw_passed/kw_rejected lists Stage 4-6 already produced.

    Returns `(inserted, failed_slugs)`: `inserted` is the same
    `[(article_id, article), ...]` shape the ordinary per-article loop
    produces, for the articles that DID commit; `failed_slugs` names any
    source whose whole batch was rolled back, so the caller can record that
    source's run honestly instead of leaving it read as OK.
    """
    by_slug: dict = {}
    for a in kw_passed:
        slug = a.get("source_slug")
        if slug in atomic_slugs:
            by_slug.setdefault(slug, {"passed": [], "rejected": []})["passed"].append(a)
    for a in kw_rejected:
        slug = a.get("source_slug")
        if slug in atomic_slugs:
            by_slug.setdefault(slug, {"passed": [], "rejected": []})["rejected"].append(a)

    inserted: list = []
    failed_slugs: set = set()
    for slug, groups in by_slug.items():
        try:
            inserted.extend(
                db.insert_articles_atomic(groups["passed"], groups["rejected"], run_id)
            )
        except Exception as exc:
            logger.error(
                "%s: atomic batch insert failed — nothing from this run's "
                "%d-record batch was committed: %s",
                slug, len(groups["passed"]) + len(groups["rejected"]), exc,
            )
            failed_slugs.add(slug)
    return inserted, failed_slugs


# ── Pipeline ──────────────────────────────────────────────────────────────────

# ── Governed manual sources ──────────────────────────────────────────────────
#
# A manual source is fetched by nobody in this process. Its records enter the
# corpus through one governed, source-pinned admission; a manual source without
# one contributes nothing and says so. Every manual source gets the same
# dispatch, the same activation check, the same fixed-code error reporting and
# the same `source_run_results` row as a scraped source, so the liveness gate,
# the run aggregate and the desk pages read one lifecycle.

class GovernedOutcome(NamedTuple):
    """What one governed admission did, in run-result terms."""
    status: str
    new_documents: int = 0
    duplicates: int = 0
    error_detail: Optional[str] = None


@dataclass(frozen=True)
class GovernedAdmission:
    """One manual source's production path.

    `label` prefixes every error_detail so a row names its path, never source
    text. `inactive_reason()` returns None once the owner activation (and any
    source-use policy) permits the admission to run, else a fixed reason.
    `admit(run_id)` performs the admission and maps its receipt to an outcome;
    it may raise one of `holds` (whose str() is a fixed machine code) or any
    other exception (reported by type name only).
    """
    label: str
    inactive_reason: Callable[[], Optional[str]]
    admit: Callable[[Optional[int]], GovernedOutcome]
    holds: tuple = ()


_AWAITING_ACTIVATION = "governed admission awaiting owner activation"


def _receipt_outcome(admitted: int, unchanged: int, *, holds=()) -> GovernedOutcome:
    """Map an admission receipt to a status, the same way for every path."""
    if admitted:
        status = collection_status.OK
    elif holds:
        return GovernedOutcome(collection_status.OK_ALL_FILTERED,
                               duplicates=unchanged,
                               error_detail="held: " + ", ".join(sorted(set(holds))))
    elif unchanged:
        status = collection_status.OK_ALL_DUPLICATES
    else:
        status = collection_status.OK_NO_PUBLICATIONS
    return GovernedOutcome(status, new_documents=admitted, duplicates=unchanged)


# Korea: the released MND source index, bridged under its own sealed decision.

def _admit_korea_mnd(run_id: Optional[int]) -> dict:
    """Run the Korean MND bridge in its own explicit transaction."""
    from core import korea_corpus_bridge
    with db.get_conn() as conn:
        # The bridge issues BEGIN IMMEDIATE itself; the connection's implicit
        # transaction handling must not open one first.
        conn.isolation_level = None
        receipt = korea_corpus_bridge.apply(conn, run_id=run_id)
        receipt["originals_waiting"] = _korea_originals_waiting(conn)
        return receipt


def _korea_originals_waiting(conn) -> Optional[str]:
    """How many verified MND originals the upstream release has not published,
    from what this repository already holds; None when there are none.

    The metadata records name every release whose original was verified, and
    the release index names the published ones. The upstream writer publishes
    oldest-posted first, so an original that a release since its verification
    went past (a later one was published) is held there individually: it is
    counted but not dated. The oldest of the rest is named. Reporting only.
    """
    from core import korea_corpus_bridge, korea_published_originals
    index = korea_published_originals.read_release_index()
    settled = {rec["source_identity"] for rec in index}
    settled.update(korea_corpus_bridge.excluded_identities())
    waiting = [(posted, identity, admitted) for identity, posted, admitted in conn.execute(
        "SELECT source_identity, publisher_posted_date, admitted_at_utc "
        "FROM korea_official_source_records "
        "WHERE official_issuer='kr_mnd' AND public_scope='official_link_only' "
        "AND original_text_sha256 IS NOT NULL")
        if identity not in settled]
    if not waiting:
        return None
    queued = [admitted for posted, identity, admitted in waiting
              if not any(rec["released_at_utc"] > admitted
                         and (rec["publisher_posted_date"], rec["source_identity"])
                         > (posted, identity) for rec in index)]
    return "originals_waiting: %d" % len(waiting) + (
        ", oldest waiting since %s" % min(queued)[:10] if queued else "")


def _korea_admission(bridge=None) -> GovernedAdmission:
    from core.korea_corpus_bridge import SOURCE_SLUG, BridgeHold
    from core.korea_published_originals import PublishedKoreaHold
    bridge = bridge or _admit_korea_mnd

    def inactive_reason():
        import config
        return None if config.KOREA_DAILY_AUTOMATION_ENABLED else _AWAITING_ACTIVATION

    def admit(run_id):
        receipt = bridge(run_id)
        admitted, unchanged = len(receipt["admitted"]), len(receipt["unchanged"])
        logger.info(
            "%s: governed admission — %d admitted, %d unchanged, %d held, "
            "%d withdrawn, %d excluded, %d deferred", SOURCE_SLUG, admitted,
            unchanged, len(receipt["held"]), len(receipt["withdrawn"]),
            len(receipt["excluded"]), len(receipt["deferred"]))
        for item in receipt["held"] + receipt["withdrawn"]:
            logger.warning("%s: %s %s", SOURCE_SLUG, item["source_identity"],
                           item["reason"])
        # Held and withdrawn Korea items are logged individually above and are
        # not a filter on this run's new material, so the status keeps its
        # established meaning: OK / all duplicates / nothing new. Originals still
        # waiting upstream are named beside it.
        return _receipt_outcome(admitted, unchanged)._replace(
            error_detail=receipt.get("originals_waiting"))

    return GovernedAdmission("korea_corpus_bridge", inactive_reason, admit,
                             holds=(BridgeHold, PublishedKoreaHold))


# Shared Daily: independently signed machine-output envelopes from private
# custody (core/daily_sources.py). Public Daily never fetches these sources.

# While False, a missing collection block (every schema /1 envelope) is "no
# verdict". Flip only after every enabled, non-attended family signs /2; see
# docs/desks/MIGRATION.md.
_REQUIRE_COLLECTION_ATTESTATION = False


def _with_collection(base: GovernedOutcome, verdict) -> GovernedOutcome:
    """base, or the collection verdict's status over it. Counts and the
    existing 'held:' detail are kept, as in _combine_lanes."""
    if verdict is None:
        return base
    status, detail = verdict
    return GovernedOutcome(status, base.new_documents, base.duplicates,
                           "; ".join(d for d in (detail, base.error_detail) if d))


def _with_links(base: GovernedOutcome, links, explained: int = 0) -> GovernedOutcome:
    """base plus the official links this run admitted: {"new": n, "held:<code>": n}.

    Signers repeat links, so an unchanged link is not news and leaves a quiet
    day quiet. A new link is new material; a failure stays a failure and keeps
    the count. `explained` new links are already in base as records admitted by
    the same run, so each release counts once. The count is stored, so the health
    check can tell a run that admitted records from one that admitted links only.
    """
    if not isinstance(links, dict):
        return base
    new = links.get("new", 0)
    parts = ["%d new" % new] if new else []
    if new and explained:
        parts.append("%d explained" % explained)
    parts += ["%d held (%s)" % (n, _vn_code(k[5:])) for k, n in sorted(links.items())
              if k.startswith("held:")]
    if not parts:
        return base
    status = base.status
    if new and not collection_status.is_failure(status):
        status = collection_status.OK
    elif status in (collection_status.OK_NO_PUBLICATIONS, collection_status.OK_ALL_DUPLICATES):
        status = collection_status.OK_ALL_FILTERED
    return GovernedOutcome(status, base.new_documents + new - explained, base.duplicates, "; ".join(
        d for d in (base.error_detail, "official_links: " + ", ".join(parts)) if d))


def _explained_in_run(family: str, identities) -> int:
    """How many links admitted by this run also got their explanation in it.

    An explanation needs its link first, so one for a link that is new this run
    was admitted by this run too.
    """
    import sqlite3
    from contextlib import closing
    if not identities:
        return 0
    ensure(DB_PATH)
    with closing(sqlite3.connect(str(DB_PATH), timeout=30)) as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM daily_machine_records WHERE source_family=? "
            "AND source_identity IN (%s)" % ",".join("?" * len(identities)),
            (family, *identities)).fetchone()[0]


def _with_link_step(base: GovernedOutcome, receipt: dict, explained: int = 0) -> GovernedOutcome:
    """base plus what the family's separate link-parent step recorded.

    A step that received no envelope, refused it or died is a failure of this
    run, never a quiet day.
    """
    if receipt.get("status") == "ok":
        links = {"new": receipt.get("admitted", 0)}
        if receipt.get("held"):
            links["held:source_version_changed"] = len(receipt["held"])
        for code in (receipt.get("refused") or {}).values():
            links["held:%s" % code] = links.get("held:%s" % code, 0) + 1
        return _with_links(base, links, explained)
    if receipt.get("status") == "no_link_envelope_delivered":
        status, detail = collection_status.FETCH_FAILURE, "no signed envelope delivered this run"
    else:
        status, detail = collection_status.ADAPTER_ERROR, _vn_code(receipt.get("reason"))
    return GovernedOutcome(
        base.status if collection_status.is_failure(base.status) else status,
        base.new_documents, base.duplicates,
        "; ".join(d for d in (base.error_detail, "official_links: " + detail) if d))


def _daily_admission(family: str, *, intake=None, clock=None) -> GovernedAdmission:
    from processing.daily_intake import IntakeHold

    def link_step():
        from core.daily_sources import link_receipt
        intake_dir = os.environ.get("IPR_DAILY_INTAKE_DIR")
        return link_receipt(intake_dir, family) if intake_dir else None

    def records_inactive():
        if os.environ.get("IPR_PRIVATE_DAILY_ENABLED") != "true":
            return _AWAITING_ACTIVATION
        from core.daily_sources import attended_pilot_gate
        gated, pilot = attended_pilot_gate(family)
        if gated and pilot is None:
            return "attended pilot gate closed"
        from processing.daily_intake import load_policy
        flags = load_policy()["sources"][family]
        if not all(flags[k] for k in ("private_model_processing",
                                      "public_machine_explanation",
                                      "unattended_release")):
            return "source-use policy withholds unattended release"
        from core.daily_sources import source_for
        source = source_for(family)
        if source is not None and not source.public_switch_on():
            return "owner public switch is off"
        return None

    def inactive_reason():
        # Links have their own switch: a run can admit them while the record
        # lane is off, and the row must still say so.
        return records_inactive() if link_step() is None else None

    def admit(run_id):
        links = link_step()
        if links is None:
            return admit_records(run_id)
        reason = records_inactive()
        try:
            base = (GovernedOutcome(collection_status.SKIPPED_DISABLED, error_detail=reason)
                    if reason else admit_records(run_id))
        except Exception as exc:
            # This run's links are already public, so a refused record envelope
            # must not take them out of the row. Fixed codes only, as the
            # dispatcher reports.
            code = exc if isinstance(exc, IntakeHold) else _exception_kind(exc)
            base = GovernedOutcome(collection_status.ADAPTER_ERROR,
                                   error_detail="daily_intake: %s" % code)
        return _with_link_step(base, links, _explained_in_run(
            family, links.get("admitted_identities")))

    def admit_records(run_id):
        intake_dir = os.environ.get("IPR_DAILY_INTAKE_DIR")
        if not intake_dir:
            return GovernedOutcome(collection_status.SKIPPED_DISABLED,
                                   error_detail="no shared Daily intake directory configured")
        from core.daily_sources import attended_only, source_for
        source = source_for(family)
        evidence = source.evidence_outcome(intake_dir) if source is not None else None
        if evidence is not None:
            # Source-wide evidence failed upstream (JCG: the terms page). The
            # machine envelope may predate that run (signed before it, or its
            # re-sign failed), so nothing is admitted from it; its withdrawals
            # wait for valid evidence too. Reported, never read as a quiet day.
            status, detail = evidence
            logger.warning("%s: %s", family, detail)
            return GovernedOutcome(status, error_detail=detail)
        from processing.daily_runner import intake_family
        receipt = (intake or intake_family)(DB_PATH, intake_dir, family)
        if receipt is None:
            # The fetch step was enabled for this family and delivered nothing.
            # This process cannot tell an outage from a silent private side,
            # so it reports the fact and lets the run aggregate carry it.
            return GovernedOutcome(collection_status.FETCH_FAILURE,
                                   error_detail="no signed envelope delivered this run")
        admitted = receipt["admitted"]
        unchanged = max(receipt["records"] - admitted, 0)
        signed_held = len(receipt.get("signed_held") or ())
        logger.info("%s: governed admission — %d records, %d admitted, %d held, %d signed_held",
                    family, receipt["records"], admitted, len(receipt["holds"]), signed_held)
        if "originals_admitted" in receipt:
            # Like the records line: the signer re-sends every pinned component,
            # so a replay of an already public one is unchanged, not a failure.
            logger.info("%s: %d original components admitted, %d unchanged", family,
                        receipt["originals_admitted"], receipt.get("originals_unchanged", 0))
        base = _receipt_outcome(admitted, unchanged, holds=receipt["holds"])
        if signed_held:
            # Reporting only: persistent paused holds never change the status.
            base = GovernedOutcome(base.status, base.new_documents, base.duplicates,
                                   "; ".join(d for d in (base.error_detail,
                                             "signed_held: %d" % signed_held) if d))
        if attended_only(family):
            # An operator-run pilot has no scheduled collector to attest.
            return base
        from core.collection import attempts
        cron, grace = source.collection_expectation()
        return _with_collection(base, attempts.verdict(
            receipt.get("collection"), now=(clock or _utcnow)(), cron_utc=cron,
            grace_hours=grace, require_attestation=_REQUIRE_COLLECTION_ATTESTATION))

    return GovernedAdmission("daily_intake", inactive_reason, admit,
                             holds=(IntakeHold,))


# Japan: verified official link metadata from the isolated shadow collector's
# branch, under config/japan_mod_official_link_policy.json. No fetch.

def _with_not_retrieved(base: GovernedOutcome, gaps) -> GovernedOutcome:
    """base plus how many listed items the collector could not retrieve.

    Reporting only, like signed_held: the status never changes. Without a count
    the detail says so; a missing count is never a zero.
    """
    part = "unknown"
    if gaps:
        part = "%d blocked" % gaps["blocked"]
        if gaps["newest"]:
            part += ", newest %s" % gaps["newest"]
        part += ", %d other, as of %s" % (gaps["other"], gaps["as_of"])
        if gaps["stale"]:
            part += ", stale"
    return base._replace(error_detail="; ".join(
        d for d in (base.error_detail, "not_retrieved: " + part) if d))


def _japan_admission(*, admit_links=None, resolve_commit=None) -> GovernedAdmission:
    from core.japan_mod_official_links import SOURCE_REF
    from core.regional_official_link_release import RegionalLinkHold

    def inactive_reason():
        if os.environ.get("JAPAN_MOD_OFFICIAL_LINKS_ENABLED") != "true":
            return _AWAITING_ACTIVATION
        return None

    def _resolve_commit():
        import subprocess
        from pathlib import Path as _Path
        root = str(_Path(__file__).resolve().parent)
        proc = subprocess.run(
            ["git", "-C", root, "rev-parse", "--verify",
             "refs/remotes/origin/%s^{commit}" % SOURCE_REF],
            capture_output=True, text=True, timeout=30)
        return proc.stdout.strip() if proc.returncode == 0 else None

    def admit(run_id):
        commit = (resolve_commit or _resolve_commit)()
        if not commit:
            return _with_not_retrieved(
                GovernedOutcome(collection_status.LISTING_FAILURE,
                                error_detail="japan_mod_source_ref_unavailable"), None)
        from scripts.admit_japan_mod_official_links import run as _run_links
        from pathlib import Path as _Path
        root = str(_Path(__file__).resolve().parent)
        try:
            receipt = (admit_links or _run_links)(root, commit, DB_PATH)
        except Exception as exc:
            # Fixed codes only, as the dispatcher reports.
            code = exc if isinstance(exc, RegionalLinkHold) else _exception_kind(exc)
            return _with_not_retrieved(
                GovernedOutcome(collection_status.ADAPTER_ERROR,
                                error_detail="japan_mod_official_links: %s" % code), None)
        new, unchanged = receipt["new_official_links"], receipt["unchanged_official_links"]
        logger.info("jp_mod_news_ja: governed admission — %d new official links, "
                    "%d unchanged", new, unchanged)
        return _with_not_retrieved(_receipt_outcome(new, unchanged),
                                   receipt.get("not_retrieved"))

    return GovernedAdmission("japan_mod_official_links", inactive_reason, admit,
                             holds=(RegionalLinkHold,))


# United States: official press-release listing metadata preserved by the
# isolated USCC and Treasury shadow collectors on their own branches, admitted
# under the owner's standing metadata-only approval of 2026-10-15
# (docs/engineering/USCC_METADATA_ONLY_PRODUCTION_RELEASE_2026-10-15.md,
# docs/engineering/US_TREASURY_LIVE_METADATA_ADMISSION_2026-10-15.md). The
# Daily workflow clones each preserved history into a run-local checkout and
# names it through the environment; nothing here fetches a publisher.

class _USMetadataFamily(NamedTuple):
    label: str
    checkout_env: str
    unavailable_code: str
    importer: str          # scripts module whose run(checkout, db) admits
    hold: tuple            # (module, class name) of the fixed-code hold


_US_METADATA_FAMILIES = {
    "uscc_press_official_metadata": _USMetadataFamily(
        "uscc_official_metadata", "IPR_USCC_SOURCE_CHECKOUT",
        "uscc_source_checkout_unavailable",
        "scripts.admit_uscc_official_metadata",
        ("core.uscc_official_metadata", "USCCAdmissionHold")),
    "us_treasury_press_official_metadata": _USMetadataFamily(
        "treasury_official_metadata", "IPR_US_TREASURY_SOURCE_CHECKOUT",
        "treasury_source_checkout_unavailable",
        "scripts.admit_us_treasury_official_metadata",
        ("core.us_treasury_official_metadata", "TreasuryAdmissionHold")),
}

_US_HISTORY_NOT_DELIVERED = "preserved source history not delivered to this run"


def _us_metadata_admission(slug: str, *, admit_metadata=None) -> GovernedAdmission:
    import importlib
    family = _US_METADATA_FAMILIES[slug]
    hold = getattr(importlib.import_module(family.hold[0]), family.hold[1])

    def inactive_reason():
        # The approval is standing, so there is no activation variable to
        # await: a run that was not handed the preserved history simply has
        # nothing to admit, and says so without failing.
        if not os.environ.get(family.checkout_env):
            return _US_HISTORY_NOT_DELIVERED
        return None

    def admit(run_id):
        from pathlib import Path as _Path
        checkout = _Path(os.environ[family.checkout_env])
        if not (checkout / ".git").exists():
            return GovernedOutcome(collection_status.LISTING_FAILURE,
                                   error_detail=family.unavailable_code)
        run_import = admit_metadata or importlib.import_module(family.importer).run
        # The importer opens its own connection, pins the checkout's HEAD,
        # validates every preserved observation and admits in one immediate
        # transaction, exactly as the retired release job invoked it.
        receipt = run_import(checkout, DB_PATH)
        new = receipt["new_official_metadata_records"]
        logger.info("%s: governed admission — %d new official metadata records "
                    "from %d preserved observations at %s", slug, new,
                    receipt["observations"], receipt["source_commit_sha"][:12])
        # One link whose URL or date no longer matches its admitted record is
        # held alone: the record stands and every other link is admitted.
        held = receipt["held_identities"]
        parts = []
        if held:
            logger.warning("%s: held as admitted_source_identity_changed: %s",
                           slug, ", ".join(held))
            parts.append("held: admitted_source_identity_changed (%d)" % len(held))
        # The history replays in full however old it is, so the row names its
        # newest capture day (the importer has just validated every file name):
        # the health check must not read a stopped collector as "nothing new".
        captures = sorted(p.name[:10] for p in (checkout / "observations").glob("*.json"))
        parts.append("capture as of %s" % captures[-1] if captures
                     else "capture date unknown")
        detail = "; ".join(parts) or None
        if new:
            return GovernedOutcome(collection_status.OK, new_documents=new,
                                   error_detail=detail)
        if held:
            return GovernedOutcome(collection_status.OK_ALL_FILTERED, error_detail=detail)
        # The whole preserved history was re-examined and is already admitted.
        # The receipt counts observation files, not records, so no duplicate
        # figure is claimed for the row.
        return GovernedOutcome(collection_status.OK_ALL_DUPLICATES, error_detail=detail)

    return GovernedAdmission(family.label, inactive_reason, admit, holds=(hold,))


# Vietnam: the private runner's signed article handoff and the Government
# Office bibliographic collector. Each writes pla_watch.db in its own Daily
# step before this process starts; the handoff replaces the database file
# atomically and so cannot run under this process's open connections. These
# admissions therefore report what those steps recorded for this run rather
# than repeat them. Activation stays with each step's own owner variable.

_VN_HANDOFF_RECEIPT_ENV = "IPR_VIETNAM_HANDOFF_RECEIPT"
# The private runner signs a fresh envelope on every scheduled run, including
# runs that publish nothing. One older than this was re-served after a missed
# private run: its records are duplicates, not evidence of a quiet source.
# This is only a backstop. A fresh signed handoff does not show a fresh
# collection: the per-family `collection` facts (core/collection/attempts.py)
# report that, and the signer is fresh even when the latest attempt failed.
_VN_HANDOFF_MAX_AGE = timedelta(hours=36)
_VN_CODE = re.compile(r"[a-z0-9_]{1,80}")
_VN_RUN = re.compile(r"[A-Za-z0-9_.-]{1,80}")
_VN_HANDOFF_LANE = "vietnam_daily_handoff"
_VN_METADATA_LANE = "vpcp_bibliographic_metadata"


def _vn_code(value) -> str:
    """A receipt's reason only when it is a fixed machine code."""
    # GitHub did not give the handoff: a refused token, a missing file or a
    # malformed answer. The step log prints the HTTP status;
    # scripts/check_credential_expiry.py names a token that is the cause. A read
    # GitHub never answered arrives as private_repository_unanswered.
    if value == "GitHub API unavailable, denied or malformed":
        return "private_repository_unreadable"
    return value if isinstance(value, str) and _VN_CODE.fullmatch(value) else "unclassified_hold"


def _vn_handoff_inactive() -> Optional[str]:
    # Parity with the "Admit Vietnam Daily handoff" step's own condition.
    if os.environ.get("VIETNAM_DAILY_HANDOFF_ENABLED") != "true":
        return _AWAITING_ACTIVATION
    if os.environ.get("VPCP_METADATA_ONLY") == "true":
        return "metadata-only run: Vietnam handoff not admitted"
    return None


def _vn_dispositions_detail(family: str, run: str, by_family,
                            crossed: int = 0) -> Optional[str]:
    """The private bridge's signed outcome counts for this family, as a fixed-code
    detail; None when there is nothing beyond published records, which by_family
    already reports, or the signer is switched off. A receipt that should carry
    the counts and does not says so. Signed published
    outcomes beyond the records that crossed in the envelope (``crossed``) wait
    for a later one; they are counted so the health check can tell a publication
    gap from a quiet source. Items the owner withholds have their own code."""
    from core.vietnam_daily_handoff import (DISPOSITIONS, SIGN_DISPOSITIONS,
                                            valid_dispositions)
    if not isinstance(by_family, dict) or by_family.get(family) is None:
        return "private bridge: dispositions_missing" if SIGN_DISPOSITIONS else None
    from core.vietnam_daily_qa import PUBLISHED
    block = by_family[family]
    if not valid_dispositions(block):
        logger.warning("%s: handoff run %s — private bridge dispositions invalid", family, run)
        return "private bridge: dispositions_invalid"
    counts = ", ".join("%d %s" % (block[code], code) for code in DISPOSITIONS
                       if block.get(code))
    logger.info("%s: handoff run %s — private bridge: %s", family, run, counts or "no outcomes")
    parts = ["%d %s" % (block[code], code) for code in DISPOSITIONS
             if code != PUBLISHED and block.get(code)]
    if block.get(PUBLISHED, 0) > crossed:
        parts.append("%d published not delivered" % (block[PUBLISHED] - crossed))
    return "private bridge: " + ", ".join(parts) if parts else None


def _vn_handoff_outcome(family: str, now: datetime) -> GovernedOutcome:
    """This family's share of the handoff step's printed receipt."""
    from pathlib import Path as _Path
    from core.vietnam_corpus_bridge import DUPLICATE
    from core.vietnam_daily_qa import PUBLISHED
    path = os.environ.get(_VN_HANDOFF_RECEIPT_ENV)
    if not path:
        # Activation was on: a missing required receipt path is a reporting
        # failure, not evidence that this source was intentionally disabled.
        return GovernedOutcome(collection_status.FETCH_FAILURE,
                               error_detail="no Vietnam handoff receipt path configured")
    try:
        receipt = json.loads(_Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return GovernedOutcome(collection_status.FETCH_FAILURE,
                               error_detail="no handoff receipt recorded this run")
    except (OSError, ValueError):
        return GovernedOutcome(collection_status.ADAPTER_ERROR,
                               error_detail="%s: receipt_unreadable" % _VN_HANDOFF_LANE)
    if not isinstance(receipt, dict) or receipt.get("status") != "OK":
        reason = receipt.get("reason") if isinstance(receipt, dict) else None
        return GovernedOutcome(collection_status.ADAPTER_ERROR,
                               error_detail="%s: %s" % (_VN_HANDOFF_LANE, _vn_code(reason)))
    run = receipt.get("run_id")
    if not (isinstance(run, str) and _VN_RUN.fullmatch(run)):
        run = "unidentified"
    try:
        generated = datetime.fromisoformat(receipt["generated_utc"].replace("Z", "+00:00"))
        if generated.tzinfo is None:
            generated = generated.replace(tzinfo=timezone.utc)
        tally = receipt["by_family"].get(family)
    except (KeyError, TypeError, AttributeError, ValueError):
        return GovernedOutcome(collection_status.ADAPTER_ERROR,
                               error_detail="%s: receipt_unreadable" % _VN_HANDOFF_LANE)
    if now - generated > _VN_HANDOFF_MAX_AGE:
        # Still admitted: after missed runs it can hold what an earlier Daily
        # never received. The run is a failure and keeps what it added.
        counts = tally if isinstance(tally, dict) else {}
        links = receipt.get("links_by_family")
        return _with_links(
            GovernedOutcome(collection_status.FETCH_FAILURE, counts.get(PUBLISHED, 0),
                            counts.get(DUPLICATE, 0),
                            "signed handoff not refreshed since %s (run %s)"
                            % (generated.strftime("%Y-%m-%dT%H:%MZ"), run)),
            links.get(family) if isinstance(links, dict) else None)
    if not isinstance(tally, dict):
        return GovernedOutcome(collection_status.FETCH_FAILURE,
                               error_detail="signed handoff (run %s) carried no report "
                               "for this family" % run)
    admitted, unchanged = tally.get(PUBLISHED, 0), tally.get(DUPLICATE, 0)
    holds = [_vn_code(k.replace(":", "_").lower()) for k in tally
             if k not in (PUBLISHED, DUPLICATE)]
    logger.info("%s: handoff run %s — %d admitted, %d unchanged, %d held",
                family, run, admitted, unchanged, len(holds))
    from core.collection import attempts
    by_collection = receipt.get("collection_by_family")
    facts = by_collection.get(family) if isinstance(by_collection, dict) else None
    bridge_by_family = receipt.get("bridge_by_family", {})
    bridge_status = bridge_by_family.get(family) if isinstance(bridge_by_family, dict) else None
    if bridge_status in ("bridge_failed", "bridge_result_invalid", "held_source",
                         "private_source_unavailable"):
        status = {
            "bridge_failed": collection_status.ANALYSIS_FAILURE,
            "bridge_result_invalid": collection_status.ADAPTER_ERROR,
            "held_source": collection_status.ANALYSIS_FAILURE,
            "private_source_unavailable": collection_status.FETCH_FAILURE,
        }[bridge_status]
        outcome = GovernedOutcome(status, error_detail="Vietnam bridge: %s (run %s)"
                                  % (bridge_status, run))
    else:
        latest = facts.get("latest") if isinstance(facts, dict) else None
        if isinstance(latest, dict) and latest.get("result") == collection_status.OK_ALL_FILTERED:
            holds.append("collection_all_filtered")
        outcome = _receipt_outcome(admitted, unchanged, holds=holds)
        private = _vn_dispositions_detail(
            family, run, receipt.get("dispositions_by_family"),
            sum(n for n in tally.values() if type(n) is int))
        if private:
            # Reporting only: the private bridge's outcomes never change the
            # status or the admitted/unchanged counts read from by_family.
            outcome = GovernedOutcome(outcome.status, outcome.new_documents, outcome.duplicates,
                                      "; ".join(d for d in (outcome.error_detail, private) if d))
        links = receipt.get("links_by_family")
        outcome = _with_links(outcome, links.get(family) if isinstance(links, dict) else None)
    # private vietnam_private_first_collector.yml: cron '17 18 * * *'
    return _with_collection(
        outcome,
        attempts.verdict(facts, now=now, cron_utc="18:17", grace_hours=14,
                         require_attestation=_REQUIRE_COLLECTION_ATTESTATION))


def _vpcp_metadata_inactive() -> Optional[str]:
    # Parity with the bibliographic collection step's own condition.
    if os.environ.get("VIETNAM_VPCP_METADATA_ENABLED") != "true":
        return _AWAITING_ACTIVATION
    return None


def _vpcp_metadata_outcome(read_report=None) -> GovernedOutcome:
    """The collector's own run record for this workflow run and attempt."""
    run = os.environ.get("GITHUB_RUN_ID")
    if not run:
        # This collector is enabled but its run cannot be authenticated to
        # a run/attempt: do not misreport missing evidence as an inactive lane.
        return GovernedOutcome(collection_status.FETCH_FAILURE,
                               error_detail="no workflow run to match a collection record")
    source_run = "%s-%s" % (run, os.environ.get("GITHUB_RUN_ATTEMPT", "1"))
    report = (read_report or _read_vpcp_collection_report)(source_run)
    if report is None:
        # The step was enabled and recorded nothing: it failed before its
        # transaction committed. Missed, not quiet.
        return GovernedOutcome(collection_status.FETCH_FAILURE,
                               error_detail="no bibliographic collection recorded this run")
    if report.get("status") == "held":
        return GovernedOutcome(collection_status.LISTING_FAILURE,
                               error_detail="%s: %s" % (_VN_METADATA_LANE,
                                                        _vn_code(report.get("hold_reason"))))
    admitted = report.get("new", 0) + report.get("revised", 0)
    held = report.get("held", 0)
    filtered_new = report.get("filtered_new", 0)
    logger.info("vn_vpcp_official_documents_vi: bibliographic run %s — %d new, "
                "%d revised, %d unchanged, %d held", source_run, report.get("new", 0),
                report.get("revised", 0), report.get("unchanged", 0), held)
    if filtered_new and not admitted and not held:
        return GovernedOutcome(
            collection_status.OK_ALL_FILTERED, duplicates=report.get("unchanged", 0),
            error_detail="%d first seen outside the subject index" % filtered_new)
    return _receipt_outcome(admitted, report.get("unchanged", 0),
                            holds=("%d_records_held" % held,) if held else ())


def _read_vpcp_collection_report(source_run: str) -> Optional[dict]:
    from scripts.collect_vietnam_government_documents import FAMILY
    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT report_json FROM official_document_collection_runs "
            "WHERE source_family=? AND source_run=?", (FAMILY, source_run)).fetchone()
    return json.loads(row[0]) if row else None


def _combine_lanes(lanes: list) -> GovernedOutcome:
    """One row for a source fed by more than one lane.

    A failed lane always shows, so a missed lane is never hidden by a quiet or
    productive one; otherwise new material, then holds, then duplicates, and
    the source is quiet only when every lane is quiet. Counts are summed.
    """
    new = sum(o.new_documents for _, o in lanes)
    dups = sum(o.duplicates for _, o in lanes)
    # A handoff detail already starts with its lane name.
    details = [o.error_detail if o.error_detail.startswith(name + ": ")
               else "%s: %s" % (name, o.error_detail)
               for name, o in lanes if o.error_detail]
    detail = "; ".join(details) or None
    statuses = [o.status for _, o in lanes]
    for status in statuses:
        if collection_status.is_failure(status):
            return GovernedOutcome(status, new, dups, detail)
    for status in (collection_status.OK, collection_status.OK_ALL_FILTERED,
                   collection_status.OK_ALL_DUPLICATES):
        if status in statuses:
            return GovernedOutcome(status, new, dups, detail)
    return GovernedOutcome(collection_status.OK_NO_PUBLICATIONS, new, dups, detail)


def _vietnam_handoff_admission(family: str, *, clock=None) -> GovernedAdmission:
    def admit(run_id):
        return _vn_handoff_outcome(family, (clock or _utcnow)())

    return GovernedAdmission(_VN_HANDOFF_LANE, _vn_handoff_inactive, admit)


def _vpcp_admission(*, clock=None, read_report=None) -> GovernedAdmission:
    from scripts.collect_vietnam_government_documents import FAMILY

    def inactive_reason():
        handoff, metadata = _vn_handoff_inactive(), _vpcp_metadata_inactive()
        return handoff if handoff and metadata else None

    def admit(run_id):
        lanes = []
        if not _vpcp_metadata_inactive():
            lanes.append((_VN_METADATA_LANE, _vpcp_metadata_outcome(read_report)))
        if not _vn_handoff_inactive():
            lanes.append((_VN_HANDOFF_LANE,
                          _vn_handoff_outcome(FAMILY, (clock or _utcnow)())))
        if len(lanes) == 1:
            return lanes[0][1]
        return _combine_lanes(lanes)

    return GovernedAdmission("vietnam_vpcp", inactive_reason, admit)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _taiwan_admission() -> GovernedAdmission:
    from core import tw_mofa_links as tw
    from scraper.sources.desk_shadow_http import Refused
    from scraper.sources.tw_mofa import Ministry

    def admit(run_id):
        run, sha = tw.daily_identity()
        try:
            batch = Ministry().collect()
        except Refused as exc:
            return GovernedOutcome(exc.status, error_detail="tw_mofa_en: publisher request refused")
        with db.get_conn() as conn:
            new, unchanged, held = tw.admit(conn, batch, run, sha)
        outcome = _receipt_outcome(new, unchanged)
        if held:
            detail = f"tw_mofa_en: {held} index entries awaiting feed agreement"
            logger.warning(detail)
            return outcome._replace(error_detail=detail)
        return outcome

    return GovernedAdmission(tw.FAMILY, tw.inactive_reason, admit, (tw.Hold,))


def _governed_admissions() -> dict:
    """slug → GovernedAdmission for every manual source with a production path."""
    from core import korea_corpus_bridge
    from core import japan_mod_official_links
    from core.daily_sources import SOURCES
    out = {korea_corpus_bridge.SOURCE_SLUG: _korea_admission()}
    for family, source in SOURCES.items():
        if source.desk_registered:
            out[family] = _daily_admission(family)
    out[japan_mod_official_links.FAMILY] = _japan_admission()
    out["tw_mofa_en"] = _taiwan_admission()
    for slug in _US_METADATA_FAMILIES:
        out[slug] = _us_metadata_admission(slug)
    # Only the registered Vietnam families; the MOIT families remain
    # unregistered and so receive no run-result row at all.
    out["vn_mps_foreign_affairs_vi"] = _vietnam_handoff_admission("vn_mps_foreign_affairs_vi")
    out["vn_vpcp_official_documents_vi"] = _vpcp_admission()
    return out


def _exception_kind(exc: BaseException) -> str:
    """The exception's type name, plus SQLite's fixed result-code name.

    Never str(exc): a message can carry SQL or source text. The code name
    (e.g. SQLITE_BUSY) is one of SQLite's fixed constants and is what tells a
    lock apart from a schema or I/O fault.
    """
    code = getattr(exc, "sqlite_errorname", None)
    if isinstance(code, str) and re.fullmatch(r"SQLITE_[A-Z_]{1,40}", code):
        return "%s[%s]" % (type(exc).__name__, code)
    return type(exc).__name__


def run_governed_manual_sources(manual_slugs: list, run_id: Optional[int],
                                registry, errors: list, *,
                                dry_run: bool = False) -> list:
    """One honest SourceRunResult per manual source; never raises."""
    from core.collection.contract import SourceRunResult

    governed = _governed_admissions()
    results = []
    for slug in manual_slugs:
        desk_id = registry.get_source(slug).desk_id
        entry = governed.get(slug)

        def _result(status, detail=None, new=0, dups=0):
            return SourceRunResult(source_slug=slug, status=status,
                                   desk_id=desk_id, new_documents=new,
                                   duplicates=dups, error_detail=detail)

        if entry is None:
            results.append(_result(collection_status.SKIPPED_DISABLED,
                                   "manual source with no governed admission"))
            continue
        try:
            reason = entry.inactive_reason()
            if reason:
                logger.info("%s: %s", slug, reason)
                results.append(_result(collection_status.SKIPPED_DISABLED, reason))
                continue
            if dry_run:
                results.append(_result(collection_status.SKIPPED_DISABLED,
                                       "dry run: governed admission not run"))
                continue
            outcome = entry.admit(run_id)
        except entry.holds as exc:
            # Fixed machine code only; never source text.
            msg = "%s: governed admission held — %s" % (slug, exc)
            logger.error(msg)
            errors.append(msg)
            results.append(_result(collection_status.ADAPTER_ERROR,
                                   "%s: %s" % (entry.label, exc)))
            continue
        except Exception as exc:
            kind = _exception_kind(exc)
            msg = "%s: governed admission failed — %s" % (slug, kind)
            logger.error(msg)
            errors.append(msg)
            results.append(_result(collection_status.ADAPTER_ERROR,
                                   "%s: %s" % (entry.label, kind)))
            continue

        if collection_status.is_failure(outcome.status):
            msg = "%s: governed admission failed — %s" % (slug, outcome.error_detail)
            logger.error(msg)
            errors.append(msg)
        results.append(_result(outcome.status, outcome.error_detail,
                               new=outcome.new_documents, dups=outcome.duplicates))
    return results


def run(
    sources:         list[str],
    target_date:     date,
    dry_run:         bool = False,
    no_analysis:     bool = False,
    lookback_days:   Optional[int] = None,
    max_listing_pages: Optional[int] = None,
) -> None:
    # C1 provides only a validated private-mode inspection seam. Collection,
    # analysis and checkpoint lifecycle wiring belongs to separately reviewed
    # C2. Refuse before directories, initialization, collector or model work.
    private_context = db.current_database_context()
    if private_context is not None:
        from core.evidence_snapshot import require
        private_context.validate()
        require(dry_run is True, "custody_pipeline_not_integrated")
        logger.info("Fictional custody dry run: verified database; no execution")
        return
    start_time = datetime.now()
    logger.info("=== PLA Watch pipeline — %s ===", target_date.isoformat())
    logger.info("Sources: %s | dry-run: %s", sources, dry_run)
    if no_analysis:
        logger.warning(
            "--no-analysis: scraping and storing only. Articles keep "
            "passed_relevance NULL and drain as backlog on a later run."
        )
    logger.info(
        "Models: relevance=%s  analysis=%s  | cap=%d",
        RELEVANCE_MODEL, ANALYSIS_MODEL, DAILY_ANALYSIS_CAP,
    )
    logger.info("Task models: translation=%s summary=%s categorization=%s fallback=%s",
                TRANSLATION_MODEL or ANALYSIS_MODEL, SUMMARY_MODEL or ANALYSIS_MODEL,
                CATEGORIZATION_MODEL or ANALYSIS_MODEL, FALLBACK_MODEL or "disabled")
    if dry_run:
        logger.info("DRY RUN — no DB writes, no API calls")

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    db.init_db()
    if lookback_days is not None:
        for slug in sources:
            problem = recovery_date_problem(slug, target_date)
            if problem:
                logger.error("Recovery refused, nothing collected: %s", problem)
                sys.exit(2)
    run_id = None if dry_run else db.start_scrape_run()

    all_scraped: list[dict] = []
    errors:      list[str]  = []

    # ── Stage 3: Scrape ───────────────────────────────────────────────────────
    #
    # Every source now produces an explicit structured result instead of a bare
    # list. "Published nothing" and "could not be reached" both used to yield
    # [] — which is how MOD China went silent for four weeks without a single
    # failed run (DECISION_LOG 2026-08-09 §5). Those are now different statuses,
    # recorded per source in `source_run_results` and reported before the run
    # closes.
    registry = get_registry()
    source_results = []
    manual_slugs: list[str] = []
    # Sources actually handed a widened catch-up window this run. Only
    # their articles go through `set_aside_stored_duplicates()` below.
    catchup_slugs: set[str] = set()
    # First date of each catch-up source's BASE window (target minus its
    # declared `production_lookback_days`). Items dated earlier are reachable
    # only through the catch-up widening; the set-aside holds those on or
    # before the latest retirement date (rule 3 in its docstring).
    catchup_base_start: dict[str, str] = {}

    for slug in sources:
        if slug not in registry:
            msg = f"{slug}: no desk manifest declares this source — skipping"
            logger.warning(msg)
            errors.append(msg)
            from core.collection.contract import SourceRunResult
            source_results.append(
                SourceRunResult(source_slug=slug,
                                status=collection_status.UNKNOWN_SOURCE,
                                error_detail="not declared in any desk manifest")
            )
            continue

        from core import china_source_use_hold as china_hold
        if china_hold.is_held_source(slug):
            # Interim source-use hold (disabled unless IPR_CHINA_SOURCE_USE_HOLD
            # is "true"). Before any adapter call, so no publisher request is
            # made. Reported as a hold, not a failure or an empty collection.
            from core.collection.contract import SourceRunResult
            logger.warning("%s: %s", slug, china_hold.hold_detail(slug))
            source_results.append(SourceRunResult(
                source_slug=slug, desk_id=registry.get_source(slug).desk_id,
                status=collection_status.SKIPPED_DISABLED,
                error_detail=china_hold.hold_detail(slug)))
            continue

        if registry.get_source(slug).access_method == "manual":
            # A manual source has no adapter and is never fetched here. It
            # enters the corpus only through its governed admission path,
            # which runs after storage (`run_governed_manual_sources`).
            manual_slugs.append(slug)
            continue

        try:
            adapter = registry.get_adapter(slug)
            if lookback_days is not None:
                # Explicit recovery of a past window (not a scheduled run).
                window = explicit_window(
                    adapter, target_date, lookback_days, max_listing_pages,
                    skip_url=_stored_article_url)
            else:
                window = production_window(adapter, target_date)
            base_lookback = getattr(adapter, "production_lookback_days", 0)
            # Only a window actually widened beyond the base lookback, or one
            # that accepts late-posted items, makes any item catch-up-only;
            # otherwise this source is deduplicated exactly as before the
            # catch-up window existed.
            if (getattr(adapter, "production_catchup", False) is True
                    and (window.lookback_days > base_lookback
                         or window.late_from is not None)):
                catchup_slugs.add(slug)
                catchup_base_start[slug] = (target_date - timedelta(
                    days=base_lookback)).isoformat()
            if getattr(adapter, "production_catchup", False) is True:
                _note_unread_before(adapter, target_date,
                                    explicit=lookback_days is not None)
            result, documents = adapter.collect(window)
        except Exception as exc:
            # An adapter that crashes must not take the run down with it: the
            # other sources' collection is still worth keeping.
            from core.collection.contract import SourceRunResult
            msg = f"{slug}: scrape failed — {exc}"
            logger.error(msg)
            errors.append(msg)
            source_results.append(
                SourceRunResult(source_slug=slug,
                                status=collection_status.ADAPTER_ERROR,
                                desk_id=registry.get_source(slug).desk_id,
                                error_detail=str(exc)[:200])
            )
            continue

        # Identify unreadable source pages before dedup/filtering can hide
        # whether they were previously stored, rejected or newly inserted.
        # Public official-source locator only; never the body or title.
        from core.collection.text_gap_receipts import log_unreadable_source_receipts
        no_text_count = log_unreadable_source_receipts(slug, documents, logger)
        if (result.text_unavailable is not None
                and no_text_count != result.text_unavailable):
            logger.warning(
                "%s: source text-gap receipt count (%d) disagrees with "
                "adapter result (%d); investigate collection accounting",
                slug, no_text_count, result.text_unavailable,
            )
        all_scraped.extend(doc.as_article_dict() for doc in documents)
        source_results.append(result)

        if result.is_failure:
            msg = f"{slug}: collection {result.status} — {result.error_detail or 'no detail'}"
            logger.error(msg)
            errors.append(msg)
        elif result.status == collection_status.OK_NO_PUBLICATIONS:
            logger.info("%s: listing reached, nothing new published", slug)
        elif result.status == collection_status.NOT_IMPLEMENTED:
            logger.warning(
                "%s: configured but the adapter is a documented stub — "
                "contributes nothing by design", slug,
            )

    logger.info("Scraped (raw): %d", len(all_scraped))

    # The collection-health table is printed AFTER per-source attribution below,
    # not here. Printed at this point it reported `dup=0 new=0` for every source
    # and an unrefined status — the fold that computes those numbers, and that
    # turns OK into OK_ALL_DUPLICATES / OK_ALL_FILTERED, has not run yet. The
    # persisted `source_run_results` rows were always correct, so the log and the
    # database disagreed, which is the opposite of what a health table is for.

    # ── Stages 4–6: Normalize, dedup, keyword filter ──────────────────────────
    normalized  = [normalize_article(a) for a in all_scraped]
    # A catch-up window re-lists already-stored items. Among items only the
    # catch-up window reaches (dated before the source's base window), take
    # stored or retired URLs, new same-title same-date copies of them, and
    # items on or before the latest retirement date out before batch title
    # selection can let a stored item decide a group (see the function's
    # docstring). China legacy base-window items with a new URL are also set
    # aside when a stored copy of equal or higher authority has the same
    # title and date, unless that copy is an unanalyzed stub (rule 4).
    stub_supersessions: list = []
    normalized = set_aside_stored_duplicates(
        normalized, catchup_slugs, base_window_start=catchup_base_start,
        cross_run_slugs=CHINA_LEGACY_CROSS_RUN_SLUGS,
        stub_supersessions=stub_supersessions)
    # Collapse PLA Daily syndicated reposts (same Chinese title across
    # multiple service-branch sub-paths) before the URL/hash dedup. A title a
    # catch-up-only item carries, found on two or more dates across the
    # batch, is grouped per date (`catchup_title_key()`); otherwise
    # `title_key` is None and the call is the unchanged title-only one.
    title_key = catchup_title_key(normalized, catchup_slugs,
                                  base_window_start=catchup_base_start)
    title_deduped = dedup_articles(normalized) if title_key is None \
        else dedup_articles_detailed(normalized, key=title_key).articles
    logger.info(
        "Title-dedup: %d in → %d out (%d syndicated reposts removed)",
        len(normalized), len(title_deduped), len(normalized) - len(title_deduped),
    )
    new_articles = deduplicate(title_deduped)
    kw_passed, kw_rejected = keyword_filter(new_articles)

    if dry_run:
        # Nothing is stored, so the attribution fold below never runs and the
        # dup/new columns cannot be filled in. Report what a dry run can honestly
        # know rather than printing nothing at all — but say so, because an
        # unlabelled `dup=0 new=0` reads as "this source delivered nothing"
        # rather than "this run did not compute that".
        logger.info(
            "DRY RUN — the table below reports discovery only. dup/new/rejected "
            "are UNAVAILABLE (no storage, so no attribution), and each status is "
            "pre-refinement: ok_all_duplicates / ok_all_filtered are not resolved."
        )
        source_results.extend(
            run_governed_manual_sources(manual_slugs, None, registry, errors,
                                        dry_run=True))
        logger.info("\n%s", human_report(source_results, run_id))
        _print_summary(all_scraped, new_articles, kw_passed, [], [], dry_run)
        return



    # ── Stage 7–8: Store articles ─────────────────────────────────────────────
    # Atomic-batch sources (ATOMIC_BATCH_SLUGS) are pulled out first and
    # inserted as their own all-or-nothing transaction; everything else goes
    # through the exact same per-article loop as always -- unfiltered, this
    # IS that original loop, just now only reached by the ~all~ articles when
    # no source opts into the atomic path, which is every run before this.
    inserted: list[tuple[int, dict]] = []   # (article_id, article)

    normal_kw_passed = [a for a in kw_passed
                       if a.get("source_slug") not in ATOMIC_BATCH_SLUGS]
    normal_kw_rejected = [a for a in kw_rejected
                         if a.get("source_slug") not in ATOMIC_BATCH_SLUGS]

    for article in normal_kw_passed:
        aid = db.insert_article(article, run_id)
        if aid is not None:
            inserted.append((aid, article))

    for article in normal_kw_rejected:
        aid = db.insert_article(article, run_id)
        if aid is not None:
            db.update_relevance(aid, 0.0, "failed keyword pre-filter", False)

    atomic_inserted, atomic_failed_slugs = _store_atomic_batches(
        kw_passed, kw_rejected, run_id)
    inserted.extend(atomic_inserted)
    # Dequeue a stored stub only now that its fuller copy is in the database.
    apply_stub_supersessions(stub_supersessions,
                             {a.get("url") for _, a in inserted})

    logger.info("Stored %d new articles (%d keyword-rejected, stored with passed=0)",
                len(inserted), len(kw_rejected))

    # ── Per-source attribution ────────────────────────────────────────────────
    # Fold the dedup and filter outcomes back onto each source's result, then
    # persist. Without this the run knows 34 articles arrived but not which
    # source stopped delivering — the exact blind spot that let MOD China go
    # silent for four weeks behind PLA Daily's volume.
    from collections import Counter

    scraped_by_source  = Counter(a.get("source_slug") for a in all_scraped)
    new_by_source      = Counter(a.get("source_slug") for a in new_articles)
    inserted_by_source = Counter(a.get("source_slug") for _, a in inserted)
    rejected_by_source = Counter(a.get("source_slug") for a in kw_rejected)

    for result in source_results:
        slug = result.source_slug
        result.duplicates = max(
            0, scraped_by_source.get(slug, 0) - new_by_source.get(slug, 0)
        )
        result.new_documents      = inserted_by_source.get(slug, 0)
        result.relevance_rejected = rejected_by_source.get(slug, 0)

        if slug in atomic_failed_slugs:
            # The batch existed and was rejected as a whole -- record that
            # honestly rather than letting new_documents == 0 read as
            # OK_ALL_DUPLICATES/OK_ALL_FILTERED below, which would claim a
            # storage failure was a healthy empty outcome.
            result.status = collection_status.STORAGE_FAILURE
            result.error_detail = (
                (result.error_detail + "; " if result.error_detail else "")
                + "atomic batch insert failed; no new records committed "
                  "this run"
            )
        # Refine a successful-but-empty outcome now that dedup and filtering
        # have run. Both are healthy states, and both are distinct from silence:
        # the source published, we simply kept none of it.
        elif result.status == collection_status.OK and result.new_documents == 0:
            if result.duplicates > 0:
                result.status = collection_status.OK_ALL_DUPLICATES
            elif result.relevance_rejected > 0:
                result.status = collection_status.OK_ALL_FILTERED

        db.record_source_run_result(run_id, result)

    # Governed manual admissions run after the fold, so their counts are not
    # overwritten by scrape attribution, and before the queues are read, so a
    # record admitted today is processed today.
    for result in run_governed_manual_sources(manual_slugs, run_id, registry,
                                              errors):
        db.record_source_run_result(run_id, result)
        source_results.append(result)

    collection_agg = aggregate_status(source_results)

    # Now the table matches what was just written to source_run_results.
    logger.info("\n%s", human_report(source_results, run_id))
    logger.info("Collection aggregate status: %s", collection_agg)

    def _record_failure(article_id: int, body: str, failure: str,
                        history: dict, verdicts: dict) -> None:
        """
        Note one observed analysis failure and decide whether to keep trying.

        A record that can never succeed used to re-enter this queue on every
        run for ever — article 2678 was retried 28 times.

        Three outcomes, and the difference between the last two matters:
        `retriable` keeps its place; `paused` is a spend control, reached at
        once by a held summary and otherwise at the retry ceiling, which
        `db.resume_paused_article()` will not lift; `terminal` is a statement about the document's content and is reached ONLY through an adapter's
        deterministic verdict, never by an attempt counter. Five bad days for
        the model API must not permanently dispose of a good document.

        `verdicts` carries those adapter verdicts for records scraped this run,
        where the parsed document is still in hand. A backlog record has none —
        nothing stored it — so it can only ever be retriable or paused, which
        is the conservative answer and is deliberate.
        """
        disposition = processing_state.classify(
            attempts_before=history.get(article_id),
            has_body=bool((body or "").strip()),
            failure=failure,
            content_verdict=verdicts.get(article_id),
        )
        history[article_id] = disposition.attempts
        db.record_processing_failure(article_id, disposition)
        if disposition.is_terminal:
            logger.warning(
                "  article %d will not be retried: %s (attempt %d)",
                article_id, disposition.reason, disposition.attempts,
            )
        elif disposition.is_paused:
            logger.warning(
                "  article %d paused for manual review after %d attempts: %s "
                "— %s",
                article_id, disposition.attempts, disposition.reason,
                "its summary has to be corrected or attempted again by hand"
                if disposition.reason == processing_state.ATTRIBUTION_HELD
                else "at its retry ceiling; a further attempt needs an owner "
                     "decision",
            )

    # ── Stages 9–12: LLM analysis ────────────────────────────────────────────
    articles_analyzed      = 0
    passed_relevance_count = 0   # articles that passed relevance this run
    attribution_held_count = 0   # of those, held for an unattributed claim
    # Why each "Analysis failed entirely" happened (analysis/analyzer.py
    # RELEVANCE_FAILURE_*): a returned-but-unusable response, or anything else.
    relevance_failure_kinds = []
    # Set when the run aborts on an account-level API failure (spend limit,
    # exhausted credit, bad credentials) rather than a per-article one.
    account_blocked: Optional[str] = None
    # Stays None when no model call was attempted (no key, --no-analysis, empty
    # queue); the usage telemetry below is recorded only when it was created.
    analyzer = None

    # Build the analysis queue, newest-first so fresh scrapes are never starved:
    #   1. inserted — scraped this run (passed_relevance NULL)
    #   2. pending  — passed relevance in a prior run but analysis never finished
    #   3. unscored — stored by a prior run that never reached relevance scoring,
    #                 INCLUDING articles truncated by the cap on an earlier day
    # Backlog (2 + 3) gets a reserved share of DAILY_ANALYSIS_CAP so a full day
    # of fresh scrapes cannot crowd it out. This comment previously claimed the
    # backlog "drains every run to fill capacity"; before the 2026-07-30 fix
    # that was false — the queue was concatenated and truncated to the cap, and
    # since every run scrapes more than the cap, the backlog got zero slots and
    # never drained at all (DECISION_LOG 2026-07-30).
    #
    # Each queued record is screened and analysed by its desk's profile
    # (processing/screening.py): China by the China path, Singapore by its own
    # rubric and its own summary-and-flag call, with no translation. A desk
    # whose profile is not in the daily queue is held out of all three sources
    # of the queue; its records keep passed_relevance NULL, "awaiting
    # screening".
    held_desks: dict[str, int] = {}
    queue_desk: dict[int, Optional[str]] = {}

    mindef_article_ids = db.get_article_ids_for_source("sg_mindef_releases")

    # Interim China source-use hold: empty (and no query) unless enabled.
    from core import china_source_use_hold as china_hold
    china_held_ids = china_hold.held_article_ids(db.get_article_ids_for_source)
    china_held_count = 0

    def _in_daily_queue(desk_id: Optional[str], *, article_id=None, source_slug=None) -> bool:
        nonlocal china_held_count
        if china_hold.is_held_source(source_slug) or article_id in china_held_ids:
            china_held_count += 1
            return False
        # NAMED COMPATIBILITY SHIM: historical MINDEF article rows stay out of
        # the public screening queue; their screening is the shared Daily lane.
        if source_slug == "sg_mindef_releases" or article_id in mindef_article_ids:
            held_desks[desk_id] = held_desks.get(desk_id, 0) + 1
            return False
        if profile_for_desk(desk_id).daily_queue:
            return True
        held_desks[desk_id] = held_desks.get(desk_id, 0) + 1
        return False

    # Format: (article_id, title_zh, body_zh, url)
    new_queue: list[tuple[int, str, str, str]] = [
        (aid,
         a.get("title_original", ""),
         a.get("text_original",  ""),
         a.get("url", "?"))
        for aid, a in inserted
        if _in_daily_queue(desk_for_source(a.get("source_slug")),
                           source_slug=a.get("source_slug"))
    ]
    queue_desk.update((aid, desk_for_source(a.get("source_slug")))
                      for aid, a in inserted)

    inserted_ids = {aid for aid, _ in inserted}

    pending_all  = db.get_articles_pending_analysis()
    unscored_all = db.get_articles_unscored()
    backlog_desks = db.get_article_desks(
        {r["id"] for r in pending_all} | {r["id"] for r in unscored_all})
    for aid, desk_id in backlog_desks.items():
        queue_desk.setdefault(aid, desk_id)
    pending_rows = [r for r in pending_all
                    if _in_daily_queue(backlog_desks.get(r["id"]), article_id=r["id"])]
    pending: list[tuple[int, str, str, str]] = [
        (r["id"],
         r["title_original"] or "",
         r["text_original"]  or "",
         r["url"]            or "?")
        for r in pending_rows
        if r["id"] not in inserted_ids
    ]
    # Deterministic content verdicts, available only for records scraped this
    # run because only the adapter saw the markup and nothing stores the
    # verdict. Absent for backlog records, which is why those can never reach a
    # terminal state — see `_record_failure`.
    content_verdicts: dict[int, str] = {
        aid: a.get("content_verdict")
        for aid, a in inserted
        if a.get("content_verdict")
    }

    queued_ids = inserted_ids | {aid for aid, *_ in pending}
    unscored_rows = [
        r for r in unscored_all
        if r["id"] not in queued_ids
        and _in_daily_queue(backlog_desks.get(r["id"]), article_id=r["id"])
    ]
    # Both backlog lanes can fail and retry. Keep each recorded count so the
    # existing reversible budget can eventually pause recurring failures.
    # The newly inserted lane has no prior retry history.
    attempts_before = prior_processing_attempts(pending_rows, unscored_rows)
    if china_held_count:
        logger.info(
            "Held out of the daily analysis queue: %d China record(s) under "
            "the interim source-use hold; no title or body is sent to a model.",
            china_held_count)
    for desk_id, held in sorted(held_desks.items(), key=lambda kv: str(kv[0])):
        if desk_id == "korea":
            # Governed admissions are processed by the Korea lane below, on
            # its own cap and only once the owner switch is on.
            logger.info("Held out of the shared queue: %d korea-desk record(s) "
                        "— handled by the Korea lane (processing/"
                        "korea_shared_queue.py).", held)
            continue
        logger.info(
            "Held out of the daily analysis queue: %d %s-desk record(s) — the "
            "desk's screening is not run by the daily pipeline "
            "(processing/screening.py); they stay awaiting screening.",
            held, desk_id,
        )

    # Unscored articles are NOT drained in plain FIFO order. Oldest-first buries
    # whatever is recency-critical: on 2026-08-02 the recovered 07-30/07-31
    # articles sat behind 1,106 older unscored rows — ~2 months of draining — so
    # they could not be screened in time for edition No. 12, which covers their
    # own week. Pure FIFO spends the whole backlog reserve on material too old to
    # reach any unwritten edition (DECISION_LOG 2026-08-02).
    #
    # Live articles (scraped within LIVE_BACKLOG_DAYS) go first, oldest-first
    # among themselves so a week fills chronologically. Everything older keeps
    # FIFO behind them, so the archive is deferred but never starved.
    # scraped_at is written by SQLite's datetime('now'), which is UTC.
    live_cutoff = (
        datetime.now(timezone.utc) - timedelta(days=LIVE_BACKLOG_DAYS)
    ).strftime("%Y-%m-%d")
    live_rows    = [r for r in unscored_rows if (r["scraped_at"] or "")[:10] >= live_cutoff]
    archive_rows = [r for r in unscored_rows if (r["scraped_at"] or "")[:10] <  live_cutoff]

    unscored: list[tuple[int, str, str, str]] = [
        (r["id"],
         r["title_original"] or "",
         r["text_original"]  or "",
         r["url"]            or "?")
        for r in live_rows + archive_rows
    ]

    # Check the ACTUAL original body that the model would receive before
    # giving it a paid queue slot. Blank bodies can result from historical
    # extraction/template drift, so this is an *in-run dispatch hold*, not a
    # terminal verdict, deletion or invented source silence. The row records
    # only that its body is missing, or the adapter's verdict that the page has
    # no text; no attempt is counted.
    # Keep all three queue sources distinct for transparent cap accounting.
    queued = new_queue + pending + unscored
    new_queue, blank_new = hold_blank_original_bodies(new_queue)
    pending, blank_pending = hold_blank_original_bodies(pending)
    unscored, blank_unscored = hold_blank_original_bodies(unscored)
    blank_withheld = blank_new + blank_pending + blank_unscored
    if blank_withheld:
        ready = {item[0] for item in new_queue + pending + unscored}
        marked = db.mark_blank_bodies([i[0] for i in queued if i[0] not in ready],
                                      content_verdicts)
        logger.warning(
            "Withheld %d stored article(s) with blank original bodies from "
            "paid analysis dispatch: %d new, %d pending, %d unscored. "
            "%d newly recorded as unextracted or media-only; no attempt was "
            "counted. Original text requires source/extraction review "
            "before analysis.",
            blank_withheld, blank_new, blank_pending, blank_unscored, marked,
        )

    backlog       = pending + unscored
    backlog_total = len(backlog)

    logger.info(
        "Unscored backlog: %d live (scraped since %s), %d archive — live first",
        len(live_rows), live_cutoff, len(archive_rows),
    )

    # Reserve a share of the cap for the backlog. A plain
    # `(new + backlog)[:cap]` starves it completely whenever a single run
    # scrapes more than the cap — which is every run — so the reservation is
    # what makes the "can't stay invisible forever" claim above actually true.
    backlog_slots = 0
    if backlog:
        backlog_slots = min(
            len(backlog),
            max(1, round(DAILY_ANALYSIS_CAP * BACKLOG_RESERVE_FRACTION)),
        )
    new_take = new_queue[: DAILY_ANALYSIS_CAP - backlog_slots]
    # Slots the fresh scrapes didn't need spill back to the backlog.
    backlog_take = backlog[: DAILY_ANALYSIS_CAP - len(new_take)]
    queue = new_take + backlog_take

    pre_cap = len(new_queue) + backlog_total
    if pre_cap > DAILY_ANALYSIS_CAP:
        logger.warning(
            "Queue has %d articles (%d new + %d backlog); capping to %d "
            "(DAILY_ANALYSIS_CAP). Set env var DAILY_ANALYSIS_CAP=N to raise it.",
            pre_cap, len(new_queue), backlog_total, DAILY_ANALYSIS_CAP,
        )

    deferred_new      = len(new_queue) - len(new_take)
    backlog_remaining = backlog_total - len(backlog_take)
    logger.info(
        "Analysis queue: %d/%d new + %d/%d backlog this run (cap=%d, reserve=%.0f%%)",
        len(new_take), len(new_queue), len(backlog_take), backlog_total,
        DAILY_ANALYSIS_CAP, BACKLOG_RESERVE_FRACTION * 100,
    )
    if deferred_new > 0:
        # Deferred new articles keep passed_relevance NULL and re-enter as
        # `unscored` on a later run. If this is nonzero every day, the cap is
        # below the scrape rate and the backlog grows without bound.
        logger.warning(
            "%d newly scraped article(s) deferred by the cap — they become "
            "backlog. Sustained deferral means DAILY_ANALYSIS_CAP (%d) is below "
            "the daily scrape rate.",
            deferred_new, DAILY_ANALYSIS_CAP,
        )
    if backlog_remaining > 0:
        logger.warning(
            "%d backlog article(s) still unprocessed after today's cap — they will "
            "drain on later runs (raise DAILY_ANALYSIS_CAP to clear them faster).",
            backlog_remaining,
        )

    if no_analysis:
        logger.info(
            "Skipping LLM analysis (--no-analysis). %d article(s) stored and "
            "left for a later run.", len(queue),
        )
    elif not ANTHROPIC_API_KEY:
        logger.warning(
            "ANTHROPIC_API_KEY is not set — skipping LLM analysis.\n"
            "Set the key in .env and re-run to complete analysis."
        )
    elif not queue:
        logger.info("No articles to analyze — all up to date.")
    else:
        from analysis.analyzer import Analyzer, FatalAPIError
        analyzer = Analyzer()

        from scripts.bounded_analysis import process_bounded

        def _analyze_queued(item):
            i, (aid, title_zh, body_zh, url) = item
            logger.info("[%d/%d] Analyzing: %s", i, len(queue), title_zh[:70])
            # A shared Analyzer has an internally synchronized usage ledger.
            # Its per-task relevance-failure context is isolated by ContextVar.
            result = analyzer.analyze_record(
                title_zh, body_zh, profile_for_desk(queue_desk.get(aid)))
            return result, analyzer.last_relevance_failure

        def _persist_analysis(item, outcome):
            nonlocal articles_analyzed, passed_relevance_count
            nonlocal attribution_held_count
            _index, (aid, title_zh, body_zh, url) = item
            result, relevance_failure = outcome
            # Every DB mutation stays on this calling thread, in queue order.
            if result is None:
                relevance_failure_kinds.append(relevance_failure)
                msg = f"Analysis failed entirely for article {aid} ({url})"
                logger.error(msg)
                errors.append(msg)
                _record_failure(aid, body_zh, "analysis_failed",
                                attempts_before, content_verdicts)
                return

            # Always write relevance result
            db.update_relevance(
                aid,
                score     = result["relevance_score"],
                reasoning = result["relevance_reasoning"],
                passed    = result["passed_relevance"],
            )

            if result["passed_relevance"]:
                passed_relevance_count += 1

            # Write full analysis only for articles that passed relevance AND
            # produced a summary. Writing on title_english alone sets
            # analyzed_at on a record with a blank summary, which reads as
            # complete here but fails validate_output.py and blocks the deploy
            # (DECISION_LOG 2026-07-31). Without the summary the article stays
            # pending and a later run retries it. An English title is required
            # only of a record the China path translates; a desk that reads
            # its sources in the original language (Singapore) has none.
            translated = (result.get("title_english")
                          or not result.get("requires_translation", True))
            if (
                result["passed_relevance"]
                and translated
                and (result.get("summary_english") or "").strip()
            ):
                db.update_analysis(
                    article_id             = aid,
                    title_english          = result.get("title_english",          ""),
                    text_english           = result.get("text_english",           ""),
                    summary_english        = result.get("summary_english",        ""),
                    is_significant         = result.get("is_significant",         False),
                    significance_reasoning = result.get("significance_reasoning"),
                    categories             = result.get("categories",             []),
                    model_id               = result["model_id"],
                    prompt_version         = result["prompt_version"],
                )
                articles_analyzed += 1
                db.clear_processing_failure(aid)

                if result.get("is_significant"):
                    logger.info(
                        "  ★ SIGNIFICANT: %s",
                        result.get("significance_reasoning", ""),
                    )
            elif result.get("attribution_held"):
                # The analysis worked and its text was refused. Asking again
                # would buy the same answer, so the record pauses now.
                attribution_held_count += 1
                msg = (
                    f"Article {aid} ({url}) held: its summary stated a disputed "
                    "territorial claim as fact twice"
                )
                logger.warning(msg)
                errors.append(msg)
                _record_failure(aid, body_zh, processing_state.ATTRIBUTION_HELD,
                                attempts_before, content_verdicts)
            elif result["passed_relevance"]:
                # Passed relevance but translation/summary failed → no publishable
                # output. analyzed_at stays NULL so this becomes pending backlog
                # and a later run retries it.
                missing = (
                    "no English translation"
                    if not translated
                    else "no summary"
                    if not result.get("requires_translation", True)
                    else "a translation but no summary"
                )
                msg = (
                    f"Post-relevance analysis incomplete for article {aid} ({url}): "
                    f"passed relevance but produced {missing}"
                )
                logger.error(msg)
                errors.append(msg)
                _record_failure(aid, body_zh, "analysis_incomplete",
                                attempts_before, content_verdicts)

        def _on_analysis_fatal(item, exc):
            nonlocal account_blocked
            i, _article = item
            account_blocked = str(exc)
            # With N workers, at most N-1 peers were dispatched before the
            # fatal result was observed. They may finish and incur charges;
            # their results are held, never marked complete or published.
            speculative = min(DAILY_ANALYSIS_WORKERS - 1, len(queue) - i)
            not_dispatched = len(queue) - i - speculative
            logger.error(
                "ABORTING analysis at %d/%d — account-level API failure: %s. "
                "Up to %d peer article(s) already dispatched; these results "
                "are not committed. %d article(s) not dispatched. All "
                "uncommitted records remain retryable.",
                i, len(queue), account_blocked, speculative, not_dispatched,
            )
            errors.append(f"Analysis aborted: {account_blocked}")

        logger.info("Daily article analysis: %d worker(s); cap=%d",
                    DAILY_ANALYSIS_WORKERS, DAILY_ANALYSIS_CAP)
        process_bounded(
            enumerate(queue, 1), _analyze_queued, _persist_analysis,
            workers=DAILY_ANALYSIS_WORKERS,
            fatal_error=FatalAPIError,
            on_fatal=_on_analysis_fatal,
        )

    # Korea MND lane (processing/korea_shared_queue.py): the shared engine's
    # Korea profile over governed admissions, after the China/Singapore queue
    # and on its own cap, so it can never take their slots. Its outcomes are
    # kept out of the counters above, which decide this run's exit status: a
    # Korea failure or hold never fails the Daily. An account-level block seen
    # here still writes the billing marker and degrades the run.
    korea_blocked: Optional[str] = None
    import config as _config
    if (_config.KOREA_DAILY_AUTOMATION_ENABLED and _config.KOREA_DAILY_PROCESSING_CAP
            and ANTHROPIC_API_KEY and not no_analysis and not dry_run
            and account_blocked is None):
        from analysis.analyzer import Analyzer, FatalAPIError
        from processing import korea_shared_queue
        analyzer = analyzer or Analyzer()
        try:
            korea_report = korea_shared_queue.run(
                analyzer, cap=_config.KOREA_DAILY_PROCESSING_CAP, db=db,
                fatal_error=FatalAPIError)
            korea_blocked = korea_report.blocked
        except Exception as exc:  # noqa: BLE001 — never fail China for Korea
            logger.error("Korea lane failed: %s", type(exc).__name__)
            errors.append("Korea lane failed: %s" % type(exc).__name__)
        if korea_blocked is not None:
            errors.append("Korea lane stopped: account-level API block")

    # Optional, independently bounded headline completion. Full analysis goes
    # first so already translated records incur no duplicate title-only call.
    # Failure here must not turn valid collection into a failed daily run.
    from config import CHINA_TITLE_TRANSLATION_LIMIT
    if (CHINA_TITLE_TRANSLATION_LIMIT and ANTHROPIC_API_KEY and not no_analysis
            and not dry_run and account_blocked is None and korea_blocked is None):
        from storage.title_translation import candidates, ready, run_batch
        try:
            with db.get_conn() as title_conn:
                rows = [r for r in candidates(title_conn) if ready(r)][:CHINA_TITLE_TRANSLATION_LIMIT]
                if rows:
                    analyzer = analyzer or Analyzer()
                    logger.info("Title-only completion: %s", run_batch(
                        title_conn, analyzer, rows, ANALYSIS_MODEL))
        except FatalAPIError:
            logger.error("Title-only completion stopped: account blocked")
        except Exception:
            logger.error("Title-only completion failed; collection continues", exc_info=False)

    # ── Stage 13: Close run record ────────────────────────────────────────────
    # --no-analysis is a deliberate skip, not a failure: it must not trip the
    # billing-failure guard or exit non-zero, or the site-generation stage and
    # the CI commit are skipped and the day's collection is discarded anyway.
    analysis_attempted = bool(len(queue) > 0 and ANTHROPIC_API_KEY and not no_analysis)

    # Relevance scoring failed and nothing was analyzed → possibly an API or
    # billing outage, so the billing marker below stops later paid windows.
    # That inference is only made when at least one failure is NOT a returned
    # response. An HTTP 200 whose content was unusable (malformed JSON, a
    # refusal, truncation) proves the account works; on 2026-11-11 (run
    # 43103361840) a one-article queue whose only failure was malformed
    # relevance JSON wrote a false billing marker and stopped render/deploy.
    # Mixed or unclassified failures stay conservative and keep the marker.
    from analysis.analyzer import RELEVANCE_FAILURE_INVALID_RESPONSE
    relevance_failed_on_invalid_responses_only = bool(relevance_failure_kinds) and all(
        kind == RELEVANCE_FAILURE_INVALID_RESPONSE for kind in relevance_failure_kinds)
    relevance_total_failure = (
        analysis_attempted
        and articles_analyzed == 0
        and any("Analysis failed entirely" in e for e in errors)
        and not relevance_failed_on_invalid_responses_only
    )
    # Nothing analyzed, and every relevance failure was a returned-but-invalid
    # response. Per-article and already counted by _record_failure (bounded by
    # core/processing_state.RETRY_BUDGET), so the run is degraded, not failed:
    # collection is rendered and deployed, and the success marker — not a
    # false billing marker — keeps later cron windows today from re-paying.
    invalid_response_only_failure = (
        analysis_attempted
        and articles_analyzed == 0
        and relevance_failed_on_invalid_responses_only
        and account_blocked is None
    )
    # Relevance scoring worked (≥1 article passed) but translation/summary failed
    # for ALL of them, so the run produced nothing publishable. Previously this
    # slipped through as a "success". Not a billing failure, but the run must
    # still fail visibly so a later cron window or manual run retries. A held
    # summary is a refusal, not an outage, and a later window would not retry it.
    post_relevance_total_failure = (
        analysis_attempted
        and articles_analyzed == 0
        and passed_relevance_count > attribution_held_count
        and not relevance_total_failure
    )
    # An account-level block is only a *run* failure if it stopped everything.
    # If some articles were analyzed before the block, that work is publishable
    # and the run should still generate the site and exit 0 — the marker below
    # is what prevents later cron windows from retrying against a dead account.
    account_block_total_failure = account_blocked is not None and articles_analyzed == 0

    total_analysis_failed = (
        relevance_total_failure
        or post_relevance_total_failure
        or account_block_total_failure
    )

    # Write the billing marker whenever the account is confirmed blocked, even
    # on a partial success: every later window today would hit the same wall.
    # This is a definitive signal from the API, unlike relevance_total_failure,
    # which infers billing trouble from "everything failed".
    if (account_blocked is not None or korea_blocked is not None) and not dry_run:
        logger.error(
            "Account-level API block detected (%s). Writing billing-failure "
            "marker so later cron windows today skip their paid retries.",
            account_blocked or "Korea lane: %s" % korea_blocked,
        )
        _write_billing_failure_marker()

    # Close the run with an honest status. Until 2026-08-09 this call omitted
    # `status`, so it always defaulted to 'completed' — including 2026-08-07,
    # which hit the credit wall after 24 of 36 articles. That run looked
    # identical to a clean day in the audit log and the outage went unnoticed
    # for two days.
    #
    # Only an account-level block downgrades a partial run. Per-article
    # "post-relevance analysis incomplete" errors are routine and self-healing
    # (the article stays pending and a later run retries it); downgrading on
    # those would mark most runs 'degraded' and make the field meaningless.
    #
    # Collection failures degrade the run too, independently of analysis. A run
    # where one required source could not be reached is not a clean day, even
    # if the other sources delivered and every article analyzed successfully —
    # that combination is precisely what reported success for four weeks while
    # MOD China was dead.
    if total_analysis_failed:
        run_status = "failed"
    elif account_blocked is not None or korea_blocked is not None:
        run_status = "degraded"
    elif invalid_response_only_failure:
        run_status = "degraded"
        logger.error(
            "Run marked degraded: nothing analyzed; %d article(s) failed "
            "relevance on an invalid model response (the API answered, so this "
            "is not a billing failure — no billing marker). They stay "
            "retriable within the retry budget.",
            len(relevance_failure_kinds),
        )
    elif collection_agg in ("failed", "degraded"):
        run_status = "degraded"
        failed_slugs = [r.source_slug for r in source_results if r.is_failure]
        logger.error(
            "Run marked degraded by collection: %d source(s) failed (%s)",
            len(failed_slugs), ", ".join(sorted(failed_slugs)),
        )
    else:
        run_status = "completed"

    if run_id is not None:
        db.complete_scrape_run(
            run_id,
            articles_scraped  = len(all_scraped),
            articles_new      = len(inserted),
            articles_analyzed = articles_analyzed,
            errors            = errors,
            status            = run_status,
        )

    # Operational accounting only (analysis/usage.py): counts what the API
    # reported, changes nothing above or below, and cannot raise.
    if analyzer is not None and not dry_run:
        _record_llm_usage(analyzer, run_status=run_status,
                          articles_queued=len(queue),
                          articles_fully_analyzed=articles_analyzed)

    elapsed = (datetime.now() - start_time).total_seconds()
    db_total = db.get_total_analyzed_count() if not dry_run else 0
    _print_summary(all_scraped, new_articles, kw_passed, inserted, errors, dry_run,
                   articles_analyzed=articles_analyzed, db_total=db_total, elapsed=elapsed,
                   pre_cap=pre_cap, backlog_remaining=backlog_remaining)

    if total_analysis_failed:
        if account_block_total_failure:
            logger.error(
                "FATAL: analysis aborted on an account-level API block before any "
                "article completed (%s). The billing-failure marker is already "
                "written. Scraped articles are stored and the workflow's persist "
                "step commits them; nothing new is publishable, so the site is "
                "not regenerated.",
                account_blocked,
            )
        elif relevance_total_failure:
            logger.error(
                "FATAL: %d article(s) queued for analysis but zero succeeded — "
                "API or billing failure. Writing billing-failure marker to prevent "
                "repeated paid retries from later cron windows today.",
                len(queue),
            )
            if not dry_run and account_blocked is None:
                _write_billing_failure_marker()
        else:
            logger.error(
                "FATAL: %d article(s) passed relevance but none produced a usable "
                "translation/summary — post-relevance analysis failed for the whole "
                "queue. Not writing the success marker; a later cron window or manual "
                "run will retry the now-pending articles. (No billing marker: relevance "
                "scoring succeeded, so this is not credit exhaustion.)",
                passed_relevance_count,
            )
        sys.exit(2)

    # ── Stage 14: Generate site ───────────────────────────────────────────────
    # --no-analysis is an outage-capture mode: store the day's articles and stop.
    # It must not regenerate output/, for two reasons found on 2026-07-31.
    # First, the generator renders from the working tree, so an uncommitted
    # template edit gets baked into output/ — and CI commits output/. A capture
    # run published a methodology draft that was deliberately left uncommitted
    # for review. An unreviewed template is not protected by being uncommitted.
    # Second, regenerating from a DB whose analysis is knowingly incomplete
    # rewrites the published site from a partial record.
    if not dry_run and not no_analysis:
        try:
            import importlib.util
            from pathlib import Path as _Path
            # Routed through site/render.py, the one place that selects a
            # frontend. No mode is passed, so this resolves to
            # DEFAULT_SITE_MODE — legacy — exactly as before. The scheduled
            # workflow sets nothing, and a contract test asserts it never does.
            _spec = importlib.util.spec_from_file_location(
                "site_render",
                _Path(__file__).parent / "site" / "render.py",
            )
            _render = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(_render)
            _report = _render.render_site()
            logger.info("Site generated (%s mode) → %s",
                        _report["mode"], _report["output_dir"])
        except Exception as exc:
            logger.error("Site generation failed: %s", exc)
            sys.exit(1)

    # An explicit recovery is asked for by hand, so an incomplete one must not
    # look finished. What it collected is stored and recorded above.
    if lookback_days is not None and not dry_run and any(
            r.is_failure or r.failed_fetches for r in source_results):
        logger.error("Recovery incomplete: a page could not be read. Items "
                     "already collected are stored; run it again for the rest.")
        sys.exit(3)


# ── LLM usage telemetry ───────────────────────────────────────────────────────

def _record_llm_usage(analyzer, *, run_status: str, articles_queued: int,
                      articles_fully_analyzed: int) -> None:
    """
    Log one usage summary and, when LLM_USAGE_RECORD_PATH is set, write this
    run's record to that runtime file.

    Observability only. It runs after the analysis stage and the run record are
    closed, so it cannot change what was analyzed, stored, published or retried;
    and it never raises, so a telemetry fault cannot fail a run that succeeded.
    It never writes a tracked file: the workflow's dedicated step appends the
    runtime record to the tracked history (daily_update.yml). Unset, as in every
    local run, it is log-only.
    """
    try:
        from analysis.usage import RECORD_PATH_ENV, record_run_usage
        from core.workflow_day import workflow_day_string
        record_run_usage(
            analyzer.usage,
            path=os.environ.get(RECORD_PATH_ENV) or None,
            run_date=workflow_day_string(),
            recorded_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            run_status=run_status,
            analysis_model=ANALYSIS_MODEL,
            relevance_model=RELEVANCE_MODEL,
            articles_queued=articles_queued,
            articles_fully_analyzed=articles_fully_analyzed,
        )
    except Exception as exc:  # noqa: BLE001 — see the docstring
        logger.warning("LLM usage telemetry NOT recorded: %s", exc)


# ── Billing-failure marker ────────────────────────────────────────────────────

BILLING_FAILURE_STATE_FILE = ".github/state/last_billing_failure_date.txt"


def _write_billing_failure_marker(now: "datetime" = None) -> None:
    """
    Record the WORKFLOW DAY on which the account was blocked.

    The scheduling guard suppresses later cron windows by comparing this file
    to the current New York date, so the value written here has to be the same
    New York date. It previously wrote the run's `target_date`, which is
    `date.today()` — the runner's UTC date — while this docstring claimed
    otherwise. The two agree for every configured cron window and diverge for
    the four hours after 20:00 New York.

    The collection target date is deliberately no longer used: it is a claim
    about which day's *articles* were sought, not about which day the workflow
    is having. Conflating a content date with a schedule date is how this
    drifted in the first place.

    The file is about the DAY and outlives this run, so it cannot say whether
    a later run was blocked too. The step output `account_blocked` is about
    THIS run, and is what the Daily's Health gate reads.

    `now` is for tests. The workflow must still commit and push this file for
    it to reach origin/main.
    """
    import os
    from pathlib import Path
    from core.workflow_day import workflow_day_string
    stamp = workflow_day_string(now)
    p = Path(BILLING_FAILURE_STATE_FILE)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(stamp)
    logger.info("Billing-failure marker written: %s → %s (workflow day, "
                "America/New_York)", p, stamp)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write("account_blocked=true\n")


# ── Terminal summary ──────────────────────────────────────────────────────────

def _print_summary(
    scraped:           list,
    after_dedup:       list,
    after_kw:          list,
    inserted:          list,
    errors:            list,
    dry_run:           bool,
    articles_analyzed: int   = 0,
    db_total:          int   = 0,
    elapsed:           float = 0.0,
    pre_cap:           int   = 0,
    backlog_remaining: int   = 0,
) -> None:
    sep = "─" * 52
    tag = "(DRY RUN)" if dry_run else ""
    print(f"\n{sep}")
    print(f"  PLA Watch pipeline complete {tag}")
    print(sep)
    print(f"  Scraped (raw):          {len(scraped):>4}")
    print(f"  After dedup:            {len(after_dedup):>4}")
    print(f"  After keyword filter:   {len(after_kw):>4}")
    if not dry_run:
        print(f"  Stored to DB:           {len(inserted):>4}")
        if pre_cap > DAILY_ANALYSIS_CAP:
            print(f"  Queue before cap:       {pre_cap:>4}")
            print(f"  Cap (DAILY_ANALYSIS_CAP):{DAILY_ANALYSIS_CAP:>4}")
        if backlog_remaining:
            print(f"  Backlog remaining:      {backlog_remaining:>4}  (drains on later runs)")
        print(f"  Analyzed this run:      {articles_analyzed:>4}")
        print(f"  Total analyzed in DB:   {db_total:>4}")
        print(f"  Relevance model:        {RELEVANCE_MODEL}")
        print(f"  Analysis model:         {ANALYSIS_MODEL}")
    if elapsed:
        print(f"  Elapsed:                {elapsed:>6.1f}s")
    if errors:
        print(f"  Errors ({len(errors)}):")
        for e in errors:
            print(f"    • {e}")
    print(sep)
    print()


def _bounded_int(low: int, high: int):
    def parse(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError("not an integer: %r" % text)
        if not low <= value <= high:
            raise argparse.ArgumentTypeError("must be %d-%d" % (low, high))
        return value
    return parse


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="PLA Watch — scrape, analyze, and store daily PLA media coverage."
    )
    parser.add_argument(
        "--source",
        choices=list(SCRAPERS.keys()),
        default=None,
        help="Scrape a single source (default: all sources)",
    )
    parser.add_argument("--private-daily-source", help="Private-only: FAMILY,GIT_CHECKOUT,COMMIT; no collection or public render")
    parser.add_argument("--private-daily-state", help="Private JSON queue ledger")
    parser.add_argument("--private-daily-out", help="Public-safe signed handoff directory in private custody")
    parser.add_argument("--private-daily-source-identity", help="Process one admitted private source identity")
    parser.add_argument("--private-daily-no-release", action="store_true", help="Private processing only; no signed output")
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=None,
        metavar="YYYY-MM-DD",
        help="Target date to scrape (default: today)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run pipeline without writing to DB or calling LLM APIs",
    )
    parser.add_argument(
        "--no-analysis",
        action="store_true",
        help=(
            "Scrape and store articles, but skip all LLM analysis. Stored "
            "articles keep passed_relevance NULL and drain as backlog on a "
            "later run. Use when the API is unavailable (spend limit, outage) "
            "so a day's collection is still captured rather than lost. Note "
            "that ANTHROPIC_API_KEY='' does NOT do this — config.py treats an "
            "empty value as unset and falls back to .env."
        ),
    )
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=None,
        metavar="N",
        help=(
            "Recovery of a past window: collect [--date - N, --date] for "
            "--source, from 0 up to that source's own catch-up bound (%d "
            "days unless its scraper declares another). Needs --source and "
            "--date. Stored items are not fetched again. Off by default; "
            "scheduled runs never set it." % CATCHUP_MAX_LOOKBACK_DAYS),
    )
    parser.add_argument(
        "--max-listing-pages",
        type=_bounded_int(1, RECOVERY_MAX_LISTING_PAGES),
        default=None,
        metavar="N",
        help="Listing pages read per section in a recovery window (1-%d)."
             % RECOVERY_MAX_LISTING_PAGES,
    )
    args = parser.parse_args()
    if args.max_listing_pages is not None and args.lookback_days is None:
        parser.error("--max-listing-pages requires --lookback-days")
    if args.lookback_days is not None:
        if not args.source or args.date is None:
            parser.error("--lookback-days requires --source and --date")
        if args.date > date.today() + timedelta(days=1):
            parser.error("--date is in the future")
        if not (args.no_analysis or args.dry_run):
            parser.error("--lookback-days requires --no-analysis (the "
                         "ordinary run's backlog drain analyses the rows)")
        if args.private_daily_source:
            parser.error("--lookback-days cannot be used with private Daily")
        adapter = get_registry().get_adapter(args.source)
        if getattr(adapter, "production_catchup", False) is not True:
            parser.error("--source %s does not support a recovery window"
                         % args.source)
        if not 0 <= args.lookback_days <= _catchup_max_days(adapter):
            parser.error("--lookback-days must be 0-%d for %s"
                         % (_catchup_max_days(adapter), args.source))
    if (args.private_daily_no_release or args.private_daily_source_identity) and not args.private_daily_source:
        parser.error("private Daily options require --private-daily-source")

    if args.private_daily_source:
        if not args.private_daily_state or not args.private_daily_out:
            parser.error("private Daily requires state and output paths")
        from processing.daily_runner import private_run
        from processing.spend_aggregates import from_environ
        # Aggregate spend (DECISION_LOG 2026-12-05): ledger path and trigger
        # come from the environment, so old and new private workflows both parse.
        spend_ledger, run_context = from_environ(os.environ)
        print(json.dumps(private_run(args.private_daily_source, public_db=DB_PATH,
            state_path=args.private_daily_state, out_dir=args.private_daily_out,
            no_analysis=args.no_analysis or args.dry_run,
            source_identity=args.private_daily_source_identity, no_release=args.private_daily_no_release,
            spend_ledger=spend_ledger, run_context=run_context)))
        sys.exit(0)

    target   = args.date or date.today()
    sources  = [args.source] if args.source else list(SCRAPERS.keys())

    run(
        sources=sources,
        target_date=target,
        dry_run=args.dry_run,
        no_analysis=args.no_analysis,
        lookback_days=args.lookback_days,
        max_listing_pages=args.max_listing_pages,
    )
