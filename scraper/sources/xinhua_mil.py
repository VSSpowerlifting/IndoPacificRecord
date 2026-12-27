"""
Scraper for Xinhua Military (新华军事) — https://www.news.cn/milpro/

Xinhua is the state news agency. Its military desk is a distinct institution
from the armed forces newspaper and the defense ministry, which is why this
source exists: the China Desk's corpus is heavily concentrated in `pla_daily`,
and concentration is a coverage fact every public surface has to show honestly.

What changed, and why this file is no longer a stub
---------------------------------------------------
The previous stub recorded that the military section "renders article listings
entirely via JavaScript API calls to xhpfmapi.zhongguowangshi.com", and that
the static HTML held only 2020-era articles. That was measured against
`www.xinhuanet.com/mil/`.

Re-measured 2026-09-16 against the agency's current domain and path:

    https://www.news.cn/robots.txt   200  text/plain   "User-Agent: * / Allow: /"
    https://www.news.cn/milpro/      200  text/html; charset=utf-8, 59,193 bytes
                                     198 hrefs, 186 article-shaped, 106 distinct
    an article page                  200  text/html; charset=utf-8, full prose

The listing is **server-rendered**. No JavaScript is executed, no API is
reverse-engineered, no headless browser is used, and robots permits every path
touched here. The stub's diagnosis was true of the path it named and is stale
for this one.

URL structure
-------------
    Listing:  https://www.news.cn/milpro/
    Article:  https://www.news.cn/milpro/YYYYMMDD/<32 hex>/c.html

The publication date is in the path and the identity is the 32-character hex
segment, so a canonical URL is a pure function of the discovered link. That is
a better identity than either existing HTML source in this desk offers.

Article structure (verified 2026-09-16 against four captured pages)
-------------------------------------------------------------------
    Title:  <h1>, with <span class="title"> carrying the same string
    Date:   <meta name="publishdate" content="YYYY-MM-DD">, corroborated by
            the date in the URL path
    Body:   <div id="detail"> → <p> tags

Dates are parsed defensively. The meta tag is preferred, the URL path is the
fallback, and the two are compared: when they disagree the URL wins, because it
is the address the agency itself published the document at, and the
disagreement is logged rather than averaged away.

What this adapter will not do
-----------------------------
It does not manufacture prose. A page whose `#detail` holds no paragraph text —
a photo set, a video shell, a redirect stub — yields an empty body and says so.
An empty body is a fact about the document; filling it from the headline, the
meta description or an image caption would be inventing text for a state news
agency, which is exactly the failure mode this project refuses.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Optional
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from scraper.base import BaseScraper

_BASE = "https://www.news.cn"
_LISTING_URL = f"{_BASE}/milpro/"

#: Every host this adapter is permitted to retrieve from. Declared, closed, and
#: asserted against the project's host-alias registry by
#: `tests/test_source_host_governance.py`.
#:
#: The manifest's `base_url` is `https://www.xinhuanet.com` and is NOT this.
#: `base_url` is publisher identity — a legacy `sources` column that
#: `sync_desk_config()` refuses to rewrite, because "a config sync must not be
#: able to rename a live source or re-point it at a different host". It has
#: never been a retrieval origin: China Military Online is declared as
#: english.chinamil.com.cn and every one of its 445 stored records is on
#: eng.chinamil.com.cn. An adapter owning its own endpoint is the existing
#: contract, not an exception made for this source.
#:
#: What this tuple is, therefore, is the narrow boundary: not a redirect, not
#: an arbitrary-host escape. `canonical_url` refuses every host outside it, so
#: a link on the listing pointing anywhere else is not followed.
PERMITTED_HOSTS = ("www.news.cn", "news.cn")

#: Article path: /milpro/YYYYMMDD/<32 hex>/c.html
_ARTICLE_PATH_RE = re.compile(r"^/milpro/(\d{8})/([0-9a-f]{32})/c\.html$")

#: Ordinary discovery window: the three calendar dates ending on target_date.
#: Xinhua stamps the path in China Standard Time while this pipeline runs on a
#: UTC date, so a strict same-day filter drops the tail of the agency's
#: publishing day on every run. Three days also lets one missed run recover
#: without a backfill. Re-seeing an item costs nothing: identity is the
#: canonical URL.
_LOOKBACK_DATES = 3

#: A longer gap widens the window to the last successful collection, up to
#: this many days (`pipeline.production_window`). The single listing page
#: reached back 12 days when captured on 2026-09-16 and 14 on 2026-12-18, and
#: the source lists about five items a day.
MAX_LOOKBACK_DAYS = 12

#: Body paragraphs shorter than this are page furniture — share prompts,
#: breadcrumb fragments, the "责任编辑" line. Chinese prose carries far more
#: meaning per character than English, so this sits well below the English
#: thresholds used elsewhere in the package.
_MIN_PARAGRAPH_CHARS = 12


def canonical_url(href: str, base: str = _LISTING_URL) -> Optional[str]:
    """
    Absolute https news.cn URL with no query and no fragment, or None.

    Returns None for anything that is not an article of this section, so the
    caller never has to decide what a link is: a link either canonicalises or
    it is not one of ours.
    """
    if not href:
        return None
    absolute = urljoin(base, href.strip())
    parts = urlsplit(absolute)
    host = parts.netloc.lower()
    if host not in PERMITTED_HOSTS:
        return None
    if not _ARTICLE_PATH_RE.match(parts.path):
        return None
    return "https://www.news.cn" + parts.path


def article_identity(url: str) -> Optional[str]:
    """The 32-character hex segment that names this document, or None."""
    match = _ARTICLE_PATH_RE.match(urlsplit(url).path)
    return match.group(2) if match else None


def url_date(url: str) -> Optional[date]:
    """The publication date encoded in the path, or None if unparseable."""
    match = _ARTICLE_PATH_RE.match(urlsplit(url).path)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%Y%m%d").date()
    except ValueError:
        return None


class XinhuaMilScraper(BaseScraper):
    """Scrapes the Xinhua military desk from its server-rendered listing."""

    PRODUCTION_LOOKBACK_DAYS = _LOOKBACK_DATES - 1
    PRODUCTION_CATCHUP = True
    PRODUCTION_CATCHUP_MAX_DAYS = MAX_LOOKBACK_DAYS
    ACCEPTS_LOOKBACK = True

    def __init__(self, target_date: Optional[date] = None,
                 lookback_days: int = _LOOKBACK_DATES - 1) -> None:
        super().__init__("xinhua_mil", target_date=target_date)
        self.lookback_days = min(MAX_LOOKBACK_DAYS, max(0, int(lookback_days)))
        # Read by `adapters.legacy`: url -> listing date, and the listing page
        # when it ends inside the window.
        self._listing_dates: dict[str, date] = {}
        self.short_listings: list[str] = []

    # ── Listing page ─────────────────────────────────────────────────────────

    def get_article_urls(self) -> list[str]:
        html = self.fetch(_LISTING_URL)
        if not html:
            self.logger.warning("Could not fetch the Xinhua military listing")
            return []

        window_start = self.target_date - timedelta(days=self.lookback_days)
        soup = self.parse(html)

        seen: list[str] = []
        known: set[str] = set()
        oldest: Optional[date] = None
        for anchor in soup.find_all("a", href=True):
            url = canonical_url(anchor["href"])
            if url is None or url in known:
                continue
            published = url_date(url)
            if published is None:
                continue
            # The dated lists only: standing features elsewhere on the page are
            # years old and say nothing about how far back it reaches.
            if anchor.find_parent(class_="army_list") is not None:
                oldest = published if oldest is None else min(oldest, published)
            if not (window_start <= published <= self.target_date):
                continue
            known.add(url)
            seen.append(url)
            self._listing_dates[url] = published
        if oldest is not None and oldest > window_start:
            self.short_listings.append(_LISTING_URL)

        self.logger.info(
            "xinhua_mil: %s, %d-day window, %d article(s)",
            self.target_date.isoformat(), self.lookback_days + 1, len(seen),
        )
        return seen

    # ── Article parsing ──────────────────────────────────────────────────────

    def parse_article(self, url: str, html: str) -> Optional[dict]:
        soup = self.parse(html)

        title = self._extract_title(soup)
        if not title:
            self.logger.debug("No title found, skipping: %s", url)
            return None

        text = self._extract_text(soup)
        return {
            "url":             canonical_url(url) or url,
            "source_slug":     self.source_slug,
            "title_original":  title,
            "text_original":   text,
            "published_date":  self._extract_date(soup, url),
            "content_verdict": self._content_verdict(soup, text),
        }

    @staticmethod
    def _content_verdict(soup: BeautifulSoup, text: str):
        """
        A deterministic statement about the document, or None.

        Only the adapter can tell "this document has no prose" from "we can no
        longer read this document", because only the adapter saw the markup.
        `media_only` is reported when all three hold:

          * the body container was found, so the template is still understood;
          * it carries media;
          * it carries no prose.

        A **missing** container is template drift, not a photo set, and returns
        None so the record stays retriable and loudly visible. That distinction
        is what keeps an extractor regression from being filed as a permanent
        property of the document — the Global Times defect of 2026-09-16.
        """
        if text.strip():
            return None
        detail = soup.find(id="detail")
        if detail is None:
            return None                      # template drift — say nothing
        if detail.find(["img", "video", "iframe"]) is not None:
            return "media_only"
        return None

    def _extract_title(self, soup: BeautifulSoup) -> Optional[str]:
        for finder in (lambda: soup.find("h1"),
                       lambda: soup.find("span", class_="title")):
            node = finder()
            if node:
                text = node.get_text(strip=True)
                if text:
                    return text
        if soup.title:
            # "标题\n-新华网" — the agency appends its own name.
            text = soup.title.get_text(strip=True)
            text = re.split(r"\s*-\s*新华网\s*$", text)[0].strip()
            if text:
                return text
        return None

    def _extract_text(self, soup: BeautifulSoup) -> str:
        """
        The article's prose, or an empty string.

        An empty string is a real answer. A photo set, a video shell or a
        redirect stub genuinely has no prose, and this returns nothing rather
        than promoting the headline or an image caption into a body.
        """
        detail = soup.find(id="detail")
        if detail is None:
            return ""
        paragraphs = [
            p.get_text(strip=True)
            for p in detail.find_all("p")
            if len(p.get_text(strip=True)) >= _MIN_PARAGRAPH_CHARS
        ]
        return "\n".join(paragraphs)

    def _extract_date(self, soup: BeautifulSoup, url: str) -> str:
        """
        The publication date, preferring the URL the agency published at.

        Both sources are read so they can be compared. They agree on every page
        measured; when they do not, the path wins and the disagreement is
        logged, because a silent tie-break is how a date defect survives.
        """
        from_url = url_date(url)
        from_meta = None
        meta = soup.find("meta", attrs={"name": "publishdate"})
        if meta and meta.get("content"):
            raw = meta["content"].strip()[:10]
            try:
                from_meta = datetime.strptime(raw, "%Y-%m-%d").date()
            except ValueError:
                self.logger.debug("Unparseable publishdate %r on %s", raw, url)

        if from_url and from_meta and from_url != from_meta:
            self.logger.warning(
                "xinhua_mil date disagreement on %s: path=%s meta=%s "
                "— using the path", url, from_url, from_meta,
            )
        chosen = from_url or from_meta or self.target_date
        return chosen.isoformat()
