"""
Deduplication filter.

Two articles are considered duplicates if they share:
  (a) an identical URL — exact match, or
  (b) an identical content hash — catches reposts at different URLs.

Both checks are run against the database so the filter is cumulative
across scrape runs, not just within a single day.
"""

import logging
from typing import Optional

from storage import db
from processing.dedup import (DedupDecision, DedupResult,
                              authority_priority, catchup_only_date,
                              title_hash)

logger = logging.getLogger(__name__)


#: China legacy sources whose base-window items are also checked against
#: stored rows across runs (rule 4 in `set_aside_stored_duplicates`). Korea MND
#: and every other desk's source are deliberately absent.
CHINA_LEGACY_CROSS_RUN_SLUGS = frozenset({
    "pla_daily", "china_mil_online", "mod_china", "xinhua_mil",
    "global_times_mil"})

#: A stored body shorter than this many characters is a stub.
STUB_BODY_CHARS = 200


def set_aside_stored_duplicates(articles: list[dict], catchup_slugs,
                                *, url_lookup=None,
                                stored_titles_lookup=None,
                                base_window_start=None,
                                retired_through_lookup=None,
                                cross_run_slugs=(),
                                stored_rows_lookup=None,
                                stub_supersessions=None) -> list[dict]:
    """
    Remove already-stored items from a catch-up source's batch BEFORE the
    batch-local title dedup (`processing.dedup.dedup_articles`) sees it.

    A catch-up window (`pipeline.production_window`) re-lists yesterday at
    ordinary daily cadence, so yesterday's stored items return in every batch.
    Left in, they take part in title canonical selection, which only knows the
    batch:

      * a stored item can win its title group and then be dropped as a stored
        URL, taking a distinct new same-title item (a recurring column) with
        it; and
      * a late-listed same-date repost from a higher-priority section can win
        against its stored original and then be stored as a second copy,
        because its URL and content hash both differ.

    Every rule applies only to CATCH-UP-ONLY items: articles from a source in
    `catchup_slugs` dated before that source's base window
    (`base_window_start[slug]`, the first date a run without catch-up would
    collect; see `processing.dedup.catchup_only_date`). A run without
    catch-up never collects such an item, so removing it cannot change how
    any other article is deduplicated compared with before the window
    existed. Every other article, base-window items of catch-up sources
    included (the target date for China sources, a same-day rerun, an
    explicit --date backfill), reaches batch title selection exactly as
    before: a stored or retired base-window item still wins its title group
    there and is then dropped by `deduplicate()`, so a lower-tier same-date
    copy from another source is not stored in its place. A slug missing from
    `base_window_start` is treated as having no base window. Three rules:

      1. A catch-up-only item whose exact URL is already stored or retired
         (`db.url_exists`) is a known duplicate. `deduplicate()` would drop
         it anyway; it is removed here so it never competes in title
         selection. Its own (title, date) and authority tier are kept for
         rule 2.
      2. A catch-up-only item with a new URL whose normalized title AND
         publication date match a stored article (of any source) or a
         rule-1 item is set aside when that copy's governed authority tier
         (`dedup.authority_priority`) is at least the new item's. A run
         cannot replace a stored article, so letting batch selection pick
         the repost would only store a second copy. A stored copy of LOWER
         authority never sets an item aside, so a stored Xinhua or Global
         Times row cannot keep a PLA Daily or China Military Online copy
         out. The date is required: a same-title item on another date is a
         different item.
      3. Retirement deletes the `articles` row and the ledger
         (`retired_article_urls`) keeps neither title nor publication date,
         so a retired original whose URL is no longer listed cannot be
         matched by rule 1 or 2. Fail closed: a catch-up-only item is held
         when its date is on or before the latest retirement date
         (`db.get_latest_retirement_date`). A retirement date is the day the
         rows were removed, on or after every retired item's publication
         date. An unreadable or malformed ledger holds every catch-up-only
         item. A held item is skipped on that run; once its date leaves the
         window it is never collected.

    What this guarantees: a batch with no catch-up-only item is returned
    unchanged (the same list object), so it is deduplicated exactly as
    before the catch-up window. A catch-up-only item is not stored when a
    copy of it of equal or higher authority, with the same normalized title
    and date, is stored, retired, or listed in the same batch, nor when its
    date is on or before a retirement date. It does NOT de-duplicate across
    runs in general: a stored copy of LOWER authority (e.g. Xinhua stored a
    day before PLA Daily lists the same item) does not set the
    higher-authority item aside, and articles from sources not in
    `catchup_slugs` are never set aside, so such cross-run pairs are both
    stored, as they were before the catch-up window. Stored rows are never
    deleted or replaced here.

    Rules 1-3 remove only catch-up-only items; stored rows of every source
    are read for the comparison.

      4. Cross-run rule (phase 1, December 2026). Rule 2 is extended to every
         item from a source in `cross_run_slugs` (the pipeline passes
         `CHINA_LEGACY_CROSS_RUN_SLUGS`) that rules 1-3 do not cover, i.e.
         base-window items included: an item with a new URL (`url_lookup`
         false) whose normalized title AND date match a STORED article of
         authority at least its own is set aside. Observed pair this closes:
         6143 (PLA Daily, stored) / 6193 (Xinhua, stored by the next run).
         A strictly higher-tier newcomer (5533 PLA Daily / 5559 MOD China)
         is still stored. Known-URL base-window items pass through untouched
         (`deduplicate()` drops them, as before), batch items hold no keys
         for this rule (batch title dedup handles them) and rule 3 is not
         applied to them. So the "both stored" statement above no longer
         holds for these five sources when the stored copy's authority is
         at least the newcomer's.

         Stub tie-break (6923 / 6924 shape: a 68-character PLA Daily stub,
         then the 1,755-character full text the same day): if EVERY stored
         match of authority at least the newcomer's is an unanalyzed stub --
         body under STUB_BODY_CHARS characters or under half the newcomer's
         body, the newcomer's body at least STUB_BODY_CHARS, the match not a
         Global Times row and the newcomer not `text_held` (a deliberately
         withheld body is not a stub) -- the newcomer is kept, and
         (stub id, newcomer URL) pairs are appended to `stub_supersessions`.
         Nothing is written here: `apply_stub_supersessions()` dequeues a
         stub only after its newcomer was actually inserted.

    Stored rows are never deleted or replaced. Every article not removed
    passes through in its original order, and a batch from which nothing is
    removed is returned as the same list object.
    """
    slugs = set(catchup_slugs or ())
    cross = set(cross_run_slugs or ())
    if not any(a.get("source_slug") in slugs | cross for a in articles):
        return articles
    url_lookup = db.url_exists if url_lookup is None else url_lookup
    stored_titles_lookup = (db.get_stored_titles_for_dates
                            if stored_titles_lookup is None
                            else stored_titles_lookup)
    retired_through_lookup = (db.get_latest_retirement_date
                              if retired_through_lookup is None
                              else retired_through_lookup)
    base_window_start = dict(base_window_start or {})

    def key_of(article):
        published = (article.get("published_date") or "")[:10]
        h = title_hash(article.get("title_zh")
                       or article.get("title_original") or "")
        return (h, published) if h and published else None

    # (title hash, date) -> highest authority of a copy already held.
    held: dict[tuple[str, str], int] = {}

    def hold(key, authority):
        held[key] = max(held.get(key, authority), authority)

    known_url: set[int] = set()
    title_keys: dict[int, tuple[str, str]] = {}
    catchup_only: dict[int, str] = {}
    for position, article in enumerate(articles):
        published = catchup_only_date(article, slugs, base_window_start)
        if not published:
            continue
        key = key_of(article)
        if url_lookup(article["url"]):
            known_url.add(position)
            if key:
                hold(key, authority_priority(article))
            continue
        if key:
            title_keys[position] = key
        catchup_only[position] = published

    dates = {d for _, d in title_keys.values()}
    if dates:
        for slug, title, published in stored_titles_lookup(dates):
            key = key_of({"title_original": title, "published_date": published})
            if key:
                hold(key, authority_priority({"source_slug": slug or ""}))
    stored_title = {
        p for p, key in title_keys.items()
        if key in held and held[key] >= authority_priority(articles[p])}

    retirement_held: set[int] = set()
    pending = {p: d for p, d in catchup_only.items() if p not in stored_title}
    if pending:
        try:
            retired_through = retired_through_lookup()
            through = (None if retired_through is None
                       else retired_through.isoformat())
        except Exception as exc:
            logger.warning(
                "Catch-up set-aside: retirement ledger unreadable (%s); "
                "holding every item only the catch-up window reaches", exc)
            through = "9999-12-31"
        if through is not None:
            retirement_held = {p for p, d in pending.items() if d <= through}

    cross_run = _cross_run_set_aside(
        articles, cross, slugs, base_window_start, key_of, url_lookup,
        stored_rows_lookup, stub_supersessions)

    if not known_url and not stored_title and not retirement_held \
            and not cross_run:
        return articles
    logger.info(
        "Catch-up set-aside: %d already-stored URL(s), %d same-title "
        "same-date copy(ies) of stored articles of equal or higher authority, "
        "%d catch-up-only item(s) held on or before the latest retirement "
        "date; cross-run: %d base-window China legacy copy(ies) of stored "
        "articles of equal or higher authority", len(known_url),
        len(stored_title), len(retirement_held), len(cross_run))
    removed = known_url | stored_title | retirement_held | cross_run
    return [a for p, a in enumerate(articles) if p not in removed]


def _is_superseded_stub(row, article) -> bool:
    """True when stored `row` is an unanalyzed stub of `article` (rule 4)."""
    if row.get("analyzed_at") is not None:
        return False
    if row.get("slug") == "global_times_mil" or article.get("text_held"):
        return False
    new_len = len(article.get("text_original") or "")
    stored_len = int(row.get("body_len") or 0)
    if new_len < STUB_BODY_CHARS:
        return False
    return stored_len < STUB_BODY_CHARS or stored_len * 2 < new_len


def _cross_run_set_aside(articles, cross, catchup_slugs, base_window_start,
                         key_of, url_lookup, stored_rows_lookup,
                         stub_supersessions) -> set:
    """Positions rule 4 sets aside; records stub supersessions."""
    if not cross:
        return set()
    candidates: dict[int, tuple[str, str]] = {}
    for position, article in enumerate(articles):
        if article.get("source_slug") not in cross:
            continue
        if catchup_only_date(article, catchup_slugs, base_window_start):
            continue                      # rules 1-3 already decided it
        key = key_of(article)
        if key and not url_lookup(article["url"]):
            candidates[position] = key
    if not candidates:
        return set()
    lookup = (db.get_stored_title_rows_for_dates if stored_rows_lookup is None
              else stored_rows_lookup)
    by_key: dict[tuple[str, str], list[dict]] = {}
    for row in lookup({d for _, d in candidates.values()}):
        key = key_of({"title_original": row.get("title"),
                      "published_date": row.get("published")})
        if key:
            by_key.setdefault(key, []).append(row)

    removed: set[int] = set()
    for position, key in candidates.items():
        article = articles[position]
        authority = authority_priority(article)
        matches = [r for r in by_key.get(key, ())
                   if r.get("url") != article.get("url")
                   and authority_priority({"source_slug": r.get("slug") or ""})
                   >= authority]
        if not matches:
            continue
        if all(_is_superseded_stub(r, article) for r in matches):
            if stub_supersessions is not None:
                stub_supersessions.extend(
                    (r["id"], article["url"]) for r in matches)
            logger.info(
                "Cross-run dedup: %s supersedes stored stub(s) %s",
                article["url"], ", ".join(str(r["id"]) for r in matches))
            continue
        removed.add(position)
    return removed


def apply_stub_supersessions(supersessions, inserted_urls) -> list[int]:
    """
    Take each stub recorded by rule 4 out of the analysis queues, but only
    when the fuller copy that superseded it was inserted this run (its URL is
    in `inserted_urls`). A dry run, a copy dropped later in dedup, or a failed
    insert dequeues nothing. Stubs are never deleted, and a stub no longer in
    a queue (already scored out, analyzed, paused or terminal) is left as it
    is (see `db.dequeue_superseded_stub`). Returns the ids dequeued.
    """
    inserted = set(inserted_urls or ())
    done: list[int] = []
    for stub_id, new_url in supersessions or ():
        if new_url not in inserted:
            continue
        try:
            changed = db.dequeue_superseded_stub(stub_id)
        except Exception as exc:          # costs spend only; never the run
            logger.warning("Cross-run dedup: could not dequeue stub %s "
                           "(%s); it stays queued", stub_id, exc)
            continue
        if changed:
            logger.info("Cross-run dedup: stub %s dequeued from analysis; "
                        "superseded by %s", stub_id, new_url)
            done.append(stub_id)
    return done


def deduplicate(articles: list[dict]) -> list[dict]:
    """Compatibility wrapper; retains the default database lookup behavior."""
    return deduplicate_detailed(articles).articles


def deduplicate_detailed(articles: list[dict], *, url_lookup=None,
                         hash_lookup=None) -> DedupResult:
    """
    Filter a list of normalized article dicts to those not yet in the DB.
    Runs two passes:
      1. URL check (fast index lookup)
      2. Content-hash check (catches cross-source reposts)

    Returns only genuinely new articles.
    """
    new_articles: list[dict] = []
    url_seen: set[str]  = set()  # Within-batch dedup for the same run
    hash_seen: set[str] = set()
    url_first = {}
    hash_first = {}
    positions = []
    decisions = []
    url_lookup = (lambda url: db.url_exists(url)) if url_lookup is None else url_lookup
    hash_lookup = (lambda sha: db.hash_exists(sha)) if hash_lookup is None else hash_lookup

    for position, article in enumerate(articles):
        url  = article["url"]
        chash = article["content_hash"]

        # Within-batch dedup
        if url in url_seen:
            decisions.append(DedupDecision(position, "batch_url_match", url_first[url]))
            logger.debug("Skipping batch duplicate URL: %s", url)
            continue
        if chash in hash_seen:
            decisions.append(DedupDecision(position, "batch_legacy_hash_match", hash_first[chash]))
            logger.debug("Skipping batch duplicate hash: %s", url)
            continue

        # DB checks
        if url_lookup(url):
            decisions.append(DedupDecision(position, "stored_url_match"))
            logger.debug("Skipping DB duplicate URL: %s", url)
            url_seen.add(url)
            url_first[url] = position
            continue
        if hash_lookup(chash):
            decisions.append(DedupDecision(position, "stored_legacy_hash_match"))
            logger.debug("Skipping DB duplicate content: %s", url)
            hash_seen.add(chash)
            hash_first[chash] = position
            continue

        url_seen.add(url)
        hash_seen.add(chash)
        url_first[url] = position
        hash_first[chash] = position
        decisions.append(DedupDecision(position, "prospective_survivor"))
        positions.append(position)
        new_articles.append(article)

    logger.info(
        "Dedup: %d in → %d new (%d duplicates removed)",
        len(articles),
        len(new_articles),
        len(articles) - len(new_articles),
    )
    return DedupResult(new_articles, positions, decisions)
