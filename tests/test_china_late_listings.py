"""Items a Chinese military site posts days or weeks after the date on them.

China Military Online's Training & Exercise page showed on 18 December 2026 an
item dated 4 December, and on 15 December one dated 21 November. The daily run
accepted two dates on page 1, so 33 items dated from 17 October were never
collected and nothing said so. PLA Daily's section pages do it now and then.

Offline: synthetic sites and temporary databases. No network, no model, never
the tracked database.
"""

from __future__ import annotations

import unittest
from datetime import date, timedelta
from unittest.mock import patch

import pipeline
from core.registry import SourceRegistry
from processing.metadata import normalize_article
from scraper.sources import china_mil_online as cmo
from scraper.sources import pla_daily as pd
from core.collection.unread_pages import CLOSED, LISTINGS, LOST, named
from tests.test_china_unread_pages import (ChinaMilitaryOnline, DailyRuns,
                                           PLADaily, day)

SITES = (PLADaily, ChinaMilitaryOnline)
BODY = "解放军 军事 演习 合成正文。" * 20


def window(slug, target=day(0), last=None, retired=None):
    adapter = SourceRegistry().get_adapter(slug)
    with patch.object(pipeline.db, "get_latest_retirement_date", lambda: retired):
        return pipeline.production_window(
            adapter, target, lambda _slug: last or target - timedelta(days=1))


class TheLateReach(unittest.TestCase):

    def test_two_sources_declare_it(self):
        registry = SourceRegistry()
        late = {s: registry.get_adapter(s).production_late_days
                for s in registry.slugs
                if registry.get_source(s).access_method != "manual"
                and getattr(registry.get_adapter(s), "production_late_days", 0)}
        self.assertEqual(late, {"pla_daily": 65, "china_mil_online": 65})

    def test_it_adds_to_the_window_and_does_not_move_it(self):
        for slug in ("pla_daily", "china_mil_online"):
            for gap, lookback in ((0, 0), (1, 1), (4, 4), (30, 7)):
                with self.subTest(slug=slug, gap=gap):
                    w = window(slug, last=day(-gap))
                    self.assertEqual(
                        (w.lookback_days, w.ordinary_from, w.late_from),
                        (lookback, day(-lookback), day(-65)))

    def test_a_backfill_or_a_source_without_history_has_none(self):
        self.assertIsNone(window("pla_daily", last=day(3)).late_from)
        adapter = SourceRegistry().get_adapter("pla_daily")
        self.assertIsNone(pipeline.production_window(
            adapter, day(0), lambda _slug: None).late_from)

    def test_it_stops_after_the_latest_retirement_date(self):
        self.assertEqual(window("pla_daily", retired=day(-20)).late_from, day(-19))
        self.assertEqual(window("pla_daily", retired=day(-90)).late_from, day(-65))
        # Retired up to yesterday or later: nothing older can be accepted.
        self.assertIsNone(window("pla_daily", retired=day(0)).late_from)

    def test_an_unreadable_ledger_means_no_late_reach(self):
        def broken():
            raise ValueError("malformed")
        adapter = SourceRegistry().get_adapter("pla_daily")
        with patch.object(pipeline.db, "get_latest_retirement_date", broken):
            w = pipeline.production_window(adapter, day(0), lambda _s: day(-1))
        self.assertEqual((w.lookback_days, w.late_from, w.skip_url), (1, None, None))


class ALateItemDayByDay(DailyRuns):

    def test_it_is_collected_by_the_first_run_after_it_appears(self):
        for site in SITES:
            with self.subTest(site.slug):
                self.use(site)
                for n in (0, 1, 2):
                    self.run_day(n)
                late = site.url(800)
                self.extra = {late: -24}
                requested, run = self.run_day(3)
                self.assertEqual(sorted(requested),
                                 [site.url(2), site.url(3), late])
                self.assertEqual((run["status"], run["new_documents"],
                                  run["error_detail"]), ("ok", 2, None))
                row = self.sql("SELECT published_date AS d FROM articles "
                               "WHERE url = ?", late)
                self.assertEqual(row[0]["d"][:10], day(-24).isoformat())
                self.assertIn(late, {r["url"] for r in
                                     self._dbmod.get_articles_unscored()})
                # Stored: not requested again, and the marker did not move back.
                requested, run = self.run_day(4)
                self.assertNotIn(late, requested)
                self.assertEqual(run["new_documents"], 1)

    def test_neither_a_retired_item_nor_one_of_its_time_comes_back(self):
        from core.retired_article_urls import url_sha256
        for site in SITES:
            with self.subTest(site.slug):
                self.use(site)
                self.run_day(0)
                self.run_day(1)
                retired, beside, after = (site.url(n) for n in (801, 802, 803))
                self.sql("DELETE FROM retired_article_urls")
                self.sql("INSERT INTO retired_article_urls (url_sha256, "
                         "original_article_id, source_slug, retired_at, "
                         "selection_sha256) VALUES (?, 990001, ?, ?, ?)",
                         url_sha256(retired), site.slug, day(-20).isoformat(), "a" * 64)
                self.extra = {retired: -30, beside: -20, after: -19}
                requested, _ = self.run_day(2)
                self.assertEqual(set(requested) & set(self.extra), {after})
                self.assertEqual(set(self.stored()) & set(self.extra), {after})

    def test_one_that_never_loads_is_named_every_day_and_then_as_lost(self):
        for site in SITES:
            with self.subTest(site.slug):
                self.use(site, late_days=12)
                self.run_day(0)
                self.run_day(1)
                dead = site.url(800)
                self.extra, self.broken = {dead: -5}, {dead}
                for n in range(2, 8):
                    requested, run = self.run_day(n)
                    self.assertIn(dead, requested)
                    self.assertEqual(named(run["error_detail"]), [dead])
                    self.assertIn(site.url(n), self.stored())
                _, run = self.run_day(8)
                self.assertEqual(named(run["error_detail"], LOST), [dead])
                self.assertIsNone(self.run_day(9)[1]["error_detail"])


class ARepostAlreadyHeld(DailyRuns):

    def setUp(self):
        super().setUp()
        self.use(PLADaily)
        self.when = day(-10)

    def hold(self, title, body=BODY, slug="pla_daily", n=1, analyzed=True):
        self.assertIsNotNone(self._dbmod.insert_article(normalize_article({
            "url": "http://example.test/%d" % n, "source_slug": slug,
            "title_original": title, "text_original": body + str(n),
            "published_date": self.when.isoformat()}), None))
        if analyzed:
            self.sql("UPDATE articles SET analyzed_at = '2026-12-01' WHERE url = ?",
                     "http://example.test/%d" % n)

    def copy(self, *texts, slug="pla_daily", when=None):
        return self.pipeline._stored_copy(slug, set(texts), when or self.when)

    def test_only_the_same_title_and_date_is_a_copy(self):
        self.hold("张升民会见外国防长")
        self.assertTrue(self.copy("2026-11-30 08:00", "张升民会见外国防长"))
        self.assertFalse(self.copy("张升民会见外国防长", when=day(-9)))
        # A column name inside a longer title is another item.
        self.hold("强军论坛", n=2)
        self.assertFalse(self.copy("强军论坛丨恢复和弘扬优良传统"))
        self.assertFalse(self.copy())

    def test_a_stub_or_a_lower_source_is_no_reason_to_skip(self):
        self.hold("海军某潜艇支队开展海上训练", body="一句图片说明。")
        self.assertFalse(self.copy("海军某潜艇支队开展海上训练"))
        # Short and not analyzed: a fuller text would still replace it.
        self.hold("战区组织联合演练", n=4, analyzed=False)
        self.assertFalse(self.copy("战区组织联合演练"))
        self.hold("新华社播发的消息", slug="xinhua_mil", n=2)
        self.assertFalse(self.copy("新华社播发的消息"))
        self.hold("国防部发布的消息", slug="mod_china", n=3, analyzed=False)
        self.assertTrue(self.copy("国防部发布的消息"))

    def test_the_daily_run_does_not_request_it(self):
        self.run_day(0)
        self.run_day(1)
        copy = PLADaily.url(800)
        title = "测试条目 %s" % copy[-13:-5]
        self.hold(title)
        self.extra = {copy: -10}
        real = PLADaily.link
        with patch.object(PLADaily, "link", staticmethod(
                lambda url, when: real(url, when).replace(
                    "%s 08:00 " % when, "<small>%s 08:00</small>" % when))):
            requested, run = self.run_day(2)
        self.assertNotIn(copy, requested)
        self.assertIsNone(run["error_detail"])


TE = "2025xb/C_251453/TE"


def te(n, when, title=None):
    return ('<a href="/%s/%d.html"><div class="title"><h3>%s</h3>'
            '<small class="time">%s 17:29</small></div></a>'
            % (TE, n, title or "Item %d" % n, when))


def te_page(items, pages):
    return ("<html><body>%s<script>function createManuscriptPageHTML(\n pageCount,"
            "\n pageno) {}\ncreateManuscriptPageHTML(\n    '%d',\n    '1',\n 'index')"
            "</script></body></html>" % ("".join(items), pages))


class TheListingPagesOfChinaMilitaryOnline(unittest.TestCase):
    """Training & Exercise as it stood on 20 December 2026."""

    T = date(2026, 12, 20)
    PAGES = [te_page([te(16506646, "2026-12-04"), te(16502730, "2026-11-29"),
                      te(16506086, "2026-11-21")], 5),
             # One date before the reach does not end the reading.
             te_page([te(16490000, "2026-09-01"), te(16499390, "2026-11-12")], 5),
             te_page([te(16493831, "2026-10-17"), te(16493000, "2026-10-16")], 5),
             te_page([te(16400000, "2026-12-19")], 5)]

    def read(self, pages=None, late_from=date(2026, 10, 17), lookback=1):
        site = {cmo.listing_page_url(TE, n): html
                for n, html in enumerate(pages or self.PAGES, 1)}
        requested = []

        def fetch(url, force_refresh=False):
            requested.append(url)
            if not site.get(url):
                scraper.failed_fetches.append(url)
            return site.get(url)
        with patch.dict(cmo._SECTIONS, {TE: "Training & Exercise"}, clear=True):
            scraper = cmo.ChinaMilOnlineScraper(self.T, lookback, late_from=late_from)
            with patch.object(scraper, "fetch", side_effect=fetch):
                urls = scraper.get_article_urls()
        return ([int(u[-13:-5]) for u in urls],
                [u.rsplit("/", 1)[1] for u in requested], scraper)

    def test_three_pages_are_read_and_every_late_item_found(self):
        found, requested, scraper = self.read()
        self.assertEqual(found, [16506646, 16502730, 16506086, 16499390, 16493831])
        self.assertEqual(requested, ["index.html", "index_2.html", "index_3.html"])
        url = "http://eng.chinamil.com.cn/%s/16506646.html" % TE
        self.assertEqual(scraper._listing_dates[url], date(2026, 12, 4))
        self.assertEqual(scraper.listing_texts[url], {"Item 16506646", "2026-12-04 17:29"})

    def test_without_a_late_reach_one_page_is_read_as_before(self):
        found, requested, _ = self.read(late_from=None)
        self.assertEqual((found, requested), ([], ["index.html"]))

    def test_it_never_asks_past_the_declared_count_or_the_reach(self):
        one = [te_page([te(16506646, "2026-12-04")], 1)]
        self.assertEqual(self.read(one)[1], ["index.html"])
        undeclared = ["<html><body>%s</body></html>" % te(16506646, "2026-12-04")]
        self.assertEqual(self.read(undeclared)[1], ["index.html"])
        self.assertEqual(self.read(late_from=date(2026, 11, 13))[1],
                         ["index.html", "index_2.html"])
        same = [self.PAGES[0], self.PAGES[0], self.PAGES[2]]
        self.assertEqual(self.read(same)[1], ["index.html", "index_2.html"])

    def test_a_further_page_that_fails_keeps_the_first_and_is_named(self):
        found, requested, scraper = self.read([self.PAGES[0], ""])
        self.assertEqual(found, [16506646, 16502730, 16506086])
        self.assertEqual(scraper.failed_fetches, [cmo.listing_page_url(TE, 2)])


class AFailedFurtherPageIsReported(DailyRuns):

    def test_the_run_names_it(self):
        self.use(ChinaMilitaryOnline)
        self.run_day(0)
        second = cmo.listing_page_url("2025xb/H_251454/L_251456", 2)
        real = ChinaMilitaryOnline.link
        pager = "<script>createManuscriptPageHTML('2','1')</script>"
        self.broken = {second}
        with patch.object(ChinaMilitaryOnline, "link", staticmethod(
                lambda url, when: real(url, when) + pager)):
            _, run = self.run_day(1)
        self.assertEqual(run["status"], "ok")
        self.assertEqual(named(run["error_detail"], LISTINGS), [second])


class PLADailyReadsNoFurtherPage(unittest.TestCase):

    def test_a_late_date_is_accepted_and_does_not_open_page_two(self):
        link = '<a href="/jw_208551/%d.html">%s 06:48 条目</a>'
        html = ("<html><body>%s%s<script>createPageHTML('10', 0)</script></body></html>"
                % (link % (16503193, "2026-11-04"), link % (16400000, "2026-10-01")))
        scraper = pd.PLADailyScraper(date(2026, 12, 20), 1, late_from=date(2026, 10, 17))
        with patch.dict(pd._SECTIONS, {"jw_208551": "CMC"}, clear=True), \
                patch.object(scraper, "fetch", return_value=html) as fetch:
            urls = scraper.get_article_urls()
        self.assertEqual(urls, ["http://www.81.cn/jw_208551/16503193.html"])
        self.assertEqual(scraper._listing_dates[urls[0]], date(2026, 11, 4))
        self.assertEqual(fetch.call_count, 1)


ROW = """<li class="article" data-type="multiple-manuscript"><div class="title">
<a href="/jw_208551/16503195.html">印发《规划》</a>
<a href="/jw_208551/16503196.html">答记者问</a></div>
<small><a href="/jw_208551/16503195.html">2026-11-25 09:01</a></small></li>"""
FEATURED = "http://www.81.cn/jw_208551/jdt_208552/%d.html"


class PLADailyLinksWithoutADate(unittest.TestCase):
    """The CMC section on 20 December 2026. The Q&A, and the only listed copy of
    a Central Military Commission document, were skipped for want of a date."""

    def read(self, body, pages=(), section="jw_208551", late=date(2026, 10, 17)):
        scraper = pd.PLADailyScraper(date(2026, 12, 20), 1, late_from=late)
        listing = "http://www.81.cn/%s/index.html" % section
        site = {listing: "<html><body>%s</body></html>" % body, **dict(pages)}
        with patch.dict(pd._SECTIONS, {section: "x"}, clear=True), \
                patch.object(scraper, "fetch", side_effect=site.get) as fetch:
            urls = scraper.get_article_urls()
        return urls, scraper, [c.args[0] for c in fetch.call_args_list][1:]

    def test_a_second_link_takes_the_date_of_its_row(self):
        loose = '<a href="/jw_208551/16503197.html">无日期</a>'
        urls, scraper, _ = self.read(ROW + loose)
        self.assertEqual(urls, ["http://www.81.cn/jw_208551/1650319%d.html" % n
                                for n in (5, 6)])
        self.assertEqual(scraper._listing_dates[urls[1]], date(2026, 11, 25))

    def test_a_featured_item_takes_the_date_on_its_own_page(self):
        page = ('<html><body><h2>印发《若干措施》</h2><div class="container '
                'artichle-info"><p>%s</p></div></body></html>')
        link = '<a href="%s"><i></i></a><a href="%s"><span>印发《若干措施》</span></a>'
        urls, scraper, asked = self.read(link % ((FEATURED % 1,) * 2))
        self.assertEqual((urls, asked), ([FEATURED % 1], []))
        record = scraper.parse_article(urls[0], page % "发布：2026-12-03 12:06:57")
        self.assertEqual((record["published_date"], record["listing_date"]),
                         ("2026-12-03", "2026-12-03"))
        self.assertIsNone(scraper.parse_article(urls[0], page % "系统维护"))

    def test_no_other_featured_item_is_requested(self):
        link = '<a href="/%s/jdt_1/7.html">图片</a>'
        self.assertEqual(self.read(link % "hj_208557", section="hj_208557")[2], [])
        # Nor any in a recovery, whose dates the person who started it chose.
        self.assertEqual(self.read(link % "jw_208551", late=None)[2], [])


class AFeaturedItemDayByDay(DailyRuns):
    """One item stays featured for weeks, so its page is met by many runs."""

    url = FEATURED % 9

    def start(self, when=-10):
        self.use(PLADaily)
        self.run_day(0)
        # Above the list of the CMC section, the harness's second one.
        self.elsewhere = {self.url: when}

    def days(self, *numbers):
        out = []
        for n in numbers:
            requested, run = self.run_day(n)
            detail = run["error_detail"]
            out.append((requested.count(self.url), named(detail, LISTINGS),
                        named(detail), named(detail, LOST), detail))
        return out

    def test_it_is_stored_once_and_then_not_requested(self):
        self.start()
        self.assertEqual([d[0] for d in self.days(1, 2, 3)], [1, 0, 0])
        row = self.sql("SELECT published_date AS d FROM articles WHERE url = ?", self.url)
        self.assertEqual([r["d"][:10] for r in row], [day(-10).isoformat()])
        # Once stored, a page that dies costs nothing and is not reported.
        self.broken = {self.url}
        self.assertEqual([(d[0], d[4]) for d in self.days(4, 5, 6)], [(0, None)] * 3)

    def unreadable(self, fault):
        from scripts.check_source_liveness import evaluate
        self.start()
        setattr(self, fault, {self.url})
        for found in self.days(*range(1, 12)):
            self.assertEqual(found[:4], (1, [], [self.url], []))
        self.assertIn(PLADaily.url(11), self.stored())
        verdict = next(f.verdict for f in evaluate(self.db_path, day(11))[0]
                       if f.slug == "pla_daily")
        self.assertEqual(verdict.state, "HEALTHY", verdict)
        # Featured no longer: lost, and no listing is said to have been unread.
        self.elsewhere = {}
        _, listings, articles, lost, detail = self.days(12)[0]
        self.assertEqual((listings, articles, lost, named(detail, CLOSED)),
                         ([], [], [self.url], []))
        self.assertIsNone(self.days(13)[0][4])

    def test_one_that_never_loads_is_an_unread_article_not_a_listing(self):
        self.unreadable("broken")

    def test_one_that_cannot_be_parsed_is_an_unread_article_too(self):
        self.unreadable("garbled")

    def test_one_dated_after_the_run_s_target_waits_for_a_later_run(self):
        self.start(6)
        self.run_day(1)
        # Day 6: a run is asked for day 2, after days without any run.
        requested, run = self.run_day(6, target=2)
        self.assertIn(self.url, requested)
        self.assertEqual(named(run["error_detail"]), [self.url])
        self.assertNotIn(self.url, self.stored())
        self.assertLessEqual(
            self._dbmod.get_last_successful_collection_date("pla_daily"), day(2))
        requested, run = self.run_day(7)
        self.assertEqual((run["status"], run["error_detail"]), ("ok", None))
        self.assertLessEqual({PLADaily.url(n) for n in range(1, 8)} | {self.url},
                             set(self.stored()))

    def test_one_from_the_retired_period_is_not_stored(self):
        from core.retired_article_urls import url_sha256
        self.start(-10)
        self.sql("INSERT INTO retired_article_urls (url_sha256, "
                 "original_article_id, source_slug, retired_at, "
                 "selection_sha256) VALUES (?, 990001, 'pla_daily', ?, ?)",
                 url_sha256(PLADaily.url(801)), day(-10).isoformat(), "a" * 64)
        self.days(1)
        self.assertNotIn(self.url, self.stored())
        self.elsewhere = {self.url: -9}
        self.days(2)
        self.assertIn(self.url, self.stored())


if __name__ == "__main__":
    unittest.main()
