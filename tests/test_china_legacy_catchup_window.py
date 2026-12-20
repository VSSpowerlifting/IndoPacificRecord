"""
PLA Daily and China Military Online: a bounded catch-up window.

Both legacy collectors used to accept exactly one listing date, the run's
target date. Every item listed on a day the scheduled run did not collect
the source was therefore never collected at all. They now opt in
(`PRODUCTION_CATCHUP`) to a window reaching back to the source's last
successful collection, capped at the source's own bound. Xinhua and MOD China
use the same window with longer bounds.

Covered here:
  * the window derivation, its cap and its fallbacks;
  * that no other adapter's window moves;
  * a three-day outage recovering the listed items, in discovery order;
  * a page with no publication date keeping the date it was listed under;
  * a retired URL found through the wider window is still refused;
  * the success marker is not advanced by a past-dated backfill or a run
    that finishes after UTC midnight;
  * stored, retired and same-batch copies set aside catch-up items only at
    equal or higher authority, and a retirement holds every item only the
    catch-up window reaches on or before its date (the ledger keeps no
    title or date);
  * same-title items on different dates survive whatever their source.

Offline: synthetic listing pages, fake fetches, temporary databases. Never
the tracked database and never a network request.
"""

from __future__ import annotations

import os
import sqlite3
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pipeline                                                    # noqa: E402
from adapters.legacy import LegacyScraperAdapter                   # noqa: E402
from core.collection.contract import (                             # noqa: E402
    CandidateReference, CollectionWindow)
from core.registry import SourceRegistry                           # noqa: E402
from core.retired_article_urls import url_sha256                   # noqa: E402
from processing.deduplicator import deduplicate                    # noqa: E402
from processing.metadata import normalize_article                  # noqa: E402
from scraper.sources import china_mil_online as cmo                # noqa: E402
from scraper.sources import mod_china as mod                        # noqa: E402
from scraper.sources import pla_daily as pd                        # noqa: E402
from scraper.sources import xinhua_mil as xm                       # noqa: E402
from core import china_source_use_hold as hold                     # noqa: E402
from tests.integration.test_pipeline_run import (                  # noqa: E402
    PipelineRunCase, scraper_factory)
from tests.integration.test_pipeline_run import (                  # noqa: E402
    article as pipeline_article)
from tests.test_singapore_scheduled_production import (            # noqa: E402
    DbBackedCase, sg_adapter)

T = date(2026, 11, 30)
OPTED_IN = ("pla_daily", "china_mil_online", "xinhua_mil", "mod_china")
#: The window each opted-in source reads with no missed day. Xinhua stamps in
#: China Standard Time and always read two extra dates; MOD China posts items
#: up to six days after the date it stamps on them.
BASE = {"pla_daily": 0, "china_mil_online": 0, "xinhua_mil": 2, "mod_china": 6}
#: The furthest each looks back, and how long an unread page of it stays owed.
#: PLA Daily lists so much that a longer window could outlast the run.
CAP = {"pla_daily": 7, "china_mil_online": 7, "xinhua_mil": 12, "mod_china": 30}
#: The duplicate rules below see only sources widened on that run. These two
#: are; Xinhua, with no missed day, is not.
WIDENED = ("pla_daily", "china_mil_online")
PD = "http://www.81.cn"
CM = "http://eng.chinamil.com.cn"
MULTIMEDIA = (REPO_ROOT / "tests" / "fixtures" / "pla_daily"
              / "multimedia_no_pubdate.html")


def ds(days_before: int) -> str:
    return (T - timedelta(days=days_before)).isoformat()


def adapter_sources(registry):
    """Every source the scheduled run hands a window to. Manual sources have
    no adapter and are never handed one (`pipeline.run`)."""
    return [s for s in registry.slugs
            if registry.get_source(s).access_method != "manual"]


def window_for(slug, last_success, target=T):
    adapter = SourceRegistry().get_adapter(slug)
    return pipeline.production_window(
        adapter, target, last_success_lookup=lambda _slug: last_success)


# ── Synthetic listings spanning three dates (plus out-of-window rows) ─────────

PD_YW = (
    "<html><body>"
    f'<a href="/yw_208727/9000001.html">{ds(0)} 08:00 today A</a>'
    f'<a href="/yw_208727/9000002.html">{ds(1)} 21:30 yesterday B</a>'
    f'<a href="/yw_208727/9000003.html">{ds(2)} 06:00 two days C</a>'
    f'<a href="/yw_208727/9000004.html">{ds(4)} 06:00 outside window</a>'
    f'<a href="/yw_208727/9000005.html">{(T + timedelta(days=1)).isoformat()}'
    " 06:00 future-stamped</a>"
    f'<a href="/yw_208727/index.html">{ds(0)} index</a>'
    "</body></html>"
)
PD_JW = (
    "<html><body>"
    f'<a href="/jw_208551/9000006.html">{ds(0)} 07:00 today D</a>'
    f'<a href="/yw_208727/9000003.html">{ds(2)} 06:00 repost of C</a>'
    f'<a href="/jw_208551/9000007.html">{ds(3)} 23:00 last-success day E</a>'
    "</body></html>"
)
PD_LISTINGS = {"yw_208727": PD_YW, "jw_208551": PD_JW}

A, B, C = (PD + "/yw_208727/9000001.html", PD + "/yw_208727/9000002.html",
           PD + "/yw_208727/9000003.html")
D, E = PD + "/jw_208551/9000006.html", PD + "/jw_208551/9000007.html"
OUTSIDE, FUTURE = PD + "/yw_208727/9000004.html", PD + "/yw_208727/9000005.html"


def synthetic_article(url):
    """A distinct, undated article page per URL (no 发布 marker anywhere)."""
    n = url.rsplit("/", 1)[-1]
    return ("<html><body><h2>合成标题 %s</h2><div class=\" m-t-list\">"
            "<p class=\"ueditor-text-p_display\">合成正文 %s</p></div>"
            "</body></html>" % (n, n))


def real_multimedia_template(_url):
    return MULTIMEDIA.read_text(encoding="utf-8")


def pd_offline(scraper, article=synthetic_article):
    def fetch(url, force_refresh=False):
        if url.endswith("/index.html"):
            return PD_LISTINGS.get(url.split("/")[-2],
                                   "<html><body></body></html>")
        if url in (A, B, C, D, E):
            return article(url)
        return None
    return patch.object(scraper, "fetch", side_effect=fetch)


def cm_item(path, stamp):
    return ('<a href="%s"><div class="title"><h3>Item</h3>'
            '<small class="time">%s</small></div></a>' % (path, stamp))


CM_LATEST = "<html><body>%s</body></html>" % "".join([
    cm_item("/2025xb/H_251454/L_251456/1001.html", ds(0) + " 10:00"),
    cm_item("/2025xb/H_251454/L_251456/1002.html", ds(1) + " 18:25"),
    cm_item("/2025xb/H_251454/L_251456/1003.html", ds(2) + " 09:00"),
    cm_item("/2025xb/H_251454/L_251456/1004.html", ds(5) + " 09:00"),
])
CM_SECTION = "2025xb/H_251454/L_251456"
CM_URLS = [CM + "/" + CM_SECTION + "/100%d.html" % i for i in (1, 2, 3, 4)]
#: A synthetic article page with a title and body but no date anywhere.
CM_UNDATED_PAGE = ("<html><body><div class='article-header'><div class='title'>"
                   "<h1>Synthetic undated item</h1></div></div>"
                   "<p class='ueditor-text-p_display'>Synthetic body text for "
                   "an undated page.</p></body></html>")


def cm_offline(scraper):
    def fetch(url, force_refresh=False):
        if url == "%s/%s/index.html" % (CM, CM_SECTION):
            return CM_LATEST
        if url.endswith("/index.html"):
            return "<html><body></body></html>"
        return CM_UNDATED_PAGE
    return patch.object(scraper, "fetch", side_effect=fetch)


# ── The window ────────────────────────────────────────────────────────────────

class TheCatchUpWindow(unittest.TestCase):

    def setUp(self):
        # Never the tracked database's ledger.
        p = patch.object(pipeline.db, "get_latest_retirement_date", lambda: None)
        p.start()
        self.addCleanup(p.stop)

    def test_only_the_four_china_listings_opt_in(self):
        registry = SourceRegistry()
        opted = {s for s in adapter_sources(registry)
                 if getattr(registry.get_adapter(s), "production_catchup",
                            False) is True}
        self.assertEqual(opted, set(OPTED_IN))

    def test_a_three_day_outage_widens_to_the_last_success(self):
        for slug in OPTED_IN:
            with self.subTest(slug=slug):
                base = BASE[slug]
                self.assertEqual(window_for(slug, T - timedelta(days=base + 3)),
                                 CollectionWindow(T, base + 3 + base))

    def test_ordinary_daily_cadence_reaches_back_one_day(self):
        for slug in OPTED_IN:
            with self.subTest(slug=slug):
                self.assertEqual(window_for(slug, T - timedelta(days=1)),
                                 CollectionWindow(T, max(1, BASE[slug])))

    def test_window_is_capped_at_the_bound_each_source_declares(self):
        self.assertEqual(pipeline.CATCHUP_MAX_LOOKBACK_DAYS, 7)
        modules = {"pla_daily": pd, "china_mil_online": cmo, "xinhua_mil": xm,
                   "mod_china": mod}
        for slug in OPTED_IN:
            adapter = SourceRegistry().get_adapter(slug)
            # One number: the window, the owed pages and the scraper's clamp.
            self.assertEqual(adapter.production_catchup_max_days, CAP[slug])
            self.assertEqual(modules[slug].MAX_LOOKBACK_DAYS, CAP[slug])
            for gap in (CAP[slug], CAP[slug] + 1, 60, 400):
                with self.subTest(slug=slug, gap=gap):
                    self.assertEqual(
                        window_for(slug, T - timedelta(days=gap)),
                        CollectionWindow(T, CAP[slug]))

    def test_a_longer_bound_skips_what_is_stored(self):
        """And only before the dates an ordinary day reads anyway."""
        for slug in OPTED_IN:
            with self.subTest(slug=slug):
                wide = window_for(slug, T - timedelta(days=BASE[slug] + 1))
                self.assertIsNotNone(wide.skip_url)
                if slug in WIDENED:     # it is the late reach that skips
                    self.assertEqual(wide.ordinary_from, T - timedelta(days=1))
                    self.assertIsNotNone(wide.late_from)
                    continue
                self.assertEqual(wide.ordinary_from, T - timedelta(days=BASE[slug]))
                self.assertEqual((wide.late_from, wide.skip_copy), (None, None))
                self.assertIsNone(window_for(slug, T).skip_url)

    def test_fallbacks_keep_the_single_day_window(self):
        def boom(_slug):
            raise sqlite3.OperationalError("unreadable")
        adapter = SourceRegistry().get_adapter("pla_daily")
        cases = {
            "no history": None,
            "same day": T,
            "explicit past --date recovery": T + timedelta(days=5),
        }
        for label, last in cases.items():
            for slug in OPTED_IN:
                with self.subTest(case=label, slug=slug):
                    self.assertEqual(window_for(slug, last),
                                     CollectionWindow(T, BASE[slug]))
        self.assertEqual(
            pipeline.production_window(adapter, T, last_success_lookup=boom),
            CollectionWindow(T, 0))

    def test_no_other_adapter_window_moves(self):
        """Even with a month-old success row, every non-opted adapter keeps
        exactly the window it was handed before, and is never looked up."""
        registry = SourceRegistry()
        lookup = MagicMock(return_value=T - timedelta(days=30))
        adapters = [(s, registry.get_adapter(s))
                    for s in adapter_sources(registry) if s not in OPTED_IN]
        adapters.append(("sg_adapter()", sg_adapter()))
        adapters.append(("MagicMock", MagicMock()))
        self.assertIn("global_times_mil", {slug for slug, _ in adapters})
        for slug, adapter in adapters:
            with self.subTest(slug=slug):
                before = CollectionWindow(
                    T, getattr(adapter, "production_lookback_days", 0))
                self.assertEqual(
                    pipeline.production_window(
                        adapter, T, last_success_lookup=lookup), before)
        lookup.assert_not_called()

    def test_scrapers_clamp_any_requested_lookback(self):
        self.assertEqual([xm.XinhuaMilScraper(target_date=T, lookback_days=n).lookback_days
                          for n in (30, -2)], [12, 0])
        self.assertEqual([mod.MODChinaScraper(target_date=T, lookback_days=n).lookback_days
                          for n in (60, -2)], [30, 0])
        for cls in (pd.PLADailyScraper, cmo.ChinaMilOnlineScraper):
            with self.subTest(cls=cls.__name__):
                self.assertEqual(cls(target_date=T, lookback_days=30)
                                 .lookback_days, 7)
                self.assertEqual(len(cls(target_date=T, lookback_days=30)
                                     .window_dates()), 8)
                self.assertEqual(cls(target_date=T, lookback_days=-2)
                                 .lookback_days, 0)
                self.assertEqual(cls(target_date=T).window_dates(), [T])


# ── Discovery and extraction across the window ────────────────────────────────

class PLADailyRecoversAnOutage(unittest.TestCase):

    def discover(self, last_success):
        adapter = SourceRegistry().get_adapter("pla_daily")
        # The catch-up alone; `test_china_late_listings` has the late reach.
        adapter.production_late_days = 0
        window = pipeline.production_window(
            adapter, T, last_success_lookup=lambda _s: last_success)
        scraper = adapter._get(window)
        with pd_offline(scraper):
            result = adapter.discover(window)
        return adapter, [r.url for r in result.references]

    def test_a_three_day_outage_recovers_every_listed_item_in_order(self):
        _, urls = self.discover(T - timedelta(days=3))
        # Section order, then listing (DOM) order; the repost collapses.
        self.assertEqual(urls, [A, B, C, D, E])
        self.assertNotIn(OUTSIDE, urls)
        self.assertNotIn(FUTURE, urls)

    def test_without_an_outage_discovery_is_exactly_the_target_date(self):
        _, urls = self.discover(T)
        self.assertEqual(urls, [A, D])
        scraper = pd.PLADailyScraper(target_date=T)
        with pd_offline(scraper):
            self.assertEqual(scraper.get_article_urls(), [A, D])

    def test_an_undated_page_keeps_the_date_it_was_listed_under(self):
        """The multimedia template has no 发布 marker. Recovered on a later
        run, it must not be stamped with that run's target date."""
        adapter, urls = self.discover(T - timedelta(days=3))
        documents = []
        with pd_offline(adapter._scraper, article=real_multimedia_template):
            for url in urls:
                capture = adapter.fetch(
                    CandidateReference(url=url, source_slug="pla_daily"))
                documents.extend(adapter.extract(capture).documents)
        dates = {d.url: d.published_date for d in documents}
        self.assertEqual(dates, {A: ds(0), B: ds(1), C: ds(2), D: ds(0),
                                 E: ds(3)})


    def test_parsed_records_carry_the_listing_date_they_were_found_under(self):
        adapter, urls = self.discover(T - timedelta(days=3))
        with pd_offline(adapter._scraper):
            records = [adapter._scraper.parse_article(
                u, adapter._scraper.fetch(u)) for u in urls]
        self.assertEqual([r["listing_date"] for r in records],
                         [ds(0), ds(1), ds(2), ds(0), ds(3)])
        # A page parsed without a listing carries no such key.
        self.assertNotIn("listing_date", pd.PLADailyScraper(
            target_date=T).parse_article(A, "<html><h1>x</h1></html>") or {})


class XinhuaRecoversAnOutage(unittest.TestCase):
    """Synthetic one-page listing: one item a day for 16 days, plus the rail."""

    @staticmethod
    def url(days_before):
        day = T - timedelta(days=days_before)
        return "https://www.news.cn/milpro/%s/%032x/c.html" % (
            day.strftime("%Y%m%d"), days_before)

    def discover(self, last_success, fetched="listing"):
        adapter = SourceRegistry().get_adapter("xinhua_mil")
        # Nothing is stored: the window must not ask the tracked database.
        with patch.object(pipeline, "_stored_article_url", lambda _url: False):
            window = pipeline.production_window(
                adapter, T, last_success_lookup=lambda _s: last_success)
        html = "<html><body>%s</body></html>" % "".join(
            '<a href="%s">item</a>' % self.url(n) for n in [*range(16), 400, -1, 3])
        with patch.object(adapter._get(window), "fetch",
                          return_value=html if fetched else None) as fetch:
            urls = [r.url for r in adapter.discover(window).references]
        self.assertEqual(fetch.call_count, 1, "the catch-up reads the same single page")
        return urls

    def test_a_missed_run_recovers_every_date_still_listed(self):
        # The missed days plus the two dates it always reads besides today.
        self.assertEqual(self.discover(T - timedelta(days=5)),
                         [self.url(n) for n in range(8)])

    def test_the_cap_holds_and_the_archive_rail_stays_out(self):
        self.assertEqual(self.discover(T - timedelta(days=30)),
                         [self.url(n) for n in range(13)])

    def test_an_ordinary_day_reads_the_window_it_always_read(self):
        for last in (T - timedelta(days=1), T, None, T + timedelta(days=5)):
            with self.subTest(last=last):
                self.assertEqual(self.discover(last), [self.url(n) for n in range(3)])


class ChinaMilOnlineRecoversAnOutage(unittest.TestCase):

    def test_three_dates_in_window_and_listing_date_fallback(self):
        scraper = cmo.ChinaMilOnlineScraper(target_date=T, lookback_days=3)
        with cm_offline(scraper):
            urls = scraper.get_article_urls()
            self.assertEqual(urls, CM_URLS[:3])
            dates = [scraper.parse_article(u, scraper.fetch(u))["published_date"]
                     for u in urls]
        self.assertEqual(dates, [ds(0), ds(1), ds(2)])

    def test_parsed_records_carry_the_listing_date_they_were_found_under(self):
        """Window membership is judged by the listing date, not the page's
        own date. Page 1002 says it was published two days before the day it
        was listed under: `listing_date` is the listing's, `published_date`
        stays the page's."""
        page_date = ds(3)
        dated_page = (
            "<html><body><div class='article-header'><div class='title'>"
            "<h1>Synthetic dated item</h1></div>"
            "<div class='pub-info'><dl><dt>Time</dt><dd>%s 08:00:00</dd></dl></div>"
            "</div><p class='ueditor-text-p_display'>Synthetic body text for "
            "a dated page.</p></body></html>" % page_date)
        scraper = cmo.ChinaMilOnlineScraper(target_date=T, lookback_days=3)
        with cm_offline(scraper):
            urls = scraper.get_article_urls()
            records = [scraper.parse_article(u, scraper.fetch(u))
                       for u in urls]
            self.assertEqual([r["listing_date"] for r in records],
                             [ds(0), ds(1), ds(2)])
            record = scraper.parse_article(urls[1], dated_page)
        self.assertEqual(record["listing_date"], ds(1))
        self.assertEqual(record["published_date"], page_date)
        # A page parsed without a listing carries no such key.
        self.assertNotIn("listing_date", cmo.ChinaMilOnlineScraper(
            target_date=T).parse_article(CM_URLS[0], CM_UNDATED_PAGE))

    def test_without_lookback_only_the_target_date(self):
        scraper = cmo.ChinaMilOnlineScraper(target_date=T)
        with cm_offline(scraper):
            self.assertEqual(scraper.get_article_urls(), CM_URLS[:1])


# ── Storage: the success lookup and the tombstone ────────────────────────────

class StorageAgainstATemporaryDatabase(DbBackedCase):

    def run_row(self, slug, status, completed_at):
        conn = sqlite3.connect(str(self.db_path))
        run_id = conn.execute(
            "INSERT INTO scrape_runs (status) VALUES ('completed')").lastrowid
        conn.execute(
            "INSERT INTO source_run_results (scrape_run_id, source_slug, "
            "status, is_failure, completed_at) VALUES (?, ?, ?, ?, ?)",
            (run_id, slug, status, 0 if status.startswith("ok") else 1,
             completed_at))
        conn.commit()
        conn.close()
        return run_id

    def test_last_success_reads_only_successful_outcomes(self):
        lookup = self.sdb.get_last_successful_collection_date
        self.assertIsNone(lookup("pla_daily"))
        self.run_row("pla_daily", "ok", "2026-11-24 22:52:33")
        self.run_row("pla_daily", "ok_no_publications", "2026-11-25 22:00:00")
        self.run_row("pla_daily", "listing_failure", "2026-11-27 22:00:00")
        self.run_row("pla_daily", "fetch_failure", "2026-11-28 22:00:00")
        self.run_row("mod_china", "ok", "2026-11-29 22:00:00")
        self.assertEqual(lookup("pla_daily"), date(2026, 11, 25))
        self.run_row("pla_daily", "ok_all_duplicates", "2026-11-26 21:00:00")
        self.assertEqual(lookup("pla_daily"), date(2026, 11, 26))
        self.assertEqual(
            pipeline.production_window(
                SourceRegistry().get_adapter("pla_daily"), T),
            CollectionWindow(T, 4))

    def store_article(self, run_id, slug, url, published):
        conn = sqlite3.connect(str(self.db_path))
        conn.execute(
            "INSERT INTO articles (url, content_hash, source_id, "
            "scrape_run_id, title_original, published_date) "
            "SELECT ?, ?, id, ?, 'T', ? FROM sources WHERE slug = ?",
            (url, url_sha256(url), run_id, published, slug))
        conn.commit()
        conn.close()

    def test_an_explicit_date_backfill_does_not_advance_the_marker(self):
        """`--date 2026-11-20` run on 12-01 completes on 12-01. It collected
        11-20, not 12-01: the next run must still reach back to 11-26."""
        lookup = self.sdb.get_last_successful_collection_date
        daily = self.run_row("pla_daily", "ok", "2026-11-26 22:00:00")
        self.store_article(daily, "pla_daily", PD + "/yw_208727/1.html",
                           "2026-11-26")
        failed = self.run_row("pla_daily", "listing_failure",
                              "2026-11-28 22:00:00")
        self.store_article(failed, "pla_daily", PD + "/yw_208727/9.html",
                           "2026-11-28")
        backfill = self.run_row("pla_daily", "ok", "2026-12-01 09:00:00")
        self.store_article(backfill, "pla_daily", PD + "/yw_208727/2.html",
                           "2026-11-20")
        self.assertEqual(lookup("pla_daily"), date(2026, 11, 26))
        # A backfill that stored nothing new is just as harmless.
        self.run_row("pla_daily", "ok_all_duplicates", "2026-12-01 10:00:00")
        self.assertEqual(lookup("pla_daily"), date(2026, 11, 26))
        self.assertEqual(
            pipeline.production_window(
                SourceRegistry().get_adapter("pla_daily"), date(2026, 12, 2)),
            CollectionWindow(date(2026, 12, 2), 6))

    def test_a_run_finishing_after_midnight_counts_for_its_own_date(self):
        """The 11-29 run finished at 00:20 UTC on 11-30; it collected 11-29."""
        lookup = self.sdb.get_last_successful_collection_date
        run = self.run_row("pla_daily", "ok", "2026-11-30 00:20:00")
        self.store_article(run, "pla_daily", PD + "/yw_208727/3.html",
                           "2026-11-29 18:00")
        self.store_article(run, "mod_china", "http://www.mod.gov.cn/x.html",
                           "2026-11-30")
        self.assertEqual(lookup("pla_daily"), date(2026, 11, 29))

    def test_a_retired_url_found_by_the_wider_window_is_still_refused(self):
        conn = sqlite3.connect(str(self.db_path))
        conn.execute(
            "INSERT INTO retired_article_urls (url_sha256, original_article_id,"
            " source_slug, retired_at, selection_sha256) "
            "VALUES (?, 999999, 'pla_daily', '2026-11-01', ?)",
            (url_sha256(C), "a" * 64))
        conn.commit()
        conn.close()

        scraper = pd.PLADailyScraper(target_date=T, lookback_days=3)
        with pd_offline(scraper):
            urls = scraper.get_article_urls()
            articles = [normalize_article(scraper.parse_article(
                u, scraper.fetch(u))) for u in urls]
        self.assertIn(C, urls)          # discovery reaches it ...
        kept = [a["url"] for a in deduplicate(articles)]
        self.assertNotIn(C, kept)       # ... the early dedup guard drops it ...
        self.assertEqual(kept, [A, B, D, E])
        retired = next(a for a in articles if a["url"] == C)
        run_id = self.sdb.start_scrape_run()
        self.assertIsNone(self.sdb.insert_article(retired, run_id))  # ... and
        conn = sqlite3.connect(str(self.db_path))       # storage refuses it.
        self.assertIsNone(conn.execute(
            "SELECT 1 FROM articles WHERE url = ?", (C,)).fetchone())
        conn.close()


# ── Dedup: stored items re-fetched by the wider window ───────────────────────
#
# At daily cadence the window always includes yesterday, so yesterday's stored
# items come back in every batch. Batch-local title dedup must not let them
# (a) be beaten by a late-listed same-date repost that is then stored a second
# time, or (b) beat a distinct new item that shares their title and so lose it.

STORED_DAY = "2026-05-09"        # the stored original's date
RUN_DAY = "2026-05-10"           # the harness run's target date
SHARED = "专栏：强军之路"          # a synthetic recurring column title


def catchup_factory(urls, parsed, opt_in=True):
    """A pla_daily stand-in; `opt_in` mirrors the real PRODUCTION_CATCHUP."""
    base = scraper_factory(urls=urls, pages={u: "<html/>" for u in urls},
                           parsed=parsed)

    class _CatchUp(base):
        PRODUCTION_CATCHUP = opt_in
    return _CatchUp


def item(url, published, title=SHARED):
    tag = url.rsplit("/", 1)[-1]
    return dict(pipeline_article(url, title=title,
                                 body="解放军 演习 正文 %s %s" % (tag, published)),
                published_date=published)


def without_hold_env():
    env = dict(os.environ)
    env.pop(hold.HOLD_ENV, None)
    return patch.dict(os.environ, env, clear=True)


class CatchUpDedupThroughThePipeline(PipelineRunCase):
    """Two real `pipeline.run()` calls on a temporary database: yesterday's
    run stores X; today's widened window lists X again beside another item
    with the same title."""

    def setUp(self):
        super().setUp()
        patcher = without_hold_env()
        patcher.start()
        self.addCleanup(patcher.stop)
        # A prior successful collection the day before the harness target
        # date, so the first run's window is genuinely widened by one day
        # (a source with no history keeps its base window). A test that needs
        # the base window calls `forget_last_success()`.
        self.seed_last_success(STORED_DAY)

    def seed_last_success(self, completed_on, slug="pla_daily"):
        conn = sqlite3.connect(str(self.db_path))
        try:
            run_id = conn.execute("INSERT INTO scrape_runs (status) "
                                  "VALUES ('completed')").lastrowid
            conn.execute(
                "INSERT INTO source_run_results (scrape_run_id, source_slug, "
                "status, is_failure, completed_at) VALUES (?, ?, 'ok', 0, ?)",
                (run_id, slug, completed_on + " 12:00:00"))
            conn.commit()
        finally:
            conn.close()

    def next_day(self):
        """The harness target date is fixed, so a second run is the same day
        by default and gets the base window. Backdate the China sources' recorded
        success to STORED_DAY to make the next run the following day's, with
        a genuinely widened window."""
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.execute(
                "UPDATE source_run_results SET completed_at = ? "
                "WHERE source_slug IN ('pla_daily', 'china_mil_online')",
                (STORED_DAY + " 12:00:00",))
            conn.commit()
        finally:
            conn.close()

    def observed_run(self, adapters_by_slug, sources=None):
        """`run_pipeline`, recording what the run was actually handed: the
        lookback of every window `production_window` built and the set of
        sources `set_aside_stored_duplicates` treated as widened. A test that
        means to exercise the widened path asserts on it, so it cannot
        silently degrade to the base window again."""
        windows, widened = [], []
        real_window = pipeline.production_window
        real_set_aside = pipeline.set_aside_stored_duplicates

        def window(*args, **kwargs):
            result = real_window(*args, **kwargs)
            windows.append(result.lookback_days)
            return result

        def set_aside(normalized, catchup_slugs, **kwargs):
            widened.append(sorted(catchup_slugs))
            return real_set_aside(normalized, catchup_slugs, **kwargs)

        with patch.object(pipeline, "production_window", window), \
                patch.object(pipeline, "set_aside_stored_duplicates",
                             set_aside):
            self.run_pipeline(adapters_by_slug, sources=sources)
        return windows, widened[-1] if widened else None

    def two_runs(self, x, other, opt_in=True):
        self.run_pipeline({"pla_daily": catchup_factory(
            [x["url"]], {x["url"]: x}, opt_in)})
        self.run_pipeline({"pla_daily": catchup_factory(
            [x["url"], other["url"]], {x["url"]: x, other["url"]: other},
            opt_in)})

    def stored_urls(self):
        conn = sqlite3.connect(str(self.db_path))
        try:
            return [r[0] for r in conn.execute(
                "SELECT url FROM articles WHERE title_original = ? ORDER BY id",
                (SHARED,))]
        finally:
            conn.close()

    def last_pla_daily_result(self):
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            return dict(conn.execute(
                "SELECT * FROM source_run_results WHERE source_slug = "
                "'pla_daily' ORDER BY id DESC LIMIT 1").fetchone())
        finally:
            conn.close()

    def test_a_late_same_date_repost_is_not_stored_beside_its_original(self):
        """(a) Y is a 要闻 repost of the stored 军委 original X, same title and
        date. Y outranks X in canonical selection, but X is already stored."""
        x = item(PD + "/jw_208551/7100001.html", STORED_DAY)
        y = item(PD + "/yw_208727/7100002.html", STORED_DAY)
        self.two_runs(x, y)
        self.assertEqual(self.stored_urls(), [x["url"]])
        result = self.last_pla_daily_result()
        self.assertEqual(result["status"], "ok_all_duplicates")
        self.assertEqual((result["duplicates"], result["new_documents"]), (2, 0))

    def test_a_distinct_new_item_sharing_a_stored_title_is_kept(self):
        """(b) Z is today's instalment of a recurring column; X is
        yesterday's, stored and outranking Z. Z must not be lost to it."""
        x = item(PD + "/yw_208727/7200001.html", STORED_DAY)
        z = item(PD + "/jw_208551/7200002.html", RUN_DAY)
        self.two_runs(x, z)
        self.assertEqual(self.stored_urls(), [x["url"], z["url"]])
        result = self.last_pla_daily_result()
        self.assertEqual((result["duplicates"], result["new_documents"]), (1, 1))

    def test_an_adapter_that_does_not_opt_in_is_deduplicated_as_before(self):
        """Without PRODUCTION_CATCHUP nothing is set aside: the stored X still
        takes part in batch title selection exactly as it always has."""
        x = item(PD + "/yw_208727/7300001.html", STORED_DAY)
        z = item(PD + "/jw_208551/7300002.html", RUN_DAY)
        self.two_runs(x, z, opt_in=False)
        self.assertEqual(self.stored_urls(), [x["url"]])

    def retire(self, url, slug="pla_daily", retired_at=STORED_DAY):
        """Retirement as it leaves the database: a `retired_article_urls`
        row and no `articles` row, so the stored title is gone."""
        conn = sqlite3.connect(str(self.db_path))
        try:
            aid = conn.execute("SELECT id FROM articles WHERE url = ?",
                               (url,)).fetchone()[0]
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute(
                "INSERT INTO retired_article_urls (url_sha256,"
                " original_article_id, source_slug, retired_at,"
                " selection_sha256) VALUES (?, ?, ?, ?, ?)",
                (url_sha256(url), aid, slug, retired_at, "a" * 64))
            conn.execute("DELETE FROM articles WHERE id = ?", (aid,))
            conn.commit()
        finally:
            conn.close()

    def test_a_retired_original_still_suppresses_its_same_date_sibling(self):
        """X outranked its same-title same-date repost Y, was stored, then
        retired. When the window lists both again, Y must not take X's place:
        it was a duplicate of X, and retiring X does not make it new."""
        x = item(PD + "/yw_208727/7400001.html", STORED_DAY)
        y = item(PD + "/jw_208551/7400002.html", STORED_DAY)
        both = {x["url"]: x, y["url"]: y}
        self.run_pipeline({"pla_daily": catchup_factory(
            [x["url"], y["url"]], both)})
        self.assertEqual(self.stored_urls(), [x["url"]])
        self.retire(x["url"])
        self.next_day()
        windows, widened = self.observed_run({"pla_daily": catchup_factory(
            [x["url"], y["url"]], both)})
        self.assertEqual((windows, widened), ([1], ["pla_daily"]))
        self.assertEqual(self.stored_urls(), [])

    def test_a_retired_original_that_is_not_relisted_still_holds_its_sibling(self):
        """X (要闻) outranked its same-title same-date repost Y (军委) and was
        stored, then retired. X has since scrolled off its listing; only Y
        is listed again. The ledger keeps no title or date for X, so Y,
        reachable only through the catch-up window, must be held rather
        than stored in X's place."""
        x = item(PD + "/yw_208727/9700001.html", STORED_DAY)
        y = item(PD + "/jw_208551/9700002.html", STORED_DAY)
        self.run_pipeline({"pla_daily": catchup_factory(
            [x["url"], y["url"]], {x["url"]: x, y["url"]: y})})
        self.assertEqual(self.stored_urls(), [x["url"]])
        self.retire(x["url"], retired_at=RUN_DAY)
        self.next_day()
        self.run_pipeline({"pla_daily": catchup_factory(
            [y["url"]], {y["url"]: y})})
        self.assertEqual(self.stored_urls(), [])

    def test_a_retired_original_from_a_source_that_does_not_opt_in_holds_the_sibling(self):
        """MOD China (no catch-up) stored M; PLA Daily's same-title same-date
        copy P lost to it in that batch. M is retired. PLA Daily's window
        re-lists P alone: it must be held, not stored in M's place."""
        m = dict(item("http://www.mod.gov.cn/gfbw/jsxd/9710001.html",
                      STORED_DAY), source_slug="mod_china")
        p = item(PD + "/yw_208727/9710002.html", STORED_DAY)
        self.run_pipeline({
            "mod_china": scraper_factory(
                urls=[m["url"]], pages={m["url"]: "<html/>"},
                parsed={m["url"]: m}),
            "pla_daily": catchup_factory([p["url"]], {p["url"]: p})})
        self.assertEqual(self.stored_urls(), [m["url"]])
        self.retire(m["url"], slug="mod_china", retired_at=RUN_DAY)
        self.next_day()
        self.run_pipeline({"pla_daily": catchup_factory(
            [p["url"]], {p["url"]: p})}, sources=["pla_daily"])
        self.assertEqual(self.stored_urls(), [])

    def test_a_retirement_never_holds_an_item_of_the_target_date(self):
        """The retirement hold is limited to dates only the catch-up window
        reaches. An item listed on the run's own target date is collected
        exactly as before the window existed."""
        x = item(PD + "/yw_208727/9720001.html", STORED_DAY)
        self.run_pipeline({"pla_daily": catchup_factory(
            [x["url"]], {x["url"]: x})})
        self.retire(x["url"], retired_at=RUN_DAY)
        self.next_day()
        z = item(PD + "/jw_208551/9720002.html", RUN_DAY)
        windows, widened = self.observed_run({"pla_daily": catchup_factory(
            [z["url"]], {z["url"]: z})})
        self.assertEqual((windows, widened), ([1], ["pla_daily"]))
        self.assertEqual(self.stored_urls(), [z["url"]])

    def test_a_non_opted_same_title_item_on_another_date_survives(self):
        """After an outage PLA Daily's window recovers Z (05-09) while
        Xinhua's own window holds N (05-08), same title. They are two items:
        N must not be lost to Z's higher tier."""
        z = item(PD + "/jw_208551/9310001.html", STORED_DAY)
        n = dict(item("http://www.news.cn/mil/2026-05/08/c_931.htm",
                      "2026-05-08"), source_slug="xinhua_mil")
        self.run_pipeline({
            "pla_daily": catchup_factory([z["url"]], {z["url"]: z}),
            "xinhua_mil": scraper_factory(
                urls=[n["url"]], pages={n["url"]: "<html/>"},
                parsed={n["url"]: n})})
        self.assertEqual(sorted(self.stored_urls()),
                         sorted([z["url"], n["url"]]))

    def test_a_recovered_item_is_not_lost_to_a_higher_tier_title_on_another_date(self):
        """MOD China (tier A) lists M on 05-08; PLA Daily's window recovers Z
        on 05-09 with the same title. Z must not be dropped for M."""
        z = item(PD + "/jw_208551/9320001.html", STORED_DAY)
        m = dict(item("http://www.mod.gov.cn/gfbw/jsxd/9320002.html",
                      "2026-05-08"), source_slug="mod_china")
        self.run_pipeline({
            "pla_daily": catchup_factory([z["url"]], {z["url"]: z}),
            "mod_china": scraper_factory(
                urls=[m["url"]], pages={m["url"]: "<html/>"},
                parsed={m["url"]: m})})
        self.assertEqual(sorted(self.stored_urls()),
                         sorted([z["url"], m["url"]]))

    def test_a_stored_lower_authority_copy_does_not_set_aside_pla_daily(self):
        """Xinhua (tier C) stored N first; PLA Daily (tier B) lists P with the
        same title and date later. A stored copy sets an item aside only at
        equal or higher authority, so P is stored."""
        n = dict(item("http://www.news.cn/mil/2026-05/09/c_1.htm", STORED_DAY),
                 source_slug="xinhua_mil")
        p = item(PD + "/yw_208727/7500001.html", STORED_DAY)
        self.run_pipeline({"xinhua_mil": scraper_factory(
            urls=[n["url"]], pages={n["url"]: "<html/>"},
            parsed={n["url"]: n})}, sources=["xinhua_mil"])
        self.run_pipeline({"pla_daily": catchup_factory(
            [p["url"]], {p["url"]: p})}, sources=["pla_daily"])
        self.assertEqual(self.stored_urls(), [n["url"], p["url"]])

    def test_a_stored_higher_authority_copy_still_sets_aside_pla_daily(self):
        """MOD China (tier A) and PLA Daily list the same release on one day;
        the MOD copy is stored. Next day only PLA Daily's window re-lists it,
        alone in its batch: it is still a copy of the stored release."""
        m = dict(item("http://www.mod.gov.cn/gfbw/jsxd/8100001.html",
                      STORED_DAY), source_slug="mod_china")
        p = item(PD + "/yw_208727/8100002.html", STORED_DAY)
        self.run_pipeline({
            "mod_china": scraper_factory(
                urls=[m["url"]], pages={m["url"]: "<html/>"},
                parsed={m["url"]: m}),
            "pla_daily": catchup_factory([p["url"]], {p["url"]: p})})
        self.assertEqual(self.stored_urls(), [m["url"]])
        self.next_day()
        self.run_pipeline({"pla_daily": catchup_factory(
            [p["url"]], {p["url"]: p})}, sources=["pla_daily"])
        self.assertEqual(self.stored_urls(), [m["url"]])

    def test_an_equal_tier_copy_from_the_other_81cn_source_is_set_aside(self):
        """PLA Daily and China Military Online (both tier B) carry one item;
        the batch keeps one. When both windows re-list it, the stored URL is
        set aside and the other source's copy must not be stored beside it."""
        p = item(PD + "/yw_208727/8200001.html", STORED_DAY)
        c = dict(item("http://www.chinamil.com.cn/jbtp/8200002.html",
                      STORED_DAY), source_slug="china_mil_online")
        adapters = {
            "pla_daily": catchup_factory([p["url"]], {p["url"]: p}),
            "china_mil_online": catchup_factory([c["url"]], {c["url"]: c})}
        self.run_pipeline(adapters)
        first = self.stored_urls()
        self.assertEqual(len(first), 1)
        self.next_day()
        self.run_pipeline(adapters)
        self.assertEqual(self.stored_urls(), first)

    def test_same_title_items_on_two_window_dates_are_both_stored(self):
        """After an outage the window spans several days. Two distinct PLA
        Daily items sharing a title on different dates are two items, not a
        syndicated repost, and neither may be lost to the other."""
        older = item(PD + "/jw_208551/7600001.html", "2026-05-08")
        newer = item(PD + "/yw_208727/7600002.html", RUN_DAY)
        self.run_pipeline({"pla_daily": catchup_factory(
            [older["url"], newer["url"]],
            {older["url"]: older, newer["url"]: newer})})
        self.assertEqual(sorted(self.stored_urls()),
                         sorted([older["url"], newer["url"]]))

    # A batch whose catch-up sources list only their base window (lookback 0:
    # a same-day rerun after a failed Daily, or an explicit --date backfill)
    # must be deduplicated exactly as before the catch-up window existed: a
    # stored or retired PLA Daily item still wins its title group in the
    # batch and is then dropped, so a lower-tier same-title same-date copy
    # from another source is not stored in its place.

    def xinhua(self, url, published):
        return dict(item(url, published), source_slug="xinhua_mil")

    def with_xinhua(self, p, n):
        return {"pla_daily": catchup_factory([p["url"]], {p["url"]: p}),
                "xinhua_mil": scraper_factory(
                    urls=[n["url"]], pages={n["url"]: "<html/>"},
                    parsed={n["url"]: n})}

    def run_pipeline_on(self, adapters_by_slug, target, sources=None):
        """`run_pipeline` for an explicit target date (a --date run)."""
        import core.registry as reg

        class ControlledRegistry(SourceRegistry):
            def get_adapter(self, slug):
                src = self.get_source(slug)
                factory = adapters_by_slug.get(slug)
                if factory is None:
                    return super().get_adapter(slug)
                return LegacyScraperAdapter(src, scraper_class=factory)

        registry = ControlledRegistry()
        reg._DEFAULT = registry
        self.pipeline.get_registry = lambda refresh=False: registry
        self.pipeline.run(sources=sources or sorted(adapters_by_slug),
                          target_date=date.fromisoformat(target),
                          dry_run=False, no_analysis=True)

    def test_a_same_day_rerun_stores_no_lower_tier_copy_of_a_stored_item(self):
        """Today's PLA Daily P is stored by a run whose Xinhua collection
        failed. A rerun the same day lists P again with Xinhua's same-title
        same-date copy N: P wins the batch and is dropped as stored; N is
        not stored, as before the catch-up window."""
        p = item(PD + "/yw_208727/9900001.html", RUN_DAY)
        n = self.xinhua("http://www.news.cn/mil/2026-05/10/c_99.htm", RUN_DAY)
        self.run_pipeline({"pla_daily": catchup_factory(
            [p["url"]], {p["url"]: p})}, sources=["pla_daily"])
        self.assertEqual(self.stored_urls(), [p["url"]])
        self.run_pipeline(self.with_xinhua(p, n))
        self.assertEqual(self.stored_urls(), [p["url"]])

    def test_a_same_day_rerun_stores_no_lower_tier_copy_of_a_retired_item(self):
        """As above, but P was retired: only the ledger knows it. Its
        syndicated Xinhua copy must not be stored in its place."""
        p = item(PD + "/yw_208727/9900011.html", RUN_DAY)
        n = self.xinhua("http://www.news.cn/mil/2026-05/10/c_991.htm", RUN_DAY)
        self.run_pipeline({"pla_daily": catchup_factory(
            [p["url"]], {p["url"]: p})}, sources=["pla_daily"])
        self.retire(p["url"], retired_at=RUN_DAY)
        self.assertEqual(self.stored_urls(), [])
        self.run_pipeline(self.with_xinhua(p, n))
        self.assertEqual(self.stored_urls(), [])

    def test_an_explicit_date_backfill_of_a_collected_date_stores_nothing_new(self):
        """A --date backfill of a date already collected: P (stored) and
        Xinhua's same-title copy N are both listed on that date. Nothing new
        is stored, as before the catch-up window."""
        p = item(PD + "/yw_208727/9900021.html", STORED_DAY)
        n = self.xinhua("http://www.news.cn/mil/2026-05/09/c_992.htm",
                        STORED_DAY)
        self.run_pipeline_on({"pla_daily": catchup_factory(
            [p["url"]], {p["url"]: p})}, STORED_DAY, sources=["pla_daily"])
        self.assertEqual(self.stored_urls(), [p["url"]])
        self.run_pipeline_on(self.with_xinhua(p, n), STORED_DAY)
        self.assertEqual(self.stored_urls(), [p["url"]])

    def test_a_malformed_retirement_date_holds_every_catch_up_only_item(self):
        """A `retired_at` that is not YYYY-MM-DD is read by the real
        `db.get_latest_retirement_date`, which refuses it; the set-aside then
        holds every item only the catch-up window reaches (Y, 05-09), even
        though a lenient reading ("2026-5-1") would hold nothing. The target
        date's item (Z) is still collected."""
        x = item(PD + "/yw_208727/9900031.html", STORED_DAY)
        self.run_pipeline({"pla_daily": catchup_factory(
            [x["url"]], {x["url"]: x})})
        self.retire(x["url"], retired_at="2026-5-1")
        # Retiring deleted the only stored article, so without `next_day()`
        # the marker falls back to the real clock and the run is not widened:
        # the retirement ledger would never be read.
        self.next_day()
        y = item(PD + "/jw_208551/9900032.html", STORED_DAY)
        z = item(PD + "/jw_208551/9900033.html", RUN_DAY)
        windows, widened = self.observed_run({"pla_daily": catchup_factory(
            [y["url"], z["url"]], {y["url"]: y, z["url"]: z})})
        self.assertEqual((windows, widened), ([1], ["pla_daily"]))
        self.assertEqual(self.stored_urls(), [z["url"]])

    def test_a_same_date_batch_still_keeps_the_pla_daily_copy(self):
        """One date per title: batch selection is the old title-only rule,
        so PLA Daily (tier B) still beats Xinhua (tier C) in one run."""
        p = item(PD + "/yw_208727/7700001.html", RUN_DAY)
        n = dict(item("http://www.news.cn/mil/2026-05/10/c_2.htm", RUN_DAY),
                 source_slug="xinhua_mil")
        self.run_pipeline({
            "pla_daily": catchup_factory([p["url"]], {p["url"]: p}),
            "xinhua_mil": scraper_factory(
                urls=[n["url"]], pages={n["url"]: "<html/>"},
                parsed={n["url"]: n})})
        self.assertEqual(self.stored_urls(), [p["url"]])


    # A lookback-0 run (no history, same-day rerun, --date backfill) has no
    # catch-up-only item: the scrapers select by LISTING date, so an item
    # listed on the target date is a base-window item even when its page says
    # the day before. Both directions must match main's dedup exactly.

    def forget_last_success(self):
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.execute("DELETE FROM source_run_results")
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def listed_on_target(record):
        """A record as the real scrapers emit it for an item listed on the
        run's target date: `listing_date` is the target, the page date is
        whatever the page says."""
        return dict(record, listing_date=RUN_DAY)

    def test_a_lookback_zero_batch_keeps_main_s_title_group_for_a_retired_item(self):
        """R (page date 05-09) is listed on the target date 05-10, retired
        long ago, and Xinhua lists a new same-title item N dated 05-10. On
        main R's retired original wins the title group and is then dropped
        by URL, so nothing is stored; N must not be stored in its place."""
        self.forget_last_success()
        r = self.listed_on_target(item(PD + "/yw_208727/9800001.html",
                                       STORED_DAY))
        n = self.xinhua("http://www.news.cn/mil/2026-05/10/c_980.htm", RUN_DAY)
        self.run_pipeline({"pla_daily": catchup_factory(
            [r["url"]], {r["url"]: r})}, sources=["pla_daily"])
        self.assertEqual(self.stored_urls(), [r["url"]])
        self.retire(r["url"], retired_at="2026-04-01")
        self.forget_last_success()
        self.run_pipeline(self.with_xinhua(r, n))
        self.assertEqual(self.stored_urls(), [])

    def test_a_lookback_zero_batch_is_not_held_by_the_retirement_floor(self):
        """The ledger floor is 05-09 and a new item N listed on the target
        date carries page date 05-09. On main nothing holds it; the
        retirement hold is for items only a widened window reaches."""
        self.forget_last_success()
        x = item(PD + "/yw_208727/9810001.html", STORED_DAY, title="别的标题")
        self.run_pipeline({"pla_daily": catchup_factory(
            [x["url"]], {x["url"]: x})}, sources=["pla_daily"])
        self.retire(x["url"], retired_at=STORED_DAY)
        self.forget_last_success()
        n = self.listed_on_target(item(PD + "/jw_208551/9810002.html",
                                       STORED_DAY))
        self.run_pipeline({"pla_daily": catchup_factory(
            [n["url"]], {n["url"]: n})}, sources=["pla_daily"])
        self.assertEqual(self.stored_urls(), [n["url"]])

    def test_the_widen_gate_alone_keeps_main_s_path_for_a_lookback_zero_run(self):
        """N is listed BEFORE the base start (05-09 against a base start of
        05-10), so listing-date protection does not shield it, and a retired
        ledger floor on that date would hold it. The run is not widened
        (no history), so the set-aside must not run at all and N is stored
        as on main. Only the widen gate separates this from the widened case
        below."""
        self.forget_last_success()
        x = item(PD + "/yw_208727/9815001.html", STORED_DAY, title="别的标题")
        self.run_pipeline({"pla_daily": catchup_factory(
            [x["url"]], {x["url"]: x})}, sources=["pla_daily"])
        self.retire(x["url"], retired_at=STORED_DAY)
        self.forget_last_success()
        n = dict(item(PD + "/jw_208551/9815002.html", STORED_DAY),
                 listing_date=STORED_DAY)
        windows, widened = self.observed_run({"pla_daily": catchup_factory(
            [n["url"]], {n["url"]: n})}, sources=["pla_daily"])
        self.assertEqual((windows, widened), ([0], []))
        self.assertEqual(self.stored_urls(), [n["url"]])

    def test_a_widened_window_still_holds_an_item_listed_before_the_target(self):
        """With a genuinely widened window the same N is listed on 05-09, a
        date only the catch-up window reaches, on or before the ledger
        floor: it is held."""
        x = item(PD + "/yw_208727/9820001.html", STORED_DAY, title="别的标题")
        self.run_pipeline({"pla_daily": catchup_factory(
            [x["url"]], {x["url"]: x})}, sources=["pla_daily"])
        self.retire(x["url"], retired_at=STORED_DAY)
        self.next_day()
        n = dict(item(PD + "/jw_208551/9820002.html", STORED_DAY),
                 listing_date=STORED_DAY)
        self.run_pipeline({"pla_daily": catchup_factory(
            [n["url"]], {n["url"]: n})}, sources=["pla_daily"])
        self.assertEqual(self.stored_urls(), [])


class SetAsideStoredDuplicates(unittest.TestCase):
    """The step before batch title dedup, with injected lookups (no DB)."""

    @staticmethod
    def art(url, title, published, slug="pla_daily"):
        return {"url": url, "source_slug": slug, "title_original": title,
                "published_date": published}

    @staticmethod
    def run_step(articles, stored_urls=(), stored_titles=(), slugs=WIDENED,
                 retired_through=None, base_start=RUN_DAY):
        """`stored_titles` rows are (source_slug, title, date), the shape
        `db.get_stored_titles_for_dates()` returns. `retired_through` is
        the latest retirement date (None: no retirement, or a callable)."""
        from processing.deduplicator import set_aside_stored_duplicates
        lookup = (retired_through if callable(retired_through)
                  else (lambda: None if retired_through is None
                        else date.fromisoformat(retired_through)))
        return set_aside_stored_duplicates(
            articles, set(slugs),
            url_lookup=lambda url: url in stored_urls,
            stored_titles_lookup=lambda dates: [
                row for row in stored_titles if row[2] in dates],
            base_window_start={slug: base_start for slug in slugs},
            retired_through_lookup=lookup)

    def test_no_catch_up_source_returns_the_batch_untouched(self):
        batch = [self.art(A, SHARED, STORED_DAY, slug="mod_china"),
                 self.art(B, SHARED, STORED_DAY, slug="xinhua_mil")]
        out = self.run_step(batch, stored_urls={A},
                            stored_titles=[("mod_china", SHARED, STORED_DAY)])
        self.assertIs(out, batch)

    def test_a_known_url_sets_aside_its_same_date_siblings(self):
        """A retired URL has no `articles` row, so its title is known only
        from the batch item itself; its siblings are still set aside,
        including the equal-tier China Military Online copy."""
        batch = [self.art(A, SHARED, STORED_DAY),                # retired
                 self.art(B, SHARED, STORED_DAY),                # sibling
                 self.art(C, SHARED, RUN_DAY),                   # other date
                 self.art(D, SHARED, STORED_DAY, slug="china_mil_online")]
        out = self.run_step(batch, stored_urls={A})
        self.assertEqual([a["url"] for a in out], [C])

    def test_a_lower_authority_stored_title_sets_nothing_aside(self):
        batch = [self.art(A, SHARED, STORED_DAY)]
        out = self.run_step(batch, stored_titles=[
            ("xinhua_mil", SHARED, STORED_DAY),
            ("global_times_mil", SHARED, STORED_DAY),
            ("not_a_governed_source", SHARED, STORED_DAY)])
        self.assertIs(out, batch)

    def test_an_equal_or_higher_authority_stored_title_sets_it_aside(self):
        for slug in ("china_mil_online", "pla_daily", "mod_china"):
            with self.subTest(slug=slug):
                batch = [self.art(A, SHARED, STORED_DAY),
                         self.art(B, "其他", STORED_DAY)]
                out = self.run_step(batch, stored_titles=[
                    ("xinhua_mil", SHARED, STORED_DAY),
                    (slug, SHARED, STORED_DAY)])
                self.assertEqual([a["url"] for a in out], [B])

    def test_nothing_stored_returns_the_batch_untouched(self):
        batch = [self.art(A, SHARED, STORED_DAY), self.art(B, SHARED, RUN_DAY),
                 self.art(C, "其他", STORED_DAY)]
        self.assertIs(self.run_step(batch), batch)

    def test_known_urls_and_same_date_titles_are_set_aside_in_order(self):
        batch = [
            self.art(A, "其他", STORED_DAY),                     # new: kept
            self.art(B, SHARED, STORED_DAY),                     # stored URL
            self.art(C, "【双语】" + SHARED, STORED_DAY),        # title + date
            self.art(D, SHARED, RUN_DAY),                        # other date
            self.art(E, SHARED, STORED_DAY, slug="mod_china"),   # not opted in
        ]
        out = self.run_step(batch, stored_urls={B},
                            stored_titles=[("pla_daily", SHARED, STORED_DAY)])
        self.assertEqual([a["url"] for a in out], [A, D, E])

    def test_a_base_window_batch_is_returned_untouched(self):
        """Items on the base window (the target date for China sources) are
        never set aside, whether their URL is stored or retired, their title
        and date match a stored copy, or a retirement covers their date: they
        reach batch title selection exactly as before the catch-up window."""
        batch = [self.art(A, SHARED, RUN_DAY),                   # known URL
                 self.art(B, SHARED, RUN_DAY, slug="xinhua_mil"),
                 self.art(C, SHARED, RUN_DAY),                   # stored title
                 self.art(D, SHARED, RUN_DAY, slug="china_mil_online")]
        out = self.run_step(batch, stored_urls={A},
                            stored_titles=[("pla_daily", SHARED, RUN_DAY)],
                            retired_through=RUN_DAY)
        self.assertIs(out, batch)

    def test_an_undated_item_never_matches_a_stored_title(self):
        batch = [self.art(A, SHARED, "")]
        out = self.run_step(batch, stored_titles=[
            ("pla_daily", SHARED, ""), ("pla_daily", SHARED, STORED_DAY)])
        self.assertEqual([a["url"] for a in out], [A])


    def test_a_retirement_holds_catch_up_only_dates_up_to_its_date(self):
        """The ledger keeps no title or date for a retired item, so every
        catch-up item on a date only the catch-up window reaches, up to the
        latest retirement date, is held. The run's own base-window date and
        later catch-up dates are untouched, as are other sources."""
        batch = [self.art(A, SHARED, "2026-05-07"),
                 self.art(B, "其他", STORED_DAY, slug="china_mil_online"),
                 self.art(C, SHARED, "2026-05-08", slug="mod_china"),
                 self.art(D, SHARED, RUN_DAY),
                 self.art(E, SHARED, "")]
        out = self.run_step(batch, retired_through="2026-05-09")
        self.assertEqual([a["url"] for a in out], [C, D, E])
        out = self.run_step(batch, retired_through="2026-05-07")
        self.assertEqual([a["url"] for a in out], [B, C, D, E])

    def test_no_retirement_holds_nothing(self):
        batch = [self.art(A, SHARED, "2026-05-07"),
                 self.art(B, SHARED, RUN_DAY)]
        self.assertIs(self.run_step(batch), batch)

    def test_an_unreadable_retirement_ledger_holds_every_catch_up_only_date(self):
        def boom():
            raise sqlite3.DatabaseError("ledger unreadable")
        batch = [self.art(A, SHARED, "2026-05-07"),
                 self.art(B, "其他", STORED_DAY),
                 self.art(C, SHARED, RUN_DAY)]
        out = self.run_step(batch, retired_through=boom)
        self.assertEqual([a["url"] for a in out], [C])


class CatchUpOnlyClassification(unittest.TestCase):
    """`catchup_only_date` judges reachability by the listing date."""

    @staticmethod
    def only(article, start=RUN_DAY):
        from processing.dedup import catchup_only_date
        return catchup_only_date(article, set(WIDENED),
                                 {"pla_daily": start})

    art = staticmethod(SetAsideStoredDuplicates.art)

    def test_an_item_listed_on_the_base_start_is_never_catch_up_only(self):
        a = dict(self.art(A, SHARED, STORED_DAY), listing_date=RUN_DAY)
        self.assertEqual(self.only(a), "")

    def test_an_item_listed_before_the_base_start_is_catch_up_only(self):
        a = dict(self.art(A, SHARED, RUN_DAY), listing_date=STORED_DAY)
        self.assertEqual(self.only(a), RUN_DAY)

    def test_without_a_listing_date_the_page_date_decides(self):
        self.assertEqual(self.only(self.art(A, SHARED, STORED_DAY)),
                         STORED_DAY)
        self.assertEqual(self.only(self.art(A, SHARED, RUN_DAY)), "")


class CatchUpTitleKey(unittest.TestCase):
    """The batch title-dedup key for a run with catch-up sources: a title that
    a catch-up source lists on two or more dates is grouped per date."""

    art = staticmethod(SetAsideStoredDuplicates.art)

    @staticmethod
    def key_for(batch, slugs=WIDENED, base_start=None):
        from processing.dedup import catchup_title_key
        if base_start is None:
            return catchup_title_key(batch, set(slugs))
        return catchup_title_key(batch, set(slugs), base_window_start={
            slug: base_start for slug in slugs})

    def kept(self, batch, slugs=WIDENED):
        from processing.dedup import dedup_articles_detailed
        return [a["url"] for a in dedup_articles_detailed(
            batch, key=self.key_for(batch, slugs)).articles]

    def test_no_catch_up_source_keeps_the_default_key(self):
        batch = [self.art(A, SHARED, "2026-05-08", slug="xinhua_mil"),
                 self.art(B, SHARED, RUN_DAY, slug="xinhua_mil")]
        self.assertIsNone(self.key_for(batch))
        self.assertIsNone(self.key_for(batch, slugs=()))

    def test_one_date_per_title_keeps_the_default_key(self):
        batch = [self.art(A, SHARED, RUN_DAY),
                 self.art(B, SHARED, RUN_DAY, slug="xinhua_mil"),
                 self.art(C, "其他", "2026-05-08", slug="xinhua_mil"),
                 self.art(D, "其他", RUN_DAY, slug="mod_china"),
                 self.art(E, SHARED, "")]
        self.assertIsNone(self.key_for(batch))

    def test_a_base_window_batch_keeps_the_default_key(self):
        """Only an item the catch-up window alone reaches can split a
        title. A lookback-0 batch (PLA Daily on its target date beside
        Xinhua's own multi-date window) keeps title-only grouping, exactly
        as before the catch-up window."""
        batch = [self.art(A, SHARED, RUN_DAY),
                 self.art(B, SHARED, RUN_DAY, slug="xinhua_mil"),
                 self.art(C, SHARED, "2026-05-08", slug="xinhua_mil")]
        self.assertIsNone(self.key_for(batch, base_start=RUN_DAY))
        # Control: once A is reachable only through the catch-up window,
        # Xinhua's other date splits the title again.
        self.assertIsNotNone(self.key_for(batch, base_start="2026-05-11"))

    def test_another_source_s_date_splits_a_catch_up_title(self):
        """The split is decided from every article carrying a title that a
        catch-up item carries, whatever its source: a Xinhua or MOD item on
        another date is another item and survives."""
        z = PD + "/jw_208551/1.html"
        for slug, url in (("xinhua_mil", "http://www.news.cn/mil/c_8.htm"),
                          ("mod_china", "http://www.mod.gov.cn/gfbw/8.html")):
            with self.subTest(slug=slug):
                batch = [self.art(z, SHARED, STORED_DAY),
                         self.art(url, SHARED, "2026-05-08", slug=slug)]
                self.assertIsNotNone(self.key_for(batch))
                self.assertEqual(sorted(self.kept(batch)), sorted([z, url]))

    def test_same_title_on_two_catch_up_dates_is_kept_per_date(self):
        older = PD + "/jw_208551/1.html"
        newer = PD + "/yw_208727/2.html"
        batch = [self.art(older, SHARED, "2026-05-08"),
                 self.art(newer, SHARED, RUN_DAY)]
        self.assertEqual(self.kept(batch), [older, newer])

    def test_a_split_title_still_selects_by_authority_within_a_date(self):
        older = PD + "/jw_208551/1.html"
        newer = PD + "/yw_208727/2.html"
        xinhua = "http://www.news.cn/mil/2026-05/10/c_3.htm"
        other = PD + "/jw_208551/4.html"
        batch = [self.art(xinhua, SHARED, RUN_DAY, slug="xinhua_mil"),
                 self.art(older, SHARED, "2026-05-08"),
                 self.art(newer, SHARED, RUN_DAY),
                 self.art(other, "其他", RUN_DAY)]
        self.assertEqual(sorted(self.kept(batch)),
                         sorted([older, newer, other]))

    def test_the_explicit_default_key_matches_the_old_call(self):
        from processing.dedup import dedup_articles_detailed, title_hash
        batch = [self.art(PD + "/jw_208551/1.html", SHARED, "2026-05-08"),
                 self.art(PD + "/yw_208727/2.html", SHARED, RUN_DAY),
                 self.art("http://www.news.cn/mil/x.htm", SHARED, RUN_DAY,
                          slug="xinhua_mil"),
                 self.art(A, "", RUN_DAY),
                 self.art(B, "其他", RUN_DAY)]
        old = dedup_articles_detailed(batch)
        for key in (None, lambda a: title_hash(
                a.get("title_zh") or a.get("title_original") or "")):
            new = dedup_articles_detailed(batch, key=key)
            self.assertEqual(new.positions, old.positions)
            self.assertEqual(new.decisions, old.decisions)


if __name__ == "__main__":
    unittest.main()
