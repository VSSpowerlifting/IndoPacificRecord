"""PLA Daily catch-up: bounded listing pagination.

Offline, synthetic listing pages only. No external request, no cache write,
no DB mutation. The page-URL form (`index.html`, then `index_2.html`,
`index_3.html`, ...; `index_1.html` does not exist) and the
`createPageHTML('<count>', ...)` page-count marker follow the 5 December 2026
probe of one 81.cn section, recorded in the PR that added this file.
"""
from __future__ import annotations

import unittest
from datetime import date, timedelta
from unittest.mock import patch

from scraper.sources import pla_daily as pd
from scraper.sources.pla_daily import PLADailyScraper

T = date(2026, 11, 30)
BASE = "http://www.81.cn"
SECTION = "hj_208557"


def ds(days_before: int) -> str:
    return (T - timedelta(days=days_before)).isoformat()


def page(items, count=10, sidebar=True):
    """A synthetic listing page: dated items, a repeated undated sidebar and
    the page-count script 81.cn section listings carry."""
    links = "".join('<a href="/%s/%d.html">%s 08:00 item %d</a>'
                    % (SECTION, n, stamp, n) for n, stamp in items)
    if sidebar:
        links += '<a href="/%s/1.html">sidebar</a>' % SECTION
    script = ("<script>createPageHTML(\n    '%d', 0, 'index', 'html');</script>"
              % count if count is not None else "")
    return "<html><body>%s%s</body></html>" % (links, script)


def url(n):
    return "%s/%s/%d.html" % (BASE, SECTION, n)


def listing(p):
    return "%s/%s/%s" % (BASE, SECTION,
                         "index.html" if p == 1 else "index_%d.html" % p)


def run(pages, lookback=3, **kwargs):
    """Discover over one section. `pages` maps page number -> html or None."""
    scraper = PLADailyScraper(target_date=T, lookback_days=lookback, **kwargs)
    requested = []

    def fetch(u, force_refresh=False):
        requested.append(u)
        for number, html in pages.items():
            if u == listing(number):
                return html
        raise AssertionError("unexpected request %s" % u)

    with patch.dict(pd._SECTIONS, {SECTION: "Navy"}, clear=True), \
            patch.object(scraper, "fetch", side_effect=fetch):
        result = scraper.get_article_urls()
    return result, requested, scraper


class ListingPageUrls(unittest.TestCase):

    def test_page_url_form(self):
        self.assertEqual(pd.listing_page_url(SECTION, 1), listing(1))
        self.assertEqual(pd.listing_page_url(SECTION, 2),
                         BASE + "/hj_208557/index_2.html")
        self.assertEqual(pd.listing_page_url(SECTION, 5),
                         BASE + "/hj_208557/index_5.html")

    def test_declared_page_count(self):
        self.assertEqual(pd._declared_page_count(page([], count=10)), 10)
        self.assertEqual(pd._declared_page_count(
            "<script>createPageHTML(3, 0, 'index', 'html')</script>"), 3)
        self.assertIsNone(pd._declared_page_count(page([], count=None)))
        self.assertIsNone(pd._declared_page_count(""))

    def test_max_pages_is_clamped(self):
        self.assertEqual(PLADailyScraper(target_date=T).max_listing_pages,
                         pd.MAX_LISTING_PAGES)
        self.assertEqual(pd.MAX_LISTING_PAGES, 5)
        self.assertEqual(PLADailyScraper(target_date=T, max_listing_pages=99)
                         .max_listing_pages, pd.MAX_LISTING_PAGES_CEILING)
        self.assertEqual(PLADailyScraper(target_date=T, max_listing_pages=0)
                         .max_listing_pages, 1)


class CatchUpPagination(unittest.TestCase):

    def test_single_date_run_reads_page_one_only(self):
        """Zero lookback (an explicit single-date run): the same single request
        as before, even when page 1 is entirely today's items and declares
        further pages."""
        pages = {1: page([(101, ds(0)), (102, ds(0))]),
                 2: page([(103, ds(0))])}
        result, requested, _ = run(pages, lookback=0)
        self.assertEqual(requested, [listing(1)])
        self.assertEqual(result, [url(101), url(102)])

    def test_catch_up_follows_pages_until_one_reaches_past_the_window(self):
        pages = {1: page([(101, ds(0)), (102, ds(1))]),
                 2: page([(103, ds(1)), (104, ds(2))]),
                 3: page([(105, ds(3)), (106, ds(4))]),   # passes the window
                 4: page([(107, ds(5))])}
        result, requested, scraper = run(pages, lookback=3)
        self.assertEqual(requested, [listing(1), listing(2), listing(3)])
        self.assertEqual(result, [url(101), url(102), url(103), url(104),
                                  url(105)])
        self.assertEqual(scraper._listing_dates[url(105)], T - timedelta(days=3))
        self.assertNotIn(listing(4), requested)

    def test_page_one_already_reaching_past_the_window_reads_nothing_more(self):
        pages = {1: page([(101, ds(0)), (102, ds(5))])}
        _, requested, _ = run(pages, lookback=3)
        self.assertEqual(requested, [listing(1)])

    def test_ordinary_scheduled_window_reads_page_one_when_it_reaches_back(self):
        """Lookback 1 (today and yesterday) is the ordinary scheduled run. A
        page 1 that already lists an item older than yesterday costs nothing
        extra; one holding only today's and yesterday's items reads page 2."""
        _, requested, _ = run({1: page([(101, ds(0)), (102, ds(2))])},
                              lookback=1)
        self.assertEqual(requested, [listing(1)])
        result, requested, _ = run(
            {1: page([(101, ds(0)), (102, ds(1))]),
             2: page([(103, ds(1)), (104, ds(3))])}, lookback=1)
        self.assertEqual(requested, [listing(1), listing(2)])
        self.assertEqual(result, [url(101), url(102), url(103)])

    def test_cap_bounds_the_pages_read(self):
        pages = {p: page([(100 + p, ds(0))]) for p in range(1, 11)}
        result, requested, _ = run(pages, lookback=3, max_listing_pages=3)
        self.assertEqual(requested, [listing(1), listing(2), listing(3)])
        self.assertEqual(result, [url(101), url(102), url(103)])

    def test_default_cap_is_five_pages(self):
        pages = {p: page([(100 + p, ds(0))]) for p in range(1, 11)}
        _, requested, _ = run(pages, lookback=7)
        self.assertEqual(requested, [listing(p) for p in range(1, 6)])

    def test_never_past_the_declared_page_count(self):
        """A page past the last would 404, be retried and be reported as a
        listing failure every run; it is never requested."""
        pages = {1: page([(101, ds(0))], count=2),
                 2: page([(102, ds(0))], count=2)}
        result, requested, scraper = run(pages, lookback=3)
        self.assertEqual(requested, [listing(1), listing(2)])
        self.assertEqual(result, [url(101), url(102)])
        self.assertEqual(scraper.failed_fetches, [])

    def test_no_page_count_marker_means_page_one_only(self):
        pages = {1: page([(101, ds(0))], count=None)}
        _, requested, _ = run(pages, lookback=3)
        self.assertEqual(requested, [listing(1)])

    def test_stops_at_the_first_failed_page(self):
        pages = {1: page([(101, ds(0))]), 2: None, 3: page([(103, ds(0))])}
        result, requested, _ = run(pages, lookback=3)
        self.assertEqual(requested, [listing(1), listing(2)])
        self.assertEqual(result, [url(101)])

    def test_stops_when_a_page_adds_no_new_item(self):
        same = page([(101, ds(0)), (102, ds(0))])
        pages = {1: same, 2: same, 3: page([(103, ds(0))])}
        result, requested, _ = run(pages, lookback=3)
        self.assertEqual(requested, [listing(1), listing(2)])
        self.assertEqual(result, [url(101), url(102)])

    def test_undated_page_stops_pagination(self):
        pages = {1: page([(101, ds(0))]),
                 2: "<html><body><a href='/hj_208557/102.html'>x</a>"
                    "<script>createPageHTML('10', 1)</script></body></html>",
                 3: page([(103, ds(0))])}
        _, requested, _ = run(pages, lookback=3)
        self.assertEqual(requested, [listing(1), listing(2)])

    def test_cross_section_duplicates_stay_removed_across_pages(self):
        pages = {1: page([(101, ds(0)), (102, ds(0))]),
                 2: page([(101, ds(0)), (103, ds(1)), (104, ds(9))])}
        result, _, _ = run(pages, lookback=3)
        self.assertEqual(result, [url(101), url(102), url(103)])


if __name__ == "__main__":
    unittest.main()
