"""Offline NSC runner, provenance, isolation and state-branch rehearsals."""
import ast
import hashlib
import io
import json
import os
import re
import socket
import sqlite3
import subprocess
import tempfile
import textwrap
import unittest
from contextlib import closing, contextmanager, redirect_stdout, redirect_stderr
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from core.collection import status as st
from core import ph_nsc_official_link_admission as admission
from core.shadow_schedule import resolve_target_date
from scraper.sources import ph_nsc
from scripts import shadow_collect_ph_nsc as runner
from tests.test_ph_nsc_adapter import (
    ARTICLE_URL, ARTICLE_BIN, CHALLENGE, LISTING_URL, ROBOTS_URL, FakeResponse, Rig,
    TARGET, TEXT_PLAIN, routes)

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / "tests/fixtures/ph_nsc_public_legacy_workflow.yml"
RAW = WORKFLOW.read_text()


def step(name):
    match = re.search(r"^      - name: " + re.escape(name) + r"\n(.*?)(?=^      - name: |\Z)",
                      RAW, re.M | re.S)
    return match.group(1)


def shell(name):
    return textwrap.dedent(step(name).split("run: |\n", 1)[1])


class RunnerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "state"
        guard = mock.patch.object(socket.socket, "connect",
                                  side_effect=AssertionError("real network forbidden"))
        guard.start()
        self.addCleanup(guard.stop)

    def go(self, rig=None, target=TARGET, lookback=22, cap=40, run_id="r1"):
        self.rig = rig or Rig()
        return runner.run(self.state, target, lookback, cap, run_id, "collector-sha",
                          adapter=self.rig.adapter)

    def rows(self):
        with closing(sqlite3.connect(str(self.state / "shadow.db"))) as db:
            return db.execute("SELECT url, source_identity, text_original, site_byline,"
                              " published_at_original, published_at_utc, capture_sha256"
                              " FROM shadow_records ORDER BY source_identity").fetchall()


class TestRunner(RunnerCase):
    def test_the_real_two_statements_are_stored_with_source_provenance(self):
        entry = self.go()
        self.assertEqual((entry["result"], entry["health"]), (st.OK, "ok"))
        self.assertEqual([entry[k] for k in ("discovered", "selected", "retrieved", "inserted")],
                         [2, 2, 2, 2])
        rows = self.rows()
        self.assertEqual([r[1] for r in rows], ["nsc:2269", "nsc:3108"])
        self.assertEqual([len(r[2]) for r in rows], [1808, 1272])
        for row in rows:
            self.assertEqual(row[3], "National Security Council")
            self.assertTrue(row[4].endswith("+08:00"))
            self.assertTrue(row[5].endswith("+00:00"))
            payload = (self.state / "captures" / (row[6] + ".bin")).read_bytes()
            self.assertIn(payload, ARTICLE_BIN.values())
            self.assertEqual(hashlib.sha256(payload).hexdigest(), row[6])

    def test_listing_evidence_and_identity_are_in_the_ledger(self):
        entry = self.go()
        self.assertEqual(entry["robots_status"], "read")
        self.assertEqual(entry["listing_status"], st.OK)
        self.assertEqual(entry["listing_report"]["items_listed"], 6)
        self.assertEqual(entry["listing_report"]["oldest"], "2026-06-03")
        self.assertEqual(entry["listing_report"]["window_start"], "2026-06-16")
        self.assertFalse(entry["listing_report"]["pagination_markup_seen"])
        self.assertTrue(entry["collector_identity"].startswith("ChinaMilWatch-ShadowCollector/0.1 "))
        self.assertEqual(entry["collector_commit"], "collector-sha")
        self.assertEqual(entry["target_date_source"], "explicit")
        self.assertEqual(len(entry["captures"]), 2)

    def test_a_current_prospective_window_is_an_honest_empty_success(self):
        entry = self.go(target=date(2026, 10, 2), lookback=6)
        self.assertEqual(entry["result"], st.OK_NO_PUBLICATIONS)
        self.assertEqual(entry["inserted"], 0)
        self.assertEqual(len(self.rig.urls), 2)  # robots and category only

    def test_unprovable_history_fails_before_fetching_and_does_not_start_clock(self):
        entry = self.go(lookback=35)
        self.assertEqual((entry["result"], entry["health"]), (st.LISTING_FAILURE, "fail"))
        self.assertIn("coverage unprovable", entry["error_detail"])
        self.assertEqual(entry["selected"], 0)
        self.assertEqual(len(self.rig.urls), 2)
        self.assertFalse((self.state / "clock.json").exists())
        self.assertEqual(len(list((self.state / "ledger").glob("*.json"))), 1)

    def test_cap_overflow_is_a_refusal_with_every_candidate_named(self):
        entry = self.go(cap=1)
        self.assertEqual(entry["result"], st.LISTING_FAILURE)
        self.assertEqual(set(entry["deferred_urls"]), set(ARTICLE_URL.values()))
        self.assertEqual(entry["retrieved"], 0)

    def test_duplicates_preserve_database_clock_and_old_ledger_bytes(self):
        first = self.go()
        old = {p: p.read_bytes() for p in self.state.rglob("*.json")}
        second = self.go(run_id="r2")
        self.assertEqual((second["result"], second["inserted"], second["duplicates"]),
                         (st.OK_ALL_DUPLICATES, 0, 2))
        self.assertEqual(second["state_sha256_before"], first["state_sha256_after"])
        self.assertEqual(second["state_sha256_after"], first["state_sha256_after"])
        self.assertEqual(len(self.rows()), 2)
        self.assertEqual(old, {p: p.read_bytes() for p in old})

    def test_a_challenge_fails_without_retry_and_preserves_the_gap_evidence(self):
        rig = Rig(routes({ARTICLE_URL[1]: FakeResponse(CHALLENGE)}))
        entry = self.go(rig)
        self.assertEqual(entry["result"], st.ACCESS_CHALLENGED)
        self.assertEqual((entry["challenged"], entry["access_failures"]), (1, 1))
        self.assertEqual(rig.urls.count(ARTICLE_URL[1]), 1)
        self.assertEqual(entry["failures"][0]["url"], ARTICLE_URL[1])
        self.assertFalse((self.state / "clock.json").exists())

    def test_robots_refusal_preserves_status_and_never_reads_listing(self):
        from tests.test_ph_nsc_adapter import robots_rig
        rig = robots_rig("User-agent: *\nDisallow: /\n")
        entry = self.go(rig)
        self.assertEqual(entry["result"], st.AUTH_FAILURE)
        self.assertEqual(len(rig.urls), 1)
        self.assertEqual(entry["robots_status"], "read")
        self.assertTrue(entry["failed_endpoints"])

    def test_fetch_and_extraction_failures_are_distinguished(self):
        with mock.patch.object(runner.PHNscAdapter, "extract") as extract:
            from core.collection.contract import ExtractionResult
            extract.return_value = ExtractionResult("ph_nsc_official_statements",
                                                    st.EXTRACTION_FAILURE, error_detail="derived failure")
            entry = self.go()
        self.assertEqual((entry["extraction_failures"], entry["fetch_failures"]), (2, 0))
        self.assertEqual(entry["result"], st.EXTRACTION_FAILURE)
        self.assertEqual(len(list((self.state / "captures").glob("*.bin"))), 2)

    def test_an_unexpected_adapter_error_still_leaves_a_failed_ledger(self):
        rig = Rig()
        with mock.patch.object(rig.adapter, "discover", side_effect=RuntimeError("derived crash")):
            entry = self.go(rig)
        self.assertEqual(entry["result"], st.ADAPTER_ERROR)
        self.assertEqual(entry["health"], "fail")
        self.assertEqual(len(list((self.state / "ledger").glob("*.json"))), 1)

    def test_disabled_source_performs_no_network_or_database_write(self):
        source = runner.load_source()
        source.enabled = False
        rig = Rig()
        with mock.patch.object(runner, "load_source", return_value=source):
            entry = self.go(rig)
        self.assertEqual(entry["result"], st.SKIPPED_DISABLED)
        self.assertEqual(rig.urls, [])
        self.assertFalse((self.state / "shadow.db").exists())

    def test_enabled_healthcheck_is_offline_and_truthful(self):
        from tests.test_ph_nsc_adapter import EnabledSource
        rig = Rig(source=EnabledSource)
        self.assertEqual(rig.adapter.healthcheck().status, st.OK)
        self.assertEqual(rig.urls, [])

    def test_state_child_symlinks_are_refused_before_a_write(self):
        self.state.mkdir()
        (self.state / "shadow.db").symlink_to(Path(self.tmp.name) / "outside.db")
        with self.assertRaises(ValueError):
            self.go()
        self.assertFalse((Path(self.tmp.name) / "outside.db").exists())

    def test_a_corrupt_prior_capture_is_refused_without_overwriting_it(self):
        self.go()
        capture = next((self.state / "captures").glob("*.bin"))
        capture.write_bytes(b"derived corruption")
        entry = self.go(run_id="r2")
        self.assertEqual((entry["result"], entry["inserted"]), (st.ADAPTER_ERROR, 0))
        self.assertEqual(capture.read_bytes(), b"derived corruption")

    def test_state_is_refused_inside_worktree_primary_checkout_or_symlink(self):
        for path in (ROOT, ROOT / "state"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                runner.assert_isolated(path)
        primary = Path(self.tmp.name).resolve() / "primary"
        (primary / ".git").mkdir(parents=True)
        nested = primary / ".worktrees" / "collector"
        nested.mkdir(parents=True)
        with mock.patch.object(runner, "REPO_ROOT", nested):
            with self.assertRaises(ValueError):
                runner.assert_isolated(primary / "state")
            runner.assert_isolated(Path(self.tmp.name) / "external-state")
        link = Path(self.tmp.name) / "inside"
        link.symlink_to(ROOT, target_is_directory=True)
        with self.assertRaises(ValueError):
            runner.assert_isolated(link / "state")

    def test_input_validation_happens_before_writes(self):
        for kw in ({"lookback": -1}, {"cap": 0}, {"run_id": "../escape"}):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.go(**kw)
        self.assertFalse(self.state.exists())

    def test_no_production_import_or_storage_path_exists_in_executable_code(self):
        tree = ast.parse(Path(runner.__file__).read_text())
        imports = [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        self.assertFalse(set(imports) & {"config", "storage.db", "pipeline"})
        literals = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        self.assertFalse(any(x in literals for x in ("pla_watch.db", "output/", "gh-pages")))
        production = json.loads((ROOT / "desks/philippines/manifest.json")
                                .read_text(encoding="utf-8"))
        self.assertNotIn("shadow_collect_ph_nsc", json.dumps(production))
        self.assertTrue(all("adapter" not in s for s in production["sources"]))


# Every page below is invented. Dates are relative to NOW; the window is six days.
NOW = date(2026, 12, 25)


def post(number, day):
    """A fictional statement: (post id, posted date, address)."""
    return (number, day, "https://nsc.gov.ph/%s/invented-%d/" % (day.replace("-", "/"), number))


def older_posts(count):
    """Newest first, all before the window of NOW and after the floor."""
    return [post(500 - n, (date(2026, 12, 10) - timedelta(days=n)).isoformat())
            for n in range(count)]


NEW = post(900, "2026-12-24")


def html(classes, head, main):
    return ('<!DOCTYPE html><html><head><title>Invented - National Security Council</title>%s</head>'
            '<body class="wp-theme-twentytwentyfour %s"><main>%s</main></body></html>'
            % (head, classes, main)).encode()


def stamp(day):
    return '<div class="wp-block-post-date"><time datetime="%sT09:00:00+08:00">d</time></div>' % day


def statement(item):
    number, day, url = item
    return FakeResponse(html(
        "single single-post postid-%d" % number, '<link rel="canonical" href="%s">' % url,
        '<h1 class="wp-block-post-title">Invented %d</h1>%s'
        '<div class="wp-block-post-author-name"><a href="https://nsc.gov.ph/author/x/">Invented</a></div>'
        '<div class="entry-content"><p>%s</p></div>'
        % (number, stamp(day), "Entirely fictional statement text. " * 5)))


def site(listed, over=None):
    listed = sorted(listed, key=lambda i: (i[1], i[0]), reverse=True)
    rows = "".join('<li class="wp-block-post post-%d category-official-statements">'
                   '<h2 class="wp-block-post-title"><a href="%s">Invented</a></h2>%s</li>'
                   % (number, url, stamp(day)) for number, day, url in listed)
    pages = {ROBOTS_URL: FakeResponse(b"User-agent: *\nDisallow:\n", headers=TEXT_PLAIN),
             LISTING_URL: FakeResponse(html(
                 "archive category category-official-statements", "",
                 '<ul class="wp-block-post-template">%s</ul>' % rows))}
    pages.update({item[2]: statement(item) for item in listed})
    pages.update(over or {})
    return Rig(pages)


class TestOlderItems(RunnerCase):
    # A statement before the floor ends every listing, so the ordinary walk is complete.
    ANCIENT = post(1, "2026-09-25")

    def read(self, items, over=None, run_id="r1", target=NOW, **kw):
        self.rig = site(list(items) + [self.ANCIENT], over)
        with redirect_stderr(io.StringIO()) as self.err:
            return runner.run(self.state, target, 6, 40, run_id, "collector-sha",
                              adapter=self.rig.adapter, **kw)

    def asked(self):
        return [u for u in self.rig.urls if u not in (ROBOTS_URL, LISTING_URL)]

    def held(self):
        return sorted(row[0] for row in self.rows())

    def assertGreen(self, entry):
        self.assertEqual((entry["result"], entry["health"]), (st.OK, "ok"), entry)

    def counts(self, entry):
        return tuple(entry["older_items"][k] for k in ("unheld", "read", "failed"))

    def test_nothing_older_unheld_leaves_requests_and_ledger_as_before(self):
        entry = self.read([NEW])
        self.assertEqual(self.rig.urls, [ROBOTS_URL, LISTING_URL, NEW[2]])
        self.assertNotIn("older_items", entry)
        self.assertEqual((entry["selected"], entry["retrieved"], entry["inserted"]), (1, 1, 1))

    def test_after_a_refusal_older_items_are_collected_and_admissible(self):
        old = older_posts(3)
        refused = self.read(old + [NEW], {ROBOTS_URL: FakeResponse(status=403)}, run_id="r0")
        self.assertEqual((refused["result"], self.asked()), (st.AUTH_FAILURE, []))
        self.assertNotIn("older_items", refused)
        at_floor = post(2, "2026-09-26")
        later = post(901, "2026-12-26")          # after the target date
        entry = self.read(old + [NEW, at_floor, later])
        self.assertGreen(entry)
        self.assertEqual(self.asked(), [NEW[2]] + [i[2] for i in old] + [at_floor[2]])
        self.assertEqual(self.counts(entry), (4, 4, 0))
        self.assertEqual(entry["older_items"]["oldest_listed"], "2026-09-25")
        self.assertEqual((entry["inserted"], entry["stored_total"], len(entry["captures"])), (1, 5, 1))
        packet = admission.replay_state(self.state, "a" * 40, admission.PRIVATE_REF)
        self.assertEqual(len(packet["links"]), 5)

    def test_older_rows_with_no_new_publication_are_still_admissible(self):
        entry = self.read(older_posts(2))
        self.assertEqual((entry["result"], entry["health"]), (st.OK_NO_PUBLICATIONS, "ok"))
        self.assertEqual(len(admission.replay_state(
            self.state, "a" * 40, admission.PRIVATE_REF)["links"]), 2)

    def test_a_refusal_ends_the_older_reading_and_keeps_what_was_stored(self):
        refusals = {"401": FakeResponse(status=401), "403": FakeResponse(status=403),
                    "429": FakeResponse(status=429), "challenge": FakeResponse(CHALLENGE)}
        old = older_posts(4)
        for name, refusal in refusals.items():
            for position in (0, 2):
                with self.subTest(refusal=name, position=position):
                    self.state = Path(self.tmp.name) / ("%s-%d" % (name, position))
                    entry = self.read(old + [NEW], {old[position][2]: refusal})
                    self.assertGreen(entry)
                    self.assertEqual(self.asked(),
                                     [NEW[2]] + [i[2] for i in old[:position + 1]])
                    self.assertEqual(self.held(),
                                     sorted([NEW[2]] + [i[2] for i in old[:position]]))
                    self.assertEqual(self.counts(entry), (4, position, 1))
                    self.assertEqual((entry["challenged"], entry["access_failures"],
                                      entry["failures"]), (0, 0, []))

    def test_an_item_that_stays_missing_for_thirty_days_never_turns_a_run_red(self):
        old = older_posts(8)
        missing = {old[0][2]: FakeResponse(b"gone", 404)}
        for n in range(30):
            entry = self.read(old, missing, run_id="d%d" % n, target=NOW + timedelta(days=n))
            self.assertEqual(entry["health"], "ok", entry)
            self.assertIn(old[0][2], self.asked())
        self.assertEqual(self.held(), sorted(i[2] for i in old[1:]))
        self.assertEqual(self.counts(entry), (1, 0, 1))

    def test_other_older_failures_move_on_to_the_next(self):
        import requests
        old = older_posts(4)
        wrong_page = statement((777, old[2][1], old[2][2]))       # not the listed post
        entry = self.read(old, {old[0][2]: requests.exceptions.Timeout(),
                                old[1][2]: FakeResponse(status=500), old[2][2]: wrong_page})
        self.assertEqual(entry["health"], "ok")
        self.assertEqual(self.counts(entry), (4, 1, 3))
        self.assertEqual(self.held(), [old[3][2]])

    def test_an_error_while_storing_an_older_item_never_reaches_the_run(self):
        old = older_posts(3)
        real = runner._collect

        def break_second(adapter, ref, conn, *rest):
            capture = real(adapter, ref, conn, *rest)
            if ref.url == old[1][2]:
                raise ValueError("invented storage fault after the insert")
            return capture

        with mock.patch.object(runner, "_collect", side_effect=break_second):
            entry = self.read(old + [NEW])
        self.assertGreen(entry)
        self.assertEqual(self.counts(entry), (3, 2, 1))
        self.assertEqual(self.held(), sorted([NEW[2], old[0][2], old[2][2]]))

    def test_an_unreadable_earlier_ledger_never_fails_the_ordinary_run(self):
        self.read([NEW], run_id="r0")
        (self.state / "ledger" / "bad.json").write_text("{")
        entry = self.read(older_posts(1) + [NEW])
        self.assertEqual((entry["result"], entry["health"]), (st.OK_ALL_DUPLICATES, "ok"))
        self.assertEqual(entry["older_items"]["error"], "JSONDecodeError")

    def test_a_held_post_or_address_is_not_asked_again(self):
        first, second = older_posts(2)
        self.read([first, second])
        moved = (first[0], first[1], first[2].replace("invented-", "renamed-"))
        renumbered = (888, second[1], second[2])
        entry = self.read([moved, renumbered], run_id="r2")
        self.assertEqual((self.asked(), entry["health"]), ([], "ok"))
        self.assertNotIn("older_items", entry)

    def test_more_than_five_waiting_drain_newest_first_and_replay_adds_nothing(self):
        old = older_posts(12)
        for run_id, chunk in (("r1", old[:5]), ("r2", old[5:10]), ("r3", old[10:]), ("r4", [])):
            entry = self.read(old + [NEW], run_id=run_id)
            self.assertEqual(entry["health"], "ok")
            expected = ([NEW[2]] + [i[2] for i in chunk])
            self.assertEqual(self.asked(), expected)
        self.assertEqual(len(self.rows()), 13)
        self.assertEqual(entry["state_sha256_before"], entry["state_sha256_after"])
        self.assertNotIn("older_items", entry)

    def test_an_ordinary_failure_means_no_older_request(self):
        old = older_posts(2)
        for n, bad in enumerate((FakeResponse(status=404), FakeResponse(status=403),
                                 FakeResponse(b"<html></html>"))):
            with self.subTest(n=n):
                entry = self.read(old + [NEW], {NEW[2]: bad}, run_id="f%d" % n)
                self.assertEqual((entry["health"], self.asked()), ("fail", [NEW[2]]))
                self.assertNotIn("older_items", entry)

    def test_only_a_scheduled_or_explicit_date_reads_older_items(self):
        old = older_posts(1)
        entry = self.read(old + [NEW], target_source="manual-utc-date")
        self.assertEqual(self.asked(), [NEW[2]])
        self.assertNotIn("older_items", entry)
        self.read(old + [NEW], run_id="r2", target_source="schedule-slot")
        self.assertEqual(self.asked(), [NEW[2], old[0][2]])

    def moved_on(self, run_id, **kw):
        """The older listing page is gone: the listing now starts at 2026-11-30."""
        self.rig = site([post(50, "2026-11-30"), NEW])
        with redirect_stderr(io.StringIO()) as self.err:
            return runner.run(self.state, kw.pop("target", NOW), 6, 40, run_id, "sha",
                              adapter=self.rig.adapter, **kw)

    def healthy_then_refused(self):
        seen = post(40, "2026-10-20")
        self.read([seen], run_id="r0", target=date(2026, 10, 21))
        self.read([seen], {ROBOTS_URL: FakeResponse(status=403)}, run_id="r1")

    def assertWarned(self, entry):
        self.assertEqual(entry["health"], "ok", entry)
        self.assertEqual(entry["older_items"]["earlier_days_may_have_left_after"], "2026-10-21")
        self.assertEqual(entry["older_items"]["oldest_listed"], "2026-11-30")
        self.assertEqual(self.err.getvalue().count("warning:"), 1)

    def test_a_listing_that_moved_past_the_last_healthy_run_is_said_once(self):
        self.healthy_then_refused()
        self.assertWarned(self.moved_on("r2"))
        again = self.moved_on("r3")
        self.assertNotIn("older_items", again)
        self.assertEqual(self.err.getvalue(), "")

    def test_an_undated_manual_run_does_not_silence_the_warning(self):
        self.healthy_then_refused()
        self.assertGreen(self.moved_on("manual", target_source="manual-utc-date"))
        self.assertWarned(self.moved_on("r2", target_source="schedule-slot"))

    def test_a_run_named_for_a_later_date_does_not_silence_the_warning(self):
        self.healthy_then_refused()
        ahead = self.read([post(40, "2026-10-20")], run_id="ahead", target=date(2027, 6, 1))
        self.assertEqual(ahead["health"], "ok", ahead)
        self.assertWarned(self.moved_on("r2"))

    @contextmanager
    def at(self, *moment):
        """Set the runner's clock to a moment in UTC."""
        with mock.patch.object(runner, "datetime") as clock:
            clock.now.return_value = datetime(*moment, tzinfo=timezone.utc)
            clock.fromisoformat.side_effect = datetime.fromisoformat
            yield

    def test_a_run_named_ahead_of_its_own_day_never_counts(self):
        seen = post(40, "2026-10-20")
        with self.at(2026, 10, 21, 10, 10):
            self.read([seen], run_id="r0", target=date(2026, 10, 21))
        with self.at(2026, 10, 22, 4):
            ahead = self.read([seen], run_id="ahead", target=date(2026, 12, 1))
        self.assertEqual(ahead["health"], "ok", ahead)
        with self.at(2026, 10, 23, 10, 10):
            self.read([seen], {ROBOTS_URL: FakeResponse(status=403)}, run_id="refused")
        # The calendar has now passed the date that the manual run named.
        warnings = []
        for n in range(4):
            with self.at(2026, 12, 25 + n, 10, 10):
                entry = self.moved_on("r%d" % (n + 1), target=date(2026, 12, 25 + n),
                                      target_source="schedule-slot")
            self.assertEqual(entry["health"], "ok", entry)
            if n == 0:
                self.assertWarned(entry)
            warnings.append(self.err.getvalue().count("warning:"))
        self.assertEqual(warnings, [1, 0, 0, 0])

    def test_a_scheduled_run_late_in_the_utc_day_still_counts(self):
        # 23:30 UTC is already the next day in Manila. Both dates are UTC days.
        late = datetime(2026, 10, 21, 23, 30, tzinfo=timezone.utc)
        target, source = resolve_target_date(late, "schedule", "10:10")
        self.assertEqual(target, date(2026, 10, 21))
        with self.at(2026, 10, 21, 23, 30):
            self.read([post(40, "2026-10-20")], run_id="r0", target=target, target_source=source)
        self.assertWarned(self.moved_on("r1"))

    def test_a_listing_starting_on_the_last_healthy_date_is_not_warned(self):
        self.read([post(40, "2026-10-20")], run_id="r0", target=date(2026, 11, 30))
        entry = self.moved_on("r1")
        self.assertGreen(entry)
        self.assertNotIn("earlier_days_may_have_left_after", entry.get("older_items", {}))
        self.assertEqual(self.err.getvalue(), "")

    def test_a_failure_on_the_first_older_item_keeps_the_ordinary_insert(self):
        old = older_posts(1)
        real = runner._collect

        def break_older(adapter, ref, conn, *rest):
            capture = real(adapter, ref, conn, *rest)
            if ref.url == old[0][2]:
                raise ValueError("invented storage fault after the insert")
            return capture

        with mock.patch.object(runner, "_collect", side_effect=break_older):
            entry = self.read(old + [NEW])
        self.assertGreen(entry)
        self.assertEqual((entry["inserted"], entry["stored_total"]), (1, 1))
        self.assertEqual(self.counts(entry), (1, 0, 1))
        self.assertEqual(self.held(), [NEW[2]])

    def test_an_older_page_that_disagrees_with_its_listed_date_is_not_stored(self):
        # The address check catches this first today, so the parser is replaced
        # to prove that the listed date still reaches the adapter.
        old = older_posts(1)
        real = ph_nsc.parse_article

        def redated(text, url):
            art = real(text, url)
            if url != old[0][2]:
                return art
            return replace(art, published=("2026-12-09",) + art.published[1:])

        with mock.patch.object(ph_nsc, "parse_article", side_effect=redated):
            entry = self.read(old + [NEW])
        self.assertGreen(entry)
        self.assertEqual(self.counts(entry), (1, 0, 1))
        self.assertEqual(self.held(), [NEW[2]])


class TestSchedule(RunnerCase):
    def setUp(self):
        super().setUp()
        # main() defaults --run-id, --event-name and --run-attempt from the
        # Actions environment; a CI rerun (attempt 2) must not change a date.
        env = {k: v for k, v in os.environ.items()
               if k not in ("GITHUB_RUN_ID", "GITHUB_EVENT_NAME")}
        env["GITHUB_RUN_ATTEMPT"] = "1"
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def invoke(self, *extra):
        real_run = runner.run
        with mock.patch.object(runner, "run", side_effect=lambda *a, **kw:
                               real_run(*a, **kw, adapter=Rig().adapter)), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return runner.main(["--state-dir", str(self.state), "--run-id", "cli"] + list(extra))

    def test_explicit_recovery_date_and_provenance_reach_the_ledger(self):
        self.assertEqual(self.invoke("--target-date", "2026-10-01", "--run-attempt", "2"), 0)
        entry = json.loads(next((self.state / "ledger").glob("*.json")).read_text())
        self.assertEqual((entry["target_date"], entry["target_date_source"]), ("2026-10-01", "explicit"))

    def test_rerun_without_date_is_refused_before_writing(self):
        self.assertEqual(self.invoke("--run-attempt", "2"), 2)
        self.assertFalse(self.state.exists())

    def test_schedule_slot_and_manual_dates_use_shared_resolver(self):
        now = datetime(2026, 10, 3, 1, tzinfo=timezone.utc)
        with mock.patch.object(runner, "datetime") as clock:
            clock.now.return_value = now
            with mock.patch.object(runner, "run", return_value={"health": "ok"}) as run, \
                    redirect_stdout(io.StringIO()):
                runner.main(["--state-dir", str(self.state), "--event-name", "schedule",
                             "--cron-utc", "10:10", "--run-attempt", "1"])
                self.assertEqual(run.call_args.args[1], date(2026, 10, 2))
                self.assertEqual(run.call_args.kwargs["target_source"], "schedule-slot")
                runner.main(["--state-dir", str(self.state), "--event-name", "workflow_dispatch"])
                self.assertEqual(run.call_args.args[1], date(2026, 10, 3))
                self.assertEqual(run.call_args.kwargs["target_source"], "manual-utc-date")

    def test_failed_collection_fails_the_command(self):
        self.assertEqual(self.invoke("--target-date", "2026-06-01"), 1)

    def test_ledger_filename_collision_never_rewrites_evidence(self):
        entry = self.go()
        before = {p: p.read_bytes() for p in (self.state / "ledger").glob("*.json")}
        with mock.patch.object(runner, "datetime") as clock:
            clock.now.return_value = datetime.fromisoformat(entry["finished_utc"])
            clock.fromisoformat.side_effect = datetime.fromisoformat
            with self.assertRaises(FileExistsError):
                runner._finish(entry, self.state, self.state / "shadow.db")
        self.assertEqual(before, {p: p.read_bytes() for p in before})


class TestWorkflow(unittest.TestCase):
    def test_collection_is_enabled_for_owner_approved_public_shadow(self):
        self.assertRegex(RAW, r"(?m)^permissions:\n  contents: read$")
        job = RAW.split("jobs:\n  shadow:\n", 1)[1]
        self.assertNotRegex(job, r"(?m)^    if:")
        self.assertIn("    permissions:\n      contents: write\n", job)
        self.assertEqual(runner.USER_AGENT,
                         "ChinaMilWatch-ShadowCollector/0.1 "
                         "(+https://chinamilwatch.org; research archive; contact via site)")

    def test_only_shadow_state_can_be_pushed_without_force(self):
        code = "\n".join(line for line in RAW.splitlines() if not line.lstrip().startswith("#"))
        self.assertEqual(re.findall(r"git push[^\n]+", code), ["git push origin shadow/ph-nsc"])
        self.assertNotIn("--force", code)
        self.assertNotIn("push -f", code)
        self.assertIn("checkout --orphan shadow/ph-nsc", code)
        self.assertIn('elif [ "$status" -eq 2 ]', code)
        for forbidden in ("pla_watch.db", "output/", "deploy", "pages", "pipeline.py", "analysis"):
            self.assertNotIn(forbidden, code.lower())

    def test_schedule_and_dispatch_are_isolated_and_date_aware(self):
        self.assertIn("contents: write", RAW)
        self.assertIn("cancel-in-progress: false", RAW)
        self.assertIn("group: ph-nsc-shadow", RAW)
        self.assertIn("--cron-utc \"10:10\"", RAW)
        self.assertIn("- cron: '10 10 * * *'", RAW)
        self.assertIn("TARGET_DATE: ${{ inputs.target_date }}", RAW)
        self.assertIn('set -- --target-date "$TARGET_DATE"', RAW)
        self.assertIn('if [ -n "${TARGET_DATE:-}" ]', RAW)
        self.assertIn('--commit "$(git rev-parse HEAD)"', RAW)
        self.assertIn('--state-dir "${RUNNER_TEMP}/shadow-state/state"', RAW)

    def test_failure_evidence_is_uploaded_even_if_state_is_not_pushed(self):
        self.assertIn("if: success()", step("Publish shadow state"))
        for name in ("Preserve run evidence", "Assert the ledger is append-only",
                     "Assert the collector left the repository untouched"):
            self.assertIn("if: always()", step(name))
        self.assertIn("actions/upload-artifact@v4", RAW)
        self.assertIn("${{ runner.temp }}/shadow-state/state/", RAW)
        self.assertIn("retention-days: 90", RAW)
        self.assertIn("shadow.db-wal", RAW)
        self.assertIn("shadow.db-shm", RAW)
        self.assertIn("git status --porcelain", RAW)

    def test_actual_bootstrap_publish_and_divergence_against_a_bare_remote(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            remote = base / "remote.git"
            subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
            env = dict(os.environ, RUNNER_TEMP=str(base / "runner"),
                       GITHUB_WORKSPACE=str(base / "workspace"), GITHUB_RUN_ID="test", GITHUB_RUN_ATTEMPT="1",
                       STATE_REMOTE=str(remote))
            Path(env["RUNNER_TEMP"]).mkdir()
            repo = Path(env["GITHUB_WORKSPACE"]) / "repo"
            repo.mkdir(parents=True)
            subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
            for cmd in (["git", "-C", str(repo), "config", "user.name", "test"],
                        ["git", "-C", str(repo), "config", "user.email", "test@example.invalid"],
                        ["git", "-C", str(repo), "commit", "--allow-empty", "-m", "collector"]):
                subprocess.run(cmd, check=True, capture_output=True)
            def execute(name):
                return subprocess.run(["bash", "-c", shell(name)], env=env, capture_output=True, text=True)
            self.assertEqual(execute("Check out shadow state").returncode, 0)
            self.assertEqual(execute("Assert the state checkout is not the repository").returncode, 0)
            state_repo = Path(env["RUNNER_TEMP"]) / "shadow-state"
            state = state_repo / "state"
            state.mkdir()
            (state / "evidence.txt").write_text("first")
            self.assertEqual(execute("Publish shadow state").returncode, 0)
            other = base / "other"
            subprocess.run(["git", "clone", "--branch", "shadow/ph-nsc", str(remote), str(other)],
                           check=True, capture_output=True)
            (state / "evidence.txt").write_text("second")
            self.assertEqual(execute("Publish shadow state").returncode, 0)
            (other / "state/evidence.txt").write_text("stale writer")
            env["RUNNER_TEMP"] = str(base / "stale")
            Path(env["RUNNER_TEMP"]).mkdir()
            other.rename(Path(env["RUNNER_TEMP"]) / "shadow-state")
            refused = execute("Publish shadow state")
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn("rejected", refused.stderr)
            branches = subprocess.check_output(["git", "--git-dir", str(remote), "branch", "--format=%(refname:short)"], text=True)
            self.assertEqual(branches.strip(), "shadow/ph-nsc")


if __name__ == "__main__":
    unittest.main()
