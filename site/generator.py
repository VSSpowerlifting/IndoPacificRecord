"""
PLA Watch — static site generator.

Reads all analyzed articles from the SQLite database and renders three page
types to the output/ directory:

  output/index.html          Daily brief for the most recent date with data
  output/archive.html        Searchable archive (client-side JS filtering)
  output/article/{id}.html   Individual article with full translation

Run standalone:
    python site/generator.py

Called from pipeline.py after each analysis run.
"""

import json
import logging
import shutil
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape as _xml_escape

from jinja2 import Environment, FileSystemLoader

# Allow running as a standalone script from the project root
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from config import OUTPUT_DIR
from core.record_corrections import apply_to_article, load_article_corrections
from scripts.pw_env import (
    EDITORIAL_DERIV_DIR,
    copy_editorial_assets,
    derivative_name,
    editorial_visual_fields,
    ensure_editorial_derivatives,
    load_editorial_manifest,
)
from storage.db import get_all_analyzed_articles

logger = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────────

CATEGORY_LABELS: dict[str, str] = {
    "taiwan":             "Taiwan",
    "south_china_sea":    "South China Sea",
    "east_china_sea":     "East China Sea",
    "us_china_military":  "U.S.–China Military",
    "exercises":          "Exercises",
    "modernization":      "Modernization",
    "doctrine":           "Doctrine",
    "personnel":          "Personnel",
    "nuclear":            "Nuclear",
    "cyber_info":         "Cyber & Info",
    "internal_security":  "Internal Security",
    "coast_guard":        "Coast Guard",
    "military_diplomacy": "Military Diplomacy",
    "political_work":     "Political Work",
}

CONFIGURED_SOURCES: list[dict[str, str]] = [
    {"slug": "pla_daily", "name": "PLA Daily", "fallback": "configured / expanding"},
    {"slug": "global_times_mil", "name": "Global Times Defense", "fallback": "configured / expanding"},
    {"slug": "mod_china", "name": "MND", "fallback": "configured / expanding"},
    {"slug": "china_mil_online", "name": "China Military Online", "fallback": "configured / expanding"},
    {"slug": "xinhua_mil", "name": "Xinhua Military", "fallback": "in development"},
]

# Lower number = higher priority; used to sort articles by category
_CATEGORY_PRIORITY: dict[str, int] = {
    "taiwan":             1,
    "south_china_sea":    2,
    "east_china_sea":     3,
    "us_china_military":  4,
    "nuclear":            5,
    "exercises":          6,
    "modernization":      7,
    "coast_guard":        8,
    "military_diplomacy": 9,
    "doctrine":           10,
    "cyber_info":         11,
    "political_work":     12,
    "personnel":          13,
    "internal_security":  14,
}


_EXTRACTION_SIGNALS = (
    "does not match",
    "body does not match",
    "cannot be meaningfully analyzed",
    "mismatch between headline",
    "insufficient substantive content",
    "visible text does not",
)


def _is_extraction_issue(article: dict) -> bool:
    summary = (article.get("summary_english") or "").lower()
    return any(s in summary for s in _EXTRACTION_SIGNALS)


def _format_date(date_str: str) -> str:
    """'2026-05-07' → '7 May 2026'"""
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d")
        return d.strftime("%-d %B %Y")
    except (ValueError, AttributeError):
        return date_str or ""


def _article_sort_key(article: dict) -> tuple:
    """Sort: significant first, then by category priority, then by relevance desc."""
    sig = 0 if article["is_significant"] else 1
    cats = article["categories"]
    cat_priority = min((_CATEGORY_PRIORITY.get(c, 99) for c in cats), default=99)
    relevance = -(article["relevance_score"] or 0.0)
    return (sig, cat_priority, relevance)


def _row_to_dict(row) -> dict:
    """Convert a sqlite3.Row to a plain dict and parse categories."""
    d = dict(row)
    slugs = d.pop("category_slugs", "") or ""
    d["categories"] = [s for s in slugs.split(",") if s]
    d["category_labels"] = [CATEGORY_LABELS.get(s, s) for s in d["categories"]]
    d["published_date_fmt"] = _format_date(d.get("published_date", ""))
    d["extraction_issue"] = _is_extraction_issue(d)
    return d


def _homepage_excerpt(text: str, limit: int = 300) -> str:
    """Display-only excerpt for homepage cards; does not alter stored summaries."""
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:")
    return f"{cut}..."


# ── Editorial imagery (manifest-driven, always optional) ─────────────────────
#
# Images come only from the curated manifest at site/assets/editorial/
# (see scripts/fetch_editorial_image.py). Association is by exact article
# URL so an image can never drift onto the wrong story across regenerations.
# The manifest's category/thread fields exist for curation context; they are
# deliberately NOT used for automatic matching. No match → no figure — the
# text-led layout is the designed fallback, not an error state.

def _editorial_entry_for_url(manifest: list, url: str, route: str):
    url = (url or "").strip()
    if not url:
        return None
    for entry in manifest:
        match = entry.get("match") or {}
        if route in (match.get("routes") or []) and url in (match.get("article_urls") or []):
            return entry
    return None


def _select_home_editorial(manifest: list, articles: list, brief_date: str):
    """
    Homepage editorial figure: the most recent model-flagged article within
    7 days of the brief date that has an exact-URL manifest entry for the
    'home' route. Returns a flat render dict or None. Falls through to the
    next candidate (and eventually None) if the entry's required derivative
    doesn't exist on the site side — the veil system never points at a
    missing generated file.
    """
    if not manifest or not brief_date:
        return None
    try:
        cutoff = (datetime.strptime(brief_date, "%Y-%m-%d")
                  - timedelta(days=7)).strftime("%Y-%m-%d")
    except ValueError:
        return None
    flagged = [
        a for a in articles
        if a.get("is_significant") and not a.get("extraction_issue")
        and cutoff <= (a.get("published_date") or "") <= brief_date
    ]
    flagged.sort(key=lambda a: a.get("published_date") or "", reverse=True)
    for a in flagged:
        entry = _editorial_entry_for_url(manifest, a.get("url"), "home")
        if not entry:
            continue
        fields = editorial_visual_fields(entry)
        kind = "dither-ink" if fields["treatment"] == "dither" else "duo-paper"
        deriv_name = derivative_name(entry, kind)
        if not (EDITORIAL_DERIV_DIR / deriv_name).exists():
            continue
        return {
            "file":            entry["file"],
            "alt":             entry.get("alt", ""),
            "width":           entry.get("width"),
            "height":          entry.get("height"),
            "focal":           entry.get("focal", "50% 50%"),
            "caption":         entry.get("caption", ""),
            "credit":          entry.get("credit", ""),
            "source_page":     entry.get("source_page", ""),
            "article_id":      a["id"],
            "article_title":   a.get("title_english") or "",
            "article_date_fmt": a.get("published_date_fmt") or "",
            "treatment":       fields["treatment"],
            "mask_focus":      fields["mask_focus"],
            "source_id":       fields["source_id"],
            "subject":         fields["subject"],
            "license":         fields["license"],
            "deriv":           f"assets/editorial/derivatives/{deriv_name}",
            "editorial_id":    entry.get("id"),
        }
    return None


def _select_home_atmosphere(manifest: list):
    """
    Homepage atmospheric veil: the manifest entry explicitly marked
    "placement": "homepage-atmosphere". A publication-identity visual,
    curated by hand and never chosen by the daily model, article matching,
    or flag status — that separation is what keeps the veil from implying
    it depicts the model-flagged story in the signal card next to it.
    Returns a flat render dict (no article fields) or None; None means the
    text-led hero, which is the designed fallback. First marked entry with
    its required derivative on disk wins.
    """
    for entry in manifest or []:
        if entry.get("placement") != "homepage-atmosphere":
            continue
        fields = editorial_visual_fields(entry)
        kind = "dither-ink" if fields["treatment"] == "dither" else "duo-paper"
        deriv_name = derivative_name(entry, kind)
        if not (EDITORIAL_DERIV_DIR / deriv_name).exists():
            continue
        return {
            "alt":          fields["alt"],
            "treatment":    fields["treatment"],
            "mask_focus":   fields["mask_focus"],
            "source_id":    fields["source_id"],
            "subject":      fields["subject"],
            "source_page":  fields["source_page"],
            "deriv":        f"assets/editorial/derivatives/{deriv_name}",
            "editorial_id": entry.get("id"),
        }
    return None


def _editorial_render_item(entry):
    """
    Flatten a manifest entry matched for the article-page 'article' route
    into the dict article.html needs: veil/dither fields plus file/width/
    height/caption for fallback provenance. Returns None when there's no
    match or the required derivative is missing on the site side (the
    text-led fallback is always safe).
    """
    if not entry:
        return None
    fields = editorial_visual_fields(entry)
    kind = "dither-ink" if fields["treatment"] == "dither" else "duo-paper"
    deriv_name = derivative_name(entry, kind)
    if not (EDITORIAL_DERIV_DIR / deriv_name).exists():
        return None
    return {
        "file":         entry.get("file", ""),
        "width":        entry.get("width"),
        "height":       entry.get("height"),
        "caption":      entry.get("caption", ""),
        "credit":       entry.get("credit", ""),
        "focal":        entry.get("focal", "50% 50%"),
        "alt":          fields["alt"],
        "treatment":    fields["treatment"],
        "mask_focus":   fields["mask_focus"],
        "source_id":    fields["source_id"],
        "subject":      fields["subject"],
        "license":      fields["license"],
        "source_page":  fields["source_page"],
        "deriv":        f"assets/editorial/derivatives/{deriv_name}",
        "editorial_id": entry.get("id"),
    }


def _dominant_category_labels(articles: list[dict], max_items: int = 3) -> list[str]:
    counter: Counter = Counter()
    for a in articles:
        if a.get("extraction_issue"):
            continue
        for slug in a.get("categories", []) or []:
            counter[slug] += 1
    return [CATEGORY_LABELS.get(slug, slug) for slug, _ in counter.most_common(max_items)]


# Falsifiable watch indicators keyed by category slug. Deterministic reader
# guidance grounded in the day's actual composition — recurrence, seniority,
# named units, geography, exercise phases, follow-on statements — never a
# prediction and never invented activity.
_WATCH_BY_CATEGORY: dict[str, str] = {
    "taiwan": (
        "Watch for follow-on MND or senior-level statements repeating today's "
        "formulation, or an operational item pairing the language with named units."
    ),
    "south_china_sea": (
        "Watch whether maritime reporting names new features or shifts from "
        "summary claims to event-level items with dates and named vessels."
    ),
    "east_china_sea": (
        "Watch whether maritime reporting names new locations or escalates from "
        "law-enforcement framing to military-unit involvement."
    ),
    "coast_guard": (
        "Watch whether CCG reporting expands geographically or begins pairing "
        "operations with PLA Navy units by name."
    ),
    "exercises": (
        "Watch for a named follow-on exercise phase, additional participating "
        "units, or new geography; recurrence across outlets would separate a "
        "campaign from a one-off report."
    ),
    "nuclear": (
        "Watch for official confirmation naming the platform or unit, or "
        "repetition at higher seniority; a single report does not establish a pattern."
    ),
    "modernization": (
        "Watch for follow-on reporting that names the platform, unit, or "
        "procurement step; capability claims without designators stay unconfirmed."
    ),
    "political_work": (
        "Watch whether the same campaign language recurs with named senior "
        "officers or moves from commentary pages to directive-level items."
    ),
    "personnel": (
        "Watch for named appointments or removals that follow today's item, "
        "especially at theater-command level or above."
    ),
    "military_diplomacy": (
        "Watch for reciprocal visits or follow-on port calls that extend "
        "today's engagement beyond ceremony."
    ),
    "internal_security": (
        "Watch whether deployment reporting expands to new provinces or brings "
        "in PLA main-force units beyond the People's Armed Police."
    ),
    "us_china_military": (
        "Watch for a matching statement from the other side or follow-on "
        "operational reporting that names units and locations."
    ),
}
_WATCH_DEFAULT = (
    "Watch whether today's dominant themes recur across more than one outlet "
    "or gain senior-level placement."
)


def _short_title(article: dict, limit: int = 110) -> str:
    title = (article.get("title_english") or article.get("title_original")
             or "Untitled").strip()
    if len(title) <= limit:
        return title
    return title[:limit].rsplit(" ", 1)[0].rstrip(",;: ") + "…"


def _lead_category(article: dict) -> str:
    cats = article.get("categories") or []
    return min(cats, key=lambda c: _CATEGORY_PRIORITY.get(c, 99), default="")


def _coverage_clause(articles: list[dict]) -> str:
    names = sorted({a.get("source_name") for a in articles if a.get("source_name")})
    if len(names) == 1:
        return (f" Today's clean items come from {names[0]} alone, so absence "
                "of corroboration is a collection limit, not evidence.")
    return ""


def _make_daily_readout(articles: list[dict]) -> dict:
    """Assemble the homepage Analyst Readout. Deterministic pipeline output
    built only from DB fields — labeled as automated on the page and in
    methodology; it must never read as analyst prose or invent activity."""
    normal = [a for a in articles if not a.get("extraction_issue")]
    significant = [a for a in normal if a.get("is_significant")]
    routine = [a for a in normal if not a.get("is_significant")]
    dominant = _dominant_category_labels(normal)
    sig_categories = _dominant_category_labels(significant)
    routine_categories = _dominant_category_labels(routine)
    coverage = _coverage_clause(normal)

    # normal is pre-sorted by _article_sort_key (flag, category priority,
    # relevance), so its head is the day's mechanically top-ranked item.
    lead = significant[0] if significant else (normal[0] if normal else None)

    if not normal:
        overview = (
            "Today’s monitored coverage did not produce enough clean article text for a clear single analytical signal. "
            "The brief should be read article-by-article, with collection notes separated from normal analysis."
        )
        mattered = "No clean analytical signal identified."
        routine_line = "Collection quality limited normal triage."
    elif significant:
        pattern = ", ".join(sig_categories) if sig_categories else "higher-signal coverage"
        overview = (
            f"Today’s monitored coverage produced {len(significant)} model-flagged item"
            f"{'' if len(significant) == 1 else 's'}, concentrated in {pattern}. "
            "Flagged items should be read as official institutional messaging, "
            "not evidence of classified activity or confirmed intent."
            f"{coverage}"
        )
        mattered = "; ".join(_short_title(a) for a in significant[:2])
        routine_line = (
            f"Most other clean items centered on {', '.join(routine_categories)}."
            if routine_categories else "Other clean items were lower-signal or routine."
        )
    else:
        pattern = ", ".join(dominant) if dominant else "routine official military-media themes"
        lead_labels = ", ".join(lead.get("category_labels") or []) if lead else ""
        overview = (
            f"No item in today’s record was model-flagged, and the coverage reads as "
            f"baseline output centered on {pattern}, the register official military "
            "media returns to when nothing is being emphasized. Routine days set the "
            "baseline that makes genuine departures visible; they should not be read "
            "as quiet in the field, only as quiet in the record."
            f"{coverage}"
        )
        mattered = (
            (f"{_short_title(lead)}. The record’s top-ranked item"
             f"{f' ({lead_labels})' if lead_labels else ''} by category priority "
             "and relevance; not model-flagged.")
            if lead else "No article was model-flagged."
        )
        routine_line = f"Dominant categories: {pattern}."

    lead_slug = _lead_category(lead) if lead else ""
    watch = _WATCH_BY_CATEGORY.get(lead_slug, _WATCH_DEFAULT)

    return {
        "overview": overview,
        "what_mattered": mattered,
        "what_was_routine": routine_line,
        "what_to_watch": watch,
    }


def _make_source_statuses(articles: list[dict]) -> list[dict]:
    collected = Counter(a.get("source_slug") for a in articles if a.get("source_slug"))
    statuses = []
    for src in CONFIGURED_SOURCES:
        count = collected.get(src["slug"], 0)
        if count:
            status = "articles collected"
        else:
            status = src["fallback"]
        statuses.append({"name": src["name"], "status": status, "count": count})
    return statuses


def _load_latest_pw_edition(output_dir: Path):
    """Newest PLA Watch sidecar, reduced to the fields the homepage module
    shows. Display-only: fields missing from the sidecar stay missing."""
    posts_dir = Path(output_dir) / "the-pla-watch" / "posts"
    latest = None
    for path in sorted(posts_dir.glob("*.json"), reverse=True):
        try:
            latest = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            logger.warning("Unreadable PLA Watch sidecar: %s", path)
            continue
        break
    if not latest or not latest.get("date"):
        return None
    title = (latest.get("title") or "").strip()
    # The stored title often opens with the publication name; the module
    # already labels itself, so drop the redundant prefix for display only.
    for prefix in ("The PLA Watch: ", "The PLA Watch — ", "The PLA Watch – "):
        if title.startswith(prefix):
            title = title[len(prefix):].strip()
            break
    return {
        "date":         latest.get("date"),
        "issue_number": latest.get("issue_number"),
        "week_ending":  latest.get("week_ending") or "",
        "title_display": title or "The PLA Watch",
        "dek":          (latest.get("dek") or "").strip(),
    }


def _load_pw_issue_ticks(output_dir: Path) -> list[dict]:
    """All published PLA Watch editions reduced to tick-strip fields
    (issue number, date, week ending). Display-only; skips sidecars
    without an issue number rather than inventing one."""
    posts_dir = Path(output_dir) / "the-pla-watch" / "posts"
    ticks = []
    for path in sorted(posts_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not data.get("date") or not data.get("issue_number"):
            continue
        ticks.append({
            "issue_number": data["issue_number"],
            "date":         data["date"],
            "week_ending":  data.get("week_ending") or "",
        })
    ticks.sort(key=lambda t: t["issue_number"])
    return ticks


def _daily_series(articles: list[dict], days: int = 30, today=None) -> list[dict]:
    """Per-day article/flag counts for the trailing window, oldest first.
    Days with no collected articles report zero — the strip labels this
    honestly rather than implying a quiet news day."""
    today = today or _latest_article_date(articles) or datetime.utcnow().date()
    counts: dict[str, dict] = {}
    for offset in range(days - 1, -1, -1):
        d = today - timedelta(days=offset)
        counts[d.isoformat()] = {"date": d.isoformat(), "total": 0, "significant": 0}
    for a in articles:
        day = counts.get(a.get("published_date") or "")
        if day is None:
            continue
        day["total"] += 1
        if a.get("is_significant"):
            day["significant"] += 1
    return list(counts.values())


# ── Jinja2 setup ──────────────────────────────────────────────────────────────

def _make_env() -> Environment:
    templates_dir = Path(__file__).parent / "templates"
    env = Environment(
        loader=FileSystemLoader(str(templates_dir)),
        autoescape=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["format_date"] = _format_date
    env.filters["homepage_excerpt"] = _homepage_excerpt
    return env


# ── Main entry point ──────────────────────────────────────────────────────────

def generate_site(output_dir: Path = OUTPUT_DIR) -> None:
    """Render the full site to output_dir."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    article_dir = output_dir / "article"
    article_dir.mkdir(exist_ok=True)
    data_dir = output_dir / "data"
    data_dir.mkdir(exist_ok=True)

    # Copy static assets
    _site = Path(__file__).parent
    for asset in ("favicon.svg", "logo-icon.png", "logo-wordmark.png"):
        src = _site / asset
        if src.exists():
            shutil.copy2(src, output_dir / asset)

    # Editorial imagery: curated manifest + local assets. Both are optional;
    # a missing or malformed manifest simply means no editorial figures.
    editorial_manifest = load_editorial_manifest()
    ensure_editorial_derivatives()
    if editorial_manifest:
        copy_editorial_assets(output_dir)

    env = _make_env()

    # ── Load all articles ─────────────────────────────────────────────────────
    rows = get_all_analyzed_articles()
    articles = [_row_to_dict(r) for r in rows]
    article_corrections = load_article_corrections()
    for a in articles:
        apply_to_article(a, article_corrections)

    if not articles:
        logger.warning("No analyzed articles in DB — site will be empty.")

    # Group by date
    by_date: dict[str, list[dict]] = {}
    for a in articles:
        d = a.get("published_date") or "unknown"
        by_date.setdefault(d, []).append(a)

    dates_sorted = sorted(by_date.keys(), reverse=True)

    # Sort each day's articles
    for d in dates_sorted:
        by_date[d].sort(key=_article_sort_key)

    # ── index.html ────────────────────────────────────────────────────────────
    brief_date = dates_sorted[0] if dates_sorted else None
    # Tie generated_at to the data date so re-runs with unchanged DB produce
    # identical HTML — prevents cosmetic "Daily update" commits with no new content.
    generated_at = brief_date if brief_date else datetime.utcnow().strftime("%Y-%m-%d")
    brief_articles = by_date.get(brief_date, []) if brief_date else []
    n_significant = sum(1 for a in brief_articles if a["is_significant"])

    # Count unique sources for the brief
    brief_sources = len({a["source_slug"] for a in brief_articles})
    daily_readout = _make_daily_readout(brief_articles)
    source_statuses = _make_source_statuses(brief_articles)
    pw_latest = _load_latest_pw_edition(output_dir)
    pw_issues = _load_pw_issue_ticks(output_dir)
    recent_signals = [a for a in articles if a.get("is_significant") and not a.get("extraction_issue")][:3]
    home_editorial = _select_home_editorial(editorial_manifest, articles, brief_date)
    home_atmosphere = _select_home_atmosphere(editorial_manifest)

    tmpl_index = env.get_template("index.html")
    (output_dir / "index.html").write_text(
        tmpl_index.render(
            root_path="",
            page_url="https://chinamilwatch.org/",
            brief_date=brief_date,
            brief_date_fmt=_format_date(brief_date) if brief_date else "",
            articles=brief_articles,
            n_significant=n_significant,
            n_sources=brief_sources,
            daily_readout=daily_readout,
            source_statuses=source_statuses,
            recent_signals=recent_signals,
            pw_latest=pw_latest,
            pw_issues=pw_issues,
            home_editorial=home_editorial,
            home_atmosphere=home_atmosphere,
            generated_at=generated_at,
        ),
        encoding="utf-8",
    )
    logger.info("Wrote index.html (%d articles)", len(brief_articles))

    # ── archive.html + data/articles.json ────────────────────────────────────
    archive_json = [
        {
            "id":                a["id"],
            "title_en":         a.get("title_english") or "",
            "title_zh":         a.get("title_original") or "",
            "summary":          a.get("summary_english") or "",
            "date":             a.get("published_date") or "",
            "date_fmt":         a["published_date_fmt"],
            "source":           a.get("source_name") or "",
            "source_slug":      a.get("source_slug") or "",
            "categories":       a["categories"],
            "category_labels":  a["category_labels"],
            "is_significant":   bool(a.get("is_significant")),
            "significance_reason": a.get("significance_reasoning") or "",
            "relevance_score":  round(a.get("relevance_score") or 0.0, 2),
            "url":              a.get("url") or "",
            "article_path":     f"article/{a['id']}.html",
            "extraction_issue": bool(a.get("extraction_issue")),
        }
        for a in articles
    ]

    (data_dir / "articles.json").write_text(
        json.dumps(archive_json, ensure_ascii=False, indent=None),
        encoding="utf-8",
    )

    articles_static = sorted(archive_json, key=lambda a: a.get("date") or "", reverse=True)[:100]

    tmpl_archive = env.get_template("archive.html")
    (output_dir / "archive.html").write_text(
        tmpl_archive.render(
            root_path="",
            page_url="https://chinamilwatch.org/archive.html",
            total_articles=len(articles),
            articles_json=json.dumps(archive_json, ensure_ascii=False),
            articles_static=articles_static,
            category_labels=CATEGORY_LABELS,
            generated_at=generated_at,
        ),
        encoding="utf-8",
    )
    logger.info("Wrote archive.html (%d articles in JSON)", len(articles))

    # ── article/{id}.html ─────────────────────────────────────────────────────
    tmpl_article = env.get_template("article.html")
    count = 0
    for a in articles:
        (article_dir / f"{a['id']}.html").write_text(
            tmpl_article.render(
                root_path="../",
                page_url=f"https://chinamilwatch.org/article/{a['id']}.html",
                article=a,
                editorial_image=_editorial_render_item(_editorial_entry_for_url(
                    editorial_manifest, a.get("url"), "article")),
                generated_at=generated_at,
            ),
            encoding="utf-8",
        )
        count += 1

    logger.info("Wrote %d article pages", count)

    # Prune orphan per-article pages whose article was removed from the DB
    # (e.g. by a manual cleanup). Without this, deleted articles
    # remain reachable via their direct URL even though nothing links to them.
    expected_ids = {a["id"] for a in articles}
    removed = 0
    for path in article_dir.glob("*.html"):
        try:
            file_id = int(path.stem)
        except ValueError:
            continue
        if file_id not in expected_ids:
            path.unlink()
            removed += 1
    if removed:
        logger.info("Pruned %d stale article page(s)", removed)
    else:
        logger.info("Pruned 0 stale article pages")

    # ── signals.html ──────────────────────────────────────────────────────────
    _write_signals_page(env, output_dir, articles, generated_at, pw_latest)

    # ── methodology.html ──────────────────────────────────────────────────────
    tmpl_method = env.get_template("methodology.html")
    (output_dir / "methodology.html").write_text(
        tmpl_method.render(
            root_path="",
            page_url="https://chinamilwatch.org/methodology.html",
            generated_at=generated_at,
        ),
        encoding="utf-8",
    )
    logger.info("Wrote methodology.html")

    # ── robots.txt ────────────────────────────────────────────────────────────
    _generate_robots_txt(output_dir)

    # ── sitemap.xml ───────────────────────────────────────────────────────────
    _generate_sitemap_xml(output_dir, articles)

    logger.info("Site generated → %s", output_dir)

    _generate_og_image(output_dir)


def _compute_window_stats(articles: list[dict], days: int, today=None) -> dict:
    """
    Read-only aggregate over `articles` for a rolling window of `days` ending on `today`
    (inclusive). Returns total count and significant count. Tolerates missing/malformed
    published_date values by skipping them.
    """
    today = today or _latest_article_date(articles) or datetime.utcnow().date()
    cutoff = today - timedelta(days=days - 1)
    total = 0
    significant = 0
    for a in articles:
        d_str = a.get("published_date")
        if not d_str:
            continue
        try:
            d = datetime.strptime(d_str, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            continue
        if cutoff <= d <= today:
            total += 1
            if a.get("is_significant"):
                significant += 1
    return {"total": total, "significant": significant}


def _latest_article_date(articles: list[dict]):
    """Return the most recent valid published_date in the corpus, or None."""
    latest = None
    for a in articles:
        d_str = a.get("published_date")
        if not d_str:
            continue
        try:
            d = datetime.strptime(d_str, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            continue
        if latest is None or d > latest:
            latest = d
    return latest


def _articles_in_window(articles: list[dict], days: int, today=None) -> list[dict]:
    today = today or _latest_article_date(articles) or datetime.utcnow().date()
    cutoff = today - timedelta(days=days - 1)
    out = []
    for a in articles:
        d_str = a.get("published_date")
        if not d_str:
            continue
        try:
            d = datetime.strptime(d_str, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            continue
        if cutoff <= d <= today:
            out.append(a)
    return out


def _write_signals_page(env, output_dir: Path, articles: list[dict], generated_at: str, pw_latest=None) -> None:
    """Render output/signals.html. Read-only — never writes to the DB."""
    in_30d = _articles_in_window(articles, 30)

    cat_counter: Counter = Counter()
    for a in in_30d:
        for slug in a.get("categories", []) or []:
            if slug:
                cat_counter[slug] += 1
    top_categories = [
        {"slug": slug, "label": CATEGORY_LABELS.get(slug, slug), "count": count}
        for slug, count in cat_counter.most_common(10)
    ]

    src_counter: Counter = Counter()
    for a in in_30d:
        name = a.get("source_name") or "Unknown"
        src_counter[name] += 1
    source_mix = [{"name": n, "count": c} for n, c in src_counter.most_common(10)]

    significant_recent = [a for a in articles if a.get("is_significant")]
    latest_significant = significant_recent[:6]

    tmpl = env.get_template("signals.html")
    (output_dir / "signals.html").write_text(
        tmpl.render(
            root_path="",
            page_url="https://chinamilwatch.org/signals.html",
            stats_7d=_compute_window_stats(articles, 7),
            stats_30d=_compute_window_stats(articles, 30),
            daily_series=_daily_series(articles, 30),
            top_categories=top_categories,
            source_mix=source_mix,
            latest_significant=latest_significant,
            pw_latest=pw_latest,
            generated_at=generated_at,
        ),
        encoding="utf-8",
    )
    logger.info("Wrote signals.html (7d=%s, 30d=%s, %d significant in latest list)",
                _compute_window_stats(articles, 7),
                _compute_window_stats(articles, 30),
                len(latest_significant))


def _generate_robots_txt(output_dir: Path) -> None:
    """Generate robots.txt for SEO."""
    robots_content = """User-agent: *
Allow: /
Sitemap: https://chinamilwatch.org/sitemap.xml
"""
    (output_dir / "robots.txt").write_text(robots_content, encoding="utf-8")
    logger.info("Wrote robots.txt")


def _generate_sitemap_xml(output_dir: Path, articles: list[dict]) -> None:
    """Generate sitemap.xml with all article pages."""
    urls = [
        "https://chinamilwatch.org/",
        "https://chinamilwatch.org/archive.html",
        "https://chinamilwatch.org/signals.html",
        "https://chinamilwatch.org/methodology.html",
        "https://chinamilwatch.org/the-pla-watch/",
        "https://chinamilwatch.org/the-pla-watch/archive.html",
        "https://chinamilwatch.org/the-pla-watch/terms.html",
    ]

    # Weekly edition pages, discovered from their canonical sidecars.
    posts_dir = Path(output_dir) / "the-pla-watch" / "posts"
    for sidecar_path in sorted(posts_dir.glob("*.json")):
        urls.append(
            f"https://chinamilwatch.org/the-pla-watch/posts/{sidecar_path.stem}.html"
        )

    for article in articles:
        urls.append(f"https://chinamilwatch.org/article/{article['id']}.html")

    sitemap_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for url in urls:
        sitemap_lines.append("  <url>")
        sitemap_lines.append(f"    <loc>{_xml_escape(url)}</loc>")
        sitemap_lines.append("  </url>")
    sitemap_lines.append("</urlset>")

    (output_dir / "sitemap.xml").write_text("\n".join(sitemap_lines) + "\n", encoding="utf-8")
    logger.info("Wrote sitemap.xml (%d URLs)", len(urls))


def _generate_og_image(output_dir: Path) -> None:
    """Render index.html to a 1200×630 PNG for Open Graph / Twitter Card."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        logger.warning("playwright not installed — skipping og-image generation")
        return

    index_path = (output_dir / "index.html").resolve()
    out_path = output_dir / "og-image.png"

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1200, "height": 630})
            page.goto(f"file://{index_path}", wait_until="networkidle")
            page.screenshot(path=str(out_path), clip={"x": 0, "y": 0, "width": 1200, "height": 630})
            browser.close()
        logger.info("Wrote og-image.png")
    except Exception as exc:
        logger.warning("og-image generation failed: %s", exc)


# ── Standalone entry ──────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        datefmt="%H:%M:%S",
    )
    generate_site()
    print(f"\nSite written to: {OUTPUT_DIR}/")
    print(f"Open with:  open {OUTPUT_DIR}/index.html\n")
