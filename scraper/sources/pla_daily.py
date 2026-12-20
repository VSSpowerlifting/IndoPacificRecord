"""
Scraper for PLA Daily (解放军报) — www.81.cn

PLA Daily is published directly under the CMC's Political Work Department and
is the primary outlet for CMC-attributed statements and official PLA narrative.

URL structure (verified May 2026):
  Listing page:  http://www.81.cn/{section_slug}_{section_id}/index.html
  Article page:  http://www.81.cn/{section_slug}_{section_id}/{numeric_id}.html

Listing pagination (probed 5 December 2026, one section, robots.txt 404):
  page 1 is index.html, page N >= 2 is index_N.html (index_1.html is 404), and
  the listing declares its page count in a `createPageHTML('<count>', ...)`
  script. Only a run with a lookback window reads past page 1, and only
  while a page still reaches into the window; see
  `PLADailyScraper.get_article_urls`.

Date filtering is done via link text on listing pages, which include
the publication datetime (e.g. "2026-05-07 06:00").  Since the article
URL path carries no date, this is the most reliable date filter. A scheduled
run accepts every date in [target - lookback, target] (see
`pipeline.production_window`); lookback is zero unless a day was missed. On the
pages it reads it also accepts older dates down to `late_from`, because the
section pages post some items weeks after the date they print.

Two kinds of link carry no date. A row can list a second article ("答记者问")
beside the dated one: it takes the row's date. The three items featured above
the list of the CMC section print none at all, and one can be the only listed
copy of a document, so their date is read from their own pages.

Article structure (verified May 2026):
  Title:  <h2> (no class, first h2 on page)
  Date:   <div class="container artichle-info"> → <p> containing "发布：YYYY-MM-DD"
  Body:   <p class="ueditor-text-p_display"> within <ul class="row m-t-list">
"""

import re
from datetime import date, timedelta
from typing import Optional
from urllib.parse import urljoin


from bs4 import BeautifulSoup

from scraper.base import BaseScraper

# Sections with highest analytical value for military/security monitoring.
# slug_id → display label (for logging)
_SECTIONS: dict[str, str] = {
    "yw_208727":   "要闻 (Top News)",
    "jw_208551":   "军委 (CMC)",
    "zq_208553":   "战区 (Theater Commands)",
    "bz_208549":   "备战 (Combat Readiness)",
    "hj_208557":   "海军 (Navy)",
    "kj_208559":   "空军 (Air Force)",
    "hjj_208561":  "火箭军 (Rocket Force)",
    "wj_208567":   "武警 (PAP)",
    "fyr":         "发言人 (Spokesperson)",
}

_BASE = "http://www.81.cn"

#: Hard ceiling on the listing-date window, whatever the caller asks for.
MAX_LOOKBACK_DAYS = 7

#: How old the date on a late-posted item may be. On 1 December 2026 the CMC
#: section posted a document it dated 4 November.
LATE_DAYS = 65

#: Listing pages a catch-up run may read per section, page 1 included.
MAX_LISTING_PAGES = 5

#: Hard ceiling on listing pages per section, whatever the caller asks for.
MAX_LISTING_PAGES_CEILING = 10

#: The page count a section listing declares, e.g. `createPageHTML('10', 0, ...)`.
_PAGE_COUNT = re.compile(r"createPageHTML\(\s*['\"]?(\d+)")

#: The listing date in an item's link text, e.g. "2026-05-07 06:00".
_LISTING_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")

#: An item featured above the list of the CMC section. The other sections
#: feature photographs and copies of listed articles, and are not read.
_FEATURED_URL = re.compile(r"https?://www\.81\.cn/jw_208551/jdt_\d+/\d+\.html$")

#: The class token both article templates put on the body container.
_CONTENT_CLASS = "m-t-list"


def _is_content_container(value) -> bool:
    """Match the body container by CLASS TOKEN, not by substring.

    BeautifulSoup hands a function matcher the raw attribute string, so the
    obvious `"m-t-list" in value` also matches `m-t-listing-sidebar`. That was
    survivable while only `<ul>` was eligible; widening the lookup to `<div>`
    widens what a stray class can hijack, and a sidebar selected as the body
    would produce plausible text from the wrong part of the page.
    """
    if not value:
        return False
    tokens = value if isinstance(value, list) else str(value).split()
    return _CONTENT_CLASS in tokens


class PLADailyScraper(BaseScraper):
    """Scrapes articles from PLA Daily (81.cn) for a given target date."""

    #: Read by `adapters.legacy.LegacyScraperAdapter`. The scheduled run then
    #: hands this scraper a lookback reaching back to its last successful
    #: collection (capped), instead of exactly one listing date.
    PRODUCTION_CATCHUP = True
    ACCEPTS_LOOKBACK = True
    #: Read by the adapter: an explicit recovery window may set the page cap
    #: and a skip test for URLs that are already stored.
    ACCEPTS_RECOVERY_OPTIONS = True
    #: Read by the adapter, which then passes `late_from`.
    PRODUCTION_LATE_DAYS = LATE_DAYS

    def __init__(self, target_date: Optional[date] = None,
                 lookback_days: int = 0,
                 max_listing_pages: int = MAX_LISTING_PAGES,
                 skip_url=None,
                 late_from: Optional[date] = None) -> None:
        super().__init__("pla_daily", target_date=target_date)
        self.lookback_days = min(MAX_LOOKBACK_DAYS, max(0, int(lookback_days)))
        self.max_listing_pages = min(MAX_LISTING_PAGES_CEILING,
                                     max(1, int(max_listing_pages)))
        # url -> the listing date it was discovered under. Used only as the
        # publication-date fallback for pages that carry no 发布 marker.
        self._listing_dates: dict[str, date] = {}
        self.late_from = late_from
        #: url -> the texts its listing links show, for recognizing a stored copy.
        self.listing_texts: dict[str, set[str]] = {}
        #: Listed URLs whose date only their own page gives.
        self.undated: list[str] = []
        # Optional: true for a URL that is already stored (recovery only).
        self._skip_url = skip_url
        self.skipped_stored = 0
        # section label -> oldest date its readable pages listed, for a section
        # that does not reach back to the window's first day.
        self.short_sections: dict[str, date] = {}

    def window_dates(self) -> list[date]:
        """[target, target-1, ..., target-lookback], newest first."""
        return [self.target_date - timedelta(days=i)
                for i in range(self.lookback_days + 1)]

    # ── Listing pages ─────────────────────────────────────────────────────────

    def get_article_urls(self) -> list[str]:
        """Discover window items, section by section, in on-page order.

        A run without a lookback (an explicit single-date run) reads page 1
        of each section, as it always has. A run with a lookback, which
        includes the ordinary scheduled run (lookback 1: today and yesterday,
        `pipeline.production_window`) and any catch-up after a missed day,
        may read further listing pages of a section. Page N+1 is requested
        only while page N's oldest listed item is still inside the window, so
        a section whose page 1 already reaches back before the window costs
        no extra request. It stops at the first of:

        * the configured cap (`max_listing_pages`, default 5);
        * the page count the section itself declares, so a page past the last
          is never requested (it would 404, be retried and be reported as a
          listing failure);
        * a page that cannot be fetched;
        * a page that adds no item not already seen in the section;
        * a page whose oldest listed date is before the window's first day,
          or that carries no listed date at all.

        Items dated from `late_from` to the window's first day are accepted on
        the pages read, and never cause a further page to be read.

        Every page goes through `fetch()`, so the politeness delay, retries
        and failure reporting are those of page 1.
        """
        # e.g. [(date(2026, 5, 7), "2026-05-07")]; one entry unless widened.
        window = [(d, d.strftime("%Y-%m-%d")) for d in self.window_dates()]
        window_start = window[-1][0]
        seen: set[str] = set()
        ordered_urls: list[str] = []

        for section_id, label in _SECTIONS.items():
            listing_url = listing_page_url(section_id, 1)
            html = self.fetch(listing_url)
            if not html:
                self.logger.warning("Could not fetch section: %s", label)
                continue

            last_page = 1
            if self.lookback_days > 0:
                last_page = min(self.max_listing_pages,
                                _declared_page_count(html) or 1)

            count = 0
            section_seen: set[str] = set()
            page = 1
            while True:
                soup = self.parse(html)
                new_on_page = 0
                oldest_listed: Optional[date] = None
                for a in soup.find_all("a", href=True):
                    href: str = a["href"]
                    full_url = urljoin(listing_url, href)
                    link_text = a.get_text()

                    if _FEATURED_URL.match(full_url):
                        if self.late_from is not None and full_url not in seen:
                            seen.add(full_url)
                            self.undated.append(full_url)
                        continue
                    if not _is_article_url(full_url):
                        continue
                    stamped = _listed_date(link_text)
                    if stamped is not None and (oldest_listed is None
                                                or stamped < oldest_listed):
                        oldest_listed = stamped
                    if full_url not in section_seen:
                        section_seen.add(full_url)
                        new_on_page += 1
                    # A section may put title and date in separate links.
                    self.listing_texts.setdefault(full_url, set()).update(
                        a.stripped_strings)
                    if full_url in seen:
                        continue
                    if stamped is None:
                        link_text = _row_text(a)
                        stamped = _listed_date(link_text)
                    listed = next(
                        (d for d, d_str in window if d_str in link_text), None)
                    if (listed is None and self.late_from is not None
                            and stamped is not None
                            and self.late_from <= stamped < window_start):
                        listed = stamped
                    if listed is None:
                        continue
                    seen.add(full_url)
                    if self._skip_url is not None and self._skip_url(full_url):
                        self.skipped_stored += 1
                        continue
                    ordered_urls.append(full_url)
                    self._listing_dates[full_url] = listed
                    count += 1

                if (page >= last_page or new_on_page == 0
                        or oldest_listed is None or oldest_listed < window_start):
                    break
                page += 1
                listing_url = listing_page_url(section_id, page)
                html = self.fetch(listing_url)
                if not html:
                    self.logger.warning("Could not fetch page %d of section: %s",
                                        page, label)
                    break

            if oldest_listed is not None and oldest_listed > window_start:
                self.short_sections[label] = oldest_listed
            self.logger.debug("Section %s: %d articles in window (to page %d)",
                              label, count, page)

        if self._skip_url is not None and self.short_sections:
            self.logger.warning(
                "Recovery window starts %s, but these sections list nothing "
                "that old; older items in them are out of reach: %s",
                window_start, ", ".join("%s (oldest %s)" % pair for pair
                                        in self.short_sections.items()))

        # Preserve section and on-page order, not Python set/hash iteration.
        # The caller stores and cap-selects fresh documents in discovery order.
        # A set remains only the membership guard for cross-section duplicates.
        return ordered_urls + self.undated

    # ── Article parsing ───────────────────────────────────────────────────────

    def parse_article(self, url: str, html: str) -> Optional[dict]:
        soup = self.parse(html)

        title = self._extract_title(soup)
        if not title:
            self.logger.debug("No title found, skipping: %s", url)
            return None

        text  = self._extract_text(soup)
        pub_date = self._extract_date(soup, url, url in self.undated)
        if not pub_date:
            self.logger.warning("No date in the listing or on the page: %s", url)
            return None
        if url in self.undated:
            listed_for = date.fromisoformat(pub_date)
            if listed_for > self.target_date:
                # A run stores nothing dated after its target: the last-success
                # marker relies on it. Left owed, for the run that reaches it.
                self.logger.warning("Dated %s, after this run's target %s: %s",
                                    pub_date, self.target_date, url)
                return None
            self._listing_dates[url] = listed_for

        record = {
            "url":            url,
            "source_slug":    self.source_slug,
            "title_original": title,
            "text_original":  text,
            "published_date": pub_date,
        }
        # The date the listing carried, which is what discovery selected on.
        # The catch-up dedup judges window membership by it, not by the page
        # date. Omitted when the page was not discovered through a listing.
        listed = self._listing_dates.get(url)
        if listed is not None:
            record["listing_date"] = listed.isoformat()
        return record

    def _extract_title(self, soup: BeautifulSoup) -> Optional[str]:
        # 81.cn uses <h2> for article titles (no class)
        h2 = soup.find("h2")
        if h2:
            text = h2.get_text(strip=True)
            if text:
                return text
        # Fallback to <h1>
        h1 = soup.find("h1")
        if h1:
            text = h1.get_text(strip=True)
            if text:
                return text
        return None

    def _extract_text(self, soup: BeautifulSoup) -> str:
        # Primary: paragraphs with class "ueditor-text-p_display" within the
        # content container. The container carries `m-t-list` on both article
        # templates, but only the ordinary one is a <ul class="row m-t-list">:
        # the multimedia template uses <div class=" m-t-list">. Matching on the
        # tag name meant every multimedia page skipped this path and fell
        # through to the page-wide fallback below, which keeps only paragraphs
        # longer than 30 characters. A photo item whose whole text is one short
        # sentence and a caption therefore extracted to the empty string, and
        # was stored as a metadata-only shell for a page that had prose on it.
        # This is the same template whose missing 发布 marker produced the
        # target-date defect (DECISION_LOG 2026-09-20).
        content_ul = soup.find(["ul", "div"], class_=_is_content_container)
        if content_ul:
            paras = content_ul.find_all("p", class_=lambda c: c and "ueditor" in c)
            if paras:
                return "\n".join(p.get_text(strip=True) for p in paras)
            # Fallback: all <p> within the container
            text = content_ul.get_text(separator="\n", strip=True)
            if len(text) > 50:
                return text

        # Broad fallback: collect substantive <p> tags anywhere on the page
        paragraphs = [
            p.get_text(strip=True)
            for p in soup.find_all("p")
            if len(p.get_text(strip=True)) > 30
               and "版权" not in p.get_text()   # Exclude copyright notices
               and "责任编辑" not in p.get_text()
        ]
        return "\n".join(paragraphs)

    def _extract_date(self, soup: BeautifulSoup,
                      url: Optional[str] = None,
                      undated: bool = False) -> str:
        # Primary: <div class="container artichle-info"> → <p> with "发布："
        info_div = soup.find("div", class_=lambda c: c and "artichle-info" in c)
        if info_div:
            text = info_div.get_text()
            match = re.search(r"发布[：:]\s*(\d{4}-\d{2}-\d{2})", text)
            if match:
                return match.group(1)

        # Fallback: any text on the page containing a recognizable date
        for el in soup.find_all(string=re.compile(r"发布[：:]\s*\d{4}-\d{2}-\d{2}")):
            match = re.search(r"(\d{4}-\d{2}-\d{2})", el)
            if match:
                return match.group(1)

        if undated:
            return ""
        # Nothing on the page says when this was published, so fall back to the
        # date this run is collecting for — never to the wall clock.
        #
        # The two are the same on an ordinary same-day run, which is why
        # `date.today()` stood here unnoticed. They diverge the moment the run
        # is given an explicit `--date`, and that is exactly when the fallback
        # matters: recovering 2026-09-18 stamped 7 of 10 records `2026-09-19`,
        # the day the recovery happened to execute. 81.cn serves multimedia
        # items (多媒体稿件) from a template with no `artichle-info` div, so the
        # 发布 field cannot be read and this branch fires for real traffic, not
        # just for malformed pages.
        #
        # `self.target_date` is set in `BaseScraper.__init__` and already
        # defaults to today when no date was requested, so same-day behaviour
        # is byte-for-byte unchanged.
        #
        # A page discovered under an earlier listing date in a catch-up window
        # takes that listing date instead: stamping it with the run's target
        # date would repeat the defect above for every multimedia item a
        # missed day is recovered with. With no lookback the listing date IS
        # the target date.
        return self._listing_dates.get(url, self.target_date).isoformat()


# ── Helpers ───────────────────────────────────────────────────────────────────

def listing_page_url(section_id: str, page: int) -> str:
    """Listing page `page` (1-based) of a section: index.html, index_2.html, ..."""
    if page <= 1:
        return f"{_BASE}/{section_id}/index.html"
    return f"{_BASE}/{section_id}/index_{page}.html"


def _declared_page_count(html: str) -> Optional[int]:
    """The page count a listing declares in its pager script, or None."""
    match = _PAGE_COUNT.search(html or "")
    if not match:
        return None
    count = int(match.group(1))
    return count if count >= 1 else None


def _listed_date(link_text: str) -> Optional[date]:
    """The listing date carried in an item's link text, or None."""
    match = _LISTING_DATE.search(link_text)
    if not match:
        return None
    try:
        return date.fromisoformat(match.group(0))
    except ValueError:
        return None


def _row_text(link) -> str:
    """The text of the listing row a link stands in, or "" outside one."""
    row = link.find_parent("li", class_="article")
    return row.get_text() if row is not None else ""


def _is_article_url(url: str) -> bool:
    """
    True if the URL looks like a 81.cn article page.
    Pattern: http://www.81.cn/{section}/{numeric_id}.html
    Excludes index pages, video subdomains, and external links.
    """
    return bool(
        re.match(r"https?://www\.81\.cn/[^/]+/\d+\.html$", url)
    )
