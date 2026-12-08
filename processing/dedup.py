"""
Chinese-title-based deduplication for PLA Daily syndicated reposts.

PLA Daily (81.cn) reposts the same article across multiple service-branch
sub-paths. The URL differs, the body text often has small variations
(headers, footers, paragraph ordering), but the Chinese title is reused
verbatim. The existing URL + content-hash dedup misses these because both
signals diverge across reposts.

Design choice: title hash is the sole grouping key. Body-prefix matching
was considered as a confirmation step but rejected — body content is not
stable across reposts (the very problem this module exists to solve), so
a prefix hash will sometimes split a true duplicate group and keep both
copies. PLA Daily reuses titles deliberately; that makes the title the
only reliable signal. The body_prefix_hash() helper is kept in the module
because it's cheap and may be useful elsewhere, but dedup_articles() does
not call it.

Canonical selection is a five-part TOTAL ordering — governed source authority,
then source identity, then 81.cn section priority, then URL length, then the
URL itself. See canonical_sort_key(). Only the first part is an editorial
judgement; the rest exist so that a tie resolves identically in every input
order. Before 2026-08-17 only section priority existed, applied to every URL
regardless of host, which silently demoted the Tier A ministry below a Tier B
newspaper; the first fix added authority but left a three-part key that still
tied at the top on 16 of 17 production groups.
"""

import hashlib
import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse


# ── Cross-source authority → canonical priority ──────────────────────────────
#
# The FIRST and dominant key in canonical selection. When the same release is
# published by two different sources, the more authoritative institution wins,
# regardless of URL shape.
#
# Why this exists: until 2026-08-17 canonical choice was decided solely by the
# first path segment of the URL (see _SOURCE_PRIORITY below), a map built for
# 81.cn's internal sections. A MOD China URL (/gfbw/…) parsed as section
# "gfbw", missed the map, and scored 70 — below PLA Daily's 要闻 at 100. So the
# Ministry of National Defense, the Tier A source of record, lost every
# head-to-head to a Tier B service newspaper reprinting the same spokesperson
# text. MOD China contributed zero stored rows between 2026-07-10 and
# 2026-08-17 while publishing on cadence throughout.
#
# Tiers mirror `authority_tier` in every desks/*/manifest.json. They are a
# constant here rather than a manifest read on purpose: dedup_articles() is a
# pure, low-level function on a list of dicts, called once per run inside the
# pipeline's hot path, and giving it manifest or database I/O would invert the
# layering — a batch-transform function would then depend on desk
# configuration loading. The drift risk this creates is covered by
# test_dedup_authority.py::test_tier_table_matches_manifest, which fails if
# this table and any manifest ever disagree.
_AUTHORITY_TIER_RANK: dict[str, int] = {
    "A": 400,   # authorized institutional position (ministry, CMC)
    "B": 300,   # service media / official mirror
    "C": 200,   # state news agency syndication
    "D": 100,   # state-linked commercial press
}

_SOURCE_AUTHORITY_TIER: dict[str, str] = {
    "mod_china":          "A",
    "pla_daily":          "B",
    "china_mil_online":   "B",
    "xinhua_mil":         "C",
    "global_times_mil":   "D",
    "sg_mindef_releases": "A",
    "kr_policy_mnd_releases": "B",
    # DAPA releases republished on Korea Policy Briefing (stage 2, 2026-12-05);
    # a manual, tier B source in the same desk manifest.
    "kr_policy_dapa_releases": "B",
    "vn_mps_foreign_affairs_vi": "A",
    "vn_vpcp_official_documents_vi": "A",
    # Manual production registrations (desks/philippines, desks/indonesia,
    # desks/japan): governed admission only, never fetched; official publishers.
    "ph_afp_articles":    "A",
    "ph_nsc_official_statements": "A",
    "id_kemhan_news":     "A",
    "jp_mod_news_ja":     "A",
    "jp_jcg_press_en":    "A",
    # desks/us-indopacific: USCC and Treasury official listing metadata,
    # governed admission under the standing 2026-10-15 approval; never fetched.
    "uscc_press_official_metadata": "A",
    # USCC press-release narratives (founder activation 2026-11-22); a manual,
    # tier A source in the same desk manifest.
    "us_uscc_press_en": "A",
    "us_treasury_press_official_metadata": "A",
}

# Fallback only: used when an article dict carries no `source_slug` (the spec
# naming variant this function also accepts). Never a substitute for the slug.
#
# Hosts are the ones sources actually serve, which are not always the manifest's
# `base_url`: China Military Online is declared as english.chinamil.com.cn but
# every one of its stored articles is on eng.chinamil.com.cn (445 as of
# 2026-09-16). Both are mapped. This mismatch is exactly why the destructive
# cleanup joins articles→sources for the slug instead of inferring it from the
# URL.
#
# This table is the project's sanctioned host-alias mechanism, and it is the
# only one: a host absent from it ranks below every governed tier, so an
# unmapped host can never displace a governed source as canonical. Adding an
# alias here is a deliberate, reviewable act — it is not a redirect and it
# grants no adapter permission to fetch from anywhere. Each adapter still
# declares the hosts it will retrieve from, and
# `tests/test_source_host_governance.py` asserts the two agree.
#
# `news.cn` is Xinhua's current domain and `xinhuanet.com` its predecessor.
# Both are the same agency, both are mapped, and the manifest `base_url`
# deliberately still reads xinhuanet.com because `sync_desk_config()` never
# re-points a live source's host.
_HOST_AUTHORITY_SLUG: dict[str, str] = {
    "www.mod.gov.cn":             "mod_china",
    "mod.gov.cn":                 "mod_china",
    "www.81.cn":                  "pla_daily",
    "81.cn":                      "pla_daily",
    "eng.chinamil.com.cn":        "china_mil_online",
    "english.chinamil.com.cn":    "china_mil_online",
    "www.chinamil.com.cn":        "china_mil_online",
    "www.xinhuanet.com":          "xinhua_mil",
    "xinhuanet.com":              "xinhua_mil",
    "www.news.cn":                "xinhua_mil",
    "news.cn":                    "xinhua_mil",
    "www.globaltimes.cn":         "global_times_mil",
    "globaltimes.cn":             "global_times_mil",
}

# Sources absent from the table rank below every governed tier, so an
# unrecognised source can never displace a governed one as canonical.
_UNKNOWN_AUTHORITY = 0


# ── 81.cn section → canonical priority ───────────────────────────────────────
#
# The THIRD key. It is reached only when authority tier AND source identity are
# both equal, so by the shape of canonical_sort_key() it can only ever separate
# candidates from the same source — a structural guarantee, not a convention.
# Built from scraper/sources/pla_daily.py _SECTIONS. Higher = more canonical.
# When the same article appears in both 要闻 (main news) and a service-branch
# section, prefer the main-news copy.
_SOURCE_PRIORITY: dict[str, int] = {
    # Main news — most canonical
    "yw_208727":  100,  # 要闻 (Top News)

    # Service branches
    "bz_208549":   90,  # 备战 (Combat Readiness / Army-adjacent)
    "hj_208557":   90,  # 海军 (Navy)
    "kj_208559":   90,  # 空军 (Air Force)
    "hjj_208561":  90,  # 火箭军 (Rocket Force)

    # Paramilitary
    "wj_208567":   85,  # 武警 (PAP)

    # Higher-level command and policy sections
    "jw_208551":   80,  # 军委 (CMC)
    "zq_208553":   80,  # 战区 (Theater Commands)

    # Other known sections from the scraper
    "fyr":         50,  # 发言人 (Spokesperson)
}

_DEFAULT_PRIORITY = 50


# ── Title normalization ─────────────────────────────────────────────────────

# Leading bracket tags like 【双语】, 【独家】, [Bilingual], [Exclusive], etc.
# Matches both CJK 【】 and ASCII [] brackets at the start of the string.
_LEADING_TAG_RE = re.compile(r"^\s*(?:【[^】]*】|\[[^\]]*\])\s*")


def _normalize_title(title: str) -> str:
    """
    Strip whitespace and leading bracket tags like 【双语】 or [Bilingual].
    Preserves all CJK characters and Chinese punctuation.
    """
    if not title:
        return ""
    t = title.strip()
    # Strip repeated leading tags, e.g. "【双语】【独家】标题"
    while True:
        stripped = _LEADING_TAG_RE.sub("", t)
        if stripped == t:
            break
        t = stripped
    return t.strip()


def title_hash(title: str) -> str:
    """SHA-1 of the normalized title. Empty string if title is empty."""
    norm = _normalize_title(title or "")
    if not norm:
        return ""
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()


def body_prefix_hash(body: str, n: int = 200) -> str:
    """
    SHA-1 of the first n non-whitespace characters of the body.

    Not used by dedup_articles() (see module docstring). Retained as a
    cheap utility for callers that need a body fingerprint.
    """
    if not body:
        return ""
    compact = re.sub(r"\s+", "", body)
    if not compact:
        return ""
    return hashlib.sha1(compact[:n].encode("utf-8")).hexdigest()


# ── URL → section / priority ────────────────────────────────────────────────

_SECTION_RE = re.compile(r"^/([^/]+)/")

# Hosts whose first path segment is an 81.cn *section*. Any other host's first
# path segment means nothing in this vocabulary and must not be scored as if it
# did — that conflation is what let /gfbw/… be read as an unmapped 81.cn
# section worth 70.
_PLA_DAILY_HOSTS = frozenset({"www.81.cn", "81.cn"})


def url_host(url: str) -> str:
    """Lowercased hostname, or empty string if it cannot be parsed."""
    if not url:
        return ""
    try:
        return (urlparse(url).hostname or "").lower()
    except Exception:
        return ""


def url_section(url: str) -> str:
    """
    Extract the section identifier from an 81.cn URL.
    e.g. "yw_208727" from "http://www.81.cn/yw_208727/16459467.html".

    Returns empty string when the URL is not an 81.cn URL at all: a first path
    segment on some other host is not an 81.cn section and must not be treated
    as one.
    """
    if not url:
        return ""
    if url_host(url) not in _PLA_DAILY_HOSTS:
        return ""
    try:
        path = urlparse(url).path
    except Exception:
        return ""
    m = _SECTION_RE.match(path)
    return m.group(1) if m else ""


def source_priority(url: str) -> int:
    """
    Intra-81.cn section priority — higher means more canonical.

    Scope: this ranks 81.cn sections against each other. It is deliberately
    NOT a cross-source authority signal; see authority_priority(). Mapped
    sections use _SOURCE_PRIORITY; an 81.cn section we have not mapped yet
    falls through to 70; anything that is not an 81.cn URL gets 50, meaning
    "no 81.cn section applies" rather than "unknown 81.cn section".
    """
    section = url_section(url)
    if section in _SOURCE_PRIORITY:
        return _SOURCE_PRIORITY[section]
    if section:
        # Section parsed but not in our map — likely a real 81.cn section we
        # haven't seen yet. Worth more than total-unknown but less than mapped.
        return 70
    return _DEFAULT_PRIORITY


# ── Cross-source authority ───────────────────────────────────────────────────

def authority_slug(article: dict) -> str:
    """
    The article's source identity. Prefers the explicit `source_slug` the
    scrapers set; falls back to the URL host only when the dict does not carry
    one (the `title_zh`/`body_zh` spec-naming variant).
    """
    slug = (_field(article, "source_slug") or "").strip()
    if slug:
        return slug
    return _HOST_AUTHORITY_SLUG.get(url_host(_field(article, "url") or ""), "")


def authority_priority(article: dict) -> int:
    """
    Governed authority rank for cross-source canonical choice — higher wins.

    Derived from the source's `authority_tier` in the desk manifest, keyed by
    source identity, never by URL path shape. An unrecognised source ranks
    below every governed tier.
    """
    tier = _SOURCE_AUTHORITY_TIER.get(authority_slug(article))
    if tier is None:
        return _UNKNOWN_AUTHORITY
    return _AUTHORITY_TIER_RANK.get(tier, _UNKNOWN_AUTHORITY)


# ── The canonical winner key ─────────────────────────────────────────────────
#
# ONE definition, used by every consumer that has to pick a survivor from a
# duplicate group — the pipeline's dedup_articles() and (formerly) the
# destructive cleanup tool, retired 6 December 2026. They previously ranked by different rules:
# the pipeline gained authority-first ordering while cleanup still sorted by
# source_priority(url) alone, so cleanup would have scored a MOD China URL at
# 50 against PLA Daily's 要闻 at 100 and deleted the Tier A ministry copy the
# pipeline had just chosen to keep. A destructive tool must not disagree with
# the tool that decided what to store.


def canonical_sort_key(article) -> tuple:
    """
    The complete ordering key for canonical selection. Higher tuple wins.

    Accepts anything supporting ``[]``/``.get`` for "url" and "source_slug" —
    both a pipeline article dict and a ``sqlite3.Row`` from the cleanup query.

        1. governed authority tier of the source
        2. source identity (slug), lexical
        3. 81.cn section priority
        4. shorter URL
        5. the URL itself, lexical

    **This ordering is total.** The earlier three-part key
    ``(authority, section, -len(url))`` tied at the top on 16 of the 17
    duplicate groups in production, which meant the winner was decided by input
    order: reverse the batch and a different row survived — from a function that
    both stores documents and deletes rows. Components 2 and 5 remove that.

    **Only component 1 is an editorial judgement.** Components 2 and 5 are
    lexical comparisons of a slug and a URL. They are determinism devices, not
    claims that `pla_daily` is a better source than `china_mil_online`, or that
    one URL is more canonical than another. They exist so that a tie resolves
    the same way on every machine, in every input order, forever. Where a real
    ranking between equal-tier sources is wanted, it belongs in the manifest as
    an authority distinction, not in this tie-break.

    **Section priority cannot cross a source boundary.** Component 3 is only
    reached when components 1 AND 2 are equal, and component 2 is the source
    identity — so two candidates from different sources are always separated
    before section priority is consulted. That is a structural guarantee of the
    key's shape, not a convention.
    """
    url = _field(article, "url") or ""
    return (
        authority_priority(article),   # 1 governed tier — the editorial judgement
        authority_slug(article),       # 2 identity — deterministic, not editorial
        source_priority(url),          # 3 81.cn section — same-identity candidates only
        -len(url),                     # 4 shorter URL
        url,                           # 5 total order — deterministic, not editorial
    )


def select_canonical(group):
    """The winning member of a duplicate group, by canonical_sort_key."""
    return max(group, key=canonical_sort_key)


def rank_canonical(group) -> list:
    """The group ordered winner-first. Same key, descending."""
    return sorted(group, key=canonical_sort_key, reverse=True)


def is_governed(article) -> bool:
    """True when the article's source identity resolves to a governed tier."""
    return authority_slug(article) in _SOURCE_AUTHORITY_TIER


def unresolved_authority(group) -> Optional[str]:
    """
    Fail-closed guard for DESTRUCTIVE callers.

    Returns None when a group is safe to rank for deletion, or a human-readable
    reason when it is not.

    Three rules, in order:

    1. **An empty identity always refuses the whole group.** An empty slug is
       the absence of an answer, never evidence that two rows share a source.
       The previous version compared ``len(set(slugs)) <= 1`` first, so two rows
       whose identity could not be resolved — different unknown hosts, or
       dangling ``source_id`` values — both mapped to ``""``, collapsed to a
       one-element set, and were ranked and deleted as though they were
       confirmed same-source duplicates. That is the one case where guessing is
       least defensible, and it was the case that passed.
    2. **One shared, explicit, presently ungoverned slug is rankable.** When
       every member carries the *same* named slug, authority is a constant
       within the group and cannot decide the winner, so an unrecognised source
       is harmless: ordering falls to the section and URL rules. This is how a
       newly added source behaves before it reaches the tier table.
    3. **A mixed group with any ungoverned identity refuses.** If identities
       differ and any of them is not governed, the ungoverned member might be
       the true authority, and picking a winner would be a guess.

    Non-destructive callers do not use this: dedup_articles() discards a
    duplicate it has not yet stored, which is recoverable on the next run. A
    DELETE is not.
    """
    slugs = [authority_slug(a) for a in group]

    # Rule 1 — unresolved identity, before any sameness test.
    if any(not s for s in slugs):
        n = sum(1 for s in slugs if not s)
        return (
            "%d of %d row(s) have no resolvable source identity; an empty "
            "identity is unresolved, not proof of a shared source" % (n, len(slugs))
        )

    # Rule 2 — one explicit identity, governed or not.
    if len(set(slugs)) == 1:
        return None

    # Rule 3 — mixed identities, any ungoverned.
    ungoverned = sorted({s for s in slugs if s not in _SOURCE_AUTHORITY_TIER})
    if ungoverned:
        return (
            "cross-source group with ungoverned source identity: %s"
            % ", ".join(ungoverned)
        )
    return None


def _field(obj, name):
    """Read a field from a dict-like or a sqlite3.Row."""
    getter = getattr(obj, "get", None)
    if getter is not None:
        try:
            return getter(name)
        except TypeError:
            pass
    try:
        return obj[name]
    except (KeyError, IndexError, TypeError):
        return None


# ── Dedup ────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class DedupDecision:
    """Position-based algorithm evidence; no source prose or event assertion."""

    position: int
    reason: str
    representative: Optional[int] = None


@dataclass
class DedupResult:
    articles: list[dict]
    positions: list[int]
    decisions: list[DedupDecision]


def _title_key(article) -> str:
    """The default grouping key: the normalized Chinese-title hash."""
    return title_hash(article.get("title_zh") or article.get("title_original")
                      or "")


def catchup_only_date(article, catchup_slugs, base_window_start=None) -> str:
    """
    The publication date (YYYY-MM-DD) of an article that only the catch-up
    window reaches, or "" for every other article.

    That is an article from a catch-up source (`catchup_slugs`) dated before
    its source's base window (`base_window_start[slug]`, the first date a run
    without catch-up would collect). A run without catch-up never collects
    such an item, so nothing that happens to it can change how the rest of
    the batch is deduplicated compared with before the window existed. A
    slug missing from `base_window_start` is treated as having no base
    window. Reachability is judged by the listing date the scraper recorded
    (`listing_date`), falling back to the page date only when there is none.
    Undated articles, articles from other sources and base-window articles
    return "".
    """
    if article.get("source_slug") not in set(catchup_slugs or ()):
        return ""
    published = (article.get("published_date") or "")[:10]
    if not published:
        return ""
    # The scrapers select by LISTING date, so that is the date the base
    # window is compared with. The page date can differ (an item listed on
    # the target date whose page says the day before); it is used only when
    # the scraper recorded no listing date. The returned date stays the page
    # date, which is what the title and retirement comparisons use.
    listed = (article.get("listing_date") or "")[:10] or published
    start = (base_window_start or {}).get(article.get("source_slug"))
    if start is not None and listed >= str(start)[:10]:
        return ""
    return published


def catchup_title_key(articles: list[dict], catchup_slugs, *,
                      base_window_start=None):
    """
    The grouping key for a batch that includes catch-up sources, or None to
    keep the default title-only key.

    Before the catch-up window (`pipeline.production_window`) a batch held one
    listing date, so title-only grouping collapsed syndicated reposts and
    nothing else. A widened window can hold two distinct items that share a
    title on different dates (a recurring column, a standing headline), and
    title-only grouping would keep one and lose the other for good. So a title
    that any catch-up item carries is grouped per (title, date) when the
    articles carrying it, from ANY source, span two or more non-empty dates.
    Every article carrying that title, catch-up source or not, is then
    grouped by its own date, and canonical selection still runs within each
    date: same-title items on different dates each survive whatever their
    source, and same-date copies still collapse by the authority rule.

    Only an item the catch-up window alone reaches (`catchup_only_date`,
    with the run's `base_window_start`) can trigger a split. A batch whose
    catch-up sources list only their base window (a lookback-0 run, a
    same-day rerun, an explicit --date backfill) keeps title-only grouping
    exactly as before the window existed, even when another source lists the
    title on several dates. A title no such item carries keeps its
    title-only group, as do titles found on one date only.

    Returns None when no title needs splitting, so the caller makes the
    unchanged default call.
    """
    slugs = set(catchup_slugs or ())
    if not slugs:
        return None
    catchup_titles = {
        h for h in (_title_key(a) for a in articles
                    if catchup_only_date(a, slugs, base_window_start)) if h}
    if not catchup_titles:
        return None
    dates_by_title: dict[str, set] = {}
    for article in articles:
        h = _title_key(article)
        published = (article.get("published_date") or "")[:10]
        if h in catchup_titles and published:
            dates_by_title.setdefault(h, set()).add(published)
    split = {h for h, dates in dates_by_title.items() if len(dates) > 1}
    if not split:
        return None

    def key(article):
        h = _title_key(article)
        if h not in split:
            return h
        return (h, (article.get("published_date") or "")[:10])
    return key


def dedup_articles(articles: list[dict]) -> list[dict]:
    """Compatibility wrapper for the pure, batch-local title engine."""
    return dedup_articles_detailed(articles).articles


def dedup_articles_detailed(articles: list[dict], key=None) -> DedupResult:
    """
    Group articles by Chinese-title hash and keep the highest-priority copy
    from each group. PLA Daily reposts the same piece across multiple
    service-branch sub-paths under the same Chinese title; this filter
    collapses those into one before LLM translation runs.

    Each input dict is expected to carry either:
        - `title_zh` / `body_zh`  (spec naming), or
        - `title_original` / `text_original`  (existing pipeline naming).
    The function reads `title_zh` first and falls back to `title_original`;
    same for body. Articles with no usable Chinese title pass through
    unchanged (we have no reliable grouping signal for them).

    `key` replaces the grouping key (default: the title hash); an article
    whose key is empty passes through. It is a pure function of one article,
    never a database lookup. Only `catchup_title_key()` supplies one, and
    only when a catch-up batch spans dates; see there.

    Returns a new list; does not mutate the input.

    Provenance limitation (unresolved, deliberately out of scope here): this
    collapses a duplicate group to ONE surviving dict and discards the losing
    copies' URLs entirely. After this change the survivor is the most
    authoritative copy rather than an arbitrary one, but the fact that MOD
    China and PLA Daily both carried a release — and at which URLs — is still
    not recorded anywhere. Representing a release as one document with several
    source-attributed locations is a provenance-model question (capture
    storage / document versioning, Phase 3 of the Defense Discourse
    foundation), not something a title-dedup filter should invent.
    """
    key = _title_key if key is None else key
    groups: dict = {}
    passthrough: list[int] = []
    decisions = [DedupDecision(i, "missing_title_passthrough")
                 for i in range(len(articles))]

    for position, article in enumerate(articles):
        h = key(article)
        if not h:
            passthrough.append(position)
            continue
        groups.setdefault(h, []).append(position)

    deduped: list[int] = []
    for h, group in groups.items():
        # Canonical selection uses the shared key — see canonical_sort_key().
        # The retired cleanup tool ranked with the same function, so a
        # destructive cleanup could never disagree with what the pipeline stored.
        if len(group) == 1:
            # The legacy singleton path never reads ranking fields.
            winner = group[0]
        else:
            selected = select_canonical([articles[i] for i in group])
            winner = next(i for i in group if articles[i] is selected)
        deduped.append(winner)
        for position in group:
            decisions[position] = DedupDecision(
                position, "title_selected" if position == winner else
                "title_suppressed", winner)

    # Preserve input order roughly: re-sort by first appearance.
    order = {id(a): i for i, a in enumerate(articles)}
    deduped.sort(key=lambda i: order.get(id(articles[i]), 0))
    passthrough.sort(key=lambda i: order.get(id(articles[i]), 0))

    positions = deduped + passthrough
    return DedupResult([articles[i] for i in positions], positions, decisions)
