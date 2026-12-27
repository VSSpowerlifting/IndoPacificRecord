"""Public statements about the record that a reader checked and found untrue.

Each was published in December 2026: 4,400 removed China records that no page
mentioned, a changelog entry dated by the newest record, per-source history
called missing while the table held it, uncaptured text labelled as screened,
and a desk counted as adding records weeks after its last one. Every count and
date here is read from the database the page was built from.
"""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from tests.test_desk_availability import record
from tests.test_desk_rollout_contract import REPO_ROOT, TRACKED_DB, DeskCase
from tests.test_reader_truth import text_of

sys.path.insert(0, str(REPO_ROOT / "site" / "preview"))
import generate_preview as gp                                    # noqa: E402
from core.desk_availability import PUBLISHING, desk_availability  # noqa: E402
from core.desk_registry import REGISTRY_PATH, RegistryError, load_registry  # noqa: E402
from core.viewmodel import PublicView                            # noqa: E402


class Removals(unittest.TestCase):
    """The record of removals, read from its own table."""

    def con(self, rows):
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        con.executescript("CREATE TABLE sources (slug TEXT, desk_id TEXT, display_name TEXT);"
                          "CREATE TABLE retired_article_urls (source_slug TEXT, retired_at TEXT);"
                          "INSERT INTO sources VALUES ('a','china','A Daily'),('b','china','B');")
        con.executemany("INSERT INTO retired_article_urls VALUES (?,?)", rows)
        return con

    def test_each_day_is_one_removal_with_its_own_counts(self):
        with closing(self.con([("a", "2026-10-16 01:00:00")] * 1200
                              + [("b", "2026-10-16 02:00:00")] * 2
                              + [("a", "2026-11-02 00:00:00")])) as con:
            later, first = gp.record_removals(con)
        self.assertEqual((first["date"], first["total"]), ("2026-10-16", 1202))
        self.assertEqual(
            gp.removal_text(first),
            "On 16 October 2026 IPR removed 1,202 China Desk records from its archive: "
            "1,200 from A Daily and 2 from B. Their record pages are gone, and their "
            "addresses are not collected again.")
        self.assertEqual(
            gp.removal_text(later),
            "On 2 November 2026 IPR removed 1 China Desk record from its archive: 1 from "
            "A Daily. Its record page is gone, and its address is not collected again.")

    def test_no_removal_is_claimed_without_one(self):
        with closing(self.con([])) as con:
            self.assertEqual(gp.record_removals(con), [])
            con.execute("DROP TABLE retired_article_urls")
            self.assertEqual(gp.record_removals(con), [])


class SourceHistory(unittest.TestCase):
    def text(self, **kept):
        return gp.source_history_text({"source_results_since": None,
                                       "target_dates_since": None, **kept})

    def test_the_history_is_stated_as_far_as_it_is_kept(self):
        self.assertIn("no per-source result", self.text())
        kept = self.text(source_results_since="2026-08-14")
        self.assertIn("kept for runs since 14 August 2026. Earlier runs kept none.", kept)
        self.assertIn("No result names the day the collection was for", kept)
        self.assertIn("Since 18 November 2026 some results also name the day",
                      self.text(source_results_since="2026-08-14",
                                target_dates_since="2026-11-18"))


    def test_only_a_date_that_was_sought_starts_the_target_history(self):
        with closing(sqlite3.connect(":memory:")) as con:
            con.row_factory = sqlite3.Row
            con.executescript(
                "CREATE TABLE scrape_runs (id INTEGER, started_at TEXT);"
                "CREATE TABLE source_run_results (scrape_run_id INTEGER, error_detail TEXT);"
                "INSERT INTO scrape_runs VALUES (1,'2026-05-08 01:00:00'),(2,'2026-08-14 01:00:00'),"
                " (3,'2026-11-01 01:00:00'),(4,'2026-11-18 01:00:00');"
                "INSERT INTO source_run_results VALUES (2,NULL),"
                " (3,'collection stale: last healthy target 2026-10-30'),"
                " (4,'collection access_challenged (run 1-1, target 2026-11-17)');")
            self.assertEqual(gp.source_result_history(con),
                             {"since": "2026-08-14", "targets_since": "2026-11-18"})


class MissedDays(unittest.TestCase):
    DAYS = ["2026-07-01", "2026-07-02", "2026-07-06", "2026-07-08"]

    def test_every_missed_day_is_counted_and_the_longest_gap_named(self):
        self.assertEqual(
            gp.missed_days_text(self.DAYS),
            "4 UTC days between 1 July 2026 and 8 July 2026 have no recorded daily run. "
            "The longest gap is 3 July 2026 to 5 July 2026, 3 days.")
        self.assertEqual(gp.missed_days_text(["2026-07-01", "2026-07-02"]), "")
        self.assertEqual(gp.china_gap_limit([], ["2026-07-01", "2026-07-02"]), [])

    def test_a_record_dated_inside_the_gap_withdraws_the_empty_claim(self):
        empty = "No China Desk record carries a date inside it."
        self.assertIn(empty, gp.china_gap_limit([], self.DAYS)[0])
        inside = {"desk_id": "china", "published_date": "2026-07-04"}
        self.assertNotIn(empty, gp.china_gap_limit([inside], self.DAYS)[0])


class AddsRecords(unittest.TestCase):
    """Whether a desk is collected, and whether new items become records."""

    def registry(self, slug, value):
        data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        next(d for d in data["desks"] if d["slug"] == slug)["new_items_become_records"] = value
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "registry.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            return load_registry(path)

    def test_only_a_collecting_desk_may_say_it_and_only_as_a_boolean(self):
        self.assertFalse(self.registry("korea", False).get("korea").adds_archive_records)
        self.assertTrue(self.registry("singapore", True).get("singapore").adds_archive_records)
        for slug, value in (("korea", "no"), ("japan", False), ("japan", True)):
            with self.subTest(desk=slug, value=value), self.assertRaises(RegistryError):
                self.registry(slug, value)

    def test_the_state_follows_what_new_items_become(self):
        desks = PublicView(TRACKED_DB).desk_directory()
        rows = [record(kind, slug, "2026-12-17", slug + kind)
                for slug in ("singapore", "korea", "japan")
                for kind in ("archive_record", "official_link")]
        held = desks.with_availability(desk_availability(rows, [d.slug for d in desks]))
        self.assertEqual(held.get("singapore").state, PUBLISHING)
        # Records it already holds are not what it publishes now.
        self.assertEqual(held.get("singapore").status_label, "Publishing official links")
        self.assertTrue(held.get("singapore").is_collecting)
        self.assertEqual(held.get("korea").state, "live")
        self.assertEqual(held.adding_records_count, held.collecting_count - 1)


class RenderedPages(DeskCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.data = gp.load_corpus(TRACKED_DB)

    def text(self, name):
        return text_of(self.page(name))

    def test_the_removal_is_on_the_desk_the_guide_and_the_changelog(self):
        with self.db() as con:
            rows = con.execute("SELECT source_slug, COUNT(*) FROM retired_article_urls "
                               "WHERE retired_at LIKE '2026-10-16%' GROUP BY 1").fetchall()
        self.assertEqual(sum(n for _slug, n in rows), 4400)
        china, guide = self.text("china.html"), self.text("corpus-guide.html")
        total = "On 16 October 2026 IPR removed {:,} China Desk records".format(
            sum(n for _slug, n in rows))
        self.assertIn(total, china)
        self.assertEqual(guide.count(total), 2)
        self.assertIn("Records removed — 2026-10-16", guide)
        for _slug, n in rows:
            self.assertIn("{:,} from ".format(n), china)
        for page in (china, guide):
            self.assertIn("addresses are not collected again", page)
            # Records of those weeks were also added afterwards.
            self.assertNotIn("only the records that were kept", page)
        # A later removal elsewhere has its own sentence, so these name the day.
        self.assertNotIn("On 16 October 2026 IPR removed", self.text("korea.html"))
        # Wherever a count could be read as everything IPR ever stored.
        self.assertIn('id="removed-records"', self.page("corpus-guide.html"))
        weeks = sorted(p.name for p in self.out.glob("week-*.html"))
        old, new = ([w for w in weeks if (w[5:15] <= "2026-10-16") is kept]
                    for kept in (True, False))
        self.assertTrue(old and new)
        for name in ["corpus.html", "archive.html"] + old:
            with self.subTest(page=name):
                self.assertIn("do not include the 4,400 China Desk records that IPR removed "
                              "on 16 October 2026", self.text(name))
        for name in new + ["source/mod_china.html"]:
            with self.subTest(page=name):
                self.assertNotIn("that IPR removed on 16 October 2026", self.text(name))
        for slug, n in rows:
            self.assertIn("not including {:,} that IPR removed on 16 October 2026".format(n),
                          self.text("source/%s.html" % slug))

    def test_every_missing_record_id_is_a_removal_the_changelog_gives(self):
        with self.db() as con:
            held = {i for i, in con.execute("SELECT id FROM articles")}
            removed = {i for i, in con.execute("SELECT original_article_id FROM retired_article_urls")}
        # As far as the record went when this was written.
        missing = set(range(1, 7793)) - held - removed
        self.assertEqual(missing, {63, 65, 66, 67, 92, 93})
        self.assertIn("Duplicate copies removed — 2026-05-10 Six PLA Daily records were removed",
                      self.text("corpus-guide.html"))

    def test_the_first_changelog_entry_keeps_its_own_date(self):
        guide = self.text("corpus-guide.html")
        self.assertIn("Initial documented snapshot — 2026-08-26", guide)
        self.assertNotIn("Initial documented snapshot — " + self.data["corpus"][0]["published_date"],
                         guide)
        self.assertNotIn("the change is recorded in the changelog", guide)
        stats = gp.corpus_guide_stats(self.data["corpus"], self.data["run_days"],
                                      self.data["removals"], self.data["source_results"])
        self.assertEqual([e["date"] for e in gp.changelog_entries(stats)][-3:],
                         ["2026-10-16", "2026-08-26", "2026-05-10"])

    def test_the_guide_dates_the_per_source_history(self):
        with self.db() as con:
            since, = con.execute(
                "SELECT MIN(substr(r.started_at,1,10)) FROM source_run_results x "
                "JOIN scrape_runs r ON r.id=x.scrape_run_id").fetchone()
        guide = self.text("corpus-guide.html")
        self.assertIn("Per-source results are kept for runs since %s." % gp.reader_date(since),
                      guide)
        for false in ("does not preserve historical per-source outcomes",
                      "does not preserve which publication dates were sought",
                      "no historical source-level outcome",
                      "Some days have no collection", "nothing was collected"):
            self.assertNotIn(false, guide)
        # The pages that count run days said the same.
        for name in ["corpus.html", "archive.html"] + sorted(
                p.name for p in self.out.glob("week-*.html")):
            with self.subTest(page=name):
                page = self.text(name)
                self.assertIn("A run date does not show which sources were reached", page)
                self.assertNotIn("run log does not record", page)
                self.assertNotIn("do not preserve target publication dates", page)

    def test_a_record_with_no_captured_text_is_never_called_screened(self):
        with self.db() as con:
            blank = dict(con.execute(
                "SELECT a.id, a.passed_relevance FROM articles a JOIN sources s ON s.id=a.source_id WHERE "
                "s.desk_id='china' AND a.analyzed_at IS NULL AND a.text_original IS NOT NULL "
                "AND TRIM(a.text_original, ' ' || char(9, 10, 13))=''").fetchall())
        states = {r["id"]: r for r in self.data["corpus"]}
        self.assertEqual({i for i, r in states.items() if r["state"] == "no_text"}, set(blank))
        # Those the stored screen result had labelled, while there are any.
        screened = [i for i, passed in blank.items() if passed == 0]
        for i in screened:
            with self.subTest(record=i):
                page = self.text(states[i]["record_path"])
                self.assertIn("Text not captured", page)
                self.assertNotIn("not selected for analysis", page.lower())
        withheld = [r for r in states.values() if r["text_original"] is None]
        self.assertTrue(withheld)
        self.assertNotIn("no_text", {r["state"] for r in withheld})

    def test_methodology_says_how_many_records_do_not_show_the_text(self):
        stats = gp.corpus_guide_stats(self.data["corpus"], self.data["run_days"])
        page = self.text("methodology.html")
        self.assertIn("Of {:,} records, {:,} do not reproduce it".format(
            stats["total"], stats["withheld_text"]), page)
        self.assertIn("and {:,} hold no captured text".format(stats["empty_text"]), page)
        self.assertIn("Most records do not show the original text.", page)
        # Counted on the built record pages, not by the formula the page uses.
        shown = linked = 0
        for r in self.data["corpus"]:
            html = self.page(r["record_path"])
            shown += '<div class="original-text"' in html
            linked += "Read the verbatim Korean original" in html
        self.assertTrue(shown and linked)
        self.assertIn("Records whose page shows the original text {:,}".format(shown), page)
        self.assertIn("Records that link to the original text on its own page here {:,}".format(
            linked), page)
        self.assertNotIn("and what the original text was", page)

    def test_methodology_dates_claim_no_more_than_they_record(self):
        page = self.text("methodology.html")
        for false in ("Collection runs daily", "everything finished", "reached its final step",
                      "fails part-way never records one"):
            self.assertNotIn(false, page)
        self.assertIn("some days have no run", page)
        self.assertIn("A run in which some sources failed still records one", page)

    def test_the_china_desk_counts_every_missed_day(self):
        page = self.page("china.html")
        self.assertIn(gp.missed_days_text(self.data["run_days"]), text_of(page))
        self.assertIn('href="coverage.html#collection-gaps"', page)
        self.assertIn('id="collection-gaps"', self.page("coverage.html"))
        self.assertNotIn("Collecting daily", text_of(page))
        self.assertIn("Known collection interruption, July 2026", text_of(page))
        self.assertIn("Every day with no run", text_of(page))
        self.assertIn(gp.missed_days_text(self.data["run_days"]), self.text("corpus-guide.html"))

    def test_singapores_newest_releases_are_links_not_records(self):
        rows = json.loads(self.page("archive-research-index.json"))["records"]
        newest = {kind: max(r["date"] for r in rows if r["desks"] == ["singapore"]
                            and r["record_type"] == kind)
                  for kind in ("archive_record", "official_link")}
        # If new releases become records again, the registry flag must change.
        self.assertGreater(newest["official_link"], newest["archive_record"])

    def test_singapores_held_records_stay_counted(self):
        held = sum(r["desk_id"] == "singapore" for r in self.data["corpus"])
        self.assertGreaterEqual(held, 102)
        page = self.text("singapore.html")
        self.assertIn("Publishing official links and machine explanations", page)
        self.assertNotIn("Live — collecting", page)
        self.assertIn("a collection gap or releases published only as official links", page)
        self.assertNotIn("releases published only as official links", self.text("korea.html"))
        self.assertIn(str(held), page)
        self.assertIn("%d archive records" % held, self.text("coverage.html"))
        adding = sum(d.adds_archive_records for d in load_registry())
        self.assertIn("%d add archive records" % adding, self.text("methodology.html"))

    def test_the_fixed_indonesia_lists_are_dated_and_no_checkpoint_is_pending(self):
        desk = load_registry().get("indonesia")
        stated = " ".join(desk.limits + [desk.status_explanation]
                          + [body for _head, body in desk.research["blockers"]])
        self.assertIn("fixed lists dated October 12, 2026", self.text("indonesia.html"))
        self.assertNotIn("checkpoint", stated)
        self.assertNotIn("Day 7", stated)
        self.assertNotIn("Day 7/14/30", self.text("indonesia.html"))
        self.assertNotIn("checkpoint", self.text("indonesia.html"))
        with self.db() as con:
            admitted = {u.rstrip("/") for u, in con.execute(
                "SELECT canonical_official_url FROM regional_official_source_links "
                "WHERE source_family='id_kemhan_news'")}
        # The fifteen fixed links were admitted as well, so the two lists overlap.
        fixed = [row["url"].rstrip("/") for row in json.loads(
            (REPO_ROOT / "research" / "indonesia_official_source_links.json").read_text(
                encoding="utf-8"))["references"]]
        self.assertEqual((len(fixed), set(fixed) - admitted), (15, set()))
        self.assertIn("The fifteen are also among the Berita links admitted since", stated)
        self.assertNotIn("formal status is still shadow", self.text("japan.html"))

    def test_nothing_new_is_said_only_of_the_dates_checked(self):
        label, note = gp.STATUS_PROSE["ok_all_duplicates"]
        self.assertEqual(label, "Nothing new")
        self.assertIn("for the dates it checked", note)
        # An item that fails the filter is stored, and run_reading then counts it.
        self.assertNotIn("topic filter", note)
        self.assertNotIn("everything it offered", self.text("coverage.html"))


if __name__ == "__main__":
    unittest.main()
