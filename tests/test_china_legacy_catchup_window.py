"""
PLA Daily and China Military Online: a bounded catch-up window.

Both legacy collectors used to accept exactly one listing date, the run's
target date. Every item listed on a day the scheduled run did not collect
the source was therefore never collected at all. They now opt in
(`PRODUCTION_CATCHUP`) to a window reaching back to the source's last
successful collection, capped at `pipeline.CATCHUP_MAX_LOOKBACK_DAYS`.

Covered here:
  * the window derivation, its cap and its fallbacks;
  * that no other adapter's window moves;
  * a three-day outage recovering the listed items, in discovery order;
  * a page with no publication date keeping the date it was listed under;
  * a retired URL found through the wider window is still refused.

Offline: synthetic listing pages, fake fetches, temporary databases. Never
the tracked database and never a network request.
"""

from __future__ import annotations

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
from core.collection.contract import (                             # noqa: E402
    CandidateReference, CollectionWindow)
from core.registry import SourceRegistry                           # noqa: E402
from core.retired_article_urls import url_sha256                   # noqa: E402
from processing.deduplicator import deduplicate                    # noqa: E402
from processing.metadata import normalize_article                  # noqa: E402
from scraper.sources import china_mil_online as cmo                # noqa: E402
from scraper.sources import pla_daily as pd                        # noqa: E402
from tests.test_singapore_scheduled_production import (            # noqa: E402
    DbBackedCase, sg_adapter)

T = date(2026, 11, 30)
OPTED_IN = ("pla_daily", "china_mil_online")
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

    def test_only_pla_daily_and_china_mil_online_opt_in(self):
        registry = SourceRegistry()
        opted = {s for s in adapter_sources(registry)
                 if getattr(registry.get_adapter(s), "production_catchup",
                            False) is True}
        self.assertEqual(opted, set(OPTED_IN))

    def test_a_three_day_outage_widens_to_the_last_success(self):
        for slug in OPTED_IN:
            with self.subTest(slug=slug):
                self.assertEqual(window_for(slug, T - timedelta(days=3)),
                                 CollectionWindow(T, 3))

    def test_ordinary_daily_cadence_reaches_back_one_day(self):
        for slug in OPTED_IN:
            with self.subTest(slug=slug):
                self.assertEqual(window_for(slug, T - timedelta(days=1)),
                                 CollectionWindow(T, 1))

    def test_window_is_capped_at_seven_days(self):
        self.assertEqual(pipeline.CATCHUP_MAX_LOOKBACK_DAYS, 7)
        for slug in OPTED_IN:
            for gap in (7, 8, 30, 400):
                with self.subTest(slug=slug, gap=gap):
                    self.assertEqual(
                        window_for(slug, T - timedelta(days=gap)),
                        CollectionWindow(T, 7))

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
            with self.subTest(case=label):
                self.assertEqual(window_for("pla_daily", last),
                                 CollectionWindow(T, 0))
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
        self.assertTrue({"mod_china", "xinhua_mil", "global_times_mil"}
                        <= {slug for slug, _ in adapters})
        for slug, adapter in adapters:
            with self.subTest(slug=slug):
                before = CollectionWindow(
                    T, getattr(adapter, "production_lookback_days", 0))
                self.assertEqual(
                    pipeline.production_window(
                        adapter, T, last_success_lookup=lookup), before)
        lookup.assert_not_called()

    def test_scrapers_clamp_any_requested_lookback(self):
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


class ChinaMilOnlineRecoversAnOutage(unittest.TestCase):

    def test_three_dates_in_window_and_listing_date_fallback(self):
        scraper = cmo.ChinaMilOnlineScraper(target_date=T, lookback_days=3)
        with cm_offline(scraper):
            urls = scraper.get_article_urls()
            self.assertEqual(urls, CM_URLS[:3])
            dates = [scraper.parse_article(u, scraper.fetch(u))["published_date"]
                     for u in urls]
        self.assertEqual(dates, [ds(0), ds(1), ds(2)])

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


if __name__ == "__main__":
    unittest.main()
