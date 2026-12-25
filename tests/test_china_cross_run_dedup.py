"""
Cross-run duplicate policy for the China legacy sources, phase 1.

Rule 4 of `processing.deduplicator.set_aside_stored_duplicates`: a China
legacy item with a new URL, base-window items included, is set aside when a
STORED article of equal or higher authority has the same normalized title and
date; a strictly higher-tier newcomer is still stored; and an unanalyzed stub
is superseded by a fuller copy (the newcomer is stored, the stub row is kept
and only taken out of the analysis queues after the newcomer is inserted).

Modelled on the observed pairs in the tracked database:
  * 6923 / 6924  PLA Daily 68-char stub, then PLA Daily 1,755-char full text,
                 same day, same title (base window, two runs);
  * 6143 / 6193  PLA Daily stored and analyzed, then Xinhua (lower tier);
  * 5533 / 5559  PLA Daily stored and analyzed, then MOD China (higher tier).

Offline: injected lookups or temporary databases only.
"""

from __future__ import annotations

import sqlite3
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from processing.deduplicator import (                              # noqa: E402
    CHINA_LEGACY_CROSS_RUN_SLUGS, set_aside_stored_duplicates)
from tests.integration.test_pipeline_run import (                  # noqa: E402
    PipelineRunCase, scraper_factory)
from tests.test_china_legacy_catchup_window import (               # noqa: E402
    without_hold_env)

DAY = "2026-05-10"                 # the harness target date (base window)
TITLE = "军委领导会见外宾"            # synthetic shared title
PD = "http://www.81.cn/yw_208727/"
STUB_BODY = "解放军 演习 简讯" + "。" * 58          # 68 characters, as 6923
FULL_BODY = "解放军 演习 正文。" + "内容" * 870      # well over 200 characters


def art(url, slug="pla_daily", body=FULL_BODY, published=DAY, title=TITLE,
        **extra):
    return dict({"url": url, "source_slug": slug, "title_original": title,
                 "text_original": body, "published_date": published}, **extra)


def row(aid, url, slug="pla_daily", body_len=1755, analyzed=True,
        published=DAY, title=TITLE):
    return {"id": aid, "url": url, "slug": slug, "title": title,
            "published": published, "body_len": body_len,
            "analyzed_at": "2026-05-10T00:00:00" if analyzed else None,
            "passed_relevance": 1 if analyzed else None,
            "processing_state": None}


def step(batch, stored=(), known_urls=(), cross=CHINA_LEGACY_CROSS_RUN_SLUGS,
         catchup=(), base_start=None):
    supersessions: list = []
    out = set_aside_stored_duplicates(
        batch, set(catchup), url_lookup=lambda u: u in set(known_urls),
        stored_titles_lookup=lambda dates: [],
        base_window_start=base_start or {},
        retired_through_lookup=lambda: None,
        cross_run_slugs=cross,
        stored_rows_lookup=lambda dates: [r for r in stored
                                          if r["published"] in dates],
        stub_supersessions=supersessions)
    return out, supersessions


class CrossRuleWithInjectedLookups(unittest.TestCase):

    def test_6923_6924_shape_full_copy_supersedes_unanalyzed_stub(self):
        new = art(PD + "16503216.html")
        out, sup = step([new], stored=[
            row(6923, PD + "16503151.html", body_len=68, analyzed=False)])
        self.assertEqual(out, [new])
        self.assertEqual(sup, [(6923, new["url"])])

    def test_6143_6193_shape_lower_tier_copy_is_set_aside(self):
        new = art("https://www.news.cn/milpro/x/c.html", slug="xinhua_mil",
                  body="解放军" * 184)
        out, sup = step([new], stored=[
            row(6143, PD + "16498338.html", body_len=859)])
        self.assertEqual(out, [])
        self.assertEqual(sup, [])

    def test_equal_tier_base_window_copy_is_set_aside(self):
        for slug in ("pla_daily", "china_mil_online"):
            with self.subTest(slug=slug):
                new = art("http://example.cn/%s/1.html" % slug, slug=slug)
                out, _ = step([new], stored=[row(1, PD + "1.html")])
                self.assertEqual(out, [])

    def test_5533_5559_shape_higher_tier_newcomer_is_still_stored(self):
        new = art("http://www.mod.gov.cn/gfbw/wzll/hj/16495569.html",
                  slug="mod_china", body="解放军" * 220)
        batch = [new]
        out, sup = step(batch, stored=[
            row(5533, PD + "16495521.html", body_len=671)])
        self.assertIs(out, batch)
        self.assertEqual(sup, [])

    def test_korea_mnd_same_title_pair_is_not_touched(self):
        self.assertNotIn("korea_mnd", CHINA_LEGACY_CROSS_RUN_SLUGS)
        new = art("https://www.mnd.go.kr/2.html", slug="korea_mnd")
        batch = [new]
        out, sup = step(batch, stored=[
            row(1, "https://www.mnd.go.kr/1.html", slug="korea_mnd")])
        self.assertIs(out, batch)
        self.assertEqual(sup, [])

    def test_non_china_newcomer_is_kept_even_beside_a_china_stored_copy(self):
        new = art("https://www.mnd.go.kr/3.html", slug="korea_mnd")
        batch = [new]
        out, _ = step(batch, stored=[row(1, PD + "1.html")])
        self.assertIs(out, batch)

    def test_without_cross_run_slugs_the_batch_is_untouched(self):
        batch = [art(PD + "2.html", slug="xinhua_mil")]
        out, _ = step(batch, stored=[row(1, PD + "1.html")], cross=())
        self.assertIs(out, batch)

    def test_another_date_or_title_is_a_different_item(self):
        batch = [art(PD + "2.html", published="2026-05-11"),
                 art(PD + "3.html", title="另一篇报道")]
        out, _ = step(batch, stored=[row(1, PD + "1.html")])
        self.assertIs(out, batch)

    def test_a_known_url_passes_through_to_deduplicate(self):
        """Rule 1 is unchanged for base-window items: a stored URL is left
        to `deduplicate()`, which drops it, and is never a stub candidate."""
        batch = [art(PD + "1.html")]
        out, sup = step(batch, stored=[row(1, PD + "1.html", body_len=10,
                                           analyzed=False)],
                        known_urls={PD + "1.html"})
        self.assertIs(out, batch)
        self.assertEqual(sup, [])

    def test_a_relisted_stub_leaves_the_batch_with_its_supersession(self):
        """Only the superseded URL is taken out: another stored item, or the
        stub when nothing supersedes it, still reaches title selection."""
        stub_row = row(7919, PD + "9.html", body_len=68, analyzed=False)
        relisted = art(PD + "9.html", body=STUB_BODY)
        other = art(PD + "8.html", title="另一条标题")
        full = art(PD + "1.html")
        known = {relisted["url"], other["url"]}
        out, sup = step([relisted, other, full], [stub_row], known)
        self.assertEqual((out, sup), ([other, full], [(7919, full["url"])]))
        out, sup = step([relisted, other], [stub_row], known)
        self.assertEqual((out, sup), ([relisted, other], []))
        short = art(PD + "2.html", body=STUB_BODY)
        out, sup = step([relisted, short], [stub_row], known)
        self.assertEqual((out, sup), ([relisted], []))

    def test_an_analyzed_stub_is_not_superseded(self):
        out, sup = step([art(PD + "2.html")], stored=[
            row(1, PD + "1.html", body_len=68, analyzed=True)])
        self.assertEqual((out, sup), ([], []))

    def test_a_stub_beside_a_full_equal_tier_copy_still_sets_aside(self):
        out, sup = step([art(PD + "3.html")], stored=[
            row(1, PD + "1.html", body_len=68, analyzed=False),
            row(2, "http://example.cn/cmo/2.html", slug="china_mil_online")])
        self.assertEqual((out, sup), ([], []))

    def test_a_stub_newcomer_never_replaces_a_stub(self):
        out, sup = step([art(PD + "2.html", body="解放军" * 50)], stored=[
            row(1, PD + "1.html", body_len=120, analyzed=False)])
        self.assertEqual((out, sup), ([], []))

    def test_half_length_rule(self):
        new = art(PD + "2.html", body="解放军" * 300)          # 900 chars
        out, sup = step([new], stored=[
            row(1, PD + "1.html", body_len=449, analyzed=False)])
        self.assertEqual((out, sup), ([new], [(1, new["url"])]))
        out, sup = step([new], stored=[
            row(1, PD + "1.html", body_len=450, analyzed=False)])
        self.assertEqual((out, sup), ([], []))

    def test_an_end_marker_does_not_make_a_copy_look_fuller(self):
        """Xinhua listed one complete 197-character item twice, the second time
        with its closing "（完）" (22 December 2026)."""
        text = "军" * 197
        stored = [row(7919, PD + "1.html", slug="xinhua_mil", body_len=197,
                      analyzed=False)]
        for ending in ("（完）", "（完）\n", "\n（完）"):
            out, sup = step([art(PD + "2.html", slug="xinhua_mil",
                                 body=text + ending)], stored=stored)
            self.assertEqual((out, sup), ([], []), ending)
        fuller = art(PD + "2.html", slug="xinhua_mil",
                     body="军" * 200 + "（完）")
        out, sup = step([fuller], stored=stored)
        self.assertEqual((out, sup), ([fuller], [(7919, fuller["url"])]))

    def test_withheld_bodies_are_not_stubs(self):
        """A Global Times row may be short because its body was withheld on
        purpose (`text_held`), and a held newcomer has no fuller text."""
        out, _ = step([art("http://gt.example/2.html", slug="global_times_mil")],
                      stored=[row(1, "http://gt.example/1.html",
                                  slug="global_times_mil", body_len=0,
                                  analyzed=False)])
        self.assertEqual(out, [])
        out, _ = step([art(PD + "2.html", text_held="non_gt_byline")],
                      stored=[row(1, PD + "1.html", body_len=68,
                                  analyzed=False)])
        self.assertEqual(out, [])

    # ── Finding 1: authority decides before the stub tie-break ──────────────

    def test_lower_tier_repost_never_dequeues_a_higher_tier_record(self):
        """A short MOD China record (still unanalyzed) is not a stub of a
        longer Xinhua or PLA Daily repost: the repost is set aside and the
        MOD record stays queued, as the authority-first rule requires."""
        for slug, mod_len, new_body in (
                ("xinhua_mil", 150, "解放军" * 90),         # 270 chars
                ("pla_daily", 400, "解放军" * 300)):        # 900 chars
            with self.subTest(slug=slug):
                out, sup = step(
                    [art("http://example.cn/%s/r.html" % slug, slug=slug,
                         body=new_body)],
                    stored=[row(100, "http://www.mod.gov.cn/1.html",
                                slug="mod_china", body_len=mod_len,
                                analyzed=False)])
                self.assertEqual((out, sup), ([], []))

    def test_lower_tier_full_text_never_dequeues_a_pla_daily_stub(self):
        for slug in ("xinhua_mil", "global_times_mil"):
            with self.subTest(slug=slug):
                out, sup = step(
                    [art("http://example.cn/%s/f.html" % slug, slug=slug)],
                    stored=[row(1, PD + "1.html", body_len=68,
                                analyzed=False)])
                self.assertEqual((out, sup), ([], []))

    def test_equal_tier_stub_from_another_source_is_superseded(self):
        """PLA Daily and China Military Online share tier B."""
        new = art(PD + "2.html")
        out, sup = step([new], stored=[
            row(7, "http://example.cn/cmo/1.html", slug="china_mil_online",
                body_len=68, analyzed=False)])
        self.assertEqual((out, sup), ([new], [(7, new["url"])]))

    def test_a_higher_tier_stub_beside_a_same_tier_stub_sets_aside(self):
        out, sup = step([art(PD + "3.html")], stored=[
            row(1, PD + "1.html", body_len=68, analyzed=False),
            row(2, "http://www.mod.gov.cn/2.html", slug="mod_china",
                body_len=68, analyzed=False)])
        self.assertEqual((out, sup), ([], []))


class StubTieBreakForCatchUpOnlyItems(unittest.TestCase):
    """Finding 2: the 6923 / 6924 shape crossing a day boundary. The stub S
    was stored on D; the full text N, listed on D, is reached on D+1 only
    through the catch-up window, so rule 2 (not rule 4) decides it."""

    D = "2026-05-09"
    STUB_URL = PD + "16503151.html"

    def run_rule(self, batch, stored, known_urls=(), retired_through=None,
                 cross=CHINA_LEGACY_CROSS_RUN_SLUGS):
        supersessions: list = []
        out = set_aside_stored_duplicates(
            batch, {"pla_daily", "xinhua_mil"},
            url_lookup=lambda u: u in set(known_urls),
            stored_titles_lookup=lambda dates: [
                (r["slug"], r["title"], r["published"]) for r in stored
                if r["published"] in dates],
            base_window_start={"pla_daily": DAY, "xinhua_mil": DAY},
            retired_through_lookup=lambda: retired_through,
            cross_run_slugs=cross,
            stored_rows_lookup=lambda dates: [r for r in stored
                                              if r["published"] in dates],
            stub_supersessions=supersessions)
        return out, supersessions

    def stub(self, **kw):
        return row(6923, self.STUB_URL, body_len=68, analyzed=False,
                   published=self.D, **kw)

    def full(self, url=PD + "16503216.html", slug="pla_daily"):
        return art(url, slug=slug, published=self.D, listing_date=self.D)

    def test_catch_up_full_text_supersedes_a_same_tier_stub(self):
        n = self.full()
        out, sup = self.run_rule([n], [self.stub()])
        self.assertEqual((out, sup), ([n], [(6923, n["url"])]))

    def test_the_stub_relisted_in_the_same_batch_does_not_block(self):
        s_item = art(self.STUB_URL, body="短", published=self.D,
                     listing_date=self.D)
        n = self.full()
        out, sup = self.run_rule([s_item, n], [self.stub()],
                                 known_urls={self.STUB_URL})
        self.assertEqual((out, sup), ([n], [(6923, n["url"])]))

    def test_another_known_url_copy_blocks_the_rescue(self):
        """A retired same-title copy (URL known, no stored row) holds it."""
        other = art(PD + "retired.html", published=self.D,
                    listing_date=self.D)
        out, sup = self.run_rule([other, self.full()], [self.stub()],
                                 known_urls={other["url"]})
        self.assertEqual((out, sup), ([], []))

    def test_an_analyzed_or_full_stored_copy_still_sets_aside(self):
        for stored in (row(6923, self.STUB_URL, body_len=68, analyzed=True,
                           published=self.D),
                       row(6923, self.STUB_URL, body_len=1755, analyzed=False,
                           published=self.D)):
            with self.subTest(stored=stored):
                out, sup = self.run_rule([self.full()], [stored])
                self.assertEqual((out, sup), ([], []))

    def test_a_higher_tier_stub_still_sets_aside(self):
        stored = row(5, "http://www.mod.gov.cn/5.html", slug="mod_china",
                     body_len=68, analyzed=False, published=self.D)
        out, sup = self.run_rule([self.full()], [stored])
        self.assertEqual((out, sup), ([], []))

    def test_a_lower_tier_catch_up_copy_of_a_stub_is_set_aside(self):
        out, sup = self.run_rule(
            [self.full("https://www.news.cn/milpro/x.html", "xinhua_mil")],
            [self.stub()])
        self.assertEqual((out, sup), ([], []))

    def test_the_retirement_floor_still_holds_a_rescued_item(self):
        import datetime
        out, sup = self.run_rule([self.full()], [self.stub()],
                                 retired_through=datetime.date(2026, 5, 9))
        self.assertEqual((out, sup), ([], []))

    def test_without_cross_run_slugs_rule_2_is_unchanged(self):
        out, sup = self.run_rule(
            [self.full()], [self.stub()], cross=())
        self.assertEqual((out, sup), ([], []))


# ── Through the real pipeline on a temporary database ────────────────────────

def factory(slug_articles):
    urls = [a["url"] for a in slug_articles]
    return scraper_factory(urls=urls, pages={u: "<html/>" for u in urls},
                           parsed={a["url"]: a for a in slug_articles})


class CrossRunThroughThePipeline(PipelineRunCase):

    def setUp(self):
        super().setUp()
        patcher = without_hold_env()
        patcher.start()
        self.addCleanup(patcher.stop)

    def rows(self):
        con = sqlite3.connect(str(self.db_path))
        con.row_factory = sqlite3.Row
        try:
            return {r["url"]: dict(r) for r in con.execute(
                "SELECT a.*, s.slug FROM articles a JOIN sources s "
                "ON s.id = a.source_id WHERE title_original = ?", (TITLE,))}
        finally:
            con.close()

    def queued_ids(self):
        """Both analysis queues, through the functions the pipeline uses."""
        return (sorted(r["id"] for r in self._dbmod.get_articles_unscored()),
                sorted(r["id"] for r in
                       self._dbmod.get_articles_pending_analysis()))

    def two_runs(self, first, second, dry_run=False):
        self.run_pipeline({first["source_slug"]: factory([first])})
        before = self.queued_ids()
        self.run_pipeline({second["source_slug"]: factory([second])},
                          dry_run=dry_run)
        return before, self.queued_ids()

    def test_stub_then_full_text_stores_full_and_dequeues_stub(self):
        stub = art(PD + "16503151.html", body=STUB_BODY)
        full = art(PD + "16503216.html")
        before, after = self.two_runs(stub, full)
        rows = self.rows()
        self.assertEqual(set(rows), {stub["url"], full["url"]})
        s, f = rows[stub["url"]], rows[full["url"]]
        self.assertEqual(before, ([s["id"]], []))
        self.assertEqual(after, ([f["id"]], []))        # one queued, not two
        self.assertEqual((s["processing_state"], s["processing_reason"]),
                         ("terminal", "superseded_by_fuller_copy"))
        self.assertIsNone(s["passed_relevance"])          # verdict untouched
        self.assertIsNone(s["processing_attempts"])       # count untouched
        self.assertEqual(s["text_original"], STUB_BODY)   # row kept as is
        self.assertIsNone(f["processing_state"])

    def test_full_text_listed_beside_its_stored_stub_is_stored(self):
        """7919 / 48198a1c shape (Xinhua, 22 December 2026): the publisher
        keeps listing the stub beside the full text. Same tier, same URL
        length, and the stub's URL sorts higher, so the stub won the title
        group, was dropped as already stored, and took the full text with it
        on every run."""
        base = "https://www.news.cn/milpro/20260510/"
        stub = art(base + "e5f388f4/c.html", slug="xinhua_mil",
                   body=STUB_BODY)
        full = art(base + "48198a1c/c.html", slug="xinhua_mil")
        self.assertGreater(stub["url"], full["url"])
        self.run_pipeline({"xinhua_mil": factory([stub])})
        for _ in range(2):                    # and a third run adds nothing
            self.run_pipeline({"xinhua_mil": factory([stub, full])})
            rows = self.rows()
            self.assertEqual(set(rows), {stub["url"], full["url"]})
        s, f = rows[stub["url"]], rows[full["url"]]
        self.assertEqual((s["processing_state"], s["processing_reason"]),
                         ("terminal", "superseded_by_fuller_copy"))
        self.assertEqual(s["text_original"], STUB_BODY)   # row kept as is
        self.assertEqual(self.queued_ids(), ([f["id"]], []))

    def test_a_stub_already_scored_out_is_not_written(self):
        """Real 6923 was relevance-filtered (passed_relevance = 0) before
        6924 arrived: nothing is queued, so nothing is written."""
        stub = art(PD + "16503151.html", body=STUB_BODY)
        self.run_pipeline({"pla_daily": factory([stub])})
        con = sqlite3.connect(str(self.db_path))
        con.execute("UPDATE articles SET passed_relevance = 0")
        con.commit()
        con.close()
        self.run_pipeline({"pla_daily": factory(
            [art(PD + "16503216.html")])})
        s = self.rows()[stub["url"]]
        self.assertEqual((s["passed_relevance"], s["processing_state"],
                          s["processing_reason"]), (0, None, None))

    def test_a_dry_run_dequeues_nothing(self):
        stub = art(PD + "16503151.html", body=STUB_BODY)
        before, after = self.two_runs(stub, art(PD + "16503216.html"),
                                      dry_run=True)
        self.assertEqual(before, after)
        self.assertEqual(set(self.rows()), {stub["url"]})
        self.assertIsNone(self.rows()[stub["url"]]["processing_state"])

    def test_lower_tier_copy_is_not_stored_or_queued(self):
        first = art(PD + "16498338.html")
        before, after = self.two_runs(first, art(
            "https://www.news.cn/milpro/20261106/x/c.html",
            slug="xinhua_mil", body="解放军 演习" + "报道" * 300))
        self.assertEqual(set(self.rows()), {first["url"]})
        self.assertEqual(before, after)                   # no extra spend
        self.assertEqual(self.results()["xinhua_mil"]["status"],
                         "ok_all_duplicates")

    def test_higher_tier_copy_is_still_stored(self):
        first = art(PD + "16495521.html")
        second = art("http://www.mod.gov.cn/gfbw/wzll/hj/16495569.html",
                     slug="mod_china", body="解放军 演习" + "报道" * 300)
        self.two_runs(first, second)
        self.assertEqual(set(self.rows()), {first["url"], second["url"]})
        self.assertIsNone(self.rows()[first["url"]]["processing_state"])


if __name__ == "__main__":
    unittest.main()
