"""Listed items the Japan MOD collector could not retrieve, up to the page.

The collector's ledger counted hundreds of items behind the publisher's block
while Coverage said only "Nothing new". Every ledger and state here is synthetic, committed to a
throwaway repository and read by the real admission.
"""
import errno
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pipeline
from core import japan_mod_official_links as gate
from core.collection import status as st
from migrations.versions import m0010_regional_official_source_links as base
from migrations.versions import m0020_japan_mod_official_links as migration
from scripts import admit_japan_mod_official_links as admission
from scripts.reconcile_db import read_only

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "site" / "preview"))
import generate_preview as gp                                    # noqa: E402

FAMILY = gate.FAMILY
HOST = "https://www.mod.go.jp"
RUN = "9000000001-1"
SHA = "a" * 40
REGISTRY = SimpleNamespace(get_source=lambda _slug: SimpleNamespace(desk_id="japan"))
NOW = datetime(2026, 12, 19, 18, 38, tzinfo=timezone.utc)
SECRET = "synthetic-title-that-must-not-leave"
SCHEMA = """
CREATE TABLE shadow_records (url TEXT PRIMARY KEY, source_slug TEXT, title_original TEXT,
  text_original TEXT, published_date TEXT, content_sha256 TEXT, capture_sha256 TEXT,
  first_seen_run TEXT);
CREATE TABLE shadow_unretrieved (url TEXT PRIMARY KEY, source_slug TEXT, title_original TEXT,
  published_date TEXT, reason TEXT);
"""


def actions(_number):
    return {"id": 9000000001, "run_attempt": 1, "status": "completed", "conclusion": "success",
            "head_branch": "main", "repository": {"full_name": gate.SOURCE_REPOSITORY},
            "path": ".github/workflows/japan_shadow.yml", "event": "schedule", "head_sha": SHA}


def gap(n, day, reason="access_challenged", slug=FAMILY):
    return ("%s/j/press/news/2026/12/gap%d-%s.html" % (HOST, n, slug), slug, SECRET, day, reason)


#: Two feeds share one ledger, so its totals are not this source's number.
PARTIAL = ([gap(n, "2026-12-%02d" % (n + 1)) for n in range(17)]
           + [gap(90, "2026-10-02", "oversized_response")]
           + [gap(n, "2026-12-18", slug="jp_mod_siteupdate_ja") for n in range(5)]
           + [gap(99, "2026-09-11", slug=None)])


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="japan-gaps-")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.repo = self.tmp / "repo"
        (self.repo / "state/ledger").mkdir(parents=True)
        self.git("init", "-q")
        self.db = self.tmp / "public.db"
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute(migration.DDL)
            con.execute("ALTER TABLE " + migration.TEMP + " RENAME TO " + base.TABLE)
            con.execute(base.INDEX_DDL)
            migration.up(con)

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c",
                               "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def collect(self, gaps, *, target="2026-12-18", finished="2026-12-19T01:39:21+00:00",
                ledger=True, **changed):
        """One committed collection that stored one document and missed `gaps`."""
        text = "synthetic body"
        content = hashlib.sha256(text.encode()).hexdigest()
        state = self.repo / "state/shadow.db"
        with closing(sqlite3.connect(state)) as con, con:
            con.executescript(SCHEMA)
            con.execute("INSERT INTO shadow_records VALUES (?,?,?,?,?,?,?,?)",
                        (HOST + "/j/press/news/2026/11/04a.pdf", FAMILY, SECRET, text,
                         "2026-11-04", content, "b" * 64, RUN))
            con.executemany("INSERT INTO shadow_unretrieved VALUES (?,?,?,?,?)", gaps)
        robots = "User-agent: *\nDisallow: /a/\n"
        entry = {"run_id": RUN, "collector_commit": SHA, "finished_utc": finished,
                 "target_date": target, "target_date_source": "schedule-slot",
                 "result": "ok", "health": "partial" if gaps else "ok", "policy_failures": [],
                 "inserted": 1, "content_hashes": [content], "unretrieved_total": len(gaps),
                 "outstanding_challenged": sum(g[4] == "access_challenged" for g in gaps),
                 "state_sha256_after": hashlib.sha256(state.read_bytes()).hexdigest(),
                 "sources": [{"source_slug": FAMILY, "listing_status": "ok",
                              "failed_endpoints": [], "robots_status": "allowed",
                              "robots_observation": {
                                  "http_status": 200, "url": HOST + "/robots.txt", "text": robots,
                                  "payload_sha256": hashlib.sha256(robots.encode()).hexdigest()}}]}
        entry.update(changed)
        entry = {k: v for k, v in entry.items() if v is not KeyError}
        if ledger:
            stamp = finished.replace("-", "").replace(":", "")
            (self.repo / ("state/ledger/%s-%s.json" % (stamp, RUN))).write_text(
                ledger if isinstance(ledger, str) else json.dumps(entry), encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "state")
        return self.git("rev-parse", "HEAD")

    def stored(self, commit, now=NOW):
        """The source's run result, exactly as the Daily dispatcher stores it."""
        def admit(_root, pinned, db):
            return admission.run(self.repo, pinned, db, fetch_run=actions, now=now)
        entry = pipeline._japan_admission(admit_links=admit, resolve_commit=lambda: commit)
        with mock.patch.object(pipeline, "_governed_admissions", return_value={FAMILY: entry}), \
                mock.patch.object(pipeline, "DB_PATH", self.db), \
                mock.patch.dict(os.environ, {"JAPAN_MOD_OFFICIAL_LINKS_ENABLED": "true"}):
            (result,) = pipeline.run_governed_manual_sources([FAMILY], 1, REGISTRY, [])
        self.assertNotIn(SECRET, result.error_detail)
        self.assertNotIn("http", result.error_detail)
        return result

    def note(self, result):
        return gp.run_reading(result.status, result.error_detail, governed=True,
                              new=result.new_documents)["note"]


class StoredCount(Case):
    UNKNOWN = "How many listed items IPR could not retrieve is not known from this run."

    def test_a_partial_collection_counts_this_source_only(self):
        result = self.stored(self.collect(PARTIAL))
        self.assertEqual((result.status, result.new_documents, result.error_detail), (
            st.OK, 1, "not_retrieved: 17 blocked, newest 2026-12-17, 1 other, as of 2026-12-18"))
        self.assertTrue(self.note(result).endswith(
            "As of the collection for 18 December 2026, 17 listed items, the newest dated "
            "17 December 2026, had not been collected because the publisher's site blocks "
            "automated access to them. The site puts its web pages behind a challenge that IPR "
            "does not try to pass, so IPR does not request them. "
            "1 more was not collected for another reason."))

    def test_the_text_is_true_of_a_page_never_requested_and_of_a_refused_pdf(self):
        """The collector gives both the same code, and sends a request only for the PDF."""
        from scraper.sources import jp_mod
        adapter, asked = jp_mod.JPModAdapter(SimpleNamespace(slug=FAMILY), session=object()), []

        def refuse(url):
            asked.append(url)
            return SimpleNamespace(status_code=403, headers={})

        page, pdf = (HOST + "/j/press/news/2026/12/17a" + end for end in (".html", ".pdf"))
        with mock.patch.object(adapter, "_get", side_effect=refuse):
            reasons = [adapter.fetch(jp_mod.CandidateReference(url, FAMILY)).status
                       for url in (page, pdf)]
        self.assertEqual((reasons, asked), ([gate.BLOCKED] * 2, [pdf]))
        note = self.note(self.stored(self.collect([gap(1, "2026-12-17")])))
        self.assertIn("1 listed item, dated 17 December 2026, had not been collected because "
                      "the publisher's site blocks automated access to it.", note)
        self.assertNotRegex(note, r"refus|requests? for")

    def test_a_quiet_day_keeps_its_status_and_still_gives_the_count(self):
        commit = self.collect(PARTIAL)
        self.stored(commit)
        result = self.stored(commit)
        self.assertEqual((result.status, result.duplicates), (st.OK_ALL_DUPLICATES, 1))
        reading = gp.run_reading(result.status, result.error_detail, governed=True)
        self.assertEqual((reading["label"], reading["held"]), ("Nothing new", 0))
        self.assertIn("17 listed items, the newest dated 17 December 2026", reading["note"])

    def test_a_fully_read_listing_is_a_measured_zero(self):
        result = self.stored(self.collect([]))
        self.assertEqual(result.error_detail, "not_retrieved: 0 blocked, 0 other, as of 2026-12-18")
        self.assertIn("the collector recorded no listed item that it could not retrieve",
                      self.note(result))

    def test_an_old_ledger_says_that_it_is_old(self):
        commit = self.collect(PARTIAL)
        # A scheduled run finished 17.5 hours after its slot on 15 December.
        late = datetime(2026, 12, 20, 16, 10, tzinfo=timezone.utc)
        self.assertNotIn("stale", self.stored(commit, late).error_detail)
        old = self.stored(commit, datetime(2026, 12, 21, 18, 0, tzinfo=timezone.utc))
        self.assertTrue(old.error_detail.endswith("as of 2026-12-18, stale"))
        self.assertEqual(old.status, st.OK_ALL_DUPLICATES)
        self.assertIn("As of the collection for 18 December 2026", self.note(old))
        self.assertIn("A later collection was expected, so this may be out of date.",
                      self.note(old))

    def test_a_missing_or_malformed_ledger_is_unknown_and_never_zero(self):
        cases = {"no branch": None,
                 "no ledger": dict(ledger=False),
                 "not JSON": dict(ledger="{"),
                 "another state": dict(state_sha256_after="0" * 64)}
        for name, options in cases.items():
            with self.subTest(name):
                self.setUp()
                result = self.stored(options and self.collect(PARTIAL, **options))
                self.assertTrue(result.is_failure)
                self.assertTrue(result.error_detail.endswith("; not_retrieved: unknown"))
                self.assertIn(self.UNKNOWN, self.note(result))
                self.assertNotRegex(self.note(result), r"_|\b0\b")

    def test_a_count_that_cannot_be_checked_leaves_the_links_alone(self):
        for name, changed in {"totals disagree": dict(unretrieved_total=3),
                              "total missing": dict(outstanding_challenged=KeyError),
                              "bad date": dict(target_date="soon")}.items():
            with self.subTest(name):
                self.setUp()
                result = self.stored(self.collect(PARTIAL, **changed))
                self.assertEqual((result.status, result.new_documents, result.error_detail),
                                 (st.OK, 1, "not_retrieved: unknown"))
                self.assertIn(self.UNKNOWN, self.note(result))

    def test_a_count_that_fails_after_the_commit_never_reports_the_links_as_lost(self):
        commit = self.collect(PARTIAL)
        with mock.patch.object(admission, "not_retrieved",
                               side_effect=OSError(errno.ENOSPC, "No space left on device")), \
                self.assertLogs(admission.logger, "WARNING"):
            result = self.stored(commit)
        self.assertEqual((result.status, result.new_documents, result.error_detail),
                         (st.OK, 1, "not_retrieved: unknown"))
        with closing(sqlite3.connect(self.db)) as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM " + base.TABLE).fetchone(), (1,))

    def test_a_day_on_which_nothing_was_served_is_unknown(self):
        result = self.stored(self.collect(PARTIAL, result="access_challenged", health="degraded"))
        self.assertTrue(result.is_failure)
        self.assertTrue(result.error_detail.endswith("; not_retrieved: unknown"))
        self.assertIn(self.UNKNOWN, self.note(result))

    def test_the_declared_schedule_is_the_collectors(self):
        hour, minute = gate.COLLECTION_CRON_UTC.split(":")
        self.assertIn("- cron: '%d %d * * *'" % (int(minute), int(hour)),
                      (ROOT / ".github/workflows/japan_shadow.yml").read_text(encoding="utf-8"))


class ReadBack(unittest.TestCase):
    def test_other_sources_details_carry_no_count(self):
        for detail in (None, "", "signed_held: 7", "official_links: 2 new",
                       "held: not_retrieved_x", "collection fetch_failure (run 1-1, target "
                       "2026-12-08); signed_held: 26; official_links: 2 new"):
            with self.subTest(detail=detail):
                self.assertIsNone(gp.not_retrieved(detail))

    def test_a_form_the_page_does_not_know_is_unknown(self):
        for part in ("unknown", "", "many blocked", "7", "7 blocked", "-1 blocked, 0 other, as of "
                     "2026-12-18", "7 blocked, newest soon, 0 other, as of 2026-12-18"):
            with self.subTest(part=part):
                self.assertEqual(gp.not_retrieved("not_retrieved: " + part)["text"],
                                 StoredCount.UNKNOWN)

    def test_one_and_other_only_read_as_sentences(self):
        for part, words in (
                ("1 blocked, newest 2026-12-17, 2 other", "1 listed item, dated 17 December 2026, "
                 "had not been collected because the publisher's site blocks automated access "
                 "to it. The site puts its web pages behind a challenge that IPR does not try to pass, "
                 "so IPR does not request them. 2 more were not collected for other reasons."),
                ("3 blocked, 0 other", "3 listed items had not been collected because the "
                 "publisher's site blocks automated access to them. The site puts its web pages behind a "
                 "challenge that IPR does not try to pass, so IPR does not request them."),
                ("0 blocked, 1 other", "1 listed item was not collected. The collector recorded no "
                 "block by the site.")):
            with self.subTest(part=part):
                text = gp.not_retrieved("signed_held: 2; not_retrieved: %s, as of 2026-12-18" % part)
                self.assertTrue(text["text"].endswith(words), text["text"])

    def test_only_a_block_is_a_line_in_the_held_back_list(self):
        gaps = {slug: gp.not_retrieved("not_retrieved: " + part) for slug, part in (
            ("a", "4 blocked, 1 other, as of 2026-12-18"),
            ("b", "0 blocked, 1 other, as of 2026-12-18"), ("c", "unknown"))}
        self.assertEqual(gp.held_back_rows({"a": {"held": 2}}, [], (), gaps), [
            {"slug": "a", "count": 4, "kind": "blocked", "text": gaps["a"]["text"]},
            {"slug": "a", "count": 2, "kind": "release"}])


class RenderedPages(unittest.TestCase):
    """One build whose newest Japan MOD result carries the longest text."""

    DETAIL = "not_retrieved: 175 blocked, newest 2026-12-17, 12 other, as of 2026-12-18, stale"

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="japan-gaps-pages-")
        cls.addClassCleanup(tmp.cleanup)
        db, cls.out = Path(tmp.name) / "pages.db", Path(tmp.name) / "build"
        with read_only(str(ROOT / "pla_watch.db")) as source, closing(sqlite3.connect(db)) as con:
            source.backup(con)
            with con:
                # Written whether or not the newest tracked run reached this source.
                con.execute("DELETE FROM source_run_results WHERE source_slug=? AND "
                            "scrape_run_id=(SELECT MAX(id) FROM scrape_runs)", (FAMILY,))
                con.execute("INSERT INTO source_run_results (scrape_run_id, source_slug, desk_id, "
                            "status, error_detail) SELECT MAX(id), ?, 'japan', "
                            "'ok_all_duplicates', ? FROM scrape_runs", (FAMILY, cls.DETAIL))
        cls.db = db
        gp.build(cls.out, "Test Title", db, snapshot=gp.snapshot_from_corpus(db))

    def soup(self, route):
        from bs4 import BeautifulSoup
        return BeautifulSoup((self.out / route).read_text(encoding="utf-8"), "html.parser")

    @staticmethod
    def words(node):
        return re.sub(r"\s+", " ", node.get_text(" ")).strip()

    def test_coverage_the_source_page_and_the_desk_give_the_same_count(self):
        text = gp.not_retrieved(self.DETAIL)["text"]
        coverage = self.soup("coverage.html")
        self.assertIn(text, self.words(coverage.select_one("#run-source-" + FAMILY)))
        (row,) = coverage.select('[data-held-source="%s"]' % FAMILY)
        self.assertEqual((row["data-held-kind"], row["data-held-count"]), ("blocked", "175"))
        self.assertIn(text, self.words(row))
        self.assertIn("explanation. Items that a publisher's site blocks were never collected",
                      self.words(row.find_parent("section")))
        self.assertIn(text, self.words(self.soup("source/%s.html" % FAMILY)))
        self.assertIn(text, self.words(self.soup("desks.html").select_one(
            "#desk-japan [data-not-retrieved]")))
        self.assertEqual(self.words(self.soup("japan.html")).count(text), 1)

    def test_the_pages_keep_their_budget_and_their_release_guard(self):
        from scripts.guard_japan_official_reference_release import validate_japan_release_html
        from scripts.verify_frontend_delivery import html_css_cap, measure_page
        for route in ("japan.html", "coverage.html"):
            with self.subTest(route=route):
                self.assertLessEqual(measure_page(self.out / route, self.out)["html_css_bytes"],
                                     html_css_cap(route))
        self.assertEqual(validate_japan_release_html(
            (self.out / "japan.html").read_text(encoding="utf-8"), self.db), [])


if __name__ == "__main__":
    unittest.main()
