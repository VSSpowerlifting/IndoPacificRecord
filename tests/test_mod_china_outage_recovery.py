"""MOD China after an outage: one section, the whole site, or one for good.

Its six sections were read with a fixed seven-date window and no memory, so a
section that was refused for longer lost its releases while the run stayed
`ok`. Day by day through the real pipeline, database, adapter and scraper, on a
synthetic two-section site: no network, no model, never the tracked database.
"""

from __future__ import annotations

import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from adapters.legacy import LegacyScraperAdapter
from core.collection.contract import CollectionWindow
from core.collection.unread_pages import (ARTICLES, CLOSED, LISTINGS, SHORT, UnreadPage,
                                          named, unread_pages)
from core.registry import SourceRegistry
from scraper.sources import mod_china as mod
from scraper.sources import xinhua_mil as xm
from scripts import check_source_liveness as liveness
from scripts import weekend_source_liveness as weekend
from tests.test_china_unread_pages import DailyRuns, day


class MODChina:
    slug, scraper = "mod_china", mod.MODChinaScraper
    sections = (mod, {"gfbw/wzll/yw_214068": "top"})
    listing = "http://www.mod.gov.cn/gfbw/wzll/yw_214068/index.html"
    second = ("gfbw/wzll/hj", "http://www.mod.gov.cn/gfbw/wzll/hj/index.html")

    @staticmethod
    def url(n):
        return "http://www.mod.gov.cn/gfbw/wzll/yw_214068/%d.html" % (16500000 + n)

    @staticmethod
    def link(url, when):
        return ('<a href="%s">测试条目 %s<small class="time hidden-xs">%s 08:00</small></a>'
                % (url, url[-13:-5], when))

    @staticmethod
    def page(url, when):
        """Carries no date, so only the listing can date a late item."""
        return ("<html><body><h1>测试条目 %s</h1><p class=\"ueditor-text-p_display\">"
                "解放军 海军 演习 合成正文 %s</p></body></html>" % (url[-13:-5], url))


HJ = MODChina.second[1]
OLD_LINK = MODChina.link(MODChina.url(900), "2026-09-01")
BOTH = {MODChina.listing, HJ}
#: The daily item of section two, and one old item that shows how far a page
#: reaches back.
def hj(n):
    return MODChina.url(1000 + n)


class Outage(DailyRuns):

    def setUp(self):
        super().setUp()
        self.use(MODChina)
        self.extra = {MODChina.url(900): -60}
        self.elsewhere = {hj(900): -60, **{hj(n): n for n in range(0, 60)}}

    def run_day(self, n, completed=None, **kwargs):
        before = set(self.stored())
        requested, run = super().run_day(n, completed, **kwargs)
        at = day(n if completed is None else completed).isoformat() + " 18:00:00"
        self.sql("UPDATE scrape_runs SET started_at = ? WHERE id = ?", at, run["scrape_run_id"])
        self.sql("UPDATE articles SET scraped_at = ? WHERE scrape_run_id = ?",
                 at, run["scrape_run_id"])
        self.new = set(self.stored()) - before
        self.again = before & set(requested)
        return requested, run

    def dates(self):
        return {r["url"]: r["published_date"][:10] for r in self.sql(
            "SELECT url, published_date FROM articles")}

    def finding(self, n):
        found, _ = liveness.evaluate(self.db_path, day(n))
        return next(f for f in found if f.slug == "mod_china")


class AnOutageWithinTheBound(Outage):

    def test_an_ordinary_day_reads_what_it_always_read(self):
        windows = []
        real = self.pipeline.production_window
        with patch.object(self.pipeline, "production_window",
                          lambda *a, **k: windows.append(real(*a, **k)) or windows[-1]):
            for n in range(0, 10):
                requested, run = self.run_day(n)
                self.assertEqual((run["status"], run["error_detail"]), ("ok", None))
        self.assertEqual(windows, [CollectionWindow(day(n), 6) for n in range(0, 10)])
        self.assertTrue(all(w.skip_url is None for w in windows))
        # Both sections, seven dates, stored or not.
        self.assertEqual(set(requested), {MODChina.url(n) for n in range(3, 10)}
                         | {hj(n) for n in range(3, 10)})

    def test_one_section_out_fourteen_days_loses_nothing(self):
        self.run_day(0)
        # Stamped before the outage, posted during it.
        late = hj(800)
        self.elsewhere[late] = -2
        self.broken = {HJ}
        for n in range(1, 15):
            _, run = self.run_day(n)
            self.assertEqual(run["status"], "ok")
            self.assertEqual(named(run["error_detail"], LISTINGS), [HJ])
            self.assertEqual(self.new, {MODChina.url(n)})       # the other section goes on
            # Stored items are read again for the ordinary seven dates only.
            self.assertEqual(self.again - {MODChina.url(-1)},
                             {MODChina.url(i) for i in range(max(0, n - 6), n)})
        self.sql("UPDATE articles SET passed_relevance = 1, analyzed_at = '2026-12-12'")
        self.broken = set()
        requested, run = self.run_day(15)
        missed = {late} | {hj(n) for n in range(1, 16)}
        self.assertEqual(self.new, missed | {MODChina.url(15)})
        self.assertEqual(set(requested) - self.new, {MODChina.url(i) for i in range(9, 15)})
        self.assertEqual((run["status"], run["error_detail"]), ("ok", None))
        dates = self.dates()
        self.assertEqual({u: dates[u] for u in missed},
                         {u: day(self.elsewhere[u]).isoformat() for u in missed})
        # Only the new items wait for a model.
        self.assertEqual({r["url"] for r in self._dbmod.get_articles_unscored()}, self.new)
        self.run_day(16)
        self.assertEqual(self.new, {MODChina.url(16), hj(16)})
        self.assertTrue(self.again)                             # ordinary window again

    def test_the_whole_site_out_fourteen_days_loses_nothing(self):
        self.run_day(0)
        self.broken = BOTH
        for n in range(1, 15):
            self.assertEqual(self.run_day(n)[1]["status"], "listing_failure")
        self.broken = set()
        requested, run = self.run_day(15)
        missed = {f(n): day(n).isoformat() for n in range(1, 16) for f in (MODChina.url, hj)}
        self.assertEqual(self.new, set(missed))
        self.assertEqual(self.again, set())
        self.assertEqual({u: self.dates()[u] for u in missed}, missed)
        self.assertIsNone(run["error_detail"])
        self.run_day(16)
        self.assertEqual(self.new, {MODChina.url(16), hj(16)})

    def test_a_listing_that_no_longer_reaches_back_is_named(self):
        self.run_day(0)
        self.broken = BOTH
        for n in range(1, 9):
            self.run_day(n)
        self.broken = set()
        del self.elsewhere[hj(900)]
        for n in range(0, 5):
            del self.elsewhere[hj(n)]
        _, run = self.run_day(9)
        self.assertEqual(named(run["error_detail"], SHORT), [HJ])
        self.assertEqual(named(run["error_detail"], LISTINGS), [])
        # It owes nothing, so the next window is the ordinary one.
        self.assertEqual(unread_pages([(1, "2026-12-19", run["error_detail"])]), [])
        self.assertIsNone(self.run_day(10)[1]["error_detail"])


class ASectionGoneForGood(Outage):

    def test_it_stays_named_and_lets_the_window_close(self):
        self.run_day(0)
        self.broken = {HJ}
        again = {}
        for n in range(1, 41):
            _, run = self.run_day(n)
            self.assertEqual((run["status"], named(run["error_detail"], LISTINGS)), ("ok", [HJ]))
            self.assertEqual(self.new, {MODChina.url(n)})
            again[n] = len(self.again)
        # Never more than an ordinary day reads, while the window is wide or after.
        self.assertEqual({again[n] for n in range(6, 41)}, {6})
        self.assertEqual(self._dbmod.get_last_successful_collection_date("mod_china", 30), day(40))
        self.assertEqual(self.finding(40).verdict.state, "UNHEALTHY")
        # Back after the bound: what it listed meanwhile is said to be missing,
        # once, and an attended recovery can still collect it.
        self.broken = set()
        _, run = self.run_day(41)
        self.assertEqual(named(run["error_detail"], CLOSED), [HJ])
        self.assertEqual(self.new, {MODChina.url(41)} | {hj(n) for n in range(35, 42)})
        self.assertEqual(self.finding(41).verdict.state, "HEALTHY")
        self.assertIsNone(self.run_day(42)[1]["error_detail"])
        requested, _ = self.run_day(42, lookback_days=30)
        self.assertEqual(self.new, {hj(n) for n in range(12, 35)})
        self.assertEqual(set(requested), self.new)


class XinhuaMilitary:
    slug, scraper = "xinhua_mil", xm.XinhuaMilScraper
    sections, second = (SimpleNamespace(_SECTIONS={}), {}), ("none", "none")
    listing = xm._LISTING_URL

    @staticmethod
    def url(n, item=0):
        return "https://www.news.cn/milpro/%s/%032x/c.html" % (
            day(n).strftime("%Y%m%d"), 1000 * (item + 1) + n)

    @staticmethod
    def link(url, when):
        return '<a href="%s">条目</a>' % url

    @staticmethod
    def page(url, when):
        return ("<html><body><h1>测试条目 %s</h1><div id='detail'><p>解放军 海军 演习 "
                "合成正文 %s</p></div></body></html>" % (url[-12:-7], url))


class AnArticleThatDoesNotLoad(Outage):
    """One dead article page is not a dead source, also in a window that
    leaves out what is already stored."""

    def finding(self, n):
        found, _ = liveness.evaluate(self.db_path, day(n))
        return next(f for f in found if f.slug == self.site.slug)

    def quiet_after(self, last):
        """Nothing dated after day `last` is listed."""
        link, limit = self.site.link, day(last).isoformat()
        patcher = patch.object(self.site, "link", lambda url, when:
                               link(url, when) if when <= limit else "")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_it_never_fails_the_runs_of_a_source_gone_quiet(self):
        for site, bound, dead in ((XinhuaMilitary, 12, XinhuaMilitary.url(3, 1)),
                                  (MODChina, 30, MODChina.url(950))):
            with self.subTest(site.slug):
                self.use(site)
                self.elsewhere = {hj(900): -60}
                for n in range(0, 3):
                    self.run_day(n)
                self.extra, self.broken = {dead: 3}, {dead}
                self.quiet_after(6)
                for n in range(3, bound + 8):
                    requested, run = self.run_day(n)
                    self.assertIn(run["status"], (
                        "ok", "ok_all_duplicates", "ok_no_publications"), n)
                    self.assertEqual(self.finding(n).verdict.failure_class, None, n)
                    if n < 3 + bound:
                        self.assertEqual(named(run["error_detail"]), [dead], n)
                # Written off once, and the window is the ordinary one again.
                self.assertNotIn(dead, requested)
                self.assertIsNone(run["error_detail"])

    def test_a_stored_page_without_text_does_not_settle_whether_the_source_works(self):
        """The first stored item can be a heading with no text, as on the real site."""
        heading, dead, page = MODChina.url(-1), MODChina.url(950), MODChina.page
        with patch.object(MODChina, "page", lambda url, when: (
                "<html><h1>解放军 例行新闻发布</h1></html>" if url == heading
                else page(url, when))):
            self.elsewhere = {hj(900): -60}
            for n in range(0, 3):
                self.run_day(n)
            self.extra, self.broken = {dead: 8}, {dead}
            unlisted, link = {MODChina.url(i) for i in range(3, 60)}, MODChina.link
            with patch.object(MODChina, "link", lambda url, when:
                              "" if url in unlisted else link(url, when)):
                for n in range(3, 8):
                    self.run_day(n)
                for n in range(8, 14):
                    requested, run = self.run_day(n)
                    self.assertTrue(run["status"].startswith("ok"), (n, run["status"]))
                    self.assertEqual(named(run["error_detail"]), [dead], n)
                    self.assertNotIn("markup drift", run["error_detail"])
                    self.assertEqual(self.finding(n).verdict.failure_class, None, n)
                self.assertIn(heading, requested)

    def test_a_dead_section_is_still_named_when_the_only_new_item_fails(self):
        self.run_day(0)
        self.broken = {HJ}
        for n in range(1, 10):
            self.run_day(n)
        new = MODChina.url(10)
        self.broken = {HJ, new}
        for _ in range(2):                          # and again on the same day
            _, run = self.run_day(10)
            self.assertEqual((run["status"], named(run["error_detail"]),
                              named(run["error_detail"], LISTINGS)),
                             ("ok_all_duplicates", [new], [HJ]))
        self.assertEqual(self.finding(10).verdict.label, "UNHEALTHY[partial_listing]")

    def test_a_dead_section_is_still_named_when_the_only_new_item_has_no_text(self):
        self.run_day(0)
        self.broken = {HJ}
        for n in range(1, 10):
            self.run_day(n)
        new, page = MODChina.url(10), MODChina.page
        with patch.object(MODChina, "page", lambda url, when: (
                "<html><h1>解放军 图集</h1></html>" if url == new else page(url, when))):
            _, run = self.run_day(10)
        self.assertEqual(named(run["error_detail"], LISTINGS), [HJ])
        self.assertTrue(run["status"].startswith("ok"), run["status"])
        self.assertIn("1 of", run["error_detail"])
        self.assertNotIn("markup drift", run["error_detail"])

    def test_a_site_that_refuses_every_article_is_still_a_failure(self):
        self.run_day(0)
        self.broken = {HJ}
        for n in range(1, 10):
            self.run_day(n)
        for quiet in (False, True):
            with self.subTest(quiet=quiet):
                if quiet:
                    self.quiet_after(10)
                self.broken = {HJ} | {MODChina.url(n) for n in range(-1, 60)}
                first = 20 if quiet else 10
                for n in range(first, first + 3):
                    _, run = self.run_day(n)
                    self.assertEqual(run["status"], "fetch_failure")
                self.assertEqual(self.finding(n).verdict.label, "UNHEALTHY[collection]")

    def test_new_pages_that_all_stop_being_readable_are_still_a_failure(self):
        """Old pages still load, as after a template change, and must not vouch
        for the new ones once an ordinary day would find nothing readable."""
        for what in ("broken", "garbled"):
            with self.subTest(what):
                self.use(MODChina)
                self.sql("DELETE FROM source_run_results")
                self.sql("DELETE FROM articles")
                self.elsewhere = {hj(900): -60, **{hj(n): n for n in range(0, 60)}}
                for n in range(0, 10):
                    self.run_day(n)
                setattr(self, what, {f(n) for n in range(10, 60) for f in (MODChina.url, hj)})
                states = {n: self.run_day(n)[1]["status"] for n in range(10, 20)}
                self.assertEqual({n for n in states if states[n].startswith("ok")},
                                 set(range(10, 16)))
                self.assertEqual(self.finding(19).verdict.label, "UNHEALTHY[collection]")

    def test_a_stored_release_still_wins_over_a_later_repost_in_a_wide_window(self):
        """A stored item of the ordinary dates stays in the batch, so a copy
        another source dates a day later is not stored beside it."""
        self.run_day(0)
        self.broken = {HJ}
        for n in range(1, 10):
            self.run_day(n)
        batches = []
        real = self.pipeline.set_aside_stored_duplicates
        with patch.object(self.pipeline, "set_aside_stored_duplicates",
                          lambda *a, **k: batches.append(real(*a, **k)) or batches[-1]):
            self.run_day(10)
        stored = next(a for a in batches[0] if a["url"] == MODChina.url(9))
        repost = {**stored, "url": XinhuaMilitary.url(10), "source_slug": "xinhua_mil",
                  "published_date": day(10).isoformat()}
        self.assertNotIn(repost, self.pipeline.dedup_articles([*batches[0], repost]))

    def test_one_that_fails_on_the_day_its_section_returns_is_asked_for_again(self):
        for out in ({HJ}, BOTH):
            with self.subTest(sections=len(out)):
                self.use(MODChina)
                self.sql("DELETE FROM source_run_results")
                self.sql("DELETE FROM articles")
                self.extra = {MODChina.url(900): -60}
                self.elsewhere = {hj(900): -60, **{hj(n): n for n in range(0, 60)}}
                self.run_day(0)
                self.broken = set(out)
                for n in range(1, 15):
                    self.run_day(n)
                failing = {hj(n) for n in range(1, 6)}
                self.broken = set(failing)
                for n in (15, 16):
                    _, run = self.run_day(n)
                    self.assertEqual((run["status"], set(named(run["error_detail"]))),
                                     ("ok", failing))
                self.broken = set()
                _, run = self.run_day(17)
                self.assertIsNone(run["error_detail"])
                self.assertLessEqual(failing, set(self.stored()))
                self.run_day(18)
                self.assertEqual(self.new, {MODChina.url(18), hj(18)})
                self.assertLessEqual(self.again, {f(n) for n in range(12, 18)
                                                  for f in (MODChina.url, hj)})

    def test_one_that_never_loads_after_the_return_lets_the_window_close(self):
        self.run_day(0)
        self.broken = {HJ}
        for n in range(1, 15):
            self.run_day(n)
        dead = hj(5)
        self.broken = {dead}
        asked = {}
        for n in range(15, 40):
            requested, run = self.run_day(n)
            asked[n] = dead in requested
            self.assertEqual(run["status"], "ok")
        self.assertEqual([n for n in asked if asked[n]], list(range(15, 36)))
        self.assertIsNone(run["error_detail"])
        self.assertEqual(self._dbmod.get_last_successful_collection_date("mod_china", 30), day(39))

    def test_a_section_back_after_the_bound_does_not_reopen_the_window(self):
        runs = [(n, day(n).isoformat(), LISTINGS + HJ) for n in range(1, 41)]
        runs.append((41, day(41).isoformat(), ARTICLES + hj(41)))
        self.assertEqual(unread_pages(reversed(runs), 30), [UnreadPage(hj(41), False, 41, True)])
        # Within it, the article is owed from the first run that missed it.
        self.assertEqual(unread_pages(reversed(runs[20:]), 30),
                         [UnreadPage(hj(41), False, 21, True)])


class TheStoredResult(unittest.TestCase):

    def collect(self, pages):
        class Offline(mod.MODChinaScraper):
            def fetch(self, url, force_refresh=False):
                if pages.get(url) is None:
                    self.failed_fetches.append(url)
                return pages.get(url)
        adapter = LegacyScraperAdapter(SourceRegistry().get_source("mod_china"), Offline)
        with patch.dict(mod._SECTIONS, {"gfbw/wzll/yw_214068": "a", "gfbw/wzll/hj": "b"},
                        clear=True):
            return adapter.collect(CollectionWindow(date(2026, 12, 10), 6))[0]

    OLD = "<html>%s</html>" % MODChina.link(MODChina.url(1), "2026-09-01")

    def test_a_quiet_site_with_a_dead_section_is_not_a_failed_run(self):
        run = self.collect({MODChina.listing: self.OLD})
        self.assertEqual((run.status, named(run.error_detail, LISTINGS)),
                         ("ok_no_publications", [HJ]))

    def test_a_section_page_with_no_dated_item_was_not_read(self):
        run = self.collect({MODChina.listing: self.OLD, HJ: "<html><a href='/'>首页</a></html>"})
        self.assertEqual((run.status, named(run.error_detail, LISTINGS)),
                         ("ok_no_publications", [HJ]))
        run = self.collect({MODChina.listing: "<html></html>", HJ: "<html></html>"})
        self.assertEqual(run.status, "listing_failure")

    def test_a_quiet_site_read_in_full_says_nothing(self):
        run = self.collect({MODChina.listing: self.OLD, HJ: self.OLD})
        self.assertEqual((run.status, run.error_detail), ("ok_no_publications", None))


class TheGateAndTheWeekendReport(Outage):

    def weekend(self, n):
        gaps = weekend.compute(self.db_path, day(n))["gaps"]
        return [(g["state"], g["failure_class"]) for g in gaps if g["slug"] == "mod_china"]

    def test_a_section_unread_for_three_daily_runs_is_named(self):
        self.run_day(0)
        self.broken = {HJ}
        for n in (1, 2):
            self.run_day(n)
            self.assertEqual(self.finding(n).verdict.state, "HEALTHY")
            self.assertEqual(self.weekend(n), [])
        self.run_day(2)                             # a second run on one day
        self.assertEqual(self.finding(2).verdict.state, "HEALTHY")
        self.run_day(3)
        verdict = self.finding(3).verdict
        self.assertEqual(verdict.label, "UNHEALTHY[partial_listing]")
        self.assertIn("listing page unread by 3 daily runs in a row, since %s: %s"
                      % (day(1), HJ), verdict.detail)
        self.assertEqual(self.weekend(3), [("UNHEALTHY", "partial_listing")])
        self.broken = set()
        self.run_day(4)
        self.assertEqual(self.finding(4).verdict.state, "HEALTHY")

    def test_a_refused_site_is_reported_after_three_daily_runs(self):
        self.run_day(0)
        self.broken = BOTH
        states = []
        for n in (1, 2, 3):
            self.run_day(n)
            states.append(self.finding(n).verdict.label)
        self.assertEqual(states, ["HEALTHY", "HEALTHY", "UNHEALTHY[collection]"])
        self.assertEqual(self.weekend(3), [("UNHEALTHY", "collection")])

    def test_a_quiet_source_read_in_full_stays_healthy(self):
        self.run_day(0)
        self.elsewhere = {hj(900): -60}
        with patch.object(MODChina, "link", lambda url, when: OLD_LINK):
            for n in range(1, 6):
                # Both sections answer and list nothing inside the window.
                _, run = self.run_day(n)
                self.assertEqual((run["status"], run["error_detail"]),
                                 ("ok_no_publications", None))
                self.assertEqual(self.finding(n).verdict.state, "HEALTHY")
                self.assertEqual(self.weekend(n), [])

    def test_neither_a_quiet_section_nor_an_unread_article_turns_it_red(self):
        self.run_day(0)
        self.elsewhere = {hj(900): -60}             # section two lists nothing new
        lost = MODChina.url(950)
        self.extra[lost] = 1
        self.broken = {lost}
        for n in range(1, 6):
            self.run_day(n)
            self.assertEqual(self.finding(n).verdict.state, "HEALTHY")

    def test_skipped_runs_neither_count_nor_settle_a_day(self):
        down = None
        self.assertEqual(liveness._unread({"2026-12-01": [down], "2026-12-02": [{"u"}],
                                           "2026-12-03": [down, {"u"}]}),
                         (("u", 3, "2026-12-01"),))
        self.assertEqual(liveness._unread({"2026-12-01": [down], "2026-12-02": [down, set()]}), ())
        self.assertEqual(liveness._unread({}), ())


if __name__ == "__main__":
    unittest.main()
