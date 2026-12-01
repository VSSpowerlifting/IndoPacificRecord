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
                              authority_priority, title_hash)

logger = logging.getLogger(__name__)


def set_aside_stored_duplicates(articles: list[dict], catchup_slugs,
                                *, url_lookup=None,
                                stored_titles_lookup=None) -> list[dict]:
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

    Two rules, applied only to articles whose `source_slug` is in
    `catchup_slugs`, and on every run in which such a source is collected,
    whatever lookback its window was given (lookback 0 included):

      1. An exact URL already stored or retired (`db.url_exists`) is a known
         duplicate. `deduplicate()` would drop it anyway; it is removed here
         so it never competes in title selection. Its own (title, date) and
         authority tier are kept for rule 2: a retired URL has no `articles`
         row, so without them a same-date sibling it once suppressed would
         be stored in its place.
      2. A new URL whose normalized title AND publication date match a
         stored article (of any source) or a rule-1 item is set aside when
         that copy's governed authority tier (`dedup.authority_priority`) is
         at least the new item's. The stored copy then stays the one copy,
         whatever its 81.cn section: a run cannot replace a stored article,
         so letting batch selection pick the repost would only store a
         second copy. A stored copy of LOWER authority never sets an item
         aside, so a stored Xinhua or Global Times row cannot keep a PLA
         Daily or China Military Online copy out. The date is required
         because before the catch-up window only same-listing-date items
         ever shared a batch, so a same-title item on another date is a
         different item. An item with no date never matches.

    Only catch-up items are ever removed; stored rows of every source are
    read for the comparison. Every other article, and every article from a
    source not in `catchup_slugs`, passes through in its original order.
    When nothing is removed the input list itself is returned, so batch
    title dedup is unchanged for runs with no catch-up source or no stored
    match.
    """
    slugs = set(catchup_slugs or ())
    if not slugs or not any(a.get("source_slug") in slugs for a in articles):
        return articles
    url_lookup = db.url_exists if url_lookup is None else url_lookup
    stored_titles_lookup = (db.get_stored_titles_for_dates
                            if stored_titles_lookup is None
                            else stored_titles_lookup)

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
    for position, article in enumerate(articles):
        if article.get("source_slug") not in slugs:
            continue
        key = key_of(article)
        if url_lookup(article["url"]):
            known_url.add(position)
            if key:
                hold(key, authority_priority(article))
            continue
        if key:
            title_keys[position] = key

    dates = {d for _, d in title_keys.values()}
    if dates:
        for slug, title, published in stored_titles_lookup(dates):
            key = key_of({"title_original": title, "published_date": published})
            if key:
                hold(key, authority_priority({"source_slug": slug or ""}))
    stored_title = {
        p for p, key in title_keys.items()
        if key in held and held[key] >= authority_priority(articles[p])}

    if not known_url and not stored_title:
        return articles
    logger.info(
        "Catch-up set-aside: %d already-stored URL(s), %d same-title "
        "same-date copy(ies) of stored articles of equal or higher authority",
        len(known_url), len(stored_title))
    removed = known_url | stored_title
    return [a for p, a in enumerate(articles) if p not in removed]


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
