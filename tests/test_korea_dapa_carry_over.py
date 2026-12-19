"""Scheduled DAPA collection finishes its own unfinished days, within its cap.

No network: a synthetic portal answers the real adapter's requests. Every
title and body here is invented.
"""
import argparse
import base64
import contextlib
import io
import json
import sqlite3
import subprocess
import tempfile
import unittest
import unittest.mock
import zipfile
from datetime import date
from pathlib import Path

import requests

from core import korea_dapa_private_to_production as bridge
from core.collection import status as st
from core.manifests import load_manifest
from core.shadow_schedule import SOURCE_EXPLICIT, SOURCE_SCHEDULE
from scraper.sources.kr_dapa_policy_briefing import KoreaDapaPolicyAdapter
from scripts import korea_dapa_signed_metadata_bridge as cli
from scripts import shadow_collect_desk as runner

MANIFEST = Path(__file__).resolve().parents[1] / "shadow/kr_dapa_policy_briefing/manifest.json"
LISTING = "https://www.korea.kr/briefing/pressReleaseList.do"
ROBOTS = "https://www.korea.kr/robots.txt"


def release_url(news_id):
    return "https://www.korea.kr/briefing/pressReleaseView.do?newsId=%d" % news_id


def document(news_id):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr(zipfile.ZipInfo("Contents/section0.xml"),
                         "<root><p><run><t>가상 본문 %d.</t></run></p></root>" % news_id)
    return stream.getvalue()


def corrupt_document():
    """An archive whose directory is intact and whose compressed data is not."""
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("Contents/section0.xml", "<root/>" * 50)
    data = bytearray(stream.getvalue())
    start = 30 + len("Contents/section0.xml")
    data[start:start + 4] = b"\xff" * 4
    return bytes(data)


def crashing_document():
    """Compressed data whose decoder raises OSError, not ValueError."""
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_BZIP2) as archive:
        archive.writestr("Contents/section0.xml", "<root/>" * 50)
    data = bytearray(stream.getvalue())
    start = 30 + len("Contents/section0.xml")
    data[start:start + 6] = b"\xff" * 6
    return bytes(data)


def listing(day, ids):
    rows = "".join(
        '<a href="/briefing/pressReleaseView.do?newsId=%d&pageIndex=1"><span class="source">'
        "<span>%s</span><span>방위사업청</span></span><strong>가상 제목 %d</strong></a>"
        % (news_id, day.replace("-", "."), news_id) for news_id in ids)
    body = (rows + '<div class="paging"></div>' if ids
            else '<div class="list_type"><p class="no_data"></p></div>')
    return ('<html><form id="mainForm" method="post" action="/briefing/pressReleaseList.do">'
            '<input name="repCode" value="B00008"><input name="pageIndex" value="1">'
            '<input name="startDate" value="%s"><input name="endDate" value="%s"></form>'
            '<label for="B00008">방위사업청</label><div class="result"><strong>%d</strong></div>'
            "%s</html>" % (day, day, len(ids), body))


def article(day, news_id, title):
    return ('<html><head><link rel="canonical" href="%s"></head><body>'
            '<div class="view_title"><h1>%s</h1></div><div class="variety"><div class="info">'
            '<span>%s</span><a class="gotosite" href="/news/ministryNewsList.do?repCode=B00008">'
            '방위사업청</a></div></div><a href="/common/download.do?fileId=%d&tblKey=GMN">'
            "document.hwpx</a></body></html>"
            % (release_url(news_id), title, day.replace("-", "."), news_id))


class Response:
    status_code = 200

    def __init__(self, url, payload, ctype):
        self.url, self.payload, self.headers = url, payload, {"Content-Type": ctype}

    def iter_content(self, size):
        for start in range(0, len(self.payload), size):
            yield self.payload[start:start + size]

    def close(self):
        pass


class Portal:
    """days: {"YYYY-MM-DD": [newsId, ...]}; faults: {newsId, day or "robots": name or HTTP status}."""
    trust_env = False

    def __init__(self, days, faults=None):
        self.days, self.faults = days, dict(faults or {})
        self.listed, self.fetched, self.delisted = [], [], {}
        self.allowance = None  # requests a run may make before the portal answers 403

    def request(self, method, url, **kwargs):
        response = self.respond(method, url, **kwargs)
        if self.allowance is not None:
            self.allowance -= 1
            if self.allowance < 0:
                response.status_code = 403
        return response

    def respond(self, method, url, data=None, **kwargs):
        if url == ROBOTS:
            self.fail("robots")
            return self.answer("robots", url, b"User-agent: *\nAllow: /\n", "text/plain")
        if url == LISTING:
            assert method == "POST" and data["startDate"] == data["endDate"]
            day = data["startDate"]
            self.listed.append(day)
            self.fail(day)
            ids = sorted(self.days.get(day, ()), reverse=True)
            return self.answer(day, url, listing(day, ids).encode(), "text/html")
        news_id = int("".join(c for c in url.split("&")[0] if c.isdigit()))
        day = next((d for d, ids in self.days.items() if news_id in ids), self.delisted.get(news_id))
        if "download.do" in url:
            payload = document(news_id)
            if self.faults.get(news_id) == "oversized":
                payload = b"x" * 2_000_001
            if self.faults.get(news_id) == "corrupt":
                payload = corrupt_document()
            if self.faults.get(news_id) == "crashes":
                payload = crashing_document()
            return Response(url, payload, "application/zip")
        self.fetched.append(news_id)
        self.fail(news_id)
        title = "다른 제목" if self.faults.get(news_id) == "disagrees" else "가상 제목 %d" % news_id
        return self.answer(news_id, url, article(day, news_id, title).encode(), "text/html")

    def answer(self, key, url, payload, ctype):
        response = Response(url, payload, ctype)
        if isinstance(self.faults.get(key), int):
            response.status_code = self.faults[key]
        return response

    def fail(self, key):
        if self.faults.get(key) == "timeout":
            raise requests.Timeout()


class CarryOver(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "vault"
        self.state = self.root / "state"
        self.runs = 0

    def collect(self, day, portal, started="T22:40:00+00:00", **kw):
        self.runs += 1
        self.run_id = "%d-1" % (40000000000 + self.runs)
        options = dict(lookback=0, cap=5, target_source=SOURCE_SCHEDULE,
                       dapa_recurring_access_authorized=True, carry_over=True, commit="a" * 40)
        options.update(kw)
        portal.listed, portal.fetched = [], []
        adapter = KoreaDapaPolicyAdapter(load_manifest(MANIFEST).sources[0],
                                         session=portal, sleeper=lambda _: None)
        entry = runner.run("korea_dapa", self.state, date.fromisoformat(day),
                           run_id=self.run_id, adapter=adapter, **options)
        # The run's own clock is the real one; give it its slot's.
        entry["started_utc"] = day + started
        path, = (self.state / "ledger").glob("*-" + self.run_id + ".json")
        path.write_text(json.dumps(entry), encoding="utf-8")
        return entry

    def stored(self):
        if not (self.state / "shadow.db").exists():
            return {}
        conn = sqlite3.connect(self.state / "shadow.db")
        try:
            return {int(url.rsplit("=", 1)[1]): run for url, run in conn.execute(
                "SELECT url, first_seen_run FROM shadow_records")}
        finally:
            conn.close()

    def left(self, entry):
        return {int(url.rsplit("=", 1)[1]): item["reason"]
                for url, item in entry["outstanding_releases"].items()}

    def test_a_day_over_the_cap_is_finished_by_the_next_run(self):
        portal = Portal({"2026-12-15": list(range(156793001, 156793008)),
                         "2026-12-16": [156793100]})
        first = self.collect("2026-12-15", portal)
        self.assertEqual((first["result"], first["health"], first["inserted"], first["selected"]),
                         ("ok", "ok", 5, 5))
        self.assertEqual(self.left(first), {156793006: "not_requested", 156793007: "not_requested"})
        second = self.collect("2026-12-16", portal)
        self.assertEqual((second["result"], second["inserted"], self.left(second)), ("ok", 3, {}))
        self.assertEqual(portal.fetched, [156793006, 156793007, 156793100])
        self.assertEqual(len(self.stored()), 8)
        third = self.collect("2026-12-17", portal)
        self.assertEqual((third["result"], portal.listed, portal.fetched),
                         (st.OK_NO_PUBLICATIONS, ["2026-12-17"], []))

    def test_days_failed_whole_by_the_old_rule_are_collected(self):
        """The exact 15 December and 29 October shapes, written by the old rule."""
        portal = Portal({"2026-10-29": [156787001, 156787002],
                         "2026-12-15": list(range(156793001, 156793008))},
                        {156787002: "disagrees"})
        old = self.collect("2026-10-29", portal, carry_over=False)
        self.assertEqual((old["result"], self.stored()), (st.EXTRACTION_FAILURE, {}))
        over = self.collect("2026-12-15", portal, carry_over=False)
        self.assertEqual(over["error_detail"], "window exceeds cap; no bodies fetched")
        for quiet in range(1, 47):  # ordinary successful days in between
            day = date.fromordinal(date(2026, 10, 29).toordinal() + quiet).isoformat()
            self.collect(day, portal, carry_over=False)
        portal.faults.clear()
        first = self.collect("2026-12-16", portal)
        self.assertEqual(portal.listed, ["2026-12-16", "2026-10-29", "2026-12-15"])
        self.assertEqual(first["inserted"], 5)
        self.collect("2026-12-17", portal)
        self.assertEqual(sorted(self.stored()), sorted(
            [156787001, 156787002] + list(range(156793001, 156793008))))

    def test_one_failing_release_does_not_cost_the_others(self):
        portal = Portal({"2026-11-18": [156789001, 156789002]}, {156789001: "oversized"})
        entry = self.collect("2026-11-18", portal)
        self.assertEqual((entry["result"], entry["health"], entry["inserted"]), ("ok", "partial", 1))
        self.assertEqual(self.left(entry), {156789001: st.OVERSIZED_RESPONSE})
        self.assertEqual(list(self.stored()), [156789002])

    def test_the_schedule_is_untouched_by_an_edit_and_a_manual_day_still_fails(self):
        portal = Portal({"2026-11-18": [156789001, 156789002]})
        self.collect("2026-11-18", portal, cap=1)
        edited = unittest.mock.patch(__name__ + ".document", lambda news_id, make=document: make(
            news_id + 5 if news_id == 156789001 else news_id))
        with edited:
            manual = self.collect("2026-11-18", portal, carry_over=False)
            self.assertEqual((manual["health"], manual["inserted"]), ("fail", 0))
            self.assertIn("human disposition required", manual["error_detail"])
            entry = self.collect("2026-11-19", portal)
        self.assertEqual((entry["result"], entry["health"], portal.fetched), ("ok", "ok", [156789002]))
        self.assertEqual(sorted(self.stored()), [156789001, 156789002])

    def busy(self, fault):
        """156789001 fails with ``fault`` on every run; each later day brings one good release."""
        days = {"2026-11-18": [156789001, 156789002]}
        days.update({"2026-11-%02d" % d: [156789000 + d] for d in range(19, 31)})
        return Portal(days, {156789001: fault})

    def asked_on(self, portal, days):
        """The run days that requested 156789001."""
        asked = []
        for day in days:
            entry = self.collect(day, portal)
            if 156789001 in portal.fetched:
                asked.append(day)
        return asked, entry

    def test_a_failing_release_is_asked_for_daily_then_weekly_and_never_given_up(self):
        days = ["2026-11-%02d" % d for d in range(18, 31)]
        for fault in ("oversized", "disagrees", "corrupt", "crashes", 403, 404, 503, "timeout"):
            with self.subTest(fault=fault):
                self.setUp()
                portal = self.busy(fault)
                asked, entry = self.asked_on(portal, days)
                # Its own day, three more, then once a week.
                self.assertEqual(asked, ["2026-11-%d" % d for d in (18, 19, 20, 21, 28)])
                self.assertEqual(self.left(entry), {156789001: "weekly_retry"})
                # Every other release was stored on its own day.
                self.assertEqual(len(self.stored()), 13)
                portal.faults.clear()
                asked, entry = self.asked_on(portal, ["2026-12-%02d" % d for d in range(1, 8)])
                self.assertEqual((asked, entry["outstanding_releases"]), (["2026-12-05"], {}))

    def test_a_repaired_collector_takes_back_every_release_by_itself(self):
        """A fault that hit every release for two weeks; nobody reruns anything."""
        for fault in ("oversized", "disagrees", 404, 503, "timeout"):
            with self.subTest(fault=fault):
                self.setUp()
                ids = {"2026-11-%02d" % d: [156789000 + d] for d in range(1, 16)}
                portal = Portal(ids, {news[0]: fault for news in ids.values()})
                for day in ids:
                    entry = self.collect(day, portal)
                    self.assertEqual((entry["result"] in st.SUCCESS_STATUSES, entry["health"]),
                                     (False, "fail"))
                portal.faults.clear()
                for day in range(16, 26):
                    self.collect("2026-11-%d" % day, portal)
                self.assertEqual(len(self.stored()), 15)

    def test_a_release_that_waits_is_named_in_a_warning_on_every_run(self):
        portal = self.busy("oversized")
        _, entry = self.asked_on(portal, ["2026-11-%d" % d for d in range(18, 23)])
        self.assertEqual((entry["result"], entry["health"]), ("ok", "ok"))
        self.assertEqual(runner.warnings(entry), [
            "::warning::korea_dapa: 1 listed release(s) not in custody: "
            "%s (weekly_retry)" % release_url(156789001)])
        self.assertNotIn("가상", "".join(runner.warnings(entry)))

    def test_a_waiting_release_can_still_be_taken_by_one_manual_day(self):
        portal = self.busy("disagrees")
        self.asked_on(portal, ["2026-11-%d" % d for d in range(18, 23)])
        portal.faults.clear()
        portal.days["2026-11-18"] = [156789001]
        manual = self.collect("2026-11-18", portal, carry_over=False, target_source=SOURCE_EXPLICIT,
                              dapa_recurring_access_authorized=False,
                              dapa_original_access_authorized=True)
        self.assertEqual((manual["health"], manual["inserted"]), ("ok", 1))
        self.assertNotIn("days", manual)
        entry = self.collect("2026-11-23", portal)
        self.assertEqual(entry["outstanding_releases"], {})

    def test_a_missed_run_is_collected_and_older_items_may_follow_newer(self):
        portal = Portal({"2026-11-28": [156791001], "2026-11-29": [156791002],
                         "2026-11-30": [156791003]})
        self.collect("2026-11-28", portal)
        self.collect("2026-11-30", portal)  # no run for the 29th
        self.assertEqual(portal.fetched, [156791002, 156791003])
        self.assertEqual(len(self.stored()), 3)
        again = self.collect("2026-12-01", portal)
        self.assertEqual((again["inserted"], portal.listed, portal.fetched),
                         (0, ["2026-12-01"], []))

    def test_a_day_whose_listing_failed_stays_unfinished(self):
        portal = Portal({"2026-11-28": [156791001], "2026-11-29": [156791002]},
                        {"2026-11-28": "timeout"})
        self.assertEqual(self.collect("2026-11-28", portal)["result"], st.TIMEOUT)
        second = self.collect("2026-11-29", portal)
        self.assertEqual((second["result"], second["inserted"]), ("ok", 1))
        portal.faults.clear()
        self.assertEqual(self.collect("2026-11-30", portal)["inserted"], 1)

    def test_a_refused_release_keeps_what_was_read_and_ends_the_fetching(self):
        portal = Portal({"2026-11-28": [156791001, 156791002, 156791003]}, {156791002: 403})
        entry = self.collect("2026-11-28", portal)
        self.assertEqual((entry["result"], entry["health"], entry["inserted"], entry["access_failures"]),
                         ("ok", "partial", 1, 1))
        self.assertEqual(portal.fetched, [156791001, 156791002])
        self.assertEqual(self.left(entry), {156791002: st.AUTH_FAILURE, 156791003: "not_requested"})
        # The refused release is asked for last, so the next run stores the others first.
        portal.days["2026-11-29"] = [156791004]
        entry = self.collect("2026-11-29", portal)
        self.assertEqual(portal.fetched, [156791003, 156791004, 156791002])
        self.assertEqual((entry["inserted"], entry["health"]), (2, "partial"))

    def test_a_lone_refused_release_does_not_keep_quiet_days_red(self):
        portal = Portal({"2026-11-28": [156791001]}, {156791001: 403})
        seen = []
        for day in ["2026-11-28", "2026-11-29", "2026-11-30"] + ["2026-12-%02d" % d for d in range(1, 10)]:
            if day == "2026-12-09":
                portal.faults.clear()  # the refusal ended; the next weekly try is not due yet
            entry = self.collect(day, portal)
            seen.append((entry["health"], portal.fetched))
        asked, quiet = ("fail", [156791001]), ("ok", [])
        self.assertEqual(seen, [asked] * 4 + [quiet] * 6 + [asked, quiet])
        self.assertEqual(self.left(entry), {156791001: "weekly_retry"})
        self.assertEqual(self.collect("2026-12-15", portal)["inserted"], 1)

    def test_a_refused_listing_or_robots_file_fetches_nothing_and_loses_nothing(self):
        for key in ("2026-11-29", "2026-11-28", "robots"):
            with self.subTest(key=key):
                self.setUp()
                portal = Portal({"2026-11-28": [156791001], "2026-11-29": [156791002]},
                                {156791001: "timeout"})
                self.collect("2026-11-28", portal)
                portal.faults = {key: 403}
                entry = self.collect("2026-11-29", portal)
                self.assertEqual((entry["result"], entry["health"], portal.fetched),
                                 (st.AUTH_FAILURE, "fail", []))
                self.assertIn(156791001, self.left(entry))
                portal.faults.clear()
                # After a refused catch-up, earlier days come back one at a time.
                for day in ("2026-11-30", "2026-12-01"):
                    self.assertEqual(self.collect(day, portal)["health"], "ok")
                self.assertEqual(len(self.stored()), 2)

    def test_an_earlier_day_that_cannot_be_listed_does_not_cost_the_run(self):
        portal = Portal({"2026-11-28": [156791001], "2026-11-29": [156791002]},
                        {"2026-11-28": "timeout"})
        self.collect("2026-11-28", portal)
        # The robots file times out on the second listing, after one good read.
        portal.faults = {}
        robots, ordinary = [], portal.request

        def second_robots_times_out(method, url, **kw):
            if url == ROBOTS:
                robots.append(url)
                if len(robots) == 2:
                    raise requests.Timeout()
            return ordinary(method, url, **kw)
        portal.request = second_robots_times_out
        entry = self.collect("2026-11-29", portal)
        self.assertEqual((entry["result"], entry["health"], entry["inserted"]), ("ok", "ok", 1))
        self.assertEqual([d["listing_status"] for d in entry["days"]], ["ok", st.TIMEOUT])
        self.assertIn("::warning::korea_dapa: earlier day could not be listed: 2026-11-28 (timeout)",
                      runner.warnings(entry))
        portal.request = ordinary
        self.assertEqual(self.collect("2026-11-30", portal)["inserted"], 1)

    def test_a_listing_that_crashes_the_parser_fails_only_its_own_day(self):
        portal = Portal({"2026-11-28": [156791001], "2026-11-29": [156791002],
                         "2026-11-30": [156791003]})
        parse = KoreaDapaPolicyAdapter.parse_listing

        def crash(adapter, text, request, number):
            if request[1]["startDate"] == "2026-11-28":
                raise RecursionError("PRIVATE-DETAIL")
            return parse(adapter, text, request, number)
        with unittest.mock.patch.object(KoreaDapaPolicyAdapter, "parse_listing", crash):
            first = self.collect("2026-11-28", portal)
            self.assertEqual((first["result"], first["health"]), (st.LISTING_FAILURE, "fail"))
            for day, stored in (("2026-11-29", 1), ("2026-11-30", 2)):
                entry = self.collect(day, portal)
                self.assertEqual((entry["result"], len(self.stored())), ("ok", stored))
            warnings = "".join(runner.warnings(entry))
            self.assertIn("earlier day could not be listed: 2026-11-28 (listing_failure)", warnings)
            self.assertNotIn("PRIVATE", warnings)
        self.assertEqual(self.collect("2026-12-01", portal)["inserted"], 1)

    def test_an_earlier_day_that_is_always_refused_is_tried_daily_then_weekly(self):
        days = {"2026-11-01": [156789500]}
        days.update({"2026-11-%02d" % d: [156789000 + d] for d in range(2, 26)})
        portal = Portal(days, {"2026-11-01": 403})
        refused = []
        for day in days:
            entry = self.collect(day, portal)
            if entry["health"] == "fail":
                refused.append(day)
            elif day > "2026-11-05":
                self.assertEqual(entry["unlisted_days"], ["2026-11-01"])
        # Its own day, three more, then once a week. The run after a refusal lists
        # one earlier day only, and the day it left unread comes first.
        self.assertEqual(refused, ["2026-11-%02d" % d for d in (1, 2, 4, 6, 13, 20)])
        self.assertEqual(len(self.stored()), 24)  # every other day's release
        portal.faults.clear()
        for day in ["2026-11-%d" % d for d in range(26, 31)] + ["2026-12-01", "2026-12-02"]:
            entry = self.collect(day, portal)
        self.assertEqual((len(self.stored()), entry["unlisted_days"]), (25, []))

    def test_a_portal_that_allows_few_requests_does_not_stall_collection(self):
        """Three missed days need more requests than this portal allows a run."""
        days = {"2026-11-%02d" % d: [156789000 + d] for d in range(1, 31)}
        portal, health = Portal(days), []
        for day in days:
            if day in ("2026-11-02", "2026-11-03", "2026-11-04"):
                continue
            portal.allowance = 8
            health.append(self.collect(day, portal)["health"])
        # One refused catch-up, then a day at a time until nothing is missing.
        self.assertEqual((health.count("fail"), health[-1]), (1, "ok"))
        self.assertEqual(len(self.stored()), 30)

    def test_a_ledger_without_a_usable_time_does_not_finish_its_day(self):
        for started in ("garbage", "", None, "2026-11-28T22:40:00"):
            with self.subTest(started=started):
                self.setUp()
                portal = Portal({"2026-11-28": [156791001]})
                self.collect("2026-11-28", portal)
                path, = (self.state / "ledger").glob("*-" + self.run_id + ".json")
                entry = json.loads(path.read_text(encoding="utf-8"))
                path.write_text(json.dumps(dict(entry, started_utc=started)), encoding="utf-8")
                portal.days["2026-11-28"] = [156791001, 156791002]
                self.collect("2026-11-29", portal)
                self.assertEqual(len(self.stored()), 2)

    def test_a_listing_read_before_the_day_ended_does_not_finish_it(self):
        manual = dict(carry_over=False, target_source=SOURCE_EXPLICIT,
                      dapa_recurring_access_authorized=False, dapa_original_access_authorized=True)
        for started, stored in (("T14:59:59+00:00", 3), ("T15:00:00+00:00", 1)):
            with self.subTest(started=started):
                self.setUp()
                portal = Portal({"2026-11-28": [156791001]})
                self.collect("2026-11-28", portal, started=started, **manual)
                portal.days["2026-11-28"] = [156791001, 156791002, 156791003]
                self.collect("2026-11-29", portal)  # the 28th's own scheduled run was missed
                self.assertEqual(len(self.stored()), stored)

    def test_days_still_waiting_to_be_listed_are_named(self):
        portal = Portal({})
        self.collect("2026-11-01", portal)
        entry = self.collect("2026-11-20", portal)
        self.assertEqual(entry["unlisted_days"], ["2026-11-%02d" % d for d in range(9, 20)])
        self.assertEqual(runner.warnings(entry), [
            "::warning::korea_dapa: 11 earlier day(s) not listed yet, first 2026-11-09, "
            "last 2026-11-19; later runs list them"])

    def test_a_release_the_bridge_would_refuse_is_not_stored_with_the_others(self):
        portal = Portal({"2026-11-28": [156791001, 156791002]})
        with unittest.mock.patch("scraper.sources.kr_dapa_policy_briefing.hwpx_text",
                                 side_effect=["가" * 200001, "가" * 200000]):
            entry = self.collect("2026-11-28", portal)
        self.assertEqual((entry["inserted"], self.left(entry)),
                         (1, {156791001: st.EXTRACTION_FAILURE}))

    def test_every_response_of_every_listed_day_is_kept_as_evidence(self):
        portal = Portal({"2026-11-28": [156791001], "2026-11-29": [156791002]},
                        {156791001: "timeout"})
        self.collect("2026-11-27", portal)
        self.collect("2026-11-28", portal)
        portal.faults.clear()
        entry = self.collect("2026-11-29", portal)
        # Robots and listing for both days, then page and document for both releases.
        self.assertEqual([q["requested_url"].split("/")[-1].split("?")[0] for q in entry["requests"]],
                         ["robots.txt", "pressReleaseList.do"] * 2
                         + ["pressReleaseView.do", "download.do"] * 2)
        self.assertEqual([q["form"]["startDate"] for q in entry["requests"] if q["form"]],
                         ["2026-11-29", "2026-11-28"])
        for request in entry["requests"]:
            self.assertTrue((self.state / "captures" / (request["capture_sha256"] + ".bin")).exists())

    def test_a_release_the_publisher_delists_is_still_fetched_and_still_checked(self):
        for fault, stored in ((None, 1), ("disagrees", 0)):
            with self.subTest(fault=fault):
                self.setUp()
                portal = Portal({"2026-11-28": [156791001]}, {156791001: "timeout"})
                self.collect("2026-11-28", portal)
                portal.days, portal.delisted = {}, {156791001: "2026-11-28"}
                portal.faults = {156791001: fault} if fault else {}
                entry = self.collect("2026-11-29", portal)
                self.assertEqual((portal.listed, entry["inserted"]),
                                 (["2026-11-29", "2026-11-28"], stored))
                if not stored:
                    self.assertIs(entry["outstanding_releases"][release_url(156791001)]["listed"], False)

    def test_a_release_whose_day_this_run_did_not_list_is_not_fetched(self):
        """The signed bridge needs the day's listing in the same run."""
        portal = Portal({"2026-11-28": list(range(156791001, 156791007)), "2026-11-29": [156791010]})
        self.collect("2026-11-28", portal)
        portal.faults["2026-11-28"] = "timeout"
        entry = self.collect("2026-11-29", portal)
        self.assertEqual((portal.listed, portal.fetched),
                         (["2026-11-29", "2026-11-28"], [156791010]))
        self.assertEqual(self.left(entry), {156791006: "not_requested"})
        portal.faults.clear()
        self.assertEqual(self.collect("2026-11-30", portal)["inserted"], 1)

    def test_one_run_lists_at_most_seven_owed_days(self):
        portal = Portal({})
        self.collect("2026-11-01", portal)
        self.collect("2026-11-20", portal)
        self.assertEqual(portal.listed, ["2026-11-20"] + ["2026-11-%02d" % d for d in range(2, 9)])
        self.collect("2026-11-21", portal)
        self.assertEqual(portal.listed, ["2026-11-21"] + ["2026-11-%02d" % d for d in range(9, 16)])

    def test_carry_over_needs_the_scheduled_authorization(self):
        for kw in ({"target_source": SOURCE_EXPLICIT, "dapa_recurring_access_authorized": False,
                    "dapa_original_access_authorized": True}, {"cap": 6}, {"lookback": 1}):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.collect("2026-11-28", Portal({}), **kw)
        self.assertFalse(self.state.exists())

    def public_table(self, path=":memory:"):
        from migrations.versions import (m0008_korea_official_source_metadata as m0008,
                                         m0011_korea_dapa_metadata_source_separation as m0011,
                                         m0027_korea_official_link_original_format as m0027)
        conn = sqlite3.connect(path)
        self.addCleanup(conn.close)
        for migration in (m0008, m0011, m0027):
            migration.up(conn)
        conn.commit()
        return conn

    def test_a_partial_mixed_day_batch_signs_and_admits_only_listed_days(self):
        portal = Portal({"2026-11-28": [156791001, 156791002], "2026-11-29": [156791003]},
                        {156791001: "oversized"})
        self.collect("2026-11-27", portal)
        entry = self.collect("2026-11-29", portal)
        self.assertEqual((entry["inserted"], entry["health"]), (2, "partial"))
        self.commit_attempt(entry)
        packet = bridge.export_from_private_checkout(self.root, self.run_id)
        self.assertEqual([(r["source_identity"], r["publisher_posted_date"])
                          for r in packet["records"]],
                         [("korea-dapa-policy:156791002", "2026-11-28"),
                          ("korea-dapa-policy:156791003", "2026-11-29")])
        key = "k" * 40
        conn = self.public_table()
        for expected in (2, 0):  # a replayed packet adds nothing
            receipt = bridge.admit(conn, packet, bridge.sign(packet, key), key,
                                   as_of_utc="2026-11-30T00:00:00Z")
            self.assertEqual(receipt["new_official_links_admitted"], expected)
        # Each of these ledgers contradicts itself and is refused.
        for change in ({"days": [d for d in entry["days"] if d["date"] != "2026-11-28"]},
                       {"health": "ok"}, {"failures": [], "extraction_failures": 0, "fetch_failures": 0},
                       {"fetch_failures": 0, "extraction_failures": 0}, {"outstanding_releases": {}},
                       {"selected": entry["selected"] + 1}, {"access_failures": 1},
                       {"target_date_source": SOURCE_EXPLICIT},
                       {"days": [dict(d, listing_status=st.TIMEOUT) if d["date"] == "2026-11-28"
                                 else d for d in entry["days"]]},
                       {"outstanding_releases": {url: dict(item, reason="timeout") for url, item
                                                 in entry["outstanding_releases"].items()}},
                       {"outstanding_releases": dict(entry["outstanding_releases"], **{
                           release_url(156791009): {"reason": st.OVERSIZED_RESPONSE}})}):
            with self.subTest(change=change), self.assertRaises(bridge.DAPABridgeHold):
                self.commit_attempt(dict(entry, **change))
                bridge.export_from_private_checkout(self.root, self.run_id)
        # A ledger without ``days`` is a manual day: no failure may ride along.
        manual = {k: v for k, v in entry.items() if k != "days"}
        self.commit_attempt(manual)
        with self.assertRaises(bridge.DAPABridgeHold):
            bridge.export_from_private_checkout(self.root, self.run_id)

    def test_a_stored_release_missing_from_public_main_is_signed_again(self):
        head = subprocess.run(["git", "-C", str(cli.ROOT), "rev-parse", "HEAD"], check=True,
                              capture_output=True, text=True).stdout.strip()
        portal = Portal({"2026-11-27": [156791001], "2026-11-28": [156791002],
                         "2026-11-29": [156791003], "2026-11-30": [156791004]})
        runs = []
        for day in portal.days:
            entry = self.collect(day, portal, commit=head)
            self.commit_attempt(entry, broken=day == "2026-11-27")
            runs.append(self.run_id)
        key = "k" * 40
        database = Path(self.root).parent / "public.db"
        conn = self.public_table(database)
        with tempfile.TemporaryDirectory() as temp, unittest.mock.patch.dict(
                "os.environ", {"DAPA_BRIDGE_KEY": key}):
            def catch_up(name, day=0):
                out = Path(temp).resolve() / name
                out.mkdir()
                log = io.StringIO()
                with contextlib.redirect_stdout(log):
                    code = cli.export_unpublished(argparse.Namespace(
                        private_checkout=str(self.root), skip_attempt=runs[-1],
                        packet_output=str(out / "packet"), mac_output=str(out / "mac")), database, date.fromordinal(3 * 2 * 100000 + day))
                self.assertEqual(code, 0)
                if not (out / "packet").exists():
                    return None, log.getvalue()
                packet = json.loads(base64.b64decode((out / "packet").read_bytes()))
                bridge.admit(conn, packet, (out / "mac").read_text(), key,
                             as_of_utc="2026-12-01T00:00:00Z")
                conn.commit()
                return packet["source_run_attempt"], log.getvalue()
            first, log = catch_up("one")
            self.assertEqual(first, runs[1])
            # The attempt whose receipt says it failed is reported, not signed.
            self.assertIn("::warning::stored DAPA release not published: %s "
                          "(dapa_private_run_attempt_not_eligible)" % release_url(156791001), log)
            self.assertNotIn("가상", log)
            # Not admitted: the next day starts with the other attempt.
            conn.execute("DELETE FROM korea_official_source_records")
            conn.commit()
            self.assertEqual([catch_up(name, day)[0] for name, day in (("a", 1), ("b", 2))],
                             [runs[1], runs[2]])
            # This run's own attempt belongs to export-private.
            self.assertIsNone(catch_up("three")[0])
        self.assertEqual(subprocess.run(
            ["git", "-C", str(self.root), "log", "-1", "--format=%s"], check=True,
            capture_output=True, text=True).stdout.strip().rsplit(" ", 1)[1], runs[-1])

    def commit_attempt(self, entry, broken=False):
        def git(*args):
            subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t",
                            "-c", "user.email=t@example.invalid", *args],
                           check=True, capture_output=True)
        if not (self.root / ".git").exists():
            git("init", "-q")
            git("checkout", "-q", "-b", bridge.REF)
        # The slot is recomputed from the ledger's own start time.
        entry["started_utc"] = entry["target_date"] + "T22:40:00+00:00"
        path, = (self.state / "ledger").glob("*-" + self.run_id + ".json")
        path.write_text(json.dumps(entry))
        receipts = self.state / "private_attempts"
        receipts.mkdir(exist_ok=True)
        (receipts / (self.run_id + ".json")).write_text(json.dumps({
            "run_attempt": self.run_id, "collector_commit": entry["collector_commit"],
            "collector_exit_status": int(broken),
            "public_admission_approved": False, "original_reuse_approved": False}))
        git("add", "-A")
        git("commit", "-q", "-m", "private-dapa: preserve source attempt " + self.run_id)


if __name__ == "__main__":
    unittest.main()
