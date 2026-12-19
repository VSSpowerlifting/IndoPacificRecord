"""What the site says about its own record, compared with the data behind it.

Every statement below was once published and false: a source described as not
collected while it was collected daily, a link that opened an Archive view
holding none of the items it named, one record carrying two processing labels,
a stale collection described as documents that "could not be fetched", and days
called empty on which other collectors had published. Each test reads the page a
build writes and the database or projection it was built from.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import sys
import unittest
from collections import Counter
from datetime import date, timedelta
from urllib.parse import parse_qs, urlsplit

from tests.test_desk_rollout_contract import REPO_ROOT, TRACKED_DB, DeskCase

sys.path.insert(0, str(REPO_ROOT / "site" / "preview"))
import generate_preview as gp                                    # noqa: E402
from core import official_link_index as oli                       # noqa: E402
from core.desk_registry import load_registry                     # noqa: E402
from core.korea_corpus_bridge import ENGLISH_STATUS_LABELS       # noqa: E402
from core.viewmodel import PublicView                            # noqa: E402
from scripts.reconcile_db import read_only                       # noqa: E402


def text_of(markup):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(markup, "html.parser")
    return re.sub(r"\s+", " ", soup.get_text(" ")).strip()


class RunReading(unittest.TestCase):
    """The reader's words for one source's result, from its stored result only."""

    STALE = ("collection stale: last healthy target 2026-12-09 "
             "(latest run 48503239064-1); expected slot 2026-12-17; signed_held: 1")

    def test_a_stale_collection_is_not_called_an_unfetched_document(self):
        reading = gp.run_reading("fetch_failure", self.STALE, governed=True)
        self.assertEqual(reading["label"], "Collection not current")
        self.assertIn("9 December 2026", reading["note"])
        self.assertIn("17 December 2026", reading["note"])
        self.assertEqual(reading["held"], 1)
        for claim in ("could not be fetched", "listing was reached", "signed_held",
                      "48503239064"):
            self.assertNotIn(claim, reading["note"])

    def test_a_collection_with_no_healthy_run_invents_no_date(self):
        reading = gp.run_reading(
            "fetch_failure", "collection stale: last healthy target none "
            "(latest run none); expected slot 2026-12-17", governed=True)
        self.assertIn("No healthy collection is on record", reading["note"])
        self.assertIn("17 December 2026", reading["note"])

    def test_a_quiet_governed_source_is_not_credited_with_reading_a_listing(self):
        """The genuine no-news day: nothing new, and nothing more is claimed."""
        for status in ("ok", "ok_all_duplicates", "ok_no_publications"):
            with self.subTest(status=status):
                note = gp.run_reading(status, None, governed=True)["note"]
                self.assertNotIn("Reached the listing", note)
                self.assertNotIn("healthy", note)
                self.assertIn("its own collector", note)
        self.assertEqual(gp.run_reading("ok_all_duplicates", None, governed=False)["note"],
                         gp.STATUS_PROSE["ok_all_duplicates"][1])

    def test_a_publishers_refusal_keeps_its_own_words_and_its_date(self):
        reading = gp.run_reading(
            "access_challenged",
            "collection access_challenged (run 50101518152-1, target 2026-12-17)",
            governed=True)
        self.assertEqual(reading["label"], gp.STATUS_PROSE["access_challenged"][0])
        self.assertIn(gp.STATUS_PROSE["access_challenged"][1], reading["note"])
        self.assertIn("17 December 2026", reading["note"])

    def test_every_stored_governed_failure_reads_as_plain_words(self):
        """No code, run number or lane name from the operator's record."""
        with read_only(str(TRACKED_DB)) as con:
            rows = [tuple(r) for r in con.execute(
                "SELECT DISTINCT r.status, r.error_detail FROM source_run_results r "
                "JOIN sources s ON s.slug=r.source_slug WHERE s.access_method='manual' "
                "AND r.error_detail IS NOT NULL AND r.is_failure=1")]
        self.assertTrue(rows)
        for status, detail in rows:
            with self.subTest(detail=detail):
                note = gp.run_reading(status, detail, governed=True)["note"]
                self.assertTrue(note.strip())
                self.assertNotRegex(note, r"_|\brun \d|\d{6,}|vietnam_|OperationalError")

    OWN = "This source has its own collector"

    #: Stored status and detail, then the exact label and note a reader gets.
    #: Written out so the test does not repeat the code it checks.
    STORED = (
        ("ok", None, "Collected",
         OWN + ", which passed new items to this run."),
        ("ok_no_publications",
         "private bridge: 66 settled, 11 duplicate, 3 published not delivered "
         "(owner-withheld or deferred)", "Nothing new",
         OWN + ", which passed nothing new to this run. Releases it holds but "
         "has not passed on are not counted here. 3 finished machine explanations were "
         "not passed on: they are withheld or wait for a later run."),
        # The refusal its collector met is named, not the run's own status.
        ("listing_failure", "vpcp_bibliographic_metadata: vpcp_bibliographic_metadata: "
         "listing_or_access_failed; vietnam_daily_handoff: collection auth_failure (run 1-1, "
         "target 2026-12-07); private bridge: 41 settled, 1 duplicate", "Access refused",
         gp.STATUS_PROSE["auth_failure"][1] + " Recorded for the collection of 7 December 2026."),
        ("ok_no_publications",
         "vietnam_daily_handoff: private bridge: 2 held_review, 35 settled", "Nothing new",
         OWN + ", which passed nothing new to this run. Releases it holds but "
         "has not passed on are not counted here. 2 releases it processed are held back."),
        # Held by this run's checks: not a topic judgment.
        ("ok_all_filtered", "held: daily_source_stale", "Held by checks",
         OWN + ". Nothing new from it was added by this run. IPR's checks held "
         "some of what arrived."),
        ("ok_all_filtered", "vpcp_bibliographic_metadata: held: 1_records_held; "
         "vietnam_daily_handoff: private bridge: 1 held_review, 35 settled, 1 duplicate",
         "Held by checks",
         OWN + ". Nothing new from it was added by this run. IPR's checks held "
         "some of what arrived. 1 release it processed is held back."),
        # The topic filter, in both stored forms.
        ("ok_all_filtered", "vietnam_daily_handoff: held: collection_all_filtered; "
         "private bridge: 42 settled, 1 duplicate", "Nothing relevant",
         OWN + ". Nothing new from it was added by this run. Its collector found "
         "nothing new that met the topic filter."),
        ("ok_all_filtered", "vpcp_bibliographic_metadata: 3 first seen outside the subject index",
         "Nothing relevant",
         OWN + ". Nothing new from it was added by this run. Its collector found "
         "nothing new that met the topic filter."),
        # The separate official-link step.
        ("ok_all_filtered", "official_links: 1 held (source_version_changed)", "Held by checks",
         OWN + ". Nothing new from it was added by this run. 1 official link is "
         "withdrawn because its release changed after it was listed here."),
        # The machine-explanation step is switched off; only the links failed.
        ("adapter_error", "owner public switch is off; official_links: mac_bad",
         "Links not updated",
         OWN + ". Machine explanations are switched off for it. Its official links "
         "were not updated by this run, so newer links may be missing here."),
        ("fetch_failure", "vietnam_daily_handoff: signed handoff not refreshed since "
         "2026-12-09T20:40Z (run 1-1); official_links: 2 new", "Nothing newer delivered",
         "The newest results available for this source were prepared on 9 December "
         "2026. Nothing newer was delivered to this run."),
        ("ok", "private bridge: 66 settled; official_links: 20 new, 1 held (a), 1 held (b)",
         "Collected",
         OWN + ", which passed new items to this run. 2 official links did not "
         "pass this run's checks and were not added."),
        ("ok", "official_links: 22 new", "Collected",
         OWN + ", which passed new items to this run."),
        ("fetch_failure", "official_links: no signed envelope delivered this run",
         "Links not updated",
         OWN + ". Its official links were not updated by this run, so newer links "
         "may be missing here."),
        ("adapter_error", "signed_held: 4; official_links: link_admission_interrupted",
         "Links not updated",
         OWN + ". Its official links were not updated by this run, so newer links "
         "may be missing here."),
        # A link failure never hides what went wrong with the rest.
        ("fetch_failure", "no signed envelope delivered this run; "
         "official_links: no signed envelope delivered this run", "Nothing delivered",
         "Nothing was delivered to this run for this source. That says nothing "
         "about what the publisher released. Its official links were not updated "
         "by this run, so newer links may be missing here."),
        ("fetch_failure", "evidence_page_changed; official_links: refused_envelope",
         "Could not retrieve documents",
         OWN + ", and this run could not confirm a complete result from it. Its "
         "official links were not updated by this run, so newer links may be "
         "missing here."),
        ("fetch_failure", "collection fetch_failure (run 1-1, target 2026-12-08); "
         "official_links: 2 new", "Could not retrieve documents",
         OWN + ", and this run could not confirm a complete result from it. "
         "Recorded for the collection of 8 December 2026."),
    )

    def test_each_stored_form_has_its_own_words(self):
        for status, detail, label, note in self.STORED:
            with self.subTest(status=status, detail=detail):
                reading = gp.run_reading(status, detail, governed=True)
                self.assertEqual((reading["label"], reading["note"]), (label, note))

    def test_a_failed_run_that_added_something_never_says_it_added_nothing(self):
        for status in sorted(gp.collection_status.FAILURE_STATUSES):
            for detail in ("vietnam_daily_handoff: vietnam_handoff_link_owner_withheld",
                           "daily_intake: JSONDecodeError; official_links: 2 new",
                           "no signed envelope delivered this run; official_links: 2 new",
                           "vietnam_daily_handoff: signed handoff (run 1-1) carried no report "
                           "for this family",
                           "signed handoff not refreshed since 2026-12-09T20:40Z (run 1-1)",
                           self.STALE):
                with self.subTest(status=status, detail=detail):
                    reading = gp.run_reading(status, detail, governed=True, new=2)
                    self.assertNotRegex(reading["label"] + reading["note"],
                                        "added nothing|Nothing delivered|Nothing was delivered|"
                                        "Nothing was collected|Nothing from it|rolled back|"
                                        "No partial content|empty result|"
                                        "did not report on this source|too old")
        self.assertEqual(gp.run_reading(
            "adapter_error", "daily_intake: JSONDecodeError; official_links: 1 new",
            governed=True, new=1), {"label": "Partly delivered", "held": 0, "note":
            "1 new item from this source was added by this run. Another part of its results "
            "was not delivered or could not be accepted, so something may be missing here."})

    def test_a_partly_failed_run_keeps_what_is_known_about_the_failure(self):
        refused = "The publisher's site refused its collector."
        for status, detail, label, has, lacks in (
                ("fetch_failure", "vietnam_daily_handoff: signed handoff not refreshed since "
                 "2026-12-09T20:40Z (run 1-1); official_links: 2 new",
                 "Nothing newer delivered", "prepared on 9 December 2026", "Another part"),
                ("auth_failure", "collection auth_failure (run 1-1, target 2026-12-08); "
                 "official_links: 2 new", "Partly delivered", refused, "Nothing was"),
                ("access_challenged", "official_links: 2 new", "Partly delivered", refused, "Nothing was"),
                ("disallowed_redirect", "collection disallowed_redirect (run 1-1, target "
                 "2026-12-08); official_links: 2 new", "Partly delivered", "Another part", "refused its"),
                ("adapter_error", "signed_held: 4; official_links: link_admission_interrupted",
                 "Links not updated", "links may be missing", "Another part")):
            with self.subTest(status=status, detail=detail):
                reading = gp.run_reading(status, detail, governed=True, new=2)
                self.assertEqual(reading["label"], label)
                self.assertIn(has, reading["note"])
                self.assertNotIn(lacks, reading["note"])

    def test_a_directly_collected_source_keeps_the_topic_filter_wording(self):
        self.assertEqual(gp.run_reading("ok_all_filtered", None, governed=False), {
            "label": "Nothing added",
            "note": "Collected fine; nothing met the topic filter.", "held": 0})

    def test_the_run_the_site_describes_now(self):
        """Run 239 as stored, worded for its readers."""
        own = self.OWN
        repeated = own + (". Everything it passed to this run was already here. Releases "
                          "it holds but has not passed on are not counted here.")
        for status, detail, label, note, held in (
                ("ok_all_duplicates", "signed_held: 26", "Nothing new", repeated, 26),
                ("ok_all_duplicates", "signed_held: 4", "Nothing new", repeated, 4),
                ("fetch_failure", self.STALE, "Collection not current",
                 "This source's own collector last completed a healthy collection for "
                 "9 December 2026. One was expected for 17 December 2026. Anything "
                 "published since may be missing here.", 1)):
            with self.subTest(detail=detail):
                self.assertEqual(gp.run_reading(status, detail, governed=True),
                                 {"label": label, "note": note, "held": held})

    def test_held_counts_are_read_only_from_the_closed_form(self):
        for detail, count in ((None, 0), ("signed_held: 7", 7),
                              ("collection fetch_failure (run 1-1, target 2026-12-08); "
                               "signed_held: 26", 26),
                              ("1_records_held", 0), ("held: signed_held_x", 0)):
            with self.subTest(detail=detail):
                self.assertEqual(gp.run_reading("ok", detail, governed=True)["held"], count)


class MissedRuns(unittest.TestCase):
    def test_single_days_are_reported_apart_from_longer_gaps(self):
        days = ["2026-07-16", "2026-07-25", "2026-07-27", "2026-07-28"]
        self.assertEqual(gp.missed_run_days(days), {
            "spans": [{"from": "2026-07-17", "to": "2026-07-24", "days": 8}],
            "singles": ["2026-07-26"]})

    def test_replay_and_order_change_nothing(self):
        days = ["2026-07-25", "2026-07-16", "2026-07-27", "2026-07-16"]
        self.assertEqual(gp.missed_run_days(days), gp.missed_run_days(sorted(set(days))))

    def test_unbroken_days_report_nothing(self):
        self.assertEqual(gp.missed_run_days(["2026-07-16", "2026-07-17"]),
                         {"spans": [], "singles": []})


class StateVocabulary(unittest.TestCase):
    def test_every_ledger_state_has_its_own_processing_state(self):
        for code, label in ENGLISH_STATUS_LABELS.items():
            with self.subTest(state=code):
                self.assertEqual(gp.STATE_LABELS["english_" + code], label)
                self.assertIn("english_" + code, gp.CITATION_PROCESSING_NOTES)

    def test_an_empty_korean_state_is_not_offered(self):
        offered = {s["code"] for s in gp.corpus_state_counts([{"state": "analyzed"}])}
        self.assertEqual(offered, {"analyzed", "not_selected", "awaiting_screening",
                                   "analysis_incomplete"})


    def test_a_record_no_machine_is_waiting_for_is_not_called_waiting(self):
        for state, text, processing, expected in (
                ("awaiting_screening", "text", "paused", "Processing stopped"),
                ("awaiting_screening", "text", "terminal", "Processing stopped"),
                ("analysis_incomplete", "text", "paused", "Processing stopped"),
                ("awaiting_screening", " \n", None, "Text not captured"),
                ("awaiting_screening", "", "retriable", "Text not captured"),
                # Text IPR withholds is None. It was captured.
                ("awaiting_screening", None, None, "Awaiting screening"),
                ("awaiting_screening", "text", "retriable", "Awaiting screening"),
                ("not_selected", "", "paused", "Not selected for analysis"),
                ("analyzed", "text", "paused", "Analyzed")):
            with self.subTest(state=state, text=text, processing=processing):
                self.assertEqual(gp.STATE_LABELS[gp.unfinished_state(
                    {"state": state, "text_original": text,
                     "processing_state": processing})], expected)

    def test_held_back_rows_count_stuck_records_and_unexplained_links(self):
        corpus = [{"state": s, "source_slug": "a"} for s in
                  ("no_text", "no_text", "stopped", "analyzed", "awaiting_screening")]
        self.assertEqual(gp.held_back_rows(
            {"b": {"held": 7}, "c": {"held": 0}}, corpus, {"d": 22, "e": 0}), [
                {"slug": "d", "count": 22, "kind": "link"},
                {"slug": "b", "count": 7, "kind": "release"},
                {"slug": "a", "count": 3, "kind": "stuck", "no_text": 2, "stopped": 1}])


class RenderedTruth(DeskCase):
    """One build of the tracked corpus, read against its own projection."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.records = json.loads((cls.out / "archive-research-index.json")
                                 .read_text("utf-8"))["records"]
        cls.index = json.loads((cls.out / "corpus-index.json").read_text("utf-8"))
        cls.data = gp.load_corpus(TRACKED_DB)

    def in_view(self, href):
        """How many items the Archive lists for an address, as browse.js decides."""
        q = {k: v[0] for k, v in parse_qs(urlsplit(html_lib.unescape(href)).query).items()}
        scope = q.pop("scope", "focus")
        focus = set(self.index["focus_ids"])
        corpus = {r["id"]: r for r in self.data["corpus"]}
        total = 0
        for r in self.records:
            number = int(r["id"][7:]) if r["id"].startswith("record:") else None
            if scope != "published" and (number is None or
                                         scope == "focus" and number not in focus):
                continue
            rec = corpus.get(number, {})
            fields = {"desk": q.get("desk") in r["desks"],
                      "record_type": q.get("record_type") == r["record_type"],
                      "source": q.get("source") == rec.get("source_slug"),
                      "status": q.get("status") == rec.get("state")}
            if all(fields[k] for k in q):
                total += 1
        return total

    # a ------------------------------------------------------------------
    def test_no_page_says_mindef_is_not_collected(self):
        mindef = [r for r in self.data["corpus"] if r["source_slug"] == "sg_mindef_releases"]
        self.assertTrue(mindef)
        newer = [r for r in self.records if r["desks"] == ["singapore"]
                 and r["record_type"] in ("official_link", "machine_explanation")]
        for rec in mindef:
            page = text_of(self.page(rec["record_path"]))
            with self.subTest(record=rec["id"]):
                self.assertNotIn("not currently collecting", page)
                self.assertNotIn("on this site at present", page)
                # A dated fact only: the site cannot vouch for what runs today.
                self.assertNotIn("collection continues", page)
                # The hold itself is unchanged: this record's text stays withheld.
                self.assertIn("title and text", page)
                self.assertIn("are not published", page)
                if newer:
                    self.assertIn("most recently one dated %s" % gp.reader_date(
                        max(r["date"] for r in newer)), page)
        for row in self.records:
            self.assertNotIn("on this site at present", row["processing"] + row["citation"])

    # b ------------------------------------------------------------------
    def test_a_desks_newest_item_is_the_one_home_and_desks_use(self):
        newest = {}
        for r in self.records:
            if r["record_type"] in ("archive_record", "official_link",
                                    "machine_explanation", "preserved_original") and r["date"]:
                for slug in r["desks"]:
                    newest[slug] = max(newest.get(slug, ""), r["date"])
        for desk in PublicView(TRACKED_DB).desk_directory():
            if desk.record_count is None:
                continue
            page = text_of(self.page(desk.route))
            with self.subTest(desk=desk.slug):
                self.assertIn("Newest published item %s" % newest[desk.slug], page)
                self.assertIn("Newest archive record %s" % desk.last_published, page)
                self.assertNotIn("Latest item", page)
                self.assertIn("Last successful collection %s" % desk.last_successful_run, page)
                self.assertIsNotNone(desk.last_successful_run)

    # c ------------------------------------------------------------------
    def test_every_desk_link_opens_a_view_holding_what_it_counts(self):
        checked = 0
        for entry in load_registry().public_entries:
            page = self.page(entry.route)
            for href, label in re.findall(r'<a[^>]*href="(archive\.html\?[^"]+)"[^>]*>(.*?)</a>',
                                          page, re.S):
                number = re.search(r"\d[\d,]*", text_of(label))
                with self.subTest(desk=entry.slug, link=text_of(label), href=href):
                    self.assertTrue(number, "a link that states no count")
                    self.assertEqual(self.in_view(href), int(number.group().replace(",", "")))
                    checked += 1
        self.assertGreater(checked, 8)

    def test_source_and_state_links_open_the_records_they_count(self):
        for source in self.index["sources"]:
            page = self.page("source/%s.html" % source["code"])
            href = re.search(r'href="\.\./(archive\.html\?[^"]+)"', page).group(1)
            with self.subTest(source=source["code"]):
                self.assertEqual(self.in_view(href), source["count"])
        archive = self.page("archive.html")
        for state in self.data["state_counts"]:
            link = re.search(r'href="(archive\.html\?[^"#]*status=%s[^"#]*)#' % state["code"],
                             archive)
            with self.subTest(state=state["code"]):
                # The filter offers no empty state, so such a link would open every record.
                self.assertEqual(bool(link), state["count"] > 0)
                if link:
                    self.assertEqual(self.in_view(link.group(1)), state["count"])

    def test_the_archives_first_list_says_what_it_leaves_out(self):
        note = re.search(r'<p class="focus-note">(.*?)</p>', self.page("archive.html"), re.S).group(1)
        self.assertIn("links to official pages", text_of(note).lower())
        self.assertIn("not in this list", text_of(note))
        total = int(re.search(r'href="archive\.html\?scope=published">\D*([\d,]+)', note)
                    .group(1).replace(",", ""))
        self.assertEqual(total, self.in_view("archive.html?scope=published"))
        self.assertEqual(total, len(self.records))

    # d ------------------------------------------------------------------
    def test_every_mindef_release_is_listed_by_month(self):
        rows = {r["source_url"]: r for r in self.records if "singapore" in r["desks"]
                and r["record_type"] in ("official_link", "machine_explanation")}
        self.assertTrue(rows)
        desk = self.page("singapore.html")
        self.assertEqual(desk.count('href="%s"' % oli.hub_route("singapore")), 1)
        listed = []
        for path in sorted((self.out / oli.month_dir("singapore")).glob("*.html")):
            page = path.read_text("utf-8")
            for item in re.findall(r"<li data-singapore-release=.*?</li>", page, re.S):
                url = re.search(r'href="(https://[^"]+)"', item).group(1)
                listed.append(html_lib.unescape(url))
                row = rows[listed[-1]]
                with self.subTest(url=url):
                    self.assertEqual(re.search(r'datetime="([^"]+)"', item).group(1), row["date"])
                    self.assertTrue(row["date"].startswith(path.stem))
                    self.assertIn("../record/" + row["ipr_url"].rsplit("/", 1)[1], item)
                    self.assertEqual("machine explanation" in item.lower()
                                     and "No machine explanation" not in item,
                                     row["record_type"] == "machine_explanation")
                    # A MINDEF address is an exact link value, never prose.
                    self.assertNotIn("mindef.gov.sg", text_of(item))
        self.assertEqual(sorted(listed), sorted(rows))

    # e ------------------------------------------------------------------
    def test_one_korean_record_has_one_label_everywhere(self):
        held = {r["id"]: r["korea_english_status"] for r in self.data["corpus"]
                if r.get("korea_english_state")}
        if not held:
            self.skipTest("no Korean record has an English state")
        labels = [s["label"] for s in self.index["states"]]
        compact = {row[0]: labels[row[3]] for row in self.index["records"]}
        research = {r["id"]: r["processing"] for r in self.records}
        for ident, label in held.items():
            with self.subTest(record=ident):
                self.assertEqual(compact[ident], label)
                self.assertTrue(research["record:%d" % ident].startswith(label))
                page = self.page("record/%d.html" % ident)
                self.assertIn('<p class="record-state">%s</p>' % label, page)
                self.assertNotIn("Awaiting screening", page)
        counts = Counter(held.values())
        stated = {s["label"]: s["count"] for s in self.data["state_counts"]}
        for label, n in counts.items():
            self.assertEqual(stated[label], n)
        self.assertNotIn("Awaiting screening</", self.page("korea.html"))

    def test_a_stopped_or_textless_record_is_not_called_waiting(self):
        stuck = [r for r in self.data["corpus"] if r["state"] in ("no_text", "stopped")]
        if not stuck:
            self.skipTest("no record is stopped or without text")
        labels = [s["label"] for s in self.index["states"]]
        compact = {row[0]: labels[row[3]] for row in self.index["records"]}
        for rec in stuck:
            label = {"no_text": "Text not captured", "stopped": "Processing stopped"}[rec["state"]]
            page = self.page("record/%d.html" % rec["id"])
            with self.subTest(record=rec["id"]):
                self.assertEqual(compact[rec["id"]], label)
                self.assertIn('<p class="record-state">%s</p>' % label, page)
                self.assertNotIn("Awaiting screening", page)

    # f ------------------------------------------------------------------
    def test_the_result_table_states_no_stale_count_of_itself(self):
        self.assertNotIn("seventeen", self.page("coverage.html"))

    def coverage_rows(self):
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(self.page("coverage.html"), "html.parser")
        return {tr["id"][len("run-source-"):]: tr
                for tr in soup.select("tr[id^=run-source-]")}

    def test_each_source_row_and_page_give_the_recorded_cause(self):
        """The page carries run_reading's words, whose text STORED pins above."""
        results = {r["source_slug"]: r for r in self.data["run_results"]}
        methods = {s.slug: s.access_method for s in PublicView(TRACKED_DB).source_directory()}
        for slug, row in self.coverage_rows().items():
            stored = results[slug]
            reading = gp.run_reading(stored["status"], stored["error_detail"],
                                     governed=methods[slug] == "manual",
                                     new=stored["new_documents"])
            cells = {td.get("data-label"): re.sub(r"\s+", " ", td.get_text(" ")).strip()
                     for td in row.select("td")}
            with self.subTest(source=slug):
                self.assertIn(reading["label"], cells["Result"])
                if methods[slug] == "manual":
                    self.assertEqual(cells["Note"], reading["note"])
                    self.assertNotIn("This is healthy", cells["Note"])
                    page = text_of(self.page("source/%s.html" % slug))
                    self.assertIn(reading["note"], page)

    # g ------------------------------------------------------------------
    def test_missed_days_name_the_run_that_missed_them(self):
        section = self.page("coverage.html").split('id="collection-gaps"', 1)[1]
        words = text_of(section)
        days = sorted(set(self.data["run_days"]))
        first, last = date.fromisoformat(days[0]), date.fromisoformat(days[-1])
        missing = {(first + timedelta(days=n)).isoformat()
                   for n in range((last - first).days)} - set(days)
        stated = set(re.findall(r'<time datetime="([^"]+)" data-missed-day', section))
        for start, end in re.findall(
                r'data-label="From">([\d-]+)</td><td data-label="To">([\d-]+)', section):
            day = date.fromisoformat(start)
            while day.isoformat() <= end:
                stated.add(day.isoformat())
                day += timedelta(days=1)
        self.assertEqual(stated, missing)
        self.assertNotIn("no collection ran at all", words)
        self.assertNotIn("no attempt was made", words)
        self.assertIn("other desks", words.lower())
        # Records dated inside a gap exist: a later run can recover a missed day.
        if {r["published_date"] for r in self.data["corpus"]} & missing:
            self.assertNotIn("nothing can be said", words)
            self.assertIn("A later run may have recovered some", words)

    def test_the_coverage_key_explains_every_label_a_source_can_get(self):
        key = text_of(self.page("coverage.html").split('id="outcomes"', 1)[1].split("</section>")[0])
        labels = {gp.run_reading(status, detail, governed=True, new=new)["label"]
                  for status, detail, _, _ in RunReading.STORED for new in (0, 2)}
        labels |= {label for _, label, _ in gp._RECORDED_CAUSES} | {p[0] for p in gp.STATUS_PROSE.values()}
        for label in sorted(labels):
            with self.subTest(label=label):
                self.assertIn(label, key)

    # h ------------------------------------------------------------------
    def test_held_releases_are_counted_by_source_and_never_named(self):
        section = self.page("coverage.html").split('id="held-back"', 1)[1].split("</section>")[0]
        stated = {(slug, kind): int(n) for slug, kind, n in re.findall(
            r'data-held-source="([^"]+)" data-held-kind="([^"]+)" data-held-count="(\d+)"',
            section)}
        expected = {}
        for r in self.data["run_results"]:
            found = re.search(r"signed_held: (\d+)", r["error_detail"] or "")
            if found:
                expected[r["source_slug"], "release"] = int(found.group(1))
        korea = [r for r in self.data["corpus"] if r.get("korea_english_state")]
        if korea:
            expected["kr_policy_mnd_releases", "english"] = len(korea)
        # Counted from the stored columns, not from the page's own labels.
        with read_only(str(TRACKED_DB)) as con:
            for slug, n in con.execute(
                    "SELECT s.slug, COUNT(*) FROM articles a JOIN sources s ON s.id=a.source_id "
                    "WHERE s.desk_id='china' AND a.analyzed_at IS NULL "
                    "AND COALESCE(a.passed_relevance, 1)=1 AND a.text_original IS NOT NULL "
                    "AND (TRIM(a.text_original, ' ' || char(9, 10, 13))='' "
                    "     OR a.processing_state IN ('paused', 'terminal')) GROUP BY 1"):
                expected[slug, "stuck"] = n
            links = con.execute(
                "SELECT COUNT(*) FROM regional_official_source_links l WHERE "
                "source_family='vn_mps_foreign_affairs_vi' AND NOT EXISTS (SELECT 1 FROM articles a "
                "WHERE a.url=l.canonical_official_url AND a.analyzed_at IS NOT NULL)").fetchone()[0]
        if links:
            expected["vn_mps_foreign_affairs_vi", "link"] = links
        self.assertEqual(stated, expected)
        words = text_of(section)
        self.assertIn("as last reported by each source's collector", words)
        self.assertIn("how many are held, not why", words)
        self.assertIn("This list is incomplete.", words)
        self.assertNotRegex(section, r"https?://|record/")


if __name__ == "__main__":
    unittest.main()
