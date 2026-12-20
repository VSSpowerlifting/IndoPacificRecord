"""
Scraper for China Military Online (中国军网英文版) — eng.chinamil.com.cn

China Military Online is the English-language website of the PLA.  It
publishes translated versions of PLA Daily and chinamil.com.cn content,
making it the most accessible English-language primary source for PLA
official narrative.

Note: The homepage is at english.chinamil.com.cn but all article links
resolve to eng.chinamil.com.cn.  This scraper uses the latter directly.

URL structure (verified May 2026):
  Listing page:  http://eng.chinamil.com.cn/2025xb/{section}/index.html
  Article page:  http://eng.chinamil.com.cn/2025xb/{section}/{numeric_id}.html

Date filtering: Listing page items include the publication datetime in the
link text via a <div class="title"> element:
  "China Coast Guard patrols around Diaoyu Dao2026-05-07 18:25"
A scheduled run accepts every date in [target - lookback, target] (see
`pipeline.production_window`); lookback is zero unless a day was missed. It also
accepts older dates down to `late_from`, because Training & Exercise and Exchange
& Cooperation post most items days or weeks after the date they print.

Article structure (verified May 2026):
  Title:  <div class="article-header"> → <div class="title"> → <h1>
  Date:   <div class="pub-info"> → <dd> containing "YYYY-MM-DD HH:MM:SS"
  Body:   <p class="ueditor-text-p_display">
"""

import re
from datetime import date, timedelta
from typing import Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from scraper.base import BaseScraper

_BASE = "http://eng.chinamil.com.cn"

#: Hard ceiling on the listing-date window, whatever the caller asks for.
MAX_LOOKBACK_DAYS = 7

#: How old the date on a late-posted item may be. In December 2026 items were
#: posted up to about four weeks after the date printed on them.
LATE_DAYS = 65

#: Listing pages read per section while they still reach `late_from`.
MAX_LISTING_PAGES = 3

#: The page count in a listing's own call, which is not the function definition:
#: `createManuscriptPageHTML(\n '5',\n '1', ...`.
_PAGE_COUNT = re.compile(r"createManuscriptPageHTML\(\s*['\"](\d+)['\"]")

# Section paths → display labels (verified May 2026)
_SECTIONS: dict[str, str] = {
    "2025xb/H_251454/L_251456": "Latest News",
    "2025xb/V_251452":          "Voice (Commentary)",
    "2025xb/C_251453/TE":       "Training & Exercise",
    "2025xb/C_251453/EC":       "Exchange & Cooperation",
}


class ChinaMilOnlineScraper(BaseScraper):
    """Scrapes articles from China Military Online (English)."""

    #: Read by `adapters.legacy.LegacyScraperAdapter`. The scheduled run then
    #: hands this scraper a lookback reaching back to its last successful
    #: collection (capped), instead of exactly one listing date.
    PRODUCTION_CATCHUP = True
    ACCEPTS_LOOKBACK = True
    #: Read by the same adapter, which then passes `late_from`.
    PRODUCTION_LATE_DAYS = LATE_DAYS

    def __init__(self, target_date: Optional[date] = None,
                 lookback_days: int = 0,
                 late_from: Optional[date] = None) -> None:
        super().__init__("china_mil_online", target_date=target_date)
        self.lookback_days = min(MAX_LOOKBACK_DAYS, max(0, int(lookback_days)))
        # url -> the listing date it was discovered under; the last-resort
        # publication-date fallback only.
        self._listing_dates: dict[str, date] = {}
        self.late_from = late_from
        #: url -> the texts its listing shows, for recognizing a stored copy.
        self.listing_texts: dict[str, set[str]] = {}

    def window_dates(self) -> list[date]:
        """[target, target-1, ..., target-lookback], newest first."""
        return [self.target_date - timedelta(days=i)
                for i in range(self.lookback_days + 1)]

    # ── Listing pages ─────────────────────────────────────────────────────────

    def get_article_urls(self) -> list[str]:
        first, last = self.window_dates()[-1], self.target_date
        if self.late_from is not None:
            first = min(first, self.late_from)
        ordered_urls: list[str] = []

        for section_path, label in _SECTIONS.items():
            page, pages, count, read = 1, 1, 0, set()
            while page <= pages:
                listing_url = listing_page_url(section_path, page)
                html = self.fetch(listing_url)
                if not html:
                    self.logger.warning("Could not fetch page %d of section: %s",
                                        page, label)
                    break
                items = list(self._listed_items(listing_url, html))
                for full_url, listed, texts in items:
                    if first <= listed <= last and full_url not in self._listing_dates:
                        self._listing_dates[full_url] = listed
                        self.listing_texts[full_url] = texts
                        ordered_urls.append(full_url)
                        count += 1
                # Only a run that accepts late items reads further pages, up to
                # the count the section declares, while a page adds items and
                # lists any date it accepts. Late items stand out of date order,
                # so one old date does not end the reading.
                urls = {url for url, _, _ in items}
                if (self.late_from is None or not urls - read
                        or all(listed < first for _, listed, _ in items)):
                    break
                read |= urls
                if page == 1:
                    declared = _PAGE_COUNT.search(html)
                    pages = min(MAX_LISTING_PAGES,
                                int(declared.group(1)) if declared else 1)
                page += 1

            self.logger.debug("Section %s: %d articles in window", label, count)

        # Authored section and page order; the mapping handles membership.
        return ordered_urls

    def _listed_items(self, listing_url: str, html: str):
        """(url, listing date, texts) of each dated article on a listing page.

        Structure: <a href="..."><div class="title"><h3>title</h3>
                     <small class="time">YYYY-MM-DD HH:MM</small></div></a>
        """
        for title_div in self.parse(html).find_all("div", class_="title"):
            time_el = title_div.find("small", class_=lambda c: c and "time" in c)
            parent_a = title_div.parent
            if time_el is None or parent_a is None or parent_a.name != "a":
                continue
            try:
                listed = date.fromisoformat(time_el.get_text(strip=True)[:10])
            except ValueError:
                continue
            full_url = urljoin(listing_url, parent_a.get("href", ""))
            if _is_article_url(full_url):
                yield full_url, listed, set(title_div.stripped_strings)

    # ── Article parsing ───────────────────────────────────────────────────────

    def parse_article(self, url: str, html: str) -> Optional[dict]:
        soup = self.parse(html)

        title = self._extract_title(soup)
        if not title:
            self.logger.debug("No title found, skipping: %s", url)
            return None

        text = self._extract_text(soup)
        pub_date = self._extract_date(soup, url)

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
        # Primary: <div class="article-header"> → <h1>
        header = soup.find("div", class_="article-header")
        if header:
            h1 = header.find("h1")
            if h1:
                text = h1.get_text(strip=True)
                if text:
                    return text

        # Fallback to any <h1>
        h1 = soup.find("h1")
        if h1:
            text = h1.get_text(strip=True)
            # Exclude boilerplate site title
            if text and text != "China Military":
                return text
        return None

    def _extract_text(self, soup: BeautifulSoup) -> str:
        # Body paragraphs use the same CMS class as 81.cn and mod.gov.cn
        paras = soup.find_all("p", class_=lambda c: c and "ueditor" in c)
        if paras:
            return "\n".join(
                p.get_text(strip=True) for p in paras
                if len(p.get_text(strip=True)) > 10
            )

        # Fallback: substantive <p> tags anywhere on page
        paragraphs = [
            p.get_text(strip=True)
            for p in soup.find_all("p")
            if len(p.get_text(strip=True)) > 40
        ]
        return "\n".join(paragraphs)

    def _extract_date(self, soup: BeautifulSoup,
                      url: Optional[str] = None) -> str:
        # <div class="pub-info"> contains: <dt>Time</dt><dd>2026-05-08 10:34:11</dd>
        pub_info = soup.find("div", class_="pub-info")
        if pub_info:
            for dd in pub_info.find_all("dd"):
                text = dd.get_text(strip=True)
                match = re.match(r"(\d{4}-\d{2}-\d{2})", text)
                if match:
                    return match.group(1)

        # Fallback: first ISO date in the page
        match = re.search(r"(\d{4}-\d{2}-\d{2})", str(soup))
        if match:
            return match.group(1)
        # Last resort: the listing date the page was discovered under, which
        # is the target date unless a catch-up window widened discovery.
        return self._listing_dates.get(url, self.target_date).isoformat()


# ── Helpers ───────────────────────────────────────────────────────────────────

def listing_page_url(section_path: str, page: int) -> str:
    """Listing page `page` (1-based) of a section: index.html, index_2.html, ..."""
    return "%s/%s/index%s.html" % (_BASE, section_path,
                                   "" if page <= 1 else "_%d" % page)


def _is_article_url(url: str) -> bool:
    """
    True if the URL looks like a chinamil article page.
    Pattern: http://eng.chinamil.com.cn/2025xb/{path}/{numeric_id}.html
    """
    return bool(
        re.match(r"https?://eng\.chinamil\.com\.cn/\S+/\d+\.html$", url)
    )
