"""The editor's daily page must never turn missing evidence into good news."""
import io
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

import editor_daily_page as page  # noqa: E402

NOON = datetime(2026, 12, 24, 17, 0, tzinfo=timezone.utc)  # 12:00 in New York
NIGHT = datetime(2026, 12, 25, 2, 0, tzinfo=timezone.utc)  # 21:00 in New York, same day
TODAY, YESTERDAY = date(2026, 12, 24), date(2026, 12, 23)
ACT = "## Does anyone need to do something today?\n\n"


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
            "last_run": NIGHT - timedelta(hours=4), "faults_before": set(), "licence": None,
            "published_at": NIGHT - timedelta(hours=3), "live_matches": True,
            "published_cleanly": True, "run_days": None, "originals": (0, None),
            "index_before": [row("1")], "index": [row("1"), row("2")],
            "desks": [("china", "China Desk", "china.html"),
                      ("korea", "South Korea Desk", "korea.html")], **changes}


class Reassurance(unittest.TestCase):
    def test_a_routine_day_asks_nothing_of_anyone(self):
        text = page.render(facts())
        self.assertIn(ACT + "**No.**", text)
        self.assertIn("| 1 record | 24 December 2026 |", text)
        self.assertIn("| Nothing new | Unknown |", text)

    def test_every_missing_piece_of_evidence_withholds_the_no(self):
        for name in ("marker", "gaps", "analysis_blocked", "published_at", "live_matches",
                     "published_cleanly"):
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
        self.assertIn("It is not proof that every release is on the site", page.render(facts()))


class MissedDays(unittest.TestCase):
    """The page is scheduled at 01:17 UTC and GitHub can start it hours late."""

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
                ("2026-12-24T01:17", "2026-12-25T08:00"),   # built on time, the evening before
                ("2026-12-25T01:20", "2026-12-26T08:00"),   # built a few minutes late
                ("2026-12-24T08:00", "2026-12-25T08:00"),   # built seven hours late
                ("2026-12-24T18:00", "2026-12-25T08:00"),   # built by hand in the afternoon
                ("2026-07-01T01:20", "2026-07-02T08:00")):  # summer time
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
        old = gap(failure_class="processing")
        text = page.render(facts(gaps=[old], faults_before={page.fault(old)}))
        self.assertIn(ACT + "**No.** You have nothing to send today.", text)
        self.assertIn("## Waiting for repair", text)
        self.assertNotIn("What the editor does", text)
        both = page.render(facts(gaps=[gap(failure_class="processing"),
                                       gap(failure_class="collection")]))
        self.assertNotIn("**No.**", both)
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
        self.assertIn("new items arrive, but some have no published explanation yet", what)
        failed = page.actions(facts(gaps=[gap(failure_class="processing",
                                              latest_failed_run="2026-12-24")]))[0][0][0]
        self.assertNotIn("new items arrive", failed)
        korea = gap(failure_class="publication", slug="kr_policy_mnd_releases",
                    last_seen="2026-12-24")
        what = page.actions(facts(gaps=[korea], originals=(27, "2026-12-11")))[1][0][0]
        self.assertIn("official links are appearing, but some full original texts are not "
                      "published yet", what.lower())
        for count in (None, (0, None)):
            self.assertNotIn("links are appearing",
                             page.actions(facts(gaps=[korea], originals=count))[1][0][0])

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


class NewRepairs(unittest.TestCase):
    """A repair is sent once: NEW says which were not on the previous page."""

    def repair(self, name="Ministry releases", failure_class="processing", **extra):
        return gap(name=name, failure_class=failure_class, **extra)

    def test_a_new_repair_is_marked_and_the_first_answer_says_to_send_it(self):
        old, new = self.repair("Old"), self.repair("Fresh")
        text = page.render(facts(gaps=[old, new], faults_before={page.fault(old)}))
        self.assertIn(ACT + '**No repair is urgent.** Send each item marked NEW under "Waiting '
                      'for repair" to the site\'s engineer today.\n', text)
        self.assertIn("1. **NEW: Fresh (South Korea Desk)", text)
        self.assertIn("2. **Old (South Korea Desk)", text)

    def test_a_changed_count_or_date_or_a_failed_run_is_not_new(self):
        yesterday = {page.fault(self.repair(last_seen="2026-12-01", reason="3 waiting"))}
        today = self.repair(last_seen="2026-12-11", reason="4 waiting")
        text = page.render(facts(gaps=[today], faults_before=yesterday))
        self.assertIn("**No.** You have nothing to send today.", text)
        self.assertNotIn("NEW:", text)
        failed = self.repair(latest_failed_run="2026-12-24")
        self.assertNotIn("NEW:", page.render(facts(gaps=[failed], faults_before=yesterday)))

    def test_another_fault_of_the_same_source_or_desk_is_new(self):
        yesterday = {page.fault(self.repair())}
        for change in ({"failure_class": "publication"}, {"desk": "china"}):
            with self.subTest(change):
                text = page.render(facts(gaps=[self.repair(**change)], faults_before=yesterday))
                self.assertIn("1. **NEW: ", text)

    def test_no_comparison_is_unknown_and_never_not_new(self):
        text = page.render(facts(gaps=[self.repair()], faults_before=None))
        self.assertIn("could not tell which items under", text)
        self.assertIn("that you have not sent before", text)
        self.assertNotIn("nothing to send", text)
        self.assertNotIn("NEW:", text)
        both = page.render(facts(gaps=[self.repair(), gap(failure_class="collection")],
                                 faults_before=None))
        self.assertIn("Also send the engineer any item under", both)
        self.assertIn("**No.** You have nothing to send today.",
                      page.render(facts(faults_before=None)))

    def test_the_comparison_is_with_the_previous_night_s_page(self):
        for now, due in (("2026-12-25T02:00", "2026-12-24T01:17"),
                         ("2026-12-25T01:00", "2026-12-23T01:17"),
                         ("2026-12-25T09:00", "2026-12-24T01:17")):
            with self.subTest(now):
                self.assertEqual(
                    datetime.fromisoformat(due).replace(tzinfo=timezone.utc),
                    page.previous_page_due(datetime.fromisoformat(now).replace(
                        tzinfo=timezone.utc)))

    def gather(self, revision, gaps=None, changed=b"", problem=None):
        calls = []

        def git(*args):
            calls.append(args)
            if args[0] == "rev-parse":
                return b"true\n" if "--is-shallow-repository" in args else b"abc\n"
            if args[0] == "rev-list":
                return revision
            if args[0] == "diff":
                return changed
            if args[0] == "fetch":
                return b""
            raise OSError

        found = {"acceptance_problem": problem, "gaps": gaps or []}
        with mock.patch("sys.stderr"), mock.patch.object(page, "git", side_effect=git), \
                mock.patch.object(page.urllib.request, "urlopen", side_effect=OSError), \
                mock.patch("core.corpus_store.ensure"), \
                mock.patch("core.corpus_store.tracked", return_value=b"db") as tracked, \
                mock.patch("weekend_source_liveness.compute", return_value=found) as compute, \
                mock.patch.object(page.sqlite3, "connect", side_effect=page.sqlite3.Error):
            before = page.gather("x.db", NIGHT)["faults_before"]
        # Every reading of a database other than today's: (file name, date).
        self.judged = [(call.args[0].name, call.args[1]) for call in compute.call_args_list
                       if str(call.args[0]) != "x.db"]
        return before, calls, tracked

    def test_a_shallow_checkout_fetches_the_earlier_corpus(self):
        entry = self.repair()
        before, calls, tracked = self.gather(b"old\n", [entry])
        self.assertEqual({page.fault(entry)}, before)
        self.assertEqual(("old", page.ROOT), tracked.call_args.args)
        self.assertEqual(1, sum(call[0] == "fetch" for call in calls))

    def test_the_earlier_corpus_is_judged_as_of_the_previous_page(self):
        _, calls, _ = self.gather(b"old\n")
        self.assertEqual([("pla_watch.db", date(2026, 12, 23))], self.judged)
        self.assertIn(("rev-list", "-1", "--first-parent", "--before=2026-12-24T01:17:00+00:00",
                       "HEAD"), calls)

    def test_an_unreadable_acceptance_list_is_unknown(self):
        self.assertIsNone(self.gather(b"old\n", problem="acceptances unreadable")[0])

    def test_changed_rules_make_the_comparison_unknown(self):
        before, calls, _ = self.gather(b"old\n", changed=b"config/x.json\n")
        self.assertIsNone(before)
        self.assertEqual([], self.judged)
        self.assertIn(("diff", "--name-only", "--no-renames", "old", "HEAD", "--", "."),
                      [call[:7] for call in calls])

    def test_every_tracked_path_but_collected_material_counts_as_a_rule(self):
        with tempfile.TemporaryDirectory() as tmp:
            def run(*args):
                return subprocess.run(
                    ["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@example.com",
                     "-c", "commit.gpgsign=false", *args], check=True, capture_output=True).stdout

            def commit(path):
                Path(tmp, path).parent.mkdir(parents=True, exist_ok=True)
                Path(tmp, path).write_text(path)
                run("add", "-f", path)
                run("commit", "-qm", path)

            run("init", "-q")
            commit("start")
            for path, rules in (
                    ("corpus/a", False), ("output/a", False), ("research/a.json", False),
                    (".github/state/a", False), ("docs/a", False), ("tests/a.py", False),
                    ("core/a.md", False), ("core/a.py", True), ("config/a.json", True),
                    ("config.py", True), ("desks/a.json", True), ("something_new/a.py", True)):
                with self.subTest(path):
                    commit(path)
                    out = run("diff", "--name-only", "HEAD~1", "HEAD", "--", ".",
                              *(":(exclude)" + p for p in page.NOT_RULES),
                              ":(exclude,glob)**/*.md")
                    self.assertEqual(rules, bool(out))

    def test_no_earlier_commit_is_unknown(self):
        self.assertIsNone(self.gather(b"")[0])


class KoreaOriginals(unittest.TestCase):
    """The reason comes from the failed run's own warning, or none is given."""

    def licence(self, message, conclusion="failure"):
        def reply(request, **_):
            url = request.full_url
            if url.endswith("/annotations"):
                body = [{"message": "Node.js is deprecated."}, {"message": message}]
            elif url.endswith("/jobs"):
                body = {"jobs": [{"id": 7, "conclusion": "failure"}]}
            else:
                body = {"workflow_runs": [{"conclusion": conclusion,
                                           "jobs_url": "https://api.example/jobs"}]}
            return io.BytesIO(json.dumps(body).encode())

        with mock.patch("sys.stderr"), mock.patch.object(page, "git", side_effect=OSError), \
                mock.patch.object(page.urllib.request, "urlopen", side_effect=reply), \
                mock.patch("core.corpus_store.ensure", side_effect=OSError), \
                mock.patch.object(page.sqlite3, "connect", side_effect=page.sqlite3.Error):
            return page.gather("x.db", NIGHT)["licence"]

    def test_the_publisher_s_own_warning_is_read(self):
        from scripts.admit_korea_standing_original_texts import hold_notice
        for code, wanted in (
                ("official_policy_unavailable_www_kogl_or_kr_connection_closed",
                 "could not be read"),
                ("official_policy_terms_changed_www_kogl_or_kr", "changed"),
                ("previously_published_korea_original_changed", None)):
            with self.subTest(code):
                self.assertEqual(wanted, self.licence(hold_notice(code, {})))
        unread = hold_notice("official_policy_unavailable_www_kogl_or_kr", {})
        self.assertIsNone(self.licence(unread, conclusion="success"))

    def test_the_line_gives_a_reason_only_on_that_evidence(self):
        waiting = (27, "2026-12-11")
        text = page.render(facts(originals=waiting, licence="could not be read"))
        for phrase in ("licence page could not be read", "Leave the hold in place.",
                       "official links remain available", "tell the owner"):
            self.assertIn(phrase, text)
        self.assertIn("owner must read",
                      page.render(facts(originals=waiting, licence="changed")))
        for change in ({"originals": waiting}, {"originals": (0, None), "licence": "changed"}):
            with self.subTest(change):
                self.assertNotIn("licence", page.render(facts(**change)))


    def test_a_changed_licence_page_is_the_owner_s_to_decide_in_the_first_answer(self):
        old = gap(failure_class="processing")
        for waiting in ((27, "2026-12-11"), None):
            with self.subTest(waiting):
                text = page.render(facts(originals=waiting, licence="changed", gaps=[old],
                                         faults_before={page.fault(old)}))
                self.assertNotIn("nothing to send", text)
                self.assertIn(ACT + "1. **An official licence page changed", text)
                self.assertIn("The owner should act: Read the changed page", text)
                self.assertIn("send each numbered item above", text)
        late = page.render(facts(originals=(27, "2026-12-11"), licence="changed",
                                 marker=date(2026, 12, 22)))
        self.assertIn(ACT + "1. **An official licence page changed", late)
        for change in ({"licence": "could not be read", "originals": (27, "2026-12-11")},
                       {"licence": "changed", "originals": (0, None)}):
            with self.subTest(change):
                self.assertIn(ACT + "**No.**", page.render(facts(**change)))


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
        item = row("2", "korea", title="DAPA official press release 156787009")
        self.assertEqual("Korea Defense Acquisition Program Administration press release "
                         "(no title available)", page.title_of(item))
        self.assertEqual("Stored", page.title_of({**item, "original_title": "Stored"}))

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
        for name in ("gaps", "last_run", "analysis_blocked", "published_at", "live_matches",
                     "published_cleanly", "index", "index_before", "run_days", "originals",
                     "faults_before", "licence"):
            self.assertIsNone(found[name], name)
        self.assertEqual(8, len(found["desks"]))
        self.assertNotIn(ACT + "**No.**", page.render(found))


if __name__ == "__main__":
    unittest.main()
