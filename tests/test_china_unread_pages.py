"""A listed page that fails to load stays owed until it is read or ages out.

A daily run used to count as a complete collection although one listed page
had failed, so after two failed days the catch-up window passed the page and
nothing asked for it again. Day by day through the real pipeline and the real
PLA Daily and China Military Online scrapers, on synthetic sites and temporary
databases. No network, no model, never the tracked database.
"""

from __future__ import annotations

import sqlite3
import unittest
from datetime import date, timedelta
from unittest.mock import patch

import core.registry as reg
import pipeline
from adapters.legacy import LegacyScraperAdapter
from core.collection.contract import CollectionWindow
from core.collection.unread_pages import LISTINGS, UnreadPage, named
from core.registry import SourceRegistry
from scraper.sources import china_mil_online as cmo
from scraper.sources import pla_daily as pd
from tests.integration.test_pipeline_run import PipelineRunCase, scraper_factory
from tests.test_china_legacy_catchup_window import without_hold_env

DAY = date(2026, 12, 10)


def day(n):
    return DAY + timedelta(days=n)


class PLADaily:
    slug, scraper, sections = "pla_daily", pd.PLADailyScraper, (pd, {"yw_208727": "top"})
    listing = pd.listing_page_url("yw_208727", 1)
    second = ("jw_208551", pd.listing_page_url("jw_208551", 1))

    @staticmethod
    def url(n):
        return "http://www.81.cn/yw_208727/%d.html" % (16500000 + n)

    @staticmethod
    def link(url, when):
        return '<a href="%s">%s 08:00 测试条目 %s</a>' % (url, when, url[-13:-5])

    @staticmethod
    def page(url, when):
        return ("<html><body><h2>测试条目 %s</h2><div class=\"container artichle-info\">"
                "<p>发布：%s</p></div><ul class=\"row m-t-list\"><p class=\"ueditor-text-p_display\">"
                "解放军 演习 正文 %s</p></ul></body></html>" % (url[-13:-5], when, url))


class ChinaMilitaryOnline:
    slug, scraper = "china_mil_online", cmo.ChinaMilOnlineScraper
    sections = (cmo, {"2025xb/H_251454/L_251456": "latest"})
    listing = "http://eng.chinamil.com.cn/2025xb/H_251454/L_251456/index.html"
    second = ("2025xb/C_251451", "http://eng.chinamil.com.cn/2025xb/C_251451/index.html")

    @staticmethod
    def url(n):
        return "http://eng.chinamil.com.cn/2025xb/H_251454/L_251456/%d.html" % (16500000 + n)

    @staticmethod
    def link(url, when):
        return ('<a href="%s"><div class="title"><h3>Item</h3><small class="time">'
                '%s 10:00</small></div></a>' % (url, when))

    @staticmethod
    def page(url, when):
        return ("<html><body><div class='article-header'><div class='title'><h1>PLA exercise "
                "item %s</h1></div></div><p class='ueditor-text-p_display'>Synthetic military "
                "exercise text for %s.</p></body></html>" % (url[-13:-5], url))


class DailyRuns(PipelineRunCase):
    """One new item a day, plus `extra` ones. `broken` pages fail every attempt,
    `garbled` ones answer with a page that cannot be parsed. A second section
    lists only `elsewhere`."""

    def setUp(self):
        super().setUp()
        hold = without_hold_env()
        hold.start()
        self.addCleanup(hold.stop)
        self._dbmod.init_db()

    def use(self, site, late_days=None):
        if late_days is not None:
            late = patch.object(site.scraper, "PRODUCTION_LATE_DAYS", late_days)
            late.start()
            self.addCleanup(late.stop)
        self.site, self.broken, self.extra = site, set(), {}
        self.garbled, self.elsewhere = set(), {}
        module, sections = site.sections
        patcher = patch.dict(module._SECTIONS, {**sections, site.second[0]: "second"},
                             clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def sql(self, statement, *args):
        with sqlite3.connect(str(self.db_path)) as con:
            con.row_factory = sqlite3.Row
            found = [dict(r) for r in con.execute(statement, args)]
        con.close()
        return found

    def run_day(self, n, completed=None, target=None, **kwargs):
        """The ordinary run of day `n`: (pages requested, stored result).

        `target` is an earlier day to collect for, as `--date` gives."""
        site, broken, garbled, requested = self.site, self.broken, self.garbled, []
        listed = {site.url(i): day(i).isoformat() for i in range(-1, n + 1)}
        listed.update({u: day(i).isoformat() for u, i in self.extra.items() if i <= n})
        second = {u: day(i).isoformat() for u, i in self.elsewhere.items() if i <= n}
        sections = {site.listing: dict(listed), site.second[1]: second}
        listed.update(second)

        class Offline(site.scraper):
            def fetch(self, url, force_refresh=False):
                if url in sections and url not in broken:
                    return "<html><body>%s</body></html>" % "".join(
                        site.link(u, when) for u, when in sections[url].items())
                if url in listed:
                    requested.append(url)
                if url in broken:
                    self.failed_fetches.append(url)     # as BaseScraper.fetch does
                    return None
                if url in garbled:
                    return "<html><body></body></html>"
                return site.page(url, listed[url])

        class Controlled(SourceRegistry):
            def get_adapter(self, slug):
                return LegacyScraperAdapter(self.get_source(slug), scraper_class=Offline)
        registry = reg._DEFAULT = Controlled()
        self.pipeline.get_registry = lambda refresh=False: registry
        self.pipeline.run(sources=[site.slug], no_analysis=True,
                          target_date=day(n if target is None else target), **kwargs)
        run = self.sql("SELECT * FROM source_run_results ORDER BY id DESC LIMIT 1")[0]
        self.sql("UPDATE source_run_results SET completed_at = ? WHERE id = ?",
                 day(n if completed is None else completed).isoformat() + " 22:00:00", run["id"])
        return requested, run

    def stored(self):
        return [r["url"] for r in self.sql("SELECT url FROM articles ORDER BY id")]


class AFailedPageIsStillOwed(DailyRuns):

    def test_a_page_that_fails_twice_is_read_by_the_next_ordinary_run(self):
        for site in (PLADaily, ChinaMilitaryOnline):
            with self.subTest(site.slug):
                self.use(site)
                self.run_day(0)
                owed = site.url(50)
                self.extra, self.broken = {owed: 1}, {owed}
                for n in (1, 2):
                    requested, run = self.run_day(n)
                    self.assertIn(owed, requested)
                    self.assertEqual((run["status"], run["failed_fetches"]), ("ok", 1))
                    self.assertEqual(named(run["error_detail"]), [owed])
                # What an analysis stage would already have paid for.
                self.sql("UPDATE articles SET passed_relevance = 1, analyzed_at = '2026-12-12'")
                self.broken = set()
                requested, run = self.run_day(3)
                self.assertIn(owed, requested)
                self.assertEqual(run["error_detail"], None)
                # Only the two new pages are stored or queued; re-read ones are not.
                queued = {r["url"] for r in self._dbmod.get_articles_unscored()}
                self.assertEqual({u for u in queued if site.url(0)[:20] in u},
                                 {owed, site.url(3)})
                stored = self.stored()
                self.assertEqual(len(stored), len(set(stored)))
                # Replay of the same day: nothing new; the next day is ordinary again.
                _, run = self.run_day(3)
                self.assertEqual((run["new_documents"], self.stored()), (0, stored))
                requested, _ = self.run_day(4)
                self.assertEqual(sorted(requested), [site.url(3), site.url(4)])

    def test_a_page_that_never_loads_ages_out_and_is_recorded_as_lost(self):
        """Beyond the catch-up alone; a longer late reach goes on asking for it
        (`test_china_late_listings`)."""
        for site in (PLADaily, ChinaMilitaryOnline):
            with self.subTest(site.slug):
                self.use(site, late_days=0)
                self.run_day(0)
                lost = site.url(50)
                self.extra, self.broken = {lost: 1}, {lost}
                asked = {}
                for n in range(1, 11):
                    requested, run = self.run_day(n)
                    asked[n] = lost in requested
                    self.assertIn(site.url(n), self.stored())     # others carry on
                    self.assertLessEqual(len(requested), pipeline.CATCHUP_MAX_LOOKBACK_DAYS + 2)
                    if n == 9:
                        self.assertIn("1 page(s) listed earlier were never read and were not "
                                      "requested by this run: " + lost, run["error_detail"])
                        self.assertEqual((run["status"], run["failed_fetches"]), ("ok", 0))
                    if n == 10:
                        self.assertIsNone(run["error_detail"])    # recorded once
                        self.assertEqual(len(requested), 2)       # window closed again
                self.assertEqual([n for n in asked if asked[n]], list(range(1, 9)))
                self.assertNotIn(lost, self.stored())

    def test_days_without_a_failure_keep_their_window_and_result(self):
        for site in (PLADaily, ChinaMilitaryOnline):
            with self.subTest(site.slug):
                self.use(site)
                self.run_day(0)
                for n in (1, 2, 3):
                    requested, run = self.run_day(n)
                    # The first has no history; the second finds what it left.
                    older = [site.url(-1)] if n == 1 else []
                    self.assertEqual(sorted(requested),
                                     older + [site.url(n - 1), site.url(n)])
                    self.assertEqual((run["status"], run["failed_fetches"], run["new_documents"],
                                      run["error_detail"]), ("ok", 0, 1 + len(older), None))

    def test_a_failure_on_the_first_run_ever_is_owed_too(self):
        self.use(PLADaily)
        owed = PLADaily.url(50)
        self.extra, self.broken = {owed: 0}, {owed}
        for n in (0, 1, 2):
            self.assertIn(owed, self.run_day(n)[0])


    def test_a_page_that_cannot_be_parsed_twice_is_owed_too(self):
        self.use(PLADaily)
        self.run_day(0)
        owed = PLADaily.url(50)
        self.extra, self.garbled = {owed: 1}, {owed}
        for n in (1, 2):
            requested, run = self.run_day(n)
            self.assertIn(owed, requested)
            self.assertEqual((run["status"], run["failed_fetches"]), ("ok", 0))
            self.assertEqual(named(run["error_detail"]), [owed])
        self.garbled = set()
        self.run_day(3)
        self.assertIn(owed, self.stored())

    def test_a_different_page_failing_each_day_does_not_widen_the_window_further(self):
        self.use(PLADaily)
        self.run_day(0)
        for n in range(1, 13):
            self.broken = {PLADaily.url(n)}             # read again the next day
            requested, run = self.run_day(n)
            self.assertLessEqual(len(requested), 4)     # not a whole week
            self.assertEqual(named(run["error_detail"]), [PLADaily.url(n)])
        self.assertTrue({PLADaily.url(n) for n in range(1, 12)} <= set(self.stored()))

    def test_a_stored_page_that_fails_when_read_again_is_not_owed(self):
        self.use(PLADaily)
        self.run_day(0)
        self.broken = {PLADaily.url(0)}                 # stored yesterday
        self.run_day(1)
        self.assertEqual(len(self.run_day(2)[0]), 2)


class ABrokenListing(DailyRuns):
    """One of two section listings fails. Its items are unknown meanwhile."""

    def marker(self):
        return self._dbmod.get_last_successful_collection_date(self.site.slug)

    def test_a_listing_that_returns_within_the_week_loses_nothing(self):
        for site in (PLADaily, ChinaMilitaryOnline):
            with self.subTest(site.slug):
                self.use(site)
                self.run_day(0)
                self.elsewhere = {site.url(60 + n): n for n in (1, 2, 3, 4)}
                self.broken = {site.second[1]}
                for n in (1, 2, 3):
                    run = self.run_day(n)[1]
                    self.assertEqual(named(run["error_detail"], LISTINGS), [site.second[1]])
                self.broken = set()
                run = self.run_day(4)[1]
                self.assertIsNone(run["error_detail"])
                self.assertTrue(set(self.elsewhere) <= set(self.stored()))
                self.assertEqual(len(self.run_day(5)[0]), 3)     # two new days, url(64)

    def test_a_listing_that_never_returns_does_not_hold_the_window_open(self):
        for site in (PLADaily, ChinaMilitaryOnline):
            with self.subTest(site.slug):
                self.use(site)
                self.run_day(0)
                self.broken = {site.second[1]}
                asked = {}
                for n in range(1, 31):
                    late = site.url(50)
                    if n in (15, 16):           # an article fails while it is down
                        self.extra = {late: 15}
                        self.broken = {site.second[1], late}
                    else:
                        self.broken = {site.second[1]}
                    requested, run = self.run_day(n)
                    asked[n] = len(requested)
                    self.assertEqual(run["status"], "ok")
                    self.assertEqual(named(run["error_detail"], LISTINGS), [site.second[1]])
                    if n == 17:
                        self.assertIn(late, requested)
                        self.assertIn(late, self.stored())
                self.assertEqual({n for n in asked if asked[n] > 2} - {15, 16, 17},
                                 {1, 2, 3, 4, 5, 6, 7, 8})    # 1: url(-1), not stored yet
                self.assertEqual(self.marker(), day(30))
                problem = self.pipeline.recovery_date_problem
                self.assertIsNone(problem(site.slug, day(25)))

    def test_an_article_that_never_loads_meanwhile_is_still_recorded_as_lost_once(self):
        self.use(PLADaily, late_days=0)
        self.run_day(0)
        lost = PLADaily.url(50)
        self.extra, self.broken = {lost: 1}, {lost, PLADaily.second[1]}
        details = {n: self.run_day(n)[1]["error_detail"] for n in range(1, 16)}
        self.assertEqual([n for n in details if "never read" in details[n]], [9])
        self.assertIn(lost, details[9])
        self.assertEqual([n for n in details if lost in named(details[n])], list(range(1, 9)))


class ARunForOtherDates(DailyRuns):
    """A recovery or a backfill must not write off what is still owed."""

    def test_it_neither_loses_nor_releases_an_owed_page(self):
        for name, target, kwargs in (("recovery", 0, {"lookback_days": 1}),
                                     ("backfill", -1, {})):
            with self.subTest(name):
                self.use(PLADaily)
                self.sql("DELETE FROM source_run_results")
                self.sql("DELETE FROM articles")
                self.run_day(0)
                owed, hidden = PLADaily.url(50), PLADaily.url(61)
                self.extra, self.elsewhere = {owed: 1}, {hidden: 1}
                self.broken = {owed, PLADaily.second[1]}
                self.run_day(1)
                self.run_day(2)
                self.broken = set()
                requested, run = self.run_day(target, completed=2, **kwargs)
                self.assertNotIn(owed, requested)
                self.assertNotIn("never read", run["error_detail"])
                self.assertEqual(named(run["error_detail"]), [owed])
                self.assertEqual(named(run["error_detail"], LISTINGS), [PLADaily.second[1]])
                self.assertIsNone(self.run_day(3)[1]["error_detail"])
                self.assertTrue({owed, hidden} <= set(self.stored()))


class TheStoredNote(unittest.TestCase):

    def collect(self, urls, pages, failed=(), before=(), raising=()):
        base = scraper_factory(urls=urls, pages={u: "<html/>" for u in pages},
                               failed_fetches=failed,
                               parsed={u: {"url": u, "title_original": "T",
                                           "text_original": "body"} for u in pages})

        class Scraper(base):
            def fetch(self, url, force_refresh=False):
                if url in raising:
                    raise OSError("reset")
                return super().fetch(url)
        adapter = LegacyScraperAdapter(SourceRegistry().get_source("pla_daily"), Scraper)
        adapter.unread_before = tuple(UnreadPage(u, False, 1, True) for u in before)
        return adapter.collect(CollectionWindow(DAY))[0]

    def test_a_fetch_that_raised_counts_as_a_failed_page(self):
        run = self.collect(["u:1", "u:2"], ["u:1"], raising=["u:2"])
        self.assertEqual((run.status, run.failed_fetches), ("ok", 1))
        self.assertEqual(named(run.error_detail), ["u:2"])

    def test_an_unread_listing_page_does_not_declare_a_page_gone(self):
        run = self.collect(["u:1"], ["u:1"], failed=["u:listing"], before=("u:0",))
        self.assertEqual(named(run.error_detail), ["u:0"])
        self.assertEqual(named(run.error_detail, LISTINGS), ["u:listing"])
        self.assertNotIn("never read", run.error_detail)

    def test_a_listing_with_nothing_left_still_records_the_loss(self):
        run = self.collect([], [], before=("u:0",))
        self.assertEqual(run.status, "ok_no_publications")
        self.assertIn("never read and were not requested by this run: u:0", run.error_detail)
        self.assertEqual(named(run.error_detail), [])


if __name__ == "__main__":
    unittest.main()
