"""Recovery of a missed past PLA Daily window through the production pipeline.

An explicit `--lookback-days` run reads [--date - N, --date] for one source,
collects only (no model), skips URLs already stored, and leaves everything an
ordinary run reads (last-success marker, latest run, window) as it was.

Offline: a synthetic 81.cn site, temporary databases, no network, no model.
Never the tracked database. Titles and bodies are synthetic.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import subprocess
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pipeline                                                   # noqa: E402
from adapters.legacy import LegacyScraperAdapter                  # noqa: E402
from core import china_source_use_hold as hold                    # noqa: E402
from core.registry import SourceRegistry                          # noqa: E402
from core.retired_article_urls import url_sha256                  # noqa: E402
from processing.metadata import normalize_article                 # noqa: E402
from scraper.sources import pla_daily as pd                       # noqa: E402
from scraper.sources import xinhua_mil as xh                      # noqa: E402
from scraper.sources.pla_daily import PLADailyScraper             # noqa: E402
from tests.integration.test_pipeline_run import PipelineRunCase   # noqa: E402

BASE = "http://www.81.cn"
WORKFLOW = (REPO_ROOT / ".github" / "workflows" / "daily_update.yml")
TRACKED_DB = REPO_ROOT / "pla_watch.db"

SECTIONS = {"hj_208557": "navy", "fyr": "spokesperson", "kj_208559": "air",
            "wj_208567": "pap", "zq_208553": "theatre", "bz_208549": "combat",
            "yw_208727": "top"}

# The thirteen items the real gap is missing: (section, id, listing date).
MISSING = [
    ("hj_208557", 16501540, "2026-11-23"), ("hj_208557", 16501542, "2026-11-23"),
    ("fyr", 16501569, "2026-11-23"),
    ("fyr", 16501563, "2026-11-23"), ("fyr", 16501993, "2026-11-25"),
    ("fyr", 16501967, "2026-11-25"), ("kj_208559", 16501876, "2026-11-25"),
    ("wj_208567", 16502350, "2026-11-27"), ("wj_208567", 16502430, "2026-11-28"),
    ("zq_208553", 16502779, "2026-11-29"), ("fyr", 16502635, "2026-11-29"),
    ("kj_208559", 16502855, "2026-11-29"), ("bz_208549", 16502764, "2026-11-29"),
]
STORED = ("hj_208557", 16501696, "2026-11-24")        # same URL already stored
DUP = ("zq_208553", 16501608, "2026-11-24")           # stored under yw, same title
DUP_STORED_AS = ("yw_208727", 16501600, "2026-11-24")
RETIRED = ("kj_208559", 16503317, "2026-11-26")       # URL on the retired ledger
BEFORE = ("hj_208557", 16501400, "2026-11-22")        # before the window
NEWER = [("hj_208557", 16503900, "2026-12-17"), ("fyr", 16503901, "2026-12-18"),
         ("kj_208559", 16503902, "2026-12-18")]


def u(item):
    return "%s/%s/%d.html" % (BASE, item[0], item[1])


def title(item):
    return "测试条目 %d" % item[1]


DUP_TITLE = "测试条目 重复"


def title_of(item):
    return DUP_TITLE if item in (DUP, DUP_STORED_AS) else title(item)


def listing_page(items, count):
    links = "".join('<a href="/%s/%d.html">%s %s 08:00</a>'
                    % (s, n, title_of((s, n, d)), d) for s, n, d in items)
    return ("<html><body>%s<script>createPageHTML('%d', 0, 'index', 'html');"
            "</script></body></html>" % (links, count))


def article_page(item):
    return ("<html><body><h2>%s</h2><div class=\"container artichle-info\">"
            "<p>发布：%s</p></div><ul class=\"row m-t-list\">"
            "<p class=\"ueditor-text-p_display\">解放军 演习 正文 %d</p>"
            "</ul></body></html>" % (title_of(item), item[2], item[1]))


def build_site(per_page=3):
    """url -> html for every listing page and article page of the fake site."""
    listed = MISSING + [STORED, DUP, RETIRED, BEFORE] + NEWER
    site = {}
    for section in SECTIONS:
        items = sorted((i for i in listed if i[0] == section),
                       key=lambda i: (i[2], i[1]), reverse=True)
        pages = [items[k:k + per_page] for k in range(0, len(items), per_page)]
        pages = pages or [[]]
        for number, chunk in enumerate(pages, 1):
            site[pd.listing_page_url(section, number)] = listing_page(
                chunk, len(pages))
    for item in listed:
        site[u(item)] = article_page(item)
    return site


def fake_scraper(site, requested):
    class Fake(PLADailyScraper):
        def fetch(self, url, force_refresh=False):
            requested.append(url)
            if url not in site:
                raise AssertionError("unexpected request %s" % url)
            if not site[url]:                  # as BaseScraper.fetch does
                self.failed_fetches.append(url)
                return None
            return site[url]
    return Fake


class RecoveryCase(PipelineRunCase):

    def setUp(self):
        super().setUp()
        env = dict(os.environ)
        env.pop(hold.HOLD_ENV, None)
        p = patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        sp = patch.dict(pd._SECTIONS, SECTIONS, clear=True)
        sp.start()
        self.addCleanup(sp.stop)
        self.site = build_site()
        self._dbmod.init_db()
        self.seed_history()

    # -- seeding ----------------------------------------------------------

    def store(self, item, run_id, as_title=None):
        art = {"url": u(item), "source_slug": "pla_daily",
               "title_original": as_title or title_of(item),
               "text_original": "解放军 演习 正文 %d" % item[1],
               "published_date": item[2]}
        self.assertIsNotNone(self._dbmod.insert_article(
            normalize_article(art), run_id))

    def seed_history(self):
        """An earlier ordinary success (latest item 2026-12-17), a stored copy
        of one listed item, the original of the duplicate under another
        section, and one retired URL."""
        db = self._dbmod
        conn = sqlite3.connect(str(self.db_path))
        run_id = conn.execute("INSERT INTO scrape_runs (status) "
                              "VALUES ('completed')").lastrowid
        conn.execute(
            "INSERT INTO source_run_results (scrape_run_id, source_slug, "
            "status, is_failure, completed_at) VALUES (?, 'pla_daily', 'ok', "
            "0, '2026-12-18 12:00:00')", (run_id,))
        conn.commit()
        conn.close()
        self.store(NEWER[0], run_id)
        self.store(STORED, run_id)
        self.store(DUP_STORED_AS, run_id, as_title=DUP_TITLE)
        conn = sqlite3.connect(str(self.db_path))
        conn.execute(
            "INSERT INTO retired_article_urls (url_sha256, "
            "original_article_id, source_slug, retired_at, selection_sha256) "
            "VALUES (?, 990001, 'pla_daily', '2026-10-16', ?)",
            (url_sha256(u(RETIRED)), "a" * 64))
        conn.commit()
        conn.close()
        self.seed_urls = self.urls()

    # -- helpers ----------------------------------------------------------

    def urls(self):
        conn = sqlite3.connect(str(self.db_path))
        try:
            return {r[0] for r in conn.execute("SELECT url FROM articles")}
        finally:
            conn.close()

    def rows(self, sql, *args):
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, args)]
        finally:
            conn.close()

    def go(self, requested, target=date(2026, 11, 29), **kwargs):
        import core.registry as reg
        factory = fake_scraper(self.site, requested)
        self.scrapers = []

        class Recording(factory):
            def __init__(inner, **kw):
                super().__init__(**kw)
                self.scrapers.append(inner)

        class Controlled(SourceRegistry):
            def get_adapter(inner, slug):
                return LegacyScraperAdapter(inner.get_source(slug),
                                            scraper_class=Recording)
        registry = Controlled()
        reg._DEFAULT = registry
        self.pipeline.get_registry = lambda refresh=False: registry
        self.pipeline.run(sources=["pla_daily"], target_date=target,
                          no_analysis=True, **kwargs)

    def recover(self, requested, **kwargs):
        kwargs.setdefault("lookback_days", 6)
        kwargs.setdefault("max_listing_pages", 10)
        self.go(requested, **kwargs)

    def article_fetches(self, requested):
        return [r for r in requested if "/index" not in r]


class TheThirteenItemRecovery(RecoveryCase):

    def test_one_window_stores_exactly_the_thirteen_missing_items(self):
        requested = []
        self.recover(requested)
        self.assertEqual(self.urls() - self.seed_urls,
                         {u(i) for i in MISSING})

    def test_stored_retired_and_out_of_window_urls_are_not_stored_or_refetched(self):
        requested = []
        self.recover(requested)
        fetched = self.article_fetches(requested)
        self.assertNotIn(u(STORED), fetched)       # stored: not fetched again
        self.assertNotIn(u(BEFORE), fetched)       # before the window
        self.assertNotIn(u(NEWER[0]), fetched)     # after the window
        self.assertNotIn(u(RETIRED), self.urls())  # retired stays out
        self.assertEqual(len(fetched), len(set(fetched)))

    def test_a_duplicate_stored_under_another_section_is_folded(self):
        requested = []
        self.recover(requested)
        self.assertNotIn(u(DUP), self.urls())
        self.assertEqual(len(self.rows(
            "SELECT 1 FROM articles WHERE title_original = ?", DUP_TITLE)), 1)

    def test_rows_wait_for_the_ordinary_drain_and_dates_are_the_listing_dates(self):
        requested = []
        self.recover(requested)
        rows = {r["url"]: r for r in self.rows(
            "SELECT url, published_date, passed_relevance FROM articles")}
        for item in MISSING:
            self.assertIsNone(rows[u(item)]["passed_relevance"])
            self.assertEqual(rows[u(item)]["published_date"][:10], item[2])

    def test_replay_stores_and_fetches_nothing_new(self):
        self.recover([])
        after_first = self.urls()
        requested = []
        self.recover(requested)
        self.assertEqual(self.urls(), after_first)
        # only the retired URL and the folded duplicate can still be read
        self.assertEqual(set(self.article_fetches(requested)),
                         {u(RETIRED), u(DUP)})

    def test_recovery_run_is_collect_only_and_renders_nothing(self):
        self.recover([])
        self.assertEqual(list(self.out_dir.iterdir()), [])
        self.assertEqual(self.rows("SELECT 1 FROM articles WHERE "
                                   "passed_relevance IS NOT NULL"), [])

    def test_source_use_hold_still_applies(self):
        requested = []
        with patch.dict(os.environ, {hold.HOLD_ENV: "true"}):
            self.recover(requested)
        self.assertEqual(requested, [])
        self.assertEqual(self.urls(), self.seed_urls)


    def test_an_unreadable_listing_is_not_reported_as_finished(self):
        for section in SECTIONS:
            self.site[pd.listing_page_url(section, 1)] = ""
        with self.assertRaises(SystemExit) as stop:
            self.recover([])
        self.assertEqual(stop.exception.code, 3)
        self.assertEqual(self.urls(), self.seed_urls)

    def test_one_unreadable_article_keeps_the_rest_and_says_incomplete(self):
        self.site[u(MISSING[0])] = ""
        with self.assertRaises(SystemExit) as stop:
            self.recover([])
        self.assertEqual(stop.exception.code, 3)
        self.assertEqual(self.urls() - self.seed_urls,
                         {u(i) for i in MISSING[1:]})

    def test_a_section_that_no_longer_lists_the_window_is_named(self):
        with self.assertLogs(level="WARNING") as log:
            self.recover([])
        text = "\n".join(log.output)
        self.assertIn("out of reach", text)
        self.assertIn("pap (oldest 2026-11-27)", text)
        self.assertNotIn("navy (oldest", text)     # lists 22 November

    def test_a_date_after_the_last_success_is_refused(self):
        # last success: 2026-12-17. Recovering 18 December alone would hide
        # any other day the ordinary catch-up still has to read.
        problem = self.pipeline.recovery_date_problem
        self.assertIn("2026-12-17", problem("pla_daily", date(2026, 12, 18)))
        self.assertIsNone(problem("pla_daily", date(2026, 12, 17)))
        self.assertIsNone(problem("pla_daily", date(2026, 11, 30)))
        runs = self.rows("SELECT COUNT(*) AS n FROM scrape_runs")
        requested = []
        with self.assertRaises(SystemExit) as stop:
            self.recover(requested, target=date(2026, 12, 18), lookback_days=0)
        self.assertEqual(stop.exception.code, 2)
        self.assertEqual(requested, [])            # refused before any request
        self.assertEqual(self.rows("SELECT COUNT(*) AS n FROM scrape_runs"), runs)


class TheOrdinaryRunAfterwards(RecoveryCase):

    def window_lookbacks(self):
        seen = []
        real = pipeline.production_window

        def window(*a, **k):
            result = real(*a, **k)
            seen.append(result)
            return result
        return seen, patch.object(pipeline, "production_window", window)

    def test_the_last_success_marker_and_next_window_do_not_move(self):
        before = self._dbmod.get_last_successful_collection_date("pla_daily")
        self.assertEqual(before, date(2026, 12, 17))
        self.recover([])
        self.assertEqual(
            self._dbmod.get_last_successful_collection_date("pla_daily"),
            before)
        seen, patcher = self.window_lookbacks()
        with patcher:
            self.go([], target=date(2026, 12, 19))
        self.assertEqual(seen[0].lookback_days, 2)       # as without recovery
        self.assertIsNone(seen[0].max_listing_pages)
        # The scraper's own skip stays a recovery option; the adapter leaves out
        # stored items listed before the ordinary dates.
        self.assertIsNone(self.scrapers[-1]._skip_url)
        self.assertEqual(seen[0].ordinary_from, date(2026, 12, 17))

    def test_the_ordinary_run_is_the_latest_run_and_owns_the_freshness_rows(self):
        self.recover([])
        recovery_run = self.rows("SELECT MAX(id) AS m FROM scrape_runs")[0]["m"]
        self.go([], target=date(2026, 12, 19))
        latest = self.rows("SELECT MAX(id) AS m FROM scrape_runs")[0]["m"]
        self.assertGreater(latest, recovery_run)
        results = self.rows("SELECT source_slug FROM source_run_results "
                            "WHERE scrape_run_id = ?", latest)
        self.assertEqual([r["source_slug"] for r in results], ["pla_daily"])

    def test_recovered_rows_are_in_the_backlog_the_ordinary_run_drains(self):
        self.recover([])
        queued = {r["id"] for r in self._dbmod.get_articles_unscored()}
        stored = {r["url"]: r["id"] for r in self.rows(
            "SELECT id, url FROM articles")}
        for item in MISSING:
            self.assertIn(stored[u(item)], queued)

    def test_recovery_writes_no_marker_file(self):
        state = REPO_ROOT / ".github" / "state"
        names = {p.name: p.stat().st_mtime_ns for p in state.glob("*.txt")}
        self.recover([])
        self.assertEqual(
            names, {p.name: p.stat().st_mtime_ns for p in state.glob("*.txt")})


class TheWindowRules(unittest.TestCase):

    def adapter(self, slug="pla_daily"):
        return SourceRegistry().get_adapter(slug)

    def test_explicit_window_is_exact(self):
        w = pipeline.explicit_window(self.adapter(), date(2026, 11, 29), 6, 10)
        self.assertEqual((w.target_date, w.lookback_days, w.max_listing_pages),
                         (date(2026, 11, 29), 6, 10))

    def test_refused_values(self):
        for lookback in (-1, 8):
            with self.assertRaises(ValueError):
                pipeline.explicit_window(self.adapter(), date(2026, 11, 29),
                                         lookback)
        for pages in (0, 11):
            with self.assertRaises(ValueError):
                pipeline.explicit_window(self.adapter(), date(2026, 11, 29), 3,
                                         pages)
        with self.assertRaises(ValueError):
            pipeline.explicit_window(self.adapter("global_times_mil"),
                                     date(2026, 11, 29), 3)

    def test_the_scheduled_window_is_unchanged(self):
        with patch.object(pipeline.db, "get_latest_retirement_date", lambda: None):
            w = pipeline.production_window(self.adapter(), date(2026, 12, 19),
                                           lambda slug: date(2026, 12, 17))
        self.assertEqual((w.lookback_days, w.max_listing_pages), (2, None))
        w = pipeline.production_window(self.adapter(), date(2026, 12, 19),
                                       lambda slug: None)
        self.assertEqual(w.lookback_days, 0)

    def test_a_scraper_without_recovery_options_gets_no_new_arguments(self):
        seen = {}

        class Plain:
            ACCEPTS_LOOKBACK = True

            def __init__(self, target_date=None, lookback_days=0):
                seen["ok"] = True
        registry = SourceRegistry()
        adapter = LegacyScraperAdapter(registry.get_source("pla_daily"),
                                       scraper_class=Plain)
        window = pipeline.explicit_window(self.adapter(), date(2026, 11, 29),
                                          6, 10, skip_url=lambda url: True)
        adapter._get(window)
        self.assertTrue(seen["ok"])


def xurl(day, digit):
    return "https://www.news.cn/milpro/%s/%s/c.html" % (day, digit * 32)


XSTUB = xurl("20261222", "a")           # stored: a short copy, sorts either way
XFULL = xurl("20261222", "1")           # same title and day, other address
XOTHER = xurl("20261222", "c")          # stored, another title
XLATER = xurl("20261224", "d")          # stored by the last ordinary run
XTITLE = "测试条目 解放军演习发布"


class AXinhuaItemRecovery(PipelineRunCase):
    """One listing page, one day, `--lookback-days 0`."""

    def setUp(self):
        super().setUp()
        env = dict(os.environ)
        env.pop(hold.HOLD_ENV, None)
        p = patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self._dbmod.init_db()
        self.titles = {XSTUB: XTITLE, XFULL: XTITLE,
                       XOTHER: "测试条目 另一条", XLATER: "测试条目 更新"}
        self.full_body = "解放军 演习 全文。" * 40

    def seed(self, analyzed=False):
        conn = sqlite3.connect(str(self.db_path))
        run_id = conn.execute("INSERT INTO scrape_runs (status) "
                              "VALUES ('completed')").lastrowid
        conn.execute(
            "INSERT INTO source_run_results (scrape_run_id, source_slug, "
            "status, is_failure, completed_at) VALUES (?, 'xinhua_mil', "
            "'ok', 0, '2026-12-24 19:00:00')", (run_id,))
        conn.commit()
        conn.close()
        for url, day in ((XSTUB, "22"), (XOTHER, "22"), (XLATER, "24")):
            self.assertIsNotNone(self._dbmod.insert_article(normalize_article(
                {"url": url, "source_slug": "xinhua_mil",
                 "title_original": self.titles[url],
                 "text_original": "解放军 演习 短讯 %s" % url[-40:],
                 "published_date": "2026-12-%s" % day}), run_id))
        if analyzed:
            conn = sqlite3.connect(str(self.db_path))
            conn.execute("UPDATE articles SET analyzed_at = "
                         "'2026-12-22 20:00:00' WHERE url = ?", (XSTUB,))
            conn.commit()
            conn.close()

    def recover(self):
        listing = '<div class="army_list">%s</div>' % "".join(
            '<a href="%s">%s</a>' % (u_, t) for u_, t in self.titles.items())
        site = {xh._LISTING_URL: listing}
        for url, name in self.titles.items():
            site[url] = ('<h1>%s</h1><div id="detail"><p>%s</p></div>'
                         % (name, self.full_body))
        requested = []

        class Fake(xh.XinhuaMilScraper):
            def fetch(self, url, force_refresh=False):
                requested.append(url)
                return site[url]

        import core.registry as reg

        class Controlled(SourceRegistry):
            def get_adapter(inner, slug):
                return LegacyScraperAdapter(inner.get_source(slug),
                                            scraper_class=Fake)
        reg._DEFAULT = registry = Controlled()
        self.pipeline.get_registry = lambda refresh=False: registry
        self.pipeline.run(sources=["xinhua_mil"],
                          target_date=date(2026, 12, 22), no_analysis=True,
                          lookback_days=0, max_listing_pages=10)
        return requested

    def stored(self):
        conn = sqlite3.connect(str(self.db_path))
        try:
            return dict(conn.execute("SELECT url, text_original FROM articles"))
        finally:
            conn.close()

    def test_the_other_address_is_stored_and_the_stub_stays_at_one(self):
        self.seed()
        before = self.stored()
        requested = self.recover()
        after = self.stored()
        self.assertEqual(set(after) - set(before), {XFULL})
        self.assertEqual(after[XSTUB], before[XSTUB])
        self.assertEqual(requested, [xh._LISTING_URL, XFULL])
        self.assertEqual(
            self._dbmod.get_last_successful_collection_date("xinhua_mil", 12),
            date(2026, 12, 24))

    def test_behind_an_analyzed_copy_it_is_read_and_set_aside(self):
        self.seed(analyzed=True)
        before = self.stored()
        self.assertIn(XFULL, self.recover())
        self.assertEqual(self.stored(), before)

    def test_a_short_text_is_no_fuller_copy_and_is_set_aside(self):
        self.seed()
        before = self.stored()
        self.full_body = "解放军 演习 短讯，内容很少。"
        self.assertIn(XFULL, self.recover())
        self.assertEqual(self.stored(), before)


class TheCommandLine(unittest.TestCase):

    def run_cli(self, *args):
        before = hashlib.sha256(TRACKED_DB.read_bytes()).hexdigest()
        proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / "pipeline.py"), *args],
            cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=120,
            env={**os.environ, "ANTHROPIC_API_KEY": ""})
        self.assertEqual(before, hashlib.sha256(
            TRACKED_DB.read_bytes()).hexdigest())
        return proc

    def refused(self, *args):
        proc = self.run_cli(*args)
        self.assertEqual(proc.returncode, 2, proc.stderr[-400:])

    OK = ["--source", "pla_daily", "--date", "2026-11-29",
          "--lookback-days", "6", "--no-analysis"]

    def test_invalid_inputs_are_refused_before_anything_runs(self):
        self.refused("--source", "nope", "--date", "2026-11-29",
                     "--lookback-days", "6", "--no-analysis")
        self.refused("--source", "pla_daily", "--date", "2026-13-40",
                     "--lookback-days", "6", "--no-analysis")
        self.refused("--source", "pla_daily", "--date", "29/11/2026",
                     "--lookback-days", "6", "--no-analysis")
        self.refused("--source", "pla_daily", "--date", "2099-01-01",
                     "--lookback-days", "6", "--no-analysis")
        for bad in ("8", "-1", "x", "6; echo hi"):
            self.refused("--source", "pla_daily", "--date", "2026-11-29",
                         "--lookback-days", bad, "--no-analysis")
        for bad in ("0", "11", "x"):
            self.refused(*self.OK, "--max-listing-pages", bad)

    def test_incomplete_or_unsafe_combinations_are_refused(self):
        self.refused("--date", "2026-11-29", "--lookback-days", "6",
                     "--no-analysis")                       # no --source
        self.refused("--source", "pla_daily", "--lookback-days", "6",
                     "--no-analysis")                       # no --date
        self.refused("--source", "pla_daily", "--date", "2026-11-29",
                     "--lookback-days", "6")                # would call models
        self.refused("--source", "global_times_mil", "--date", "2026-11-29",
                     "--lookback-days", "6", "--no-analysis")  # no catch-up
        self.refused("--source", "mod_china", "--date", "2026-11-29",
                     "--lookback-days", "31", "--no-analysis")  # over its bound
        self.refused("--source", "pla_daily", "--date", "2026-11-29",
                     "--max-listing-pages", "5", "--no-analysis")


class TheWorkflowStep(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        text = WORKFLOW.read_text(encoding="utf-8")
        cls.text = text
        parts = text.split("\n      - name: ")
        cls.steps = {p.split("\n", 1)[0]: p for p in parts[1:]}
        cls.step = cls.steps["Recover missed window (collect only)"]
        cls.order = [p.split("\n", 1)[0] for p in parts[1:]]

    def test_dispatch_only_and_never_with_the_metadata_only_mode(self):
        self.assertIn("github.event_name == 'workflow_dispatch'", self.step)
        self.assertIn("!inputs.vpcp_metadata_only", self.step)
        self.assertIn("steps.timecheck.outputs.should_run == 'true'", self.step)

    def test_it_cannot_stop_the_daily_and_runs_before_it(self):
        self.assertIn("continue-on-error: true", self.step)
        self.assertLess(self.order.index("Recover missed window (collect only)"),
                        self.order.index("Run pipeline"))
        pipeline_step = self.steps["Run pipeline"]
        self.assertNotIn("recovery", pipeline_step)

    def test_the_source_use_hold_reaches_this_step_itself(self):
        line = ("IPR_CHINA_SOURCE_USE_HOLD: "
                "${{ vars.IPR_CHINA_SOURCE_USE_HOLD }}")
        for name in ("Recover missed window (collect only)", "Run pipeline"):
            env = self.steps[name].split("        env:", 1)[1].split("run: |", 1)[0]
            self.assertIn(line, env, name)

    def test_no_model_key_no_secret_and_no_interpolation_in_the_script(self):
        self.assertNotIn("secrets.", self.step)
        self.assertNotIn("ANTHROPIC", self.step)
        script = self.step.split("run: |", 1)[1]
        self.assertNotIn("${{", script)
        for name in ("RECOVER_SOURCE", "RECOVER_DATE",
                     "RECOVER_LOOKBACK_DAYS", "RECOVER_MAX_LISTING_PAGES"):
            self.assertIn('"$%s"' % name, script)
            self.assertIn("%s: ${{ inputs." % name, self.step)
        self.assertIn("--no-analysis", script)

    def test_inputs_are_a_fixed_list_and_off_by_default(self):
        head = self.text.split("concurrency:", 1)[0]
        self.assertIn("options: [none, pla_daily, xinhua_mil]", head)
        self.assertIn("default: none", head)

    def test_the_success_marker_step_is_not_touched_by_recovery(self):
        marker = self.steps["Record successful run"]
        self.assertNotIn("recover", marker.lower())


if __name__ == "__main__":
    unittest.main()
