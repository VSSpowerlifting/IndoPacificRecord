"""The editor's daily page must never turn missing evidence into good news."""
import sys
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
            "last_run": (NIGHT - timedelta(hours=4), 48),
            "published_at": NIGHT - timedelta(hours=3), "live_matches": True,
            "published_cleanly": True,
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
        self.assertIn("**Not finished when checked.**", text)
        self.assertIn(ACT + "**No.**", text)
        older = page.render(facts(now=NOON, marker=YESTERDAY - timedelta(days=1)))
        self.assertNotIn(ACT + "**No.**", older)

    def test_a_marker_from_the_future_is_not_a_finished_update(self):
        self.assertIn("**Unknown.**", page.update_status(date(2026, 12, 25), NIGHT)[0])

    def test_an_older_public_copy_and_a_blocked_ai_account_name_who_acts(self):
        text = page.render(facts(live_matches=False, analysis_blocked=True))
        self.assertIn("serving an older copy", text)
        self.assertIn("Engineering should act", text)
        self.assertIn("The owner should act: Check the spending limit", text)

    def test_a_desk_held_by_the_publisher_is_not_reported_as_current(self):
        text = page.render(facts(published_cleanly=False))
        self.assertIn("**Partly.**", text)
        self.assertIn("One desk or the whole site may still show its last good version", text)
        self.assertNotIn("**No.** The update", text)

    def test_the_page_never_claims_complete_coverage(self):
        self.assertIn("It is not proof that every release is on the site", page.render(facts()))


class Sources(unittest.TestCase):
    def test_sources_with_one_cause_are_one_action(self):
        found = page.actions(facts(gaps=[gap(name="First", failure_class="collection"),
                                         gap(name="Second", failure_class="collection")]))
        self.assertEqual(1, len(found))
        self.assertIn("First (South Korea Desk) and Second (South Korea Desk)", found[0][0])

    def test_known_conditions_are_shown_without_a_task(self):
        for state in page.KNOWN_TEXT:
            with self.subTest(state):
                text = page.render(facts(gaps=[gap(state=state)]))
                self.assertIn(ACT + "**No.**", text)
                self.assertIn("Already known", text)

    def test_a_state_this_page_does_not_know_still_asks_for_action(self):
        self.assertEqual(1, len(page.actions(facts(gaps=[gap(state="NEW", failure_class="x")]))))

    def test_every_state_and_class_the_health_check_can_return_has_wording(self):
        import check_source_liveness as liveness
        self.assertLessEqual(set(liveness.NOTICE_STATES), set(page.KNOWN_TEXT))
        for name in ("collection", "processing", "publication", liveness.PARTIAL_LISTING):
            self.assertIn(("UNHEALTHY", name), page.SOURCE_TEXT)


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
        self.assertIn(r"a\](https://evil.example)", line)
        for mark in ("<img>", "@someone", "# heading", " | "):
            self.assertNotIn(mark, line)

    def test_a_large_day_stays_short(self):
        text = page.render(facts(index=[row(str(n)) for n in range(2, 400)]))
        self.assertIn("| 398 records |", text)
        self.assertEqual(page.LINKS_PER_DESK, text.count("\n- China Desk: "))


class Gathering(unittest.TestCase):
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
                     "published_cleanly", "index", "index_before"):
            self.assertIsNone(found[name], name)
        self.assertEqual(8, len(found["desks"]))
        self.assertNotIn(ACT + "**No.**", page.render(found))


if __name__ == "__main__":
    unittest.main()
