"""The editor's daily page must never turn missing evidence into good news."""
import io
import json
import re
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

import editor_daily_page as page  # noqa: E402
# Imported before any test patches `ensure`, which these modules would keep.
from tests import test_source_liveness_governed as governed  # noqa: E402

NOON = datetime(2026, 12, 24, 17, 0, tzinfo=timezone.utc)  # 12:00 in New York
NIGHT = datetime(2026, 12, 25, 2, 0, tzinfo=timezone.utc)  # 21:00 in New York, same day
TODAY, YESTERDAY = date(2026, 12, 24), date(2026, 12, 23)
GAINED = "IPR's records last gained something new from it on"
ACT = "## Does anyone need to do something today?\n\n"
NOTHING = ACT + "**No.** You have nothing to send today."
WAITING_ONLY = (ACT + "**No repair is urgent.** Send the site's engineer any item under "
                '"Waiting for repair" that you have not sent before.\n')


def row(identity, desk="china", kind="archive_record", **extra):
    return {"id": identity, "desks": [desk], "record_type": kind, "date": "2026-12-24",
            "title": "Title of " + identity, "original_title": None,
            "source_url": None, "ipr_url": "https://indopacificrecord.org/record/%s.html"
            % identity, **extra}


def gap(state="UNHEALTHY", failure_class=None, desk="korea", name="Ministry releases", **extra):
    return {"desk": desk, "slug": name, "name": name, "state": state,
            "failure_class": failure_class, "last_seen": "2026-12-11", **extra}


def facts(**changes):
    return {"now": NIGHT, "marker": TODAY, "gaps": [], "analysis_blocked": False,
            "key_check": (True, TODAY, None), "korea_run": (0, ""),
            "published_at": NIGHT - timedelta(hours=3), "live_matches": True,
            "published_cleanly": True, "run_days": set(), "originals": (0, None),
            "index_before": [row("1")], "index": [row("1"), row("2")],
            "desks": [("china", "China Desk", "china.html"),
                      ("korea", "South Korea Desk", "korea.html")], **changes}


class Reassurance(unittest.TestCase):
    def test_initial_delivery_before_daily_does_not_claim_an_empty_source_or_success(self):
        initial = gap(state="INERT", desk="taiwan", name="Foreign ministry",
                      last_seen="2026-12-23", last_good_run=None, latest_failed_run=None)
        output = page.render(facts(gaps=[initial]))
        self.assertIn("IPR added material on 23 December 2026", output)
        self.assertIn("Its first Daily check is pending.", output)
        self.assertNotIn("has not started publishing", output)
        for change in ({"last_seen": None}, {"last_good_run": "2026-12-22"},
                       {"latest_failed_run": "2026-12-24"}):
            other = page.render(facts(gaps=[{**initial, **change}]))
            self.assertNotIn("first Daily check is pending", other)
            self.assertIn("Daily has no current collection result", other)

    def test_taiwan_leads_keep_dates_and_other_desks_separate(self):
        item = row("12", title="Cross-Strait meeting")
        day = facts(desks=[("taiwan", "Taiwan Desk", "taiwan.html"), ("china", "China Desk", "china.html")],
                    index=[item, item, row("4", "taiwan", "official_link", title="Taipei release"),
                           row("3", title="Taiwan last week", date="2025-12-01")],
                    taiwan_receipt=("2026-12-24", 33, 7))
        leads = "\n".join(page.taiwan_leads(day))
        self.assertEqual(1, leads.count("Cross-Strait meeting"))
        self.assertNotIn("last week", leads)
        self.assertNotIn("Taipei release", leads)
        self.assertIn("7 were held", leads)
        self.assertIn("1 official link", page.desk_lines(day)[0][2])

    def test_manual_research_does_not_report_a_quiet_or_failed_collection(self):
        day = facts(desks=[("taiwan", "Taiwan Desk", "taiwan.html")],
                    research_desks=["taiwan"], index=[row("2", "taiwan", "human_analysis")])
        table, links = page.desk_lines(day)
        self.assertIn("Manual research | No scheduled collection", table[-1])
        self.assertNotIn("Nothing new", table[-1])
        self.assertFalse(links)

    def test_a_routine_day_asks_nothing_of_anyone(self):
        text = page.render(facts())
        self.assertIn(ACT + "**No.**", text)
        self.assertIn("| 1 record | 24 December 2026 |", text)
        self.assertIn("| Nothing new | Unknown |", text)

    def test_every_missing_piece_of_evidence_withholds_the_no(self):
        for name in ("marker", "gaps", "analysis_blocked", "published_at", "live_matches",
                     "published_cleanly", "originals", "korea_run", "index", "index_before",
                     "run_days", "key_check"):
            with self.subTest(name):
                text = page.render(facts(**{name: None}))
                self.assertNotIn(ACT + "**No.**", text)
                self.assertIn(ACT + "1. **", text)

    def test_unreadable_lists_are_unknown_and_never_nothing_new(self):
        for name in ("index", "index_before"):
            with self.subTest(name):
                text = page.render(facts(**{name: None}))
                self.assertNotIn("Nothing new", text)
                self.assertIn("| Unknown |", text)

    def test_a_missed_update_is_seen_after_a_republish_of_older_data(self):
        text = page.render(facts(marker=YESTERDAY))
        self.assertIn("Daily update: **No.**", text)
        self.assertIn("Public site: **Yes.**", text)
        self.assertNotIn(ACT + "**No.**", text)

    def test_an_update_still_due_is_not_called_missed(self):
        text = page.render(facts(now=NOON, marker=YESTERDAY,
                                 published_at=NOON - timedelta(hours=15)))
        self.assertIn("Today's update had not finished when this page was made. "
                      "Check tomorrow's page.", text)
        self.assertIn(ACT + "**No.**", text)
        older = page.render(facts(now=NOON, marker=YESTERDAY - timedelta(days=1)))
        self.assertNotIn(ACT + "**No.**", older)

    def test_a_marker_from_the_future_is_not_a_finished_update(self):
        self.assertIn("**Unknown.**", page.update_status(date(2026, 12, 25), NIGHT)[0])

    def test_an_older_public_copy_and_a_blocked_ai_account_name_who_acts(self):
        text = page.render(facts(live_matches=False, analysis_blocked=True))
        self.assertIn("serving an older copy", text)
        self.assertIn("The site's engineer should act", text)
        self.assertIn("The owner should act: Check the spending limit", text)

    def test_a_desk_held_by_the_publisher_is_not_reported_as_current(self):
        text = page.render(facts(published_cleanly=False))
        self.assertIn("**Partly.**", text)
        self.assertIn("One desk or the whole site may still show its last good version", text)
        self.assertNotIn("**No.** The update", text)

    def test_a_missed_update_explains_a_failed_publishing_run_without_hiding_a_held_desk(self):
        missed = facts(marker=date(2026, 12, 22), published_cleanly=False)
        text = page.render(missed)
        self.assertNotIn("Readers may be seeing an older copy", text)
        self.assertIn("The missed update may be the only cause", text)
        self.assertIn("check whether a desk is held at older pages", text)
        self.assertIn("One desk or the whole site may still show its last good version", text)
        older = page.render(facts(marker=date(2026, 12, 22), published_cleanly=False,
                                  live_matches=False))
        self.assertIn("Readers may be seeing an older copy", older)
        self.assertNotIn("only cause", page.render(facts(published_cleanly=False)))

    def test_the_page_never_claims_complete_coverage(self):
        self.assertIn("That does not prove that every release is on the site", page.render(facts()))


class MissedDays(unittest.TestCase):
    """The page is scheduled at 01:27 UTC and GitHub can start it hours late."""

    # (UTC time of the build, New York date then, what is said for a marker of
    # that date, the date before, and two days before)
    BUILDS = (
        # winter
        ((2026, 12, 24, 23, 47), date(2026, 12, 24), "today", "waiting", "missed-today"),
        ((2026, 12, 25, 1, 17), date(2026, 12, 24), "today", "missed-today", "missed-today"),
        ((2026, 12, 25, 6, 30), date(2026, 12, 25), "today", "yesterday", "missed-yesterday"),
        ((2026, 12, 25, 10, 0), date(2026, 12, 25), "today", "yesterday", "missed-yesterday"),
        # summer
        ((2026, 7, 14, 23, 47), date(2026, 7, 14), "today", "waiting", "missed-today"),
        ((2026, 7, 15, 1, 17), date(2026, 7, 14), "today", "missed-today", "missed-today"),
        ((2026, 7, 15, 6, 30), date(2026, 7, 15), "today", "yesterday", "missed-yesterday"),
        ((2026, 7, 15, 10, 0), date(2026, 7, 15), "today", "yesterday", "missed-yesterday"),
    )

    def test_each_build_time_judges_the_day_that_should_be_complete(self):
        for when, today, *expected in self.BUILDS:
            now = datetime(*when, tzinfo=timezone.utc)
            yesterday = today - timedelta(days=1)
            for age, outcome in enumerate(expected):
                with self.subTest(when=when, marker_age=age):
                    text, act = page.update_status(today - timedelta(days=age), now)
                    wanted = {
                        "today": "**Yes.** Today's update finished.",
                        "waiting": "Today's update had not finished",
                        "yesterday": "**Yes.** The update for %s finished." % page.day(yesterday),
                        "missed-today": "**No.** The update for %s was missed" % page.day(today),
                        "missed-yesterday": "**No.** The update for %s was missed"
                                            % page.day(yesterday),
                    }[outcome]
                    self.assertIn(wanted, text)
                    self.assertEqual(outcome.startswith("missed"), act)

    def test_a_missed_day_before_a_finished_one_is_said(self):
        ran = {TODAY, TODAY - timedelta(days=2)}
        self.assertIn("The update for 23 December 2026 did not run.",
                      page.render(facts(run_days=ran)))

    def test_a_missed_day_is_claimed_only_on_evidence(self):
        for name, ran in (("unreadable", None), ("no rows", set()), ("it ran", {
                TODAY, YESTERDAY, TODAY - timedelta(days=2)}), ("history too short", {TODAY})):
            with self.subTest(name):
                self.assertNotIn("did not run", page.render(facts(run_days=ran)))

    def test_stored_runs_are_dated_in_new_york_with_room_near_midnight(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "runs.db")
            conn = sqlite3.connect(db)
            conn.execute("CREATE TABLE scrape_runs (id INTEGER PRIMARY KEY, started_at TEXT, "
                         "completed_at TEXT, articles_new INTEGER, errors TEXT)")
            conn.executemany("INSERT INTO scrape_runs (started_at, completed_at) VALUES (?, ?)",
                             [("2026-12-21 18:00:00", "2026-12-21 18:30:00"),
                              ("2026-12-23 05:05:00", "2026-12-23 05:30:00"),
                              ("2026-12-24 18:00:00", None)])
            conn.commit()
            conn.close()
            with mock.patch("sys.stderr"), mock.patch.object(page, "git", side_effect=OSError), \
                    mock.patch.object(page.urllib.request, "urlopen", side_effect=OSError), \
                    mock.patch("core.corpus_store.ensure", side_effect=OSError):
                found = page.gather(db, NIGHT)
        self.assertEqual({date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23)},
                         found["run_days"])


class Expiry(unittest.TestCase):
    def test_a_page_lasts_until_the_next_one_should_have_replaced_it(self):
        for now, end in (
                ("2026-12-24T01:27", "2026-12-25T08:00"),   # built on time, the evening before
                ("2026-12-25T01:30", "2026-12-26T08:00"),   # built a few minutes late
                ("2026-12-24T08:00", "2026-12-25T08:00"),   # built seven hours late
                ("2026-12-24T18:00", "2026-12-25T08:00"),   # built by hand in the afternoon
                ("2026-07-01T01:30", "2026-07-02T08:00")):  # summer time
            with self.subTest(now=now):
                built = datetime.fromisoformat(now).replace(tzinfo=timezone.utc)
                self.assertEqual(datetime.fromisoformat(end).replace(tzinfo=page.NEW_YORK),
                                 page.expires(built))

    def test_the_first_line_says_when_to_stop_trusting_the_page(self):
        first = page.render(facts()).splitlines()[0]
        self.assertIn("past 8 a.m. New York time on", first)
        self.assertIn("out of date", first)
        self.assertIn("tell the site's engineer", first)


class Sources(unittest.TestCase):
    def test_a_repair_that_can_wait_is_not_a_task_for_today(self):
        text = page.render(facts(gaps=[gap(failure_class="processing")]))
        self.assertIn(WAITING_ONLY, text)
        self.assertNotIn("nothing to send", text)
        self.assertIn("## Waiting for repair", text)
        self.assertIn("Send each item once, and again if the sources, problem, or person it names "
                      "change.", text)
        self.assertNotIn("What the editor does", text)
        both = page.render(facts(gaps=[gap(failure_class="processing"),
                                       gap(failure_class="collection")]))
        self.assertNotIn("**No", both)
        self.assertIn('Also send any unsent item under "Waiting for repair".', both)
        self.assertNotIn("Also send", page.render(facts(gaps=[gap(failure_class="collection")])))
        self.assertLess(both.index("What the editor does"), both.index("## Waiting for repair"))

    def test_a_failed_run_is_a_task_for_today_whatever_its_class(self):
        for name in ("collection", "processing", "publication"):
            with self.subTest(name):
                text = page.render(facts(gaps=[gap(failure_class=name,
                                                   latest_failed_run="2026-12-24")]))
                self.assertNotIn("**No.**", text)
                self.assertNotIn("Waiting for repair", text)
                self.assertNotIn("Collection and everything already", text)
                self.assertNotIn("nothing here is urgent", text)

    def test_a_routine_day_has_no_repair_list(self):
        self.assertNotIn("Waiting for repair", page.render(facts()))

    def test_a_source_with_no_class_is_not_called_quiet(self):
        entry = gap(last_seen="2026-12-24", latest_failed_run="2026-12-24",
                    latest_failed_status="adapter_error")
        text = page.render(facts(gaps=[entry]))
        self.assertIn("Ministry releases (South Korea Desk) has a problem getting new material "
                      "that needs checking", text)
        self.assertNotIn("added nothing new", text)
        self.assertNotIn("publisher is quiet or", text)

    def test_three_sources_take_a_serial_comma_and_agree(self):
        what = page.actions(facts(gaps=[gap(name=n) for n in ("A", "B", "C")]))[0][0][0]
        self.assertIn("A (South Korea Desk), B (South Korea Desk), and C (South Korea Desk) "
                      "each have a problem getting new material", what)

    def test_the_wording_is_plain(self):
        what = page.actions(facts(gaps=[gap(failure_class="processing")]))[1][0][0]
        self.assertIn("some items have no published explanation yet", what)
        failed = page.actions(facts(gaps=[gap(failure_class="processing",
                                              latest_failed_run="2026-12-24")]))[0][0][0]
        self.assertNotIn("no published explanation", failed)
        korea = gap(failure_class="publication", slug="kr_policy_mnd_releases",
                    last_seen="2026-12-24")
        what = page.actions(facts(gaps=[korea], originals=(27, "2026-12-11")))[1][0][0]
        self.assertIn("official links are appearing, but some full original texts are not "
                      "published yet", what.lower())
        for count in (None, (0, None)):
            self.assertNotIn("links are appearing",
                             page.actions(facts(gaps=[korea], originals=count))[1][0][0])

    def test_waiting_korea_originals_have_their_own_wording(self):
        korea = gap(failure_class="publication", slug="kr_policy_mnd_releases",
                    last_seen="2026-12-24")
        do = page.actions(
            facts(gaps=[korea], originals=(27, "2026-12-11")))[1][0][2]
        self.assertEqual("Use the private processing records to tell stopped items from stuck "
                         "ones.", do)

    def test_waiting_korea_originals_are_shown_without_a_warning(self):
        text = page.render(facts(originals=(27, "2026-12-11")))
        self.assertIn("original texts waiting to be published: 27, the oldest waiting since "
                      "11 December 2026.", text)
        self.assertIn("published: Unknown.", page.render(facts(originals=None)))
        self.assertIn("published: none.", page.render(facts()))

    def test_the_count_is_the_daily_run_s_own(self):
        with mock.patch("sys.stderr"), mock.patch.object(page, "git", side_effect=OSError), \
                mock.patch.object(page.urllib.request, "urlopen", side_effect=OSError), \
                mock.patch("core.corpus_store.ensure", side_effect=OSError), \
                mock.patch.object(page.sqlite3, "connect", return_value=mock.MagicMock(
                    **{"__enter__.return_value.execute.return_value.fetchone.return_value":
                       None})), \
                mock.patch("pipeline._korea_originals_waiting",
                           return_value="originals_waiting: 27, oldest waiting since 2026-12-11"):
            self.assertEqual((27, "2026-12-11"), page.gather("x.db", NIGHT)["originals"])

    def test_sources_with_one_cause_are_one_action(self):
        found = page.actions(facts(gaps=[gap(name="First", failure_class="collection"),
                                         gap(name="Second", failure_class="collection")]))[0]
        self.assertEqual(1, len(found))
        self.assertIn("First (South Korea Desk) and Second (South Korea Desk)", found[0][0])

    def test_a_waiting_item_carries_the_stored_date_that_identifies_it(self):
        one = page.actions(facts(gaps=[gap(failure_class="processing")]))[1][0][0]
        self.assertTrue(one.endswith("(%s 11 December 2026)." % GAINED), one)
        two = page.actions(facts(gaps=[
            gap(name="First", failure_class="processing"),
            gap(name="Second", failure_class="processing", last_seen="2026-12-19")]))[1][0][0]
        self.assertIn("First (South Korea Desk; %s 11 December 2026) and Second (South Korea "
                      "Desk; %s 19 December 2026)" % (GAINED, GAINED), two)
        none = page.actions(facts(gaps=[gap(failure_class="processing", last_seen=None)]))
        self.assertNotIn(GAINED, none[1][0][0])
        korea = gap(failure_class="publication", slug="kr_policy_mnd_releases",
                    last_seen="2026-12-24")
        what = page.actions(facts(gaps=[korea], originals=(27, "2026-12-11")))[1][0][0]
        self.assertTrue(what.endswith("(oldest waiting since 11 December 2026)."), what)
        undated = page.actions(facts(gaps=[korea], originals=(27, None)))[1][0][0]
        self.assertNotIn("(", undated.split("published yet")[1])

    def test_known_conditions_are_shown_without_a_task(self):
        for state in page.KNOWN_TEXT:
            with self.subTest(state):
                text = page.render(facts(gaps=[gap(state=state)]))
                self.assertIn(ACT + "**No.**", text)
                self.assertIn("Already known", text)

    def test_a_state_this_page_does_not_know_still_asks_for_action(self):
        today, repair = page.actions(facts(gaps=[gap(state="NEW", failure_class="x")]))
        self.assertEqual((1, 0), (len(today), len(repair)))

    def test_every_state_and_class_the_health_check_can_return_has_wording(self):
        import check_source_liveness as liveness
        self.assertLessEqual(set(liveness.NOTICE_STATES), set(page.KNOWN_TEXT))
        for name in ("collection", "processing", "publication", liveness.PARTIAL_LISTING):
            self.assertIn(("UNHEALTHY", name), page.SOURCE_TEXT)


class KoreaOriginals(unittest.TestCase):
    """The reason comes from the failed run's own warning, or none is given."""

    WAITING = (27, "2026-12-11")

    def korea_run(self, message="", conclusions=("failure",), refused=(),
                  events=()):
        def reply(request, **_):
            url = request.full_url
            if any(url.endswith(part) for part in refused):
                raise OSError("refused")
            if url.endswith("/annotations"):
                body = [{"message": "Node.js is deprecated."}, {"message": message}]
            elif url.endswith("/jobs"):
                body = {"jobs": [{"id": 7, "conclusion": "failure"}]}
            else:
                body = {"workflow_runs": [{"conclusion": conclusion,
                                           "event": events[n] if n < len(events) else "schedule",
                                           "jobs_url": "https://api.example/jobs"}
                                          for n, conclusion in enumerate(conclusions)]}
            return io.BytesIO(json.dumps(body).encode())

        with mock.patch("sys.stderr"), mock.patch.object(page, "git", side_effect=OSError), \
                mock.patch.object(page.urllib.request, "urlopen", side_effect=reply), \
                mock.patch("core.corpus_store.ensure", side_effect=OSError), \
                mock.patch.object(page.sqlite3, "connect", side_effect=page.sqlite3.Error):
            return page.gather("x.db", NIGHT)["korea_run"]

    def test_the_publisher_s_own_warning_is_read(self):
        from scripts.admit_korea_standing_original_texts import hold_notice
        for code, wanted in (
                ("official_policy_unavailable_www_kogl_or_kr_connection_closed",
                 "could not be read"),
                ("official_policy_terms_changed_www_kogl_or_kr", "changed"),
                ("previously_published_korea_original_changed", "")):
            with self.subTest(code):
                self.assertEqual((1, wanted), self.korea_run(hold_notice(code, {})))
        unread = hold_notice("official_policy_unavailable_www_kogl_or_kr", {})
        self.assertEqual((0, ""), self.korea_run(unread, conclusions=("success", "failure")))

    def test_failed_attempts_are_counted_back_to_the_last_success(self):
        self.assertEqual((3, ""), self.korea_run(conclusions=(
            "failure", "cancelled", "timed_out", "skipped", "failure", "success", "failure")))

    def test_a_pull_request_run_does_not_hide_the_failures_on_main(self):
        self.assertEqual((2, ""), self.korea_run(conclusions=("success", "failure", "failure"),
                                                 events=("pull_request",)))

    def test_a_refused_read_is_unknown_and_never_no_problem(self):
        for part in ("/jobs", "/annotations"):
            with self.subTest(part):
                self.assertEqual((2, None), self.korea_run(
                    conclusions=("failure", "failure"), refused=(part,)))
        self.assertIsNone(self.korea_run(refused=("per_page=10",)))
        self.assertIsNone(self.korea_run(conclusions=()))
        once = page.render(facts(originals=self.WAITING, korea_run=(1, None)))
        self.assertNotIn("nothing to send", once)
        self.assertIn("could not be read: why the latest attempt to publish those original "
                      "texts failed.", once)
        self.assertIn("failed, and the reason could not be read.", once)
        twice = page.render(facts(originals=self.WAITING, korea_run=(2, None)))
        # The unread reason could be a changed licence page, so it is for today.
        self.assertNotIn("No repair is urgent", twice)
        self.assertIn("could not be read: why the latest attempt to publish those original "
                      "texts failed.", twice)
        self.assertIn("the latest attempts failed, and the reason could not be read", twice)
        lost = page.render(facts(originals=self.WAITING, korea_run=None))
        self.assertIn("Whether the latest attempt to publish them worked could not be read.",
                      lost)
        self.assertNotIn("nothing to send", lost)

    def test_one_failed_attempt_is_only_a_sentence_in_the_originals_line(self):
        for why, phrase in (("could not be read", "an official licence page could not be read. "
                             "The site tries again every day."),
                            ("", "This page has no record of the reason.")):
            with self.subTest(why):
                text = page.render(facts(originals=self.WAITING, korea_run=(1, why)))
                self.assertIn(NOTHING, text)
                self.assertNotIn("Waiting for repair", text)
                self.assertIn(phrase, text)
                self.assertIn("The ministry's official links remain available.", text)
                self.assertNotIn("tell the owner", text)
                self.assertEqual("licence" in phrase, "Leave the hold in place." in text)

    def test_a_licence_page_unread_twice_waits_for_the_owner(self):
        text = page.render(facts(originals=self.WAITING, korea_run=(2, "could not be read")))
        self.assertIn(ACT + '**No repair is urgent.** Send any item under "Waiting for repair" '
                      "that you have not sent before to the person it names, the site's "
                      "engineer or the owner.\n", text)
        repair = text.split("## Waiting for repair")[1].split("## Did it run")[0]
        for phrase in ("the latest one could not read an official licence page (oldest waiting "
                       "since 11 December 2026).", "The owner should act", "Leave the hold",
                       "official links remain available", "Do not publish by hand or use a "
                       "substitute page."):
            self.assertIn(phrase, repair)

    def test_failures_with_no_licence_warning_are_the_engineer_s(self):
        text = page.render(facts(originals=self.WAITING, korea_run=(2, "")))
        self.assertIn(WAITING_ONLY, text)
        self.assertIn("the latest attempts failed, and this page has no record of the reason",
                      text)
        self.assertIn("The site's engineer should act: Find out why the attempts fail.", text)
        self.assertNotIn("licence", text)

    def test_nothing_waiting_means_no_korea_item(self):
        for why in ("changed", "could not be read", "", None):
            with self.subTest(why):
                text = page.render(facts(korea_run=(5, why)))
                self.assertIn(NOTHING, text)
                self.assertNotIn("licence", text)

    def test_the_stalled_originals_are_listed_once(self):
        korea = gap(failure_class="publication", slug="kr_policy_mnd_releases",
                    last_seen="2026-12-24")
        for run in ((1, "changed"), (2, "could not be read"), (2, "")):
            with self.subTest(run):
                text = page.render(facts(gaps=[korea], originals=self.WAITING, korea_run=run))
                self.assertNotIn("official links are appearing", text)
        self.assertIn("official links are appearing", page.render(
            facts(gaps=[korea], originals=self.WAITING, korea_run=(1, ""))))

    def test_a_changed_licence_page_is_the_owner_s_to_decide_in_the_first_answer(self):
        for waiting in (self.WAITING, None):
            with self.subTest(waiting):
                text = page.render(facts(originals=waiting, korea_run=(1, "changed"),
                                         gaps=[gap(failure_class="processing")]))
                self.assertNotIn("nothing to send", text)
                self.assertIn(ACT + "1. **", text)
                self.assertIn("**An official licence page changed", text)
                self.assertIn("Avoid: Leave the hold in place.", text)
                self.assertIn("The owner should act: Read the changed page", text)
                self.assertIn("send each numbered item to the person it names", text)
        late = page.render(facts(originals=self.WAITING, korea_run=(3, "changed"),
                                 marker=date(2026, 12, 22)))
        self.assertIn(ACT + "1. **An official licence page changed", late)


class Readers(unittest.TestCase):
    def test_an_explanation_that_replaces_a_link_is_not_a_new_release(self):
        url = "https://publisher.example/release"
        before = [row("link", kind="official_link", source_url=url)]
        after = [row("explained", kind="machine_explanation", source_url=url)]
        self.assertEqual([], page.newly_listed(before, after))

    def test_a_link_without_its_own_page_goes_to_the_publisher(self):
        item = row("2", ipr_url=None, source_url="https://publisher.example/2")
        self.assertIn("](https://publisher.example/2)", page.render(facts(index=[item])))

    def test_a_publisher_title_cannot_add_links_markup_or_mentions(self):
        item = row("2", title="a](https://evil.example) <img> | @someone\n# heading")
        line = next(l for l in page.render(facts(index=[item])).splitlines() if "evil" in l)
        self.assertIn(r"a\](https evil.example)", line)
        for mark in ("<img>", "@someone", "# heading", " | "):
            self.assertNotIn(mark, line)

    def test_a_long_title_cannot_be_cut_into_a_live_link(self):
        title = "x" * 137 + "[](https://evil.example)"
        item = row("2", title=title)
        line = next(l for l in page.render(facts(index=[item])).splitlines() if "xxx" in l)
        self.assertEqual(1, len(re.findall(r"(?<!\\)\]\(", line)), line)
        for cut in range(130, 141):
            with self.subTest(cut):
                text = page.title_of(row("2", title="x" * cut + "]" * 5))
                self.assertIsNone(re.search(r"(?<!\\)(\\\\)*\\$", text))

    def test_bare_addresses_and_mentions_in_titles_stay_text(self):
        text = page.title_of(row("2", title="See HTTPS://evil.example and www.evil.example @x"))
        for live in ("://", "www.", "@"):
            self.assertNotIn(live, text)

    def test_a_publisher_url_cannot_break_out_of_its_link(self):
        item = row("2", ipr_url=None, source_url="https://publisher.example/a)@someone(b")
        line = next(l for l in page.render(facts(index=[item])).splitlines() if "Title of" in l)
        self.assertTrue(line.endswith("](https://publisher.example/a%29@someone%28b)"), line)
        for bad in ("https://publisher.example/a) @someone", "javascript:alert(1)"):
            with self.subTest(bad):
                text = page.render(facts(index=[row("2", ipr_url=None, source_url=bad)]))
                self.assertIn("- China Desk: Title of 2\n", text)
                self.assertNotIn(bad, text)

    def test_a_placeholder_label_is_replaced_and_a_stored_title_is_used(self):
        for desk, label, issuer, said in (
                ("korea", "DAPA official press release 156787009",
                 "Republic of Korea Defense Acquisition Program Administration",
                 "Korea Defense Acquisition Program Administration"),
                ("japan", "Source metadata — Japan Coast Guard record 9802",
                 "Japan Coast Guard", "Japan Coast Guard"),
                ("indonesia", "Source metadata — Kemhan release of 2026-12-24",
                 "Kementerian Pertahanan Republik Indonesia", "Indonesia Ministry of Defense")):
            with self.subTest(label):
                item = row("2", desk, title=label, issuer=issuer)
                self.assertEqual("%s release dated 24 December 2026 (no title available)" % said,
                                 page.title_of(item))
                self.assertEqual("Stored", page.title_of({**item, "original_title": "Stored"}))
                self.assertIn("release with no date recorded (no title available)",
                              page.title_of({**item, "date": None}))

    def test_an_example_with_no_title_links_to_its_page_on_the_site(self):
        item = row("2", title="Source metadata — AFP release 77",
                   issuer="Armed Forces of the Philippines")
        self.assertIn("- China Desk: [Armed Forces of the Philippines release dated 24 December "
                      "2026 (no title available)](https://indopacificrecord.org/record/2.html)\n",
                      page.render(facts(index=[item])))

    def test_an_item_with_no_stored_title_is_described_and_linked(self):
        for stored in (None, "", "  "):
            with self.subTest(stored=stored):
                item = row("2", "korea", title=stored,
                           issuer="Republic of Korea Ministry of National Defense")
                said = ("Korea Ministry of National Defense release dated 24 December 2026 "
                        "(no title available)")
                self.assertEqual(said, page.title_of(item))
                self.assertIn("[%s](https://indopacificrecord.org/record/2.html)" % said,
                              page.render(facts(index=[item])))

    def test_an_unconfirmed_site_is_not_described_as_reaching_readers(self):
        for change in ({"live_matches": False}, {"live_matches": None},
                       {"published_cleanly": False}):
            with self.subTest(change):
                text = page.render(facts(**change))
                self.assertIn("| Saved in the last 24 hours, not yet confirmed on the site |",
                              text)
                self.assertNotIn("New on the site", text)
                self.assertNotIn("What reached readers", text)
        self.assertIn("| New on the site in the last 24 hours |", page.render(facts()))

    def test_a_large_day_stays_short(self):
        text = page.render(facts(index=[row(str(n)) for n in range(2, 400)]))
        self.assertIn("| 398 records |", text)
        self.assertEqual(page.LINKS_PER_DESK, text.count("\n- China Desk: "))


class DailyPageFacts(unittest.TestCase):
    def test_the_date_of_an_arrival_is_not_called_the_items_date(self):
        what = page.actions(facts(gaps=[gap(failure_class="collection")]))[0][0][0]
        self.assertIn("%s 11 December 2026" % GAINED, what)
        # The public database cannot see what was collected and not released.
        self.assertNotIn("reached IPR", what)
        bis = gap(failure_class="collection", slug="us_bis_official_links")
        what = page.actions(facts(gaps=[bis]))[0][0][0]
        self.assertIn("the newest reading of its list in IPR's records is from 11 December 2026",
                      what)
        self.assertNotIn(GAINED, what)

    def test_every_source_with_an_unexplained_link_is_named(self):
        def link(identity, issuer, source, desk="indonesia", kind="official_link"):
            return row(identity, desk, kind, issuer=issuer, source=source,
                       source_url="https://example.org/" + identity)

        explained = link("5", "Armed Forces of the Philippines", "AFP")
        cited = link("6", "A cited body", "Cited")
        cited["desks"] = []
        index = [link("1", None, "Kemhan"),
                 link("2", "Republic of Korea Ministry of National Defense", "Policy Briefing",
                      "korea", "preserved_original"),
                 link("3", "Ministry of Defence, Singapore", "MINDEF", "singapore"),
                 link("4", "A new publisher", "New"), explained,
                 {**explained, "id": "5e", "record_type": "machine_explanation"}, cited]
        line = page.unexplained_line(index)
        self.assertIn(": A new publisher, Indonesia Ministry of Defense, Korea Ministry of "
                      "National Defense, and Singapore Ministry of Defence. This page cannot see "
                      "whether each is waiting, stopped on purpose, stuck, or never planned.", line)
        self.assertNotIn("Philippines", line)
        self.assertNotIn("cited", line.lower())
        self.assertIn(line, page.render(facts(index=index)))
        self.assertTrue(page.unexplained_line([explained, index[-2]]).endswith(": none."))
        for unreadable in (None, []):
            self.assertTrue(page.unexplained_line(unreadable).endswith(": Unknown."), unreadable)

    def test_only_links_and_originals_count_and_any_explanation_explains(self):
        def item(identity, kind, url):
            return row(identity, "japan", kind, issuer=identity, source=identity, source_url=url)

        url = "https://example.org/release"
        for kind in page.KINDS:
            line = page.unexplained_line([item("Body", kind[0], url)])
            listed = kind[0] in ("official_link", "preserved_original")
            self.assertEqual(listed, "Body" in line, kind[0])
        for kind in ("machine_explanation", "reviewed_analysis", "reviewed_translation"):
            with self.subTest(kind):
                line = page.unexplained_line([item("Body", "official_link", url),
                                              item("Reader", kind, url)])
                self.assertTrue(line.endswith(": none."), line)

    def test_unread_source_health_claims_nothing_about_quiet_desks(self):
        claim = "Scheduled sources are checked for new material."
        self.assertIn(claim, page.render(facts()))
        self.assertNotIn(claim, page.render(facts(gaps=None)))

    def test_a_stopped_item_task_says_how_and_others_do_not_borrow_it(self):
        for cls in ("processing", "publication"):
            with self.subTest(cls):
                do = page.actions(facts(gaps=[gap(failure_class=cls)]))[1][0][2]
                self.assertEqual("Use the private processing records to tell stopped items from "
                                 "stuck ones.", do)
        do = page.actions(facts(gaps=[gap(failure_class="collection")]))[0][0][2]
        self.assertNotIn("processing records", do)

    def test_the_key_check_is_passed_failed_or_unknown(self):
        passed = page.render(facts())
        self.assertIn("- Access keys: three of the four GitHub access keys passed their check on 24 "
                      "December 2026. The fourth is not on this page.", passed)
        self.assertIn(ACT + "**No.**", passed)
        failed = page.render(facts(key_check=(False, YESTERDAY, None)))
        # The check exits 1 for one bad key, or for none: never say all three failed.
        self.assertIn("- Access keys: the check of three of the four GitHub access keys **failed** "
                      "on 23 December 2026, so at least one of them, or the check itself, needs "
                      "attention.", failed)
        self.assertNotIn("keys **failed** their check", failed)
        self.assertIn("**The daily check of three access keys failed on 23 December 2026.**",
                      failed)
        self.assertIn("The owner should act", failed)
        self.assertIn('Open the failed "GitHub token expiry check" run. ', failed)
        self.assertIn("Create a new key only if the run says to.", failed)
        self.assertNotIn("renew that key", failed)
        url = "https://github.com/VSSpowerlifting/IndoPacificRecord/actions/runs/1"
        self.assertIn('Open the failed "GitHub token expiry check" run at %s. ' % url,
                      page.render(facts(key_check=(False, YESTERDAY, url))))
        unknown = page.render(facts(key_check=None))
        self.assertIn("- Access keys: **Unknown.**", unknown)
        self.assertNotIn("passed their check", unknown)
        self.assertIn("a recent result of the daily check of access keys", unknown)
        for text in (passed, failed, unknown):
            self.assertIn('- Private backup: not covered here. See "Failed backup" in the '
                          "operator guide.", text)

    def test_only_a_recent_real_run_is_evidence_about_the_keys(self):
        def read(*runs):
            with mock.patch("sys.stderr"), mock.patch.object(page, "git", side_effect=OSError), \
                    mock.patch.object(page.urllib.request, "urlopen",
                                      side_effect=lambda *a, **k: io.BytesIO(
                                          json.dumps({"workflow_runs": runs}).encode())), \
                    mock.patch("core.corpus_store.ensure", side_effect=OSError), \
                    mock.patch.object(page.sqlite3, "connect", side_effect=page.sqlite3.Error):
                return page.gather("x.db", NIGHT)["key_check"]

        def run(conclusion, hours, event="schedule"):
            at = (NIGHT - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
            return {"conclusion": conclusion, "created_at": at, "event": event,
                    "html_url": "https://example.org/runs/%d" % hours}

        self.assertEqual((True, TODAY, "https://example.org/runs/9"), read(run("success", 9)))
        self.assertEqual((False, TODAY, "https://example.org/runs/9"),
                         read(run("cancelled", 1), run("success", 2, "pull_request"),
                              run("failure", 9), run("success", 33)))
        for skipped in ("skipped", "cancelled"):
            self.assertEqual((True, TODAY), read(run(skipped, 1), run("success", 9))[:2], skipped)
        self.assertEqual((True, TODAY - timedelta(days=1)), read(run("success", 35))[:2])
        self.assertIsNone(read(run("success", 37)))
        self.assertIsNone(read())

    def test_a_reason_given_by_an_item_is_not_repeated(self):
        waiting = {"originals": (27, "2026-12-11")}
        once = page.render(facts(korea_run=(1, ""), **waiting))
        self.assertIn("This page has no record of the reason.", once)
        twice = page.render(facts(korea_run=(2, ""), **waiting))
        self.assertIn("waiting since 11 December 2026.\n", twice)
        self.assertNotIn("The site tries again every day.", twice)
        self.assertEqual(1, twice.count("official links remain available"))


class Refusals(unittest.TestCase):
    def refused(self, state="LATEST_RUN_FAILED", last_good="2026-12-20", **extra):
        return gap(state=state, latest_failed_status="access_challenged",
                   last_good_run=last_good, **extra)

    def test_a_redirect_ipr_did_not_follow_is_not_called_a_refusal(self):
        entry = gap(state="LATEST_RUN_FAILED", latest_failed_status="disallowed_redirect",
                    last_good_run="2026-12-20")
        found = page.mark_refusals([entry], {})
        self.assertEqual([entry], found)
        self.assertNotIn("refused IPR's collector", page.render(facts(gaps=found)))

    def test_a_refusal_nobody_accepted_is_a_task(self):
        for state in ("LATEST_RUN_FAILED", "INERT"):
            text = page.render(facts(gaps=page.mark_refusals([self.refused(state)], {})))
            self.assertNotIn(ACT + "**No.**", text, state)
            self.assertNotIn("Already known", text, state)
            self.assertIn("refused IPR's collector at the latest check", text, state)

    def test_only_an_acceptance_that_covers_the_gap_keeps_it_quiet(self):
        from check_source_liveness import Acceptance
        accepted = {"Ministry releases": Acceptance(
            frozenset({"access_challenged"}), "decision", "2026-12-01")}
        for last_good, state in (("2026-11-17", "LATEST_RUN_FAILED"),
                                 ("2026-12-20", "REFUSED"), (None, "REFUSED")):
            found = page.mark_refusals([self.refused(last_good=last_good)], accepted)
            self.assertEqual(state, found[0]["state"], last_good)

    def test_gathering_marks_a_refusal_from_the_health_check(self):
        import weekend_source_liveness
        entry = self.refused()
        with mock.patch("sys.stderr"), mock.patch.object(page, "git", side_effect=OSError), \
                mock.patch.object(page.urllib.request, "urlopen", side_effect=OSError), \
                mock.patch("core.corpus_store.ensure"), \
                mock.patch.object(weekend_source_liveness, "compute", return_value={
                    "acceptance_problem": None, "gaps": [entry]}), \
                mock.patch.object(page.sqlite3, "connect", side_effect=page.sqlite3.Error):
            found = page.gather("x.db", NIGHT)
        self.assertEqual("REFUSED", found["gaps"][0]["state"])


class PersistingRefusals(unittest.TestCase):
    """The health check calls a refusal a failed run first and UNHEALTHY later.
    These run its own verdict on stored runs, on each day the refusal lasts."""

    SAID = "refused IPR's collector at the latest check"
    TELL = "Tell the owner, who has not accepted this gap."
    DAYS = (1, 2, 3, 5, 9, 12)

    def setUp(self):
        self.health = governed.liveness
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp, self.n = Path(tmp.name), 0

    def verdict(self, days, status="access_challenged", accepted=False, extra="",
                first=None, expectation=None, slot_lag=0, unread=""):
        """(finding, page) after `days` failed daily runs that began on 2 December."""
        good = first or ("gov_mil", "2026-11-30 12:00:00", "ok", 0, None)
        runs = [good]
        for n in range(1, days + 1):
            run = date(2026, 12, 1) + timedelta(days=n)
            target = run - timedelta(days=1 + slot_lag)
            runs.append(("gov_mil", "%s 15:25:55" % run, status, 1,
                         "collection %s (run 1-1, target %s)%s" % (status, target, extra)))
        self.n += 1
        history = self.health.governed_runs(governed.run_db(
            self.tmp / ("%d.db" % self.n), runs))["gov_mil"]
        today = date(2026, 12, 1) + timedelta(days=days)
        acceptance = governed.ACCEPTED if accepted else None
        found = self.health.assess(
            "gov_mil", 0, None, today, 7, expectation or governed.NSC_LIKE,
            runs=history, acceptance=acceptance)
        finding = self.health.Finding("gov_mil", "Ministry releases", 0, None, found, history)
        import weekend_source_liveness
        entry = weekend_source_liveness._entry(finding)
        gaps = page.mark_refusals(
            [{"desk": "korea", **entry}], {"gov_mil": acceptance} if acceptance else {},
            {"gov_mil": self.health.other_faults(finding, today)})
        return finding, page.render(facts(gaps=gaps))

    def test_a_refusal_is_said_on_every_day_it_lasts(self):
        states = []
        for days in self.DAYS:
            with self.subTest(days=days):
                finding, text = self.verdict(days)
                states.append(finding.verdict.state)
                self.assertEqual(1, text.count(self.SAID))
                self.assertEqual(1, text.count(self.TELL))
                self.assertNotIn("Already known", text)
                self.assertNotIn("new material is not coming in", text)
                self.assertNotIn("has a problem getting new material", text)
                self.assertNotIn("Waiting for repair", text)
        self.assertEqual(["HEALTHY"] * 2 + ["UNHEALTHY"] * 4, states)

    def test_an_accepted_refusal_stays_already_known(self):
        for days in self.DAYS:
            with self.subTest(days=days):
                text = self.verdict(days, accepted=True)[1]
                self.assertIn(ACT + "**No.**", text)
                self.assertIn("Already known", text)
                self.assertNotIn(self.SAID, text)

    def test_an_accepted_refusal_whose_collector_stopped_is_still_a_task(self):
        # The health check withholds the acceptance from a stale attempt.
        finding, text = self.verdict(5, accepted=True, slot_lag=4)
        self.assertEqual("UNHEALTHY", finding.verdict.state)
        self.assertIn("new material is not coming in", text)
        self.assertNotIn(self.SAID, text)

    def test_another_failure_keeps_its_own_wording(self):
        for status, said in (("fetch_failure", "new material is not coming in"),
                             ("adapter_error", "new material is not coming in")):
            with self.subTest(status):
                finding, text = self.verdict(5, status=status)
                self.assertEqual("UNHEALTHY", finding.verdict.state)
                self.assertIn(said, text)
                self.assertNotIn(self.SAID, text)
                self.assertNotIn(self.TELL, text)

    def test_a_refusal_does_not_hide_held_explanations_or_the_reverse(self):
        admitted = ("gov_mil", "2026-11-20 12:00:00", "ok", 0, "signed_held: 2", 1)
        for days in self.DAYS:
            with self.subTest(days=days):
                text = self.verdict(days, first=admitted, extra="; signed_held: 5")[1]
                self.assertEqual(1, text.count(self.SAID))
                self.assertEqual(1, text.count(self.TELL))
                self.assertIn("some items also have no published explanation yet", text)
                self.assertNotIn("The latest collection worked", text)
                self.assertLess(text.index(self.SAID), text.index("## Waiting for repair"))

    def test_each_second_fault_of_a_refused_source_has_wording(self):
        for cls in (self.health.PROCESSING, self.health.PUBLICATION,
                    self.health.PARTIAL_LISTING):
            self.assertIn(("REFUSED", cls), page.SOURCE_TEXT)
        entry = gap(latest_failed_status="access_challenged", latest_failed_run="2026-12-24",
                    last_good_run=None, failure_class="partial_listing")
        text = page.render(facts(gaps=page.mark_refusals(
            [entry], {}, {entry["slug"]: ("partial_listing",)})))
        self.assertIn(self.SAID, text)
        self.assertIn("some listing pages also did not load", text)

    def test_gathering_passes_the_health_check_s_other_faults_on(self):
        import weekend_source_liveness
        finding = self.verdict(5, first=("gov_mil", "2026-11-20 12:00:00", "ok", 0,
                                         "signed_held: 2", 1), extra="; signed_held: 5")[0]

        import check_source_liveness

        def compute(_db, _today, evaluate):
            evaluate()
            return {"acceptance_problem": None, "gaps": [
                {"desk": "korea", **weekend_source_liveness._entry(finding)}]}

        with mock.patch("sys.stderr"), mock.patch.object(page, "git", side_effect=OSError), \
                mock.patch.object(page.urllib.request, "urlopen", side_effect=OSError), \
                mock.patch("core.corpus_store.ensure"), \
                mock.patch.object(check_source_liveness, "evaluate",
                                  return_value=([finding], None)), \
                mock.patch.object(weekend_source_liveness, "compute", compute), \
                mock.patch.object(page.sqlite3, "connect", side_effect=page.sqlite3.Error):
            found = page.gather("x.db", NIGHT)
        self.assertEqual([None, "processing"], [g["failure_class"] for g in found["gaps"]])


class EmptyList(unittest.TestCase):
    def test_an_empty_published_list_is_not_good_news(self):
        for name in ("index", "index_before"):
            with self.subTest(name):
                text = page.render(facts(**{name: []}))
                self.assertNotIn("nothing to send", text)
                self.assertIn("could not be read: the list of what is on the site", text)
                self.assertIn("Find out why the page could not read it.", text)
                self.assertNotIn("Nothing new", text)


class Timestamps(unittest.TestCase):
    """GitHub ends times in Z, which datetime.fromisoformat rejects before Python 3.11."""

    def test_a_time_ending_in_z_is_read_as_python_3_9_reads_it(self):
        class Old(datetime):
            @classmethod
            def fromisoformat(cls, text):
                if text.endswith("Z"):
                    raise ValueError("Invalid isoformat string")
                return datetime.fromisoformat(text)

        runs = {"workflow_runs": [{"conclusion": "success", "event": "schedule",
                                   "created_at": "2026-12-25T01:00:00Z"}]}
        with mock.patch("sys.stderr"), mock.patch.object(page, "datetime", Old), \
                mock.patch.object(page, "git", return_value=b"2026-12-25T01:00:00Z\n"), \
                mock.patch.object(page.urllib.request, "urlopen",
                                  side_effect=lambda *a, **k: io.BytesIO(
                                      json.dumps(runs).encode())), \
                mock.patch("core.corpus_store.ensure", side_effect=OSError), \
                mock.patch.object(page.sqlite3, "connect", side_effect=page.sqlite3.Error):
            found = page.gather("x.db", NIGHT)
        self.assertIsNotNone(found["key_check"])
        self.assertIsNotNone(found["published_at"])


class Gathering(unittest.TestCase):
    def test_a_cancelled_publish_run_is_not_a_failure(self):
        runs = {"workflow_runs": [{"conclusion": "cancelled"}, {"conclusion": "skipped"},
                                  {"conclusion": "success"}]}
        with mock.patch("sys.stderr"), mock.patch.object(page, "git", side_effect=OSError), \
                mock.patch.object(page.urllib.request, "urlopen",
                                  side_effect=lambda *a, **k: io.BytesIO(
                                      json.dumps(runs).encode())), \
                mock.patch("core.corpus_store.ensure", side_effect=OSError), \
                mock.patch.object(page.sqlite3, "connect", side_effect=page.sqlite3.Error):
            self.assertTrue(page.gather("x.db", NIGHT)["published_cleanly"])

    def test_a_failed_read_is_unknown(self):
        with mock.patch("sys.stderr"):
            self.assertIsNone(page.attempt(lambda: 1 / 0))

    def test_an_unreadable_database_and_site_leave_every_answer_unknown(self):
        with mock.patch("sys.stderr"), \
                mock.patch.object(page, "git", side_effect=OSError), \
                mock.patch.object(page.urllib.request, "urlopen", side_effect=OSError), \
                mock.patch("core.corpus_store.ensure", side_effect=OSError), \
                mock.patch.object(page.sqlite3, "connect", side_effect=page.sqlite3.Error):
            found = page.gather("absent.db", NIGHT)
        for name in ("gaps", "key_check", "analysis_blocked", "published_at", "live_matches",
                     "published_cleanly", "index", "index_before", "run_days", "originals",
                     "korea_run"):
            self.assertIsNone(found[name], name)
        self.assertEqual(9, len(found["desks"]))
        self.assertIn(("taiwan", "Taiwan Desk", "taiwan.html"), found["desks"])
        self.assertEqual([], found["research_desks"])
        self.assertIn("taiwan.html) | Unknown | Unknown |",
                      page.render(found))
        self.assertNotIn(ACT + "**No.**", page.render(found))


if __name__ == "__main__":
    unittest.main()
