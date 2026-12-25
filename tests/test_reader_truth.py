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
import sqlite3
import sys
import tempfile
import unittest
from collections import Counter
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from tests.test_desk_rollout_contract import REPO_ROOT, TRACKED_DB, DeskCase

sys.path.insert(0, str(REPO_ROOT / "site" / "preview"))
import generate_preview as gp                                    # noqa: E402
from core import official_link_index as oli                       # noqa: E402
from core.collection import unread_pages                        # noqa: E402
from core.collection.status import ALL_STATUSES, SUCCESS_STATUSES  # noqa: E402
from core.desk_registry import load_registry                     # noqa: E402
from core.desk_availability import current_refusal               # noqa: E402
from core.korea_corpus_bridge import ENGLISH_STATUS_LABELS       # noqa: E402
from core.source_scope import SOURCE_SCOPE                       # noqa: E402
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
        # Withheld by decision and still waiting are two different things.
        ("ok_no_publications", "private bridge: 66 settled, 11 duplicate, 3 owner_withheld",
         "Nothing new",
         OWN + ", which passed nothing new to this run. Releases it holds but "
         "has not passed on are not counted here. 3 finished machine explanations are "
         "withheld by IPR's own decision."),
        ("ok_no_publications", "private bridge: 1 owner_withheld, 1 published not delivered",
         "Nothing new",
         OWN + ", which passed nothing new to this run. Releases it holds but "
         "has not passed on are not counted here. 1 finished machine explanation is "
         "withheld by IPR's own decision. 1 finished machine explanation was not passed "
         "on and waits for a later run."),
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

    def test_a_source_whose_listing_was_partly_unread_is_not_called_healthy(self):
        address = "http://www.mod.gov.cn/gfbw/wzll/hj/index.html"
        for status in ("ok", "ok_no_publications", "ok_all_duplicates"):
            for label, words in (
                    (unread_pages.LISTINGS, "One of this source's listing pages could not be read"),
                    (unread_pages.SHORT, "older items from then may be missing"),
                    (unread_pages.CLOSED, "older items from then may be missing"),
                    (unread_pages.ARTICLES, "One item this source listed could not be read"),
                    (unread_pages.LOST, "One item this source listed could not be read")):
                with self.subTest(status=status, label=label):
                    reading = gp.run_reading(status, unread_pages.note(label, [address]),
                                             governed=False)
                    self.assertEqual(reading["label"], gp.PARTLY_READ[0])
                    self.assertIn(words, reading["note"])
                    self.assertIn("missing here", reading["note"])
                    self.assertNotIn("healthy", reading["note"])
                    self.assertNotIn("http", reading["note"])
        two = "; ".join((unread_pages.note(unread_pages.LOST, [address]),
                         unread_pages.note(unread_pages.ARTICLES, [address])))
        self.assertIn("2 items this source listed could not be read",
                      gp.run_reading("ok", two, governed=False)["note"])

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


class StoredItems(unittest.TestCase):
    """An item that fails the topic filter is stored, so it is never left out."""

    def test_items_off_topic_count_as_new_unless_the_batch_was_rolled_back(self):
        for status, new, off_topic, total in (("ok", 36, 3, 39), ("ok_all_duplicates", 0, 2, 2),
                                              ("ok", 5, None, 5), ("storage_failure", 0, 4, 0)):
            with self.subTest(status=status, new=new):
                self.assertEqual(gp.stored_new(SimpleNamespace(
                    status=status, new_documents=new, relevance_rejected=off_topic)), total)

    def test_the_note_says_how_many_were_off_topic(self):
        read = "Reached the listing and stored new items. "
        for status, new, off_topic, words in (
                ("ok", 36, 3, "3 of them did not meet the topic filter, so IPR will not analyze them. "
                 "Later screening can rule out more."),
                ("ok", 4, 1, "One of them did not meet the topic filter, so IPR will not analyze it. "
                 "Later screening can rule out more."),
                ("ok_all_duplicates", 0, 2, "None of them met the topic filter, so IPR will not analyze them."),
                ("ok_all_filtered", 0, 1, "None of them met the topic filter, so IPR will not analyze them.")):
            with self.subTest(status=status, new=new):
                reading = gp.run_reading(status, None, governed=False, new=new, off_topic=off_topic)
                self.assertEqual((reading["label"], reading["note"]), ("Collected", read + words))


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


class UniversalClaims(unittest.TestCase):
    def test_the_philippines_desk_does_not_say_everything_read_is_published(self):
        desk = next(d for d in load_registry().public_entries if d.slug == "philippines")
        words = json.dumps([desk.status_explanation, desk.research["source_families"]])
        self.assertNotIn("What they read is published", words)
        self.assertNotIn("machine explanations published automatically", words)
        self.assertNotIn("of what it reads published automatically", words)
        self.assertIn("Only some also receive", desk.status_explanation)
        self.assertIn("others are held", desk.status_explanation)

    def test_a_challenge_is_not_solved_but_the_publisher_is_asked_again(self):
        words = gp.STATUS_PROSE["access_challenged"][1]
        self.assertNotIn("retried", words)
        self.assertIn("IPR asks the publisher again at its next scheduled collection", words)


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
                # Nothing was read, so nothing was screened on what it said.
                ("not_selected", "", "paused", "Text not captured"),
                ("not_selected", " \n", None, "Text not captured"),
                ("not_selected", "text", "paused", "Not selected for analysis"),
                ("not_selected", None, None, "Not selected for analysis"),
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


class PublisherRefusal(unittest.TestCase):
    """A refusal is read from stored results and ends when the site answers."""

    REFUSED, HELD, DOWN = "access_challenged", "ok_all_duplicates", "fetch_failure"
    REFUSALS = {"access_challenged", "auth_failure"}

    def read(self, *results):
        found = current_refusal([(status, "2026-11-%02dT21:00:00Z" % day)
                                 for day, status in enumerate(results, 1)])
        return found and (found["since"], found["last"], found["count"])

    def test_a_refusal_begins_after_the_last_real_answer(self):
        self.assertEqual(self.read(self.HELD, self.REFUSED, self.REFUSED),
                         ("2026-11-02", "2026-11-03", 2))
        self.assertEqual(self.read(self.REFUSED, self.HELD, self.REFUSED),
                         ("2026-11-03", "2026-11-03", 1))

    def test_a_site_that_answered_again_is_not_called_refusing(self):
        self.assertIsNone(self.read(self.REFUSED, self.REFUSED, self.HELD))
        self.assertIsNone(self.read(self.HELD))
        self.assertIsNone(self.read())

    def test_no_answer_neither_begins_nor_ends_a_refusal(self):
        self.assertIsNone(self.read(self.HELD, self.DOWN))
        self.assertEqual(self.read(self.HELD, self.DOWN, self.REFUSED, self.DOWN),
                         ("2026-11-03", "2026-11-03", 1))

    def test_a_redirect_ipr_did_not_follow_is_not_a_refusal(self):
        self.assertIsNone(self.read(self.HELD, "disallowed_redirect", "disallowed_redirect"))
        self.assertEqual(self.read(self.HELD, self.REFUSED, "disallowed_redirect"),
                         ("2026-11-02", "2026-11-02", 1))

    def test_coverage_wording_does_not_call_a_redirect_a_refusal(self):
        template = (REPO_ROOT / "site/preview/templates/coverage.html").read_text("utf-8")
        section = template.split('id="refusals"', 1)[1].split("</section>", 1)[0]
        self.assertIn("by a login wall or a challenge page", " ".join(section.split()))
        self.assertNotIn("redirect", section)
        # Some collectors store the code before any request is sent.
        self.assertEqual(
            ("Address not followed", "A request led, or would have led, to an address "
             "that IPR does not follow for this source."),
            gp.STATUS_PROSE["disallowed_redirect"])

    def test_only_a_successful_run_ends_a_refusal(self):
        for status in sorted(ALL_STATUSES - self.REFUSALS):
            with self.subTest(status=status):
                after = self.read(self.HELD, self.REFUSED, self.REFUSED, status)
                between = self.read(self.HELD, self.REFUSED, status, self.REFUSED)
                if status in SUCCESS_STATUSES:
                    self.assertIsNone(after)
                    self.assertEqual(between, ("2026-11-04", "2026-11-04", 1))
                else:
                    self.assertEqual(after, ("2026-11-02", "2026-11-03", 2))
                    self.assertEqual(between, ("2026-11-02", "2026-11-04", 2))

    def test_stored_runs_give_the_refusal_its_dates(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "runs.db"
            with closing(sqlite3.connect(db)) as con:
                con.execute("CREATE TABLE scrape_runs (id INTEGER, started_at TEXT)")
                con.execute("CREATE TABLE source_run_results "
                            "(scrape_run_id INTEGER, source_slug TEXT, status TEXT)")
                for run, (day, status) in enumerate((
                        ("2026-11-17", self.HELD), ("2026-11-18", self.REFUSED),
                        ("2026-12-01", "listing_failure"), ("2026-12-18", self.REFUSED),
                        ("2026-12-19", "listing_failure")), 1):
                    con.execute("INSERT INTO scrape_runs VALUES (?,?)", (run, day + "T21:00:00Z"))
                    con.execute("INSERT INTO source_run_results VALUES (?,'nsc',?)", (run, status))
                con.commit()
            history = gp.stored_results(db)
        source = SimpleNamespace(slug="nsc", desk_slug="philippines",
                                 institution="National Security Council")
        unread = SimpleNamespace(slug="new", desk_slug="philippines", institution="New")
        self.assertEqual(gp.publisher_refusals(history, [source, unread]), {"philippines": [
            {"since": "2026-11-18", "last": "2026-12-18", "count": 2, "slug": "nsc",
             "name": "National Security Council"}]})


class SourceNotes(unittest.TestCase):
    """The shared sentences keep to their facts when those facts change."""

    @classmethod
    def setUpClass(cls):
        from jinja2 import Environment, FileSystemLoader
        env = Environment(loader=FileSystemLoader(str(gp.TEMPLATES)), autoescape=True)
        env.filters["reader_date"] = gp.reader_date
        cls.notes = env.get_template("_source_notes.html").module

    def test_quiet_days_are_expected_only_of_a_site_that_was_read(self):
        refusal = {"slug": "ph_nsc_official_statements", "name": "National Security Council",
                   "since": "2026-11-18", "last": "2026-12-18", "count": 2}
        def note(refusal, read):
            return text_of(str(self.notes.nsc_check_note(refusal, read)))
        for read in (True, False, None):
            refused = note(refusal, read)
            self.assertIn("The National Security Council website has refused IPR's collector. "
                          "IPR's public run history shows these refusals from the update of "
                          "18 November 2026 to the update of 18 December 2026, but they may have "
                          "started earlier. No update since 18 November 2026 has read the site.",
                          refused)
            self.assertNotIn("refused IPR's collector since", refused)
            self.assertIn("IPR's collector is scheduled to ask again once a day.", refused)
            self.assertNotIn("quiet days", refused)
        self.assertIn("quiet days are expected", note(None, True))
        self.assertIn("did not complete this check, so newer statements may be missing",
                      note(None, False))
        for read in (False, None):
            self.assertNotIn("quiet days", note(None, read))

    def test_the_korean_text_note_stays_true_when_texts_appear(self):
        behind = text_of(str(self.notes.korea_text_note(
            {"linked": 9, "missing": 1, "held": 0, "newest": "2026-12-08"})))
        self.assertIn("1 of them has no Korean text on this site yet.", behind)
        self.assertIn("cannot say why a particular release has no text", behind)
        reason = "1 of the releases without text is held for the reason given beside the link"
        self.assertNotIn(reason, behind)
        both = text_of(str(self.notes.korea_text_note(
            {"linked": 9, "missing": 2, "held": 1, "newest": "2026-12-20"})))
        self.assertIn(reason, both)
        self.assertIn("cannot say why any other release has no text", both)
        # When only the held release is left, its reason is known.
        held = text_of(str(self.notes.korea_text_note(
            {"linked": 9, "missing": 1, "held": 1, "newest": "2026-12-20"})))
        self.assertIn(reason, held)
        self.assertNotIn("cannot say why", held)
        self.assertNotIn("All of them", held)
        # A link without captured text says so; the count says how many do.
        uncaptured = text_of(str(self.notes.korea_text_note(
            {"linked": 9, "missing": 3, "held": 1, "uncaptured": 2, "newest": "2026-12-20"})))
        self.assertIn("IPR has not captured the text of 2 linked releases.", uncaptured)
        self.assertNotIn("cannot say why", uncaptured)
        mixed = text_of(str(self.notes.korea_text_note(
            {"linked": 9, "missing": 3, "held": 0, "uncaptured": 1, "newest": "2026-12-20"})))
        self.assertIn("IPR has not captured the text of 1 linked release.", mixed)
        self.assertIn("cannot say why any other release has no text", mixed)
        level = text_of(str(self.notes.korea_text_note(
            {"linked": 9, "missing": 0, "held": 0, "newest": "2026-12-20"})))
        self.assertIn("All of them have their Korean text on this site.", level)
        self.assertNotIn("cannot say why", level)
        for note in (behind, level):
            self.assertIn("must confirm the licence terms on the official pages. "
                          "It tries again each day.", note)
            self.assertNotIn("The last Korean text was added", note)
        quiet = text_of(str(self.notes.korea_text_note(
            {"linked": 9, "missing": 1, "held": 0, "newest": "2026-12-08", "added": "2026-12-10"})))
        self.assertIn("It tries again each day. The last Korean text was added on "
                      "10 December 2026, and no later attempt has added one.", quiet)
        # With every missing text held or uncaptured, trying again adds none.
        held = text_of(str(self.notes.korea_text_note(
            {"linked": 9, "missing": 2, "held": 1, "uncaptured": 1, "newest": "2026-12-08",
             "added": "2026-12-10"})))
        self.assertNotIn("The last Korean text was added", held)
        for note in (behind, quiet, level):
            self.assertNotRegex(note, "fail|block|stopped")

    def test_the_korean_text_gap_counts_ministry_releases_only(self):
        fixed = [{"source_identity": "korea-policy:1", "editorial_hold": ""},
                 {"source_identity": "korea-policy:4", "editorial_hold": "Two years differ."}]
        collected = [{"source_identity": i} for i in
                     ("korea-policy:1", "korea-policy:2", gp.KOREA_DAPA_PREFIX + "3")]
        links = gp.korea_ministry_links(fixed, collected)
        self.assertEqual([r["source_identity"] for r in links],
                         ["korea-policy:1", "korea-policy:4", "korea-policy:2"])
        originals = [{"source_identity": "korea-policy:1", "publisher_posted_date": "2026-12-01",
                      "released_at_utc": "2026-12-10T09:45:38Z"}]
        gap = {"linked": 3, "missing": 2, "held": 1, "uncaptured": 0,
               "historical": 0, "waiting": 0, "newest": "2026-12-01", "added": None}
        self.assertEqual(gp.korea_text_gap(links, originals, "2026-12-13"), gap)
        # Several days without a new text, while texts are owed, are stated.
        self.assertEqual(gp.korea_text_gap(links, originals, "2026-12-14"),
                         dict(gap, added="2026-12-10"))
        self.assertIsNone(gp.korea_text_gap(links[:1], originals, "2026-12-30")["added"])
        self.assertIsNone(gp.korea_text_gap(links, originals, None)["added"])
        # A release whose text later appears is no longer counted as uncaptured.
        marked = [dict(r, text_not_captured=True) for r in links]
        # The held one of the two keeps its hold as its only stated reason.
        self.assertEqual(gp.korea_text_gap(marked, originals, None)["uncaptured"], 1)
        self.assertIsNone(gp.korea_text_gap([], originals, "2026-12-14"))
        # The fixed historical lists are outside the standing writer; a held
        # or uncaptured release is counted once, under its stated reason.
        fixed += [{"source_identity": "korea-policy:5", "editorial_hold": ""}]
        collected += [{"source_identity": "korea-policy:6", "text_not_captured": True}]
        links = gp.korea_ministry_links(fixed, collected)
        fixed_ids = {r["source_identity"] for r in fixed}
        split = gp.korea_text_gap(links, originals, None, fixed_ids,
                                  {"korea-policy:2": "2026-12-11T00:00:00Z"})
        self.assertEqual({k: split[k] for k in
                          ("missing", "held", "uncaptured", "historical", "waiting")},
                         {"missing": 4, "held": 1, "uncaptured": 1, "historical": 1,
                          "waiting": 1})
        # A release linked before the newest text was released has already
        # been passed over by a run whose licence check succeeded: no reason.
        early = gp.korea_text_gap(links, originals, None, fixed_ids,
                                  {"korea-policy:2": "2026-12-01T00:00:00Z"})
        self.assertEqual(early["waiting"], 0)
        # Without the historical lists nothing is called historical, and a
        # release with no recorded link time is never called waiting.
        bare = gp.korea_text_gap(links, originals, None)
        self.assertEqual((bare["historical"], bare["waiting"]), (0, 0))
        # A held release whose text was also not captured is counted once.
        both = [dict(r, editorial_hold="Two years differ.", text_not_captured=True)
                for r in links if r["source_identity"] == "korea-policy:2"]
        twice = gp.korea_text_gap(both, originals, None)
        self.assertEqual((twice["held"], twice["uncaptured"], twice["waiting"]), (1, 0, 0))

    def test_every_korean_text_gap_has_a_stated_reason(self):
        note = text_of(str(self.notes.korea_text_note(
            {"linked": 101, "missing": 39, "held": 1, "uncaptured": 3, "historical": 12,
             "waiting": 22, "newest": "2026-12-01", "added": "2026-12-10"})))
        self.assertIn("39 of them have no Korean text on this site yet.", note)
        self.assertIn("It tries again each day. The last Korean text was added on "
                      "10 December 2026, and no later attempt has added one. 22 of the "
                      "releases without text can have their texts added only after that "
                      "check succeeds.", note)
        self.assertIn("IPR has not captured the text of 3 linked releases.", note)
        self.assertIn("12 of the releases without text were linked before IPR began adding "
                      "Korean texts automatically, and are not added automatically.", note)
        # The one release passed over by a successful run has no stated reason.
        self.assertIn("This page cannot say why any other release has no text.", note)
        self.assertNotRegex(note, "fail|block|stopped|kogl|KOGL")
        # Only historical and held releases left: retrying adds nothing.
        old = text_of(str(self.notes.korea_text_note(
            {"linked": 14, "missing": 13, "held": 1, "uncaptured": 0, "historical": 12,
             "waiting": 0, "newest": "2026-10-01", "added": "2026-12-10"})))
        self.assertIn("12 of the releases without text were linked before", old)
        self.assertNotIn("The last Korean text was added", old)
        self.assertNotIn("after that check succeeds", old)
        self.assertNotIn("cannot say why", old)
        one = text_of(str(self.notes.korea_text_note(
            {"linked": 3, "missing": 2, "held": 0, "uncaptured": 0, "historical": 1,
             "waiting": 1, "newest": "2026-10-01"})))
        self.assertIn("1 of the releases without text can have its text added only after "
                      "that check succeeds.", one)
        self.assertIn("1 of the releases without text was linked before IPR began adding "
                      "Korean texts automatically, and is not added automatically.", one)
        self.assertNotIn("cannot say why", one)
        # A negative or absent count is never printed.
        none = text_of(str(self.notes.korea_text_note(
            {"linked": 3, "missing": 1, "held": 0, "uncaptured": 0, "historical": 0,
             "waiting": 0, "newest": "2026-10-01"})))
        self.assertNotIn("after that check succeeds", none)
        self.assertIn("cannot say why a particular release has no text", none)


class WithheldOrMissing(unittest.TestCase):
    """What a source-use decision keeps off a page is not a capture defect."""

    def test_each_kind_of_record_is_counted_as_its_page_describes_it(self):
        family = "vn_mps_foreign_affairs_vi"
        vietnam = {"source_slug": family, "url": "https://example.org/1", "title_original": "",
                   "text_original": "", "vietnam": {
                       "source_family": family, "canonical_official_url": "https://example.org/1",
                       "source_identity": "i", "rights_decision_sha256": "d",
                       "permissions": {"public_title_display": False}, "original_withheld": 1}}
        for name, rec, title, text in (
                ("mindef", {"source_slug": "sg_mindef_releases", "title_original": "IPR label",
                            "text_original": None}, True, True),
                ("vietnam", vietnam, True, True),
                ("vietnam without a decision", dict(vietnam, vietnam={}), False, False),
                ("china body", {"source_slug": "pla_daily", "title_original": "t",
                                "text_original": None, "china_text_withheld": "notice"}, False, True),
                ("empty capture", {"source_slug": "pla_daily", "title_original": "t",
                                   "text_original": " "}, False, False)):
            with self.subTest(record=name):
                self.assertIs(gp.original_title_withheld(rec), title)
                self.assertIs(gp.source_text_withheld(rec), text)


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
        scope = q.pop("scope", "published" if q else "focus")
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

    def test_a_selected_list_is_not_called_the_newest_and_home_opens_every_record(self):
        """China's desk lists a software selection: on 19 Dec 2026 its five
        rows skipped 58 newer records under the heading "Newest archive
        records". Home's "All N records" opened that selection too."""
        china = self.page("china.html")
        self.assertIn("Newest selected records</h2>", china)
        self.assertIn("Newer records may not be listed here.", china)
        self.assertNotIn("Newest archive records</h2>", china)
        self.assertIn("Newest archive records</h2>", self.page("korea.html"))
        home = re.search(r'<a href="(archive\.html\?scope=all)">All ([\d,]+) records</a>',
                         self.page("index.html"))
        self.assertTrue(home)
        self.assertEqual(int(home.group(2).replace(",", "")), len(self.data["corpus"]))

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
        total = int(re.search(r'href="archive\.html\?scope=published" data-scope="published">\D*([\d,]+)', note)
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
                                     new=stored["new_documents"],
                                     off_topic=stored["relevance_rejected"])
            cells = {td.get("data-label"): re.sub(r"\s+", " ", td.get_text(" ")).strip()
                     for td in row.select("td")}
            with self.subTest(source=slug):
                self.assertIn(reading["label"], cells["Result"])
                note = " ".join(reading["note"].split())
                self.assertEqual(cells["Note"], note)
                self.assertIn(note, text_of(self.page("source/%s.html" % slug)))
                if methods[slug] == "manual":
                    self.assertNotIn("This is healthy", cells["Note"])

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
        labels.add(gp.PARTLY_READ[0])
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
            blocked = re.search(r"not_retrieved: (\d+) blocked", r["error_detail"] or "")
            if blocked and int(blocked.group(1)):
                expected[r["source_slug"], "blocked"] = int(blocked.group(1))
        korea = [r for r in self.data["corpus"] if r.get("korea_english_state")]
        too_long = self.too_long()
        if len(korea) > len(too_long):
            expected["kr_policy_mnd_releases", "english"] = len(korea) - len(too_long)
        if too_long:
            expected["kr_policy_mnd_releases", "too_long"] = len(too_long)
        # Counted from the stored columns, not from the page's own labels.
        with read_only(str(TRACKED_DB)) as con:
            for slug, n in con.execute(
                    "SELECT s.slug, COUNT(*) FROM articles a JOIN sources s ON s.id=a.source_id "
                    "WHERE s.desk_id='china' AND a.analyzed_at IS NULL "
                    "AND a.text_original IS NOT NULL "
                    "AND (TRIM(a.text_original, ' ' || char(9, 10, 13))='' "
                    "     OR COALESCE(a.passed_relevance, 1)=1 "
                    "        AND a.processing_state IN ('paused', 'terminal')) GROUP BY 1"):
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
        self.assertIn("releases held by IPR's checks", words)
        self.assertIn("do not count every release that has no machine explanation", words)
        self.assertNotIn("releases with no machine explanation published, as last reported", words)
        self.assertIn("This list is incomplete.", words)
        self.assertNotRegex(section, r"https?://|record/")

    # Korea ------------------------------------------------------------------
    def too_long(self):
        """Releases the translation step refused for length, from the ledger itself."""
        return {aid for (aid,) in self.sql(
            "SELECT article_id FROM korea_corpus_admissions WHERE processing_state='qa_held' "
            "AND processing_attempts=0 AND processing_reason='korea_source_too_large'")
            } & {r["id"] for r in self.data["corpus"]}

    @staticmethod
    def sql(query):
        with read_only(str(TRACKED_DB)) as con:
            return [tuple(r) for r in con.execute(query)]

    def korean_links(self):
        """{source identity: Archive row} of the desk's official links."""
        return {r["id"][len("official:"):]: r for r in self.records
                if r["id"].startswith("official:korea-")}

    def test_each_korean_link_is_credited_to_its_own_issuer(self):
        links = self.korean_links()
        agency = {i for i in links if i.startswith("korea-dapa-policy:")}
        self.assertTrue(agency)
        self.assertEqual(agency, {i for (i,) in self.sql(
            "SELECT source_identity FROM korea_official_source_records "
            "WHERE source_identity LIKE 'korea-dapa-policy:%'")} & set(links))
        for identity, row in links.items():
            issuer = "Republic of Korea " + (
                "Defense Acquisition Program Administration" if identity in agency
                else "Ministry of National Defense")
            with self.subTest(identity=identity):
                self.assertEqual(row["issuer"], issuer)
                self.assertTrue(row["citation"].startswith(issuer + ". "))

    def test_a_korean_release_too_long_to_translate_says_so(self):
        for aid in self.too_long():
            with self.subTest(record=aid):
                words = text_of(self.page("record/%d.html" % aid))
                self.assertIn("Too long to translate", words)
                self.assertIn("no translation has been attempted", words)
                self.assertNotIn("English held for QA", words)
                self.assertNotIn("has not passed IPR's checks", words)

    def test_the_korea_desk_promises_a_translation_only_where_the_record_has_one(self):
        page = self.page("korea.html")
        translated = {r["id"] for r in self.data["corpus"] if r.get("text_english")}
        rows = re.findall(r'<a href="record/(\d+)\.html" data-korea-record-link="[^"]+">(.*?)</a>', page)
        self.assertTrue(rows)
        for aid, label in rows:
            with self.subTest(record=aid):
                self.assertEqual("no full English translation" not in label,
                                 int(aid) in translated)
        self.assertIn("A release may still have no link, for example when the ministry "
                      "publishes several versions of its original document.", text_of(page))

    def test_a_korean_link_with_a_stored_date_shows_it(self):
        stored = dict(self.sql("SELECT source_identity, publisher_posted_date "
                               "FROM korea_official_source_records"))
        page = self.page("korea.html")
        from core.korea_additional_public_links import EXPECTED
        links = self.korean_links()
        self.assertTrue(set(stored) & {"korea-policy:" + n for n in EXPECTED})
        for identity, row in links.items():
            if identity in stored:
                with self.subTest(identity=identity):
                    self.assertEqual(row["date"], stored[identity])
        for number in EXPECTED:
            day = stored.get("korea-policy:" + number)
            item = re.search(r'newsId=%s"(.*?)</li>' % number, page, re.S).group(1)
            with self.subTest(release=number):
                self.assertIn("Portal posted: " + (day or "date not recorded"), text_of(item))

    def test_korean_releases_without_text_are_counted_from_the_public_data(self):
        # Counted from what the desk and its month pages link, fixed lists included.
        desk = self.page("korea.html")
        pages = [desk] + [p.read_text("utf-8") for p in
                          (self.out / "korea-official-links").glob("*.html")]
        linked = {i for page in pages
                  for i in re.findall(r'data-korea-[a-z-]+="(korea-policy:\d+)"', page)}
        shown = set(re.findall(r'data-korea-original-text="(korea-policy:\d+)"', desk))
        missing = len(linked - shown)
        self.assertIn('data-label="Links" class="num">%d</td>' % len(linked),
                      self.page("sources.html"))
        for name in ("korea.html", "coverage.html"):
            with self.subTest(page=name):
                page = self.page(name)
                self.assertEqual(re.findall(r'data-korea-text-missing="(\d+)"', page),
                                 [str(missing)])
                self.assertIn("IPR links to %d ministry releases." % len(linked), text_of(page))
                self.assertIn("It tries again each day.", text_of(page))

    # Where a link leads -----------------------------------------------------
    def test_each_philippine_and_indonesian_row_links_its_own_record(self):
        from core.daily_machine_records import load_all
        records = {r["source_identity"]: r for r in load_all(TRACKED_DB)
                   if r["desk_id"] in ("philippines", "indonesia")}
        for desk in ("philippines", "indonesia"):
            pages = [desk + ".html"] + sorted(
                str(p.relative_to(self.out)) for p in (self.out / (desk + "-official-links")).glob("*.html"))
            self.assertGreater(len(pages), 1)
            for name in pages:
                for identity, row in re.findall(
                        r'data-regional-official-source-id="([^"]+)">(.*?)</li>',
                        self.page(name), re.S):
                    if identity not in records:
                        continue
                    with self.subTest(page=name, release=identity):
                        record = records[identity]
                        found = re.findall(r'href="(?:\.\./)?(record/source-[^"]+)">([^<]+)<', row)
                        self.assertEqual(found, [(record["record_path"], "IPR Record" if
                                         record.get("metadata_only") else
                                         "IPR Record with machine explanation")])
                        if not record.get("metadata_only"):
                            self.assertNotIn("metadata only", row)
                        self.assertTrue((self.out / record["record_path"]).is_file())

    def test_a_record_without_an_explanation_says_what_it_cannot_tell(self):
        from core.daily_machine_records import load_all
        for r in [r for r in load_all(TRACKED_DB) if r.get("metadata_only")]:
            self.assertIn("This page cannot tell whether an explanation is waiting, held "
                          "back by IPR's checks or not planned.", text_of(self.page(r["record_path"])))

    # Publishers -------------------------------------------------------------
    def test_a_refusing_publisher_is_named_with_the_recorded_date(self):
        history = {}
        for slug, status, started in self.sql(
                "SELECT s.source_slug, s.status, r.started_at FROM source_run_results s "
                "JOIN scrape_runs r ON r.id=s.scrape_run_id ORDER BY r.id"):
            history.setdefault(slug, []).append((status, started))
        refusing = {slug: current_refusal(rows) for slug, rows in history.items()
                    if current_refusal(rows)}
        nsc = refusing.get("ph_nsc_official_statements")
        desk = text_of(self.page("philippines.html"))
        if nsc:
            day = date.fromisoformat(nsc["since"])
            words = "%d %s" % (day.day, day.strftime("%B %Y"))
            self.assertIn("IPR's public run history shows these refusals from the update of "
                          "%s to" % words, desk)
            self.assertIn("No update since %s has read the site." % words, desk)
            self.assertIn('. <span data-publisher-refusal="ph_nsc_official_statements">',
                          self.page("philippines.html"))
            for name in ("desks.html", "coverage.html"):
                shown = text_of(self.page(name))
                self.assertIn("National Security Council: IPR's public run history shows its "
                              "website refusing IPR's collector from the update of %s to" % words,
                              shown)
                self.assertNotIn("refusing our collector since", shown)
            self.assertNotIn("quiet days", desk)
        else:
            self.assertNotIn("has refused IPR's collector", desk)
        for denied in ("AFP and NSC are collected daily", "date the refusals began",
                       "asks again in each daily update"):
            self.assertNotIn(denied, desk)
        self.assertIn("A separate collector is scheduled to ask the NSC website once a day.", desk)
        latest = history["ph_nsc_official_statements"][-1][0]
        self.assertEqual("quiet days are expected" in desk, latest in SUCCESS_STATUSES)
        self.assertNotIn("A quiet source is not a failure", desk)

    def test_the_philippines_desk_does_not_deny_the_text_it_shows(self):
        from core.daily_machine_records import load_all
        shown = [r for r in load_all(TRACKED_DB)
                 if r["desk_id"] == "philippines" and r.get("original_text")]
        words = text_of(self.page("philippines.html"))
        self.assertNotIn("Original headlines, article text, photographs and translations "
                         "are not republished", words)
        if shown:
            self.assertRegex(words, r"\b%d AFP Records? shows? the original title and text" % len(shown))
        page = self.page("philippines.html")
        for rec in shown:
            self.assertIn('<a href="%s">' % rec["record_path"],
                          page.split("<dt><strong>Not covered</strong></dt>")[1].split("</dd>")[0])
            self.assertIn('<h2 id="record-text">Original text</h2>', self.page(rec["record_path"]))

    def test_no_desk_page_names_an_internal_file(self):
        pages = {p.name for p in self.out.glob("*.html")}
        self.assertIn("singapore.html", pages)
        for name in sorted(pages):
            self.assertNotIn("DECISION_LOG", self.page(name), name)

    def test_vietnam_says_what_is_left_out_and_what_is_read(self):
        from processing.government_document_intake import topics
        page = text_of(self.page("vietnam.html"))
        self.assertIn("contains one of IPR's fixed phrases for five groups", page)
        self.assertIn("Other documents are not linked, even if they concern one of these "
                      "subjects in other words.", page)
        self.assertNotIn("Documents on other subjects are not linked.", page)
        self.assertNotIn("does not retrieve or analyze attachments", page)
        self.assertIn("saves the official PDF privately and reads its text", page)
        self.assertIn("It does not republish the PDF or its text.", page)
        # The page names the same groups the intake uses.
        for subject in ("an ninh năng lượng", "an ninh hàng không", "biển đông",
                        "cảng biển", "bán dẫn"):
            group, = topics({"subject": subject})
            self.assertIn(group.lower(), page)

    def test_every_source_with_published_links_says_how_many(self):
        listing = self.page("sources.html")
        rows = {slug: row for slug, row in re.findall(
            r'<a href="source/([a-z0-9_]+)\.html">(.*?)</tr>', listing, re.S)}
        stored = {
            "ph_afp_articles": "source_family='ph_afp_articles'",
            "ph_nsc_official_statements": "source_family='ph_nsc_official_statements'",
            "id_kemhan_news": "source_family='id_kemhan_news'",
        }
        for slug, where in stored.items():
            count, first, last = self.sql(
                "SELECT COUNT(*), MIN(publisher_posted_date), MAX(publisher_posted_date) "
                "FROM regional_official_source_links WHERE " + where)[0]
            with self.subTest(source=slug):
                self.assertIn('class="num">%s</td>' % format(count, ","),
                              re.search(r'<td data-label="Links".*', rows[slug]).group(0))
                page = text_of(self.page("source/%s.html" % slug))
                self.assertRegex(page, r"Official links published %d, dated %s" % (count, first))
                self.assertIn(last, page)
        # Nothing a source has published may read as zero or as nothing yet.
        for path in sorted((self.out / "source").glob("*.html")):
            words = text_of(path.read_text("utf-8"))
            with self.subTest(page=path.name):
                self.assertNotIn("Records held 0", words)
                if "Official links published" in words:
                    self.assertNotIn("None yet", words)

    def test_a_source_whose_links_are_counted_twice_says_so_in_the_list(self):
        row = re.search(r'<a href="source/us_uscc_press_en\.html">.*?</tr>',
                        self.page("sources.html"), re.S).group()
        if "Official links published" in text_of(self.page("source/us_uscc_press_en.html")):
            self.assertIn("also counted in the press-release listing", text_of(row))

    def test_a_link_only_source_claims_no_original_text(self):
        shown = {r["source_slug"] for r in self.data["corpus"] if r["has_text"]}
        from core.daily_machine_records import load_all
        shown |= {r["source_family"] for r in load_all(TRACKED_DB) if r.get("original_text")}
        for path in sorted((self.out / "source").glob("*.html")):
            words = text_of(path.read_text("utf-8"))
            with self.subTest(page=path.name):
                self.assertEqual("IPR does not show the original text of items from this source"
                                 in words, path.stem not in shown)

    # United States ----------------------------------------------------------
    def test_the_two_us_link_counts_are_explained_together(self):
        listed = [r for r in self.records if r["desks"] == ["us-indopacific"]]
        links = [r for r in listed if r["record_type"] == "official_link"]
        fixed = [r for r in links if "Pacific Command" in (r["issuer"] or "")]
        collected = sum(self.sql("SELECT COUNT(*) FROM " + t)[0][0] for t in (
            "uscc_official_source_records", "treasury_official_source_records",
            "bis_authenticated_official_source_records"))
        moved = collected - (len(links) - len(fixed))
        for name in ("us-indopacific.html", "desks.html", "coverage.html"):
            words = text_of(self.page(name))
            with self.subTest(page=name):
                self.assertIn("The Archive lists %d official links for this desk. IPR collected %d "
                              "from" % (len(links), collected), words)
                self.assertIn("It adds %d U.S. Pacific Command links from a fixed list"
                              % len(fixed), words)
                if moved:
                    self.assertIn("lists %d of them as machine explanations" % moved, words)

    def test_the_pacific_command_has_the_registrys_name(self):
        registry = json.loads((REPO_ROOT / "desks/registry.json").read_text("utf-8"))
        self.assertIn("U.S. Pacific Command", json.dumps(registry))
        issuers = {r["issuer"] for r in self.records
                   if r["id"].startswith("official:") and "pacom" in r["source_url"]}
        self.assertEqual(issuers, {"U.S. Pacific Command"})

    def test_bis_links_say_where_they_come_from_and_when(self):
        count, = self.sql("SELECT COUNT(*) FROM bis_authenticated_official_source_records")[0]
        seen, = self.sql("SELECT MAX(observed_on_utc) FROM bis_authenticated_official_observations")[0]
        day = date.fromisoformat(seen[:10])
        for name in ("coverage.html", "sources.html", "desks.html"):
            words = text_of(self.page(name))
            with self.subTest(page=name):
                self.assertIn("Bureau of Industry and Security (BIS): %d official link" % count, words)
                self.assertIn("last accepted that front-page list on %d %s" % (
                    day.day, day.strftime("%B %Y")), words)

    # Singapore --------------------------------------------------------------
    def test_the_two_left_out_speeches_have_a_plain_reason_and_no_identity(self):
        from core.mindef_public_boundary import HELD_IDENTITIES
        page = self.page("singapore.html")
        words = text_of(page)
        self.assertNotRegex(words, r"shadow/|CORRECTIONS|overlay|extractor")
        self.assertIn("damaged the Chinese characters", words)
        self.assertIn("They stay out until", words)
        for identity in HELD_IDENTITIES:
            self.assertNotIn(str(identity).split(":")[-1], page)

    # Withheld, missing and unlisted -----------------------------------------
    def test_the_guide_counts_withheld_and_missing_as_the_record_pages_do(self):
        counts = Counter()
        for rec in self.data["corpus"]:
            page = self.page(rec["record_path"])
            # Only the page's own sentences: a stored text may use the same words.
            section = page[page.index('id="record-text"'):]
            said = text_of(" ".join(re.findall(
                r'<p class="record-lead">.*?</p>', section[:section.index("</section>")], re.S)))
            cited = re.search(r'id="cite-source-text">(.*?)</p>', page, re.S).group(1)
            counts["missing"] += "Original text is unavailable in this stored record." in said
            counts["text"] += bool(re.search("not reproduced (here|on this page)", said))
            counts["title"] += "Original title withheld under the source-use decision." in cited
        guide = text_of(self.page("corpus-guide.html"))
        self.assertIn("{:,} records hold an empty body capture.".format(counts["missing"]), guide)
        self.assertIn("For {:,} other records these pages do not reproduce the source text"
                      .format(counts["text"]), guide)
        self.assertIn("For {:,} of them the original title is withheld too."
                      .format(counts["title"]), guide)
        self.assertIn("reaches every record except the {:,} whose original title is withheld."
                      .format(counts["title"]), guide)
        # No sentence may promise an original title on every record.
        for promise in ("present on every record", "Every record has one.",
                        "Each item keeps its original-language title",
                        "always quotes the original-language title"):
            self.assertNotIn(promise, guide)
        self.assertEqual(guide.count("except where a source-use decision withholds it."), 2)
        self.assertIn("quotes the original-language title, or says that it is withheld", guide)

    def test_a_desk_that_collects_is_not_told_what_it_needs_to_collect(self):
        for entry in load_registry().public_entries:
            if entry.is_collecting:
                with self.subTest(desk=entry.slug):
                    self.assertNotIn("before this desk can collect", self.page(entry.route))
        self.assertNotRegex(text_of(self.page("vietnam.html")),
                            r"(?i)\b(\d+|two|three|four) metadata-only links")

    def test_every_list_of_ministry_releases_says_what_it_leaves_out(self):
        from core import vietnam_corpus_bridge as bridge
        # The rule the sentence states: a screened-out release is offered no link.
        self.assertNotIn(bridge.qa.SCREENED_OUT, bridge._EXPLANATION_HELD)
        months = ["vietnam-official-links/" + p.name
                  for p in (self.out / "vietnam-official-links").glob("*.html")]
        self.assertTrue(months)
        for name in ["vietnam.html", "vietnam-official-links.html", "coverage.html"] + months:
            with self.subTest(page=name):
                self.assertIn("A release that scores too low is not listed, and is not scored "
                              "again unless the publisher changes it. Three links, dated 5 and "
                              "14 October 2026, are exceptions: they were approved by hand and "
                              "listed before the model scored them, and it later scored them too "
                              "low. IPR may therefore hold newer releases than it lists.", text_of(self.page(name)))
        self.assertNotIn("scores too low", self.page("japan-official-links.html"))

    def test_the_day_of_the_last_korean_text_comes_from_the_release_index(self):
        from core.korea_published_originals import read_release_index
        added = max(r["released_at_utc"][:10] for r in read_release_index())
        waited = (date.fromisoformat(max(self.data["run_days"])) - date.fromisoformat(added)).days
        for name in ("korea.html", "coverage.html"):
            page = text_of(self.page(name))
            owed = int(re.search(r'data-korea-text-missing="(\d+)"', self.page(name)).group(1))
            with self.subTest(page=name):
                self.assertEqual("The last Korean text was added on %s, and no later attempt has "
                                 "added one." % gp.reader_date(added) in page,
                                 owed > 0 and waited > gp.KOREA_TEXT_QUIET_DAYS)

    def test_the_korea_desk_names_every_reason_a_text_makes_no_record(self):
        import inspect
        from core import korea_corpus_bridge as bridge
        said = {"excluded_pdf_derived_original": "its text was taken from a PDF file",
                "excluded_reviewed_english": "it has an editor-reviewed English text",
                "excluded_frozen_baseline": "in the frozen October baseline",
                "excluded_research_hold": "on research hold",
                # Not a ministry release, so not one the sentence is about.
                "excluded_not_mnd_identity": "each MND release"}
        self.assertEqual(set(re.findall(r'"(excluded_\w+)"', inspect.getsource(bridge)))
                         - {"excluded_identities"}, set(said))
        page = text_of(self.page("korea.html"))
        for code, words in said.items():
            with self.subTest(code=code):
                self.assertIn(words, page)
        self.assertIn("on research hold, or a check holds it. English is shown there", page)
        self.assertIn("unless the text came from a PDF file, the release has an editor-reviewed "
                      "English text, it is in the frozen October baseline or on research hold, "
                      "or a check holds it.", page)
        # The lead once said that every release with a published text is sent.
        self.assertNotIn("MND releases with published Korean text are", page)
        self.assertIn("Not every MND release with published Korean text enters the article "
                      "record; the reasons are given below.", page)

    # Archive search ---------------------------------------------------------
    def test_each_source_option_says_which_part_it_holds(self):
        """One publisher can have archive records under one name and links under another."""
        menu = re.search(r'<select id="f-source".*?</select>', self.page("archive.html"), re.S).group()
        options = {html_lib.unescape(v): text_of(t) for v, t in
                   re.findall(r'<option value="([^"]+)">(.*?)</option>', menu)}
        stored = {s["code"]: s["count"] for s in self.index["sources"]}
        self.assertTrue(stored)
        for value, label in options.items():
            with self.subTest(source=value):
                if value in stored:
                    self.assertTrue(label.endswith("— {:,} archive {}".format(
                        stored[value], "record" if stored[value] == 1 else "records")), label)
                    continue
                held = Counter(r["record_type"] for r in self.records if r["source"] == value
                               and r["record_type"] != "archive_record")
                named = {k: (one, many) for k, one, many in
                         gp.COMPONENTS + gp.OTHER_PUBLICATION_KINDS}
                said = label.rsplit(" — ", 1)[1].split(", ")
                self.assertEqual(sorted(said), sorted(
                    "{:,} {}".format(n, named[kind][n != 1]) for kind, n in held.items()))
        self.assertLessEqual(set(stored), set(options))

    def test_the_archive_help_matches_what_the_search_reads(self):
        words = text_of(self.page("archive.html"))
        self.assertIn("Title, source or summary", words)
        self.assertIn("It does not match a desk's name", words)
        self.assertNotIn("cannot be found by address", words)
        self.assertIn("No records match. Include a dot or a slash to search by web address. "
                      "An item another outlet also carried may be held under that outlet's "
                      "address, so try its title too. IPR does not read every section of a "
                      "source: each source's page says what it reads. You can also browse "
                      "every record by week", words)
        self.assertIn("the original title unless a source-use decision withholds it", words)
        self.assertNotIn("original title always", words)
        # The field reads an address only when the query has a dot or a slash.
        self.assertIn("if you include a dot or a slash, as in pacom.mil", words)
        self.assertNotIn("part of a web address", self.page("archive.html"))
        self.assertTrue([r for r in self.records if "pacom.mil" in (r["source_url"] or "")])
        # Exported records carry no address; the display fields do, so every
        # stored record is found by the address its own page shows.
        self.assertFalse([r["id"] for r in self.records
                          if r["record_type"] == "archive_record" and r["source_url"]])
        display = json.loads((self.out / "archive-research-index.json")
                             .read_text("utf-8"))["display"]
        self.assertEqual({k: v["url"] for k, v in display.items()},
                         {"record:%d" % r["id"]: r["url"] for r in self.data["corpus"]})

    def test_each_source_page_says_what_ipr_reads(self):
        for slug, scope in SOURCE_SCOPE.items():
            with self.subTest(source=slug):
                self.assertIn("What IPR reads " + scope, text_of(self.page("source/%s.html" % slug)))

    def test_new_counts_every_item_a_run_stored(self):
        results = {r["source_slug"]: r for r in self.data["run_results"]}
        for slug, row in self.coverage_rows().items():
            stored = results[slug]
            with self.subTest(source=slug):
                self.assertEqual(int(row.select_one('td[data-label="New"]').get_text()),
                                 gp.stored_new(SimpleNamespace(**{k: stored[k] for k in (
                                     "status", "new_documents", "relevance_rejected")})))


if __name__ == "__main__":
    unittest.main()
