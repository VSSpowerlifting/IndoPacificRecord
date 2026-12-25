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
from datetime import date, timedelta
from pathlib import Path

import requests

from core import corpus_store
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


PAGE = 20  # releases on one page of the portal


def listing(start, end, posted, number=1, issuer=lambda news_id: "방위사업청"):
    """posted: [(day, newsId), ...], newest first. ``number`` is the page asked for."""
    rows = "".join(
        '<a href="/briefing/pressReleaseView.do?newsId=%d&pageIndex=%d"><span class="source">'
        "<span>%s</span><span>%s</span></span><strong>가상 제목 %d</strong></a>"
        % (news_id, number, day.replace("-", "."), issuer(news_id), news_id)
        for day, news_id in posted[PAGE * (number - 1):PAGE * number])
    pages = "".join(
        '<a class="on" href="#pageLink" onclick="return false;">%d</a>' % n if n == number else
        '<a href="#pageLink" onclick="pageLink(%d); return false;">%d</a>' % (n, n)
        for n in range(1, (len(posted) - 1) // PAGE + 2))
    body = (rows + '<div class="paging">' + pages + "</div>" if rows
            else '<div class="list_type"><p class="no_data"></p></div>')
    return ('<html><form id="mainForm" method="post" action="/briefing/pressReleaseList.do">'
            '<input name="repCode" value="B00008"><input name="pageIndex" value="%d">'
            '<input name="startDate" value="%s"><input name="endDate" value="%s"></form>'
            '<label for="B00008">방위사업청</label><div class="result"><strong>%d</strong></div>'
            "%s</html>" % (number, start, end, len(posted), body))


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
    """days: {"YYYY-MM-DD": [newsId, ...]}; faults: {key: name or HTTP status}.

    A key is a newsId, a day, "robots", "range" (any search over several days)
    or "page 2". A day's fault hits every search that covers the day.
    ``listed`` holds one day, or "first..last", for every search answered.
    """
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
            assert method == "POST"
            start, end, number = data["startDate"], data["endDate"], int(data["pageIndex"])
            assert start <= end
            if number == 1:
                self.listed.append(start if start == end else start + ".." + end)
            keys = ["page %d" % number] + ["range"] * (start != end) + [
                key for key in self.faults if type(key) is str and start <= key <= end]
            key = next((key for key in keys if key in self.faults), None)
            self.fail(key)
            posted = [(day, news_id) for day in sorted(self.days, reverse=True) if start <= day <= end
                      for news_id in sorted(self.days[day], reverse=True)]
            bad = self.days.get(key, ()) if self.faults.get(key) == "malformed" else ()
            return self.answer(key, url, listing(start, end, posted, number, lambda news_id: (
                "다른 기관" if news_id in bad else "방위사업청")).encode(), "text/html")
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
                         (st.OK_NO_PUBLICATIONS, ["2026-12-17", "2026-12-15..2026-12-16"], []))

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
        self.assertEqual(portal.listed, ["2026-12-16", "2026-10-29..2026-12-15"])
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
                         (0, ["2026-12-01", "2026-11-28..2026-11-30"], []))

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
        # Its own day, three more, then once a week. Asked for alone, it does not
        # stop the range, which starts after it.
        self.assertEqual(refused, ["2026-11-%02d" % d for d in (1, 2, 3, 4, 11, 18, 25)])
        self.assertEqual(portal.listed, ["2026-11-25", "2026-11-02..2026-11-24", "2026-11-01"])
        self.assertEqual(len(self.stored()), 23)  # every other day's, but this refused run's own
        portal.faults.clear()
        for day in ["2026-11-%d" % d for d in range(26, 31)] + ["2026-12-01", "2026-12-02"]:
            entry = self.collect(day, portal)
        self.assertEqual((len(self.stored()), entry["unlisted_days"]), (25, []))

    def test_a_portal_that_allows_few_requests_does_not_stall_collection(self):
        """Three missed days, listed one by one, need more requests than this portal allows a run."""
        days = {"2026-11-%02d" % d: [156789000 + d] for d in range(1, 31)}
        # One refused catch-up, then a day at a time until nothing is missing.
        # A range that answers asks for so little that nothing is refused; one that
        # never answers costs every run a robots request more.
        for faults, allowance, failed in (({"range": "timeout"}, 9, 1), ({}, 8, 0)):
            with self.subTest(faults=faults):
                self.setUp()
                portal, health = Portal(days, faults), []
                for day in days:
                    if day in ("2026-11-02", "2026-11-03", "2026-11-04"):
                        continue
                    portal.allowance = allowance
                    health.append(self.collect(day, portal)["health"])
                self.assertEqual((health.count("fail"), health[-1]), (failed, "ok"))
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
                # Without a range, only a day nobody has listed since it ended is listed again.
                portal = Portal({"2026-11-28": [156791001]}, {"range": "timeout"})
                self.collect("2026-11-27", portal)
                self.collect("2026-11-28", portal, started=started, **manual)
                portal.days["2026-11-28"] = [156791001, 156791002, 156791003]
                self.collect("2026-11-29", portal)  # the 28th's own scheduled run was missed
                self.assertEqual(len(self.stored()), stored)

    def test_days_still_waiting_to_be_listed_are_named(self):
        portal = Portal({}, {"range": "timeout"})
        self.collect("2026-11-01", portal)
        entry = self.collect("2026-11-20", portal)
        self.assertEqual(entry["unlisted_days"], ["2026-11-%02d" % d for d in range(9, 20)])
        self.assertEqual(runner.warnings(entry), [
            "::warning::korea_dapa: earlier days could not be listed together: "
            "2026-11-01 to 2026-11-19 (timeout)",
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
        # Robots and listing for its own day and for the range, then page and document for both releases.
        self.assertEqual([q["requested_url"].split("/")[-1].split("?")[0] for q in entry["requests"]],
                         ["robots.txt", "pressReleaseList.do"] * 2
                         + ["pressReleaseView.do", "download.do"] * 2)
        self.assertEqual([q["form"]["startDate"] for q in entry["requests"] if q["form"]],
                         ["2026-11-29", "2026-11-27"])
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

    def test_one_run_lists_at_most_seven_owed_days_one_by_one(self):
        portal = Portal({}, {"range": 503})
        self.collect("2026-11-01", portal)
        self.collect("2026-11-20", portal)
        self.assertEqual(portal.listed, ["2026-11-20", "2026-11-01..2026-11-19"]
                         + ["2026-11-%02d" % d for d in range(2, 9)])
        self.collect("2026-11-21", portal)
        self.assertEqual(portal.listed, ["2026-11-21", "2026-11-01..2026-11-20"]
                         + ["2026-11-%02d" % d for d in range(9, 16)])

    def daily(self, portal, first, last, each=None):
        """One run a day, first to last. Returns {day: (entry, searches, releases asked for)}."""
        runs = {}
        for day in runner.days(first, last):
            if each:
                each(day)
            entry = self.collect(day, portal)
            runs[day] = entry, portal.listed, portal.fetched
        return runs

    def test_a_release_listed_up_to_thirty_days_late_is_taken_by_the_next_run(self):
        for lag, stored in ((1, True), (12, True), (29, True), (30, True), (31, False)):
            with self.subTest(lag=lag):
                self.setUp()
                portal = Portal({"2026-11-05": [156788001]})
                self.daily(portal, "2026-11-04", (date(2026, 11, 4) + timedelta(lag)).isoformat())
                portal.days["2026-11-05"] = [156788001, 156788002]
                found = (date(2026, 11, 5) + timedelta(lag)).isoformat()
                entry = self.collect(found, portal)
                self.assertEqual((entry["inserted"], 156788002 in self.stored()), (int(stored), stored))

    def test_quiet_days_cost_one_search_more(self):
        runs = self.daily(Portal({}), "2026-10-17", "2026-12-05")
        for day, (entry, searches, fetched) in runs.items():
            before = (date.fromisoformat(day) - timedelta(1)).isoformat()
            start = max("2026-10-17", (date.fromisoformat(day) - timedelta(30)).isoformat())
            expected = [day] + [start if start == before else start + ".." + before] * (day > "2026-10-17")
            self.assertEqual((searches, fetched, len(entry["requests"])), (expected, [], 2 * len(expected)))
            self.assertEqual((entry["result"], entry["health"], entry["unlisted_days"],
                              entry["outstanding_releases"], runner.warnings(entry)),
                             (st.OK_NO_PUBLICATIONS, "ok", [], {}, []))

    LATE = {"2026-10-20": 156785913, "2026-11-09": 156788399, "2026-11-12": 156788855,
            "2026-12-01": 156791726, "2026-12-07": 156792587}

    def preserved(self, portal):
        """The private ledgers of 17 October to 19 December 2026, as they stood
        when the five late releases were found. Titles are invented."""
        for day in runner.days("2026-10-17", "2026-12-18"):
            if day not in ("2026-10-22", "2026-11-29"):  # no run left a ledger
                after = (date.fromisoformat(day) + timedelta(1)).isoformat()
                self.collect(day, portal, carry_over=False)
                path, = (self.state / "ledger").glob("*-" + self.run_id + ".json")
                entry = json.loads(path.read_text(encoding="utf-8"))
                path.write_text(json.dumps(dict(entry, started_utc=after + "T01:20:22.106660+00:00")),
                                encoding="utf-8")
        portal.days["2026-12-15"] = [156793829, 156793830, 156793831]  # the other four were stored
        owed = {156787009: ("2026-10-29", 1), 156789687: ("2026-11-18", 1), 156793829: ("2026-12-15", 0),
                156793830: ("2026-12-15", 0), 156793831: ("2026-12-15", 0)}
        entry = dict(entry, started_utc="2026-12-20T01:00:15.417892+00:00", target_date="2026-12-19",
                     window_start="2026-12-19", run_id="50562275683-1", failures=[], unlisted_days=[],
                     days=[{"date": day, "listing_status": status, "listed": count} for day, status, count in (
                         ("2026-12-19", st.OK_NO_PUBLICATIONS, 0), ("2026-10-22", st.OK_NO_PUBLICATIONS, 0),
                         ("2026-11-29", st.OK_NO_PUBLICATIONS, 0), ("2026-10-29", st.OK, 2),
                         ("2026-11-18", st.OK, 1), ("2026-12-15", st.OK, 7))],
                     outstanding_releases={release_url(news): {
                         "date": day, "title": "가상 제목 %d" % news, "listed": True, "failures": failures,
                         "reason": "not_requested"} for news, (day, failures) in owed.items()})
        # Ledgers are read in file order, and these carry the stamps of the real clock.
        path.with_name(path.name.replace(self.run_id, entry["run_id"])).write_text(
            json.dumps(entry), encoding="utf-8")

    def test_the_five_real_late_releases_are_named_taken_and_signed_by_the_next_run(self):
        portal = Portal({"2026-10-20": [156785900], "2026-10-29": [156787009],
                         "2026-11-18": [156789687], "2026-12-01": [156791700],
                         "2026-12-15": list(range(156793825, 156793832))},
                        {156787009: "disagrees", 156789687: "oversized"})
        self.preserved(portal)
        self.assertEqual(sorted(self.stored()), [156785900, 156791700])
        for day, news_id in self.LATE.items():
            portal.days[day] = portal.days.get(day, []) + [news_id]
        del portal.faults[156787009]  # the title rule was repaired after that run
        entry = self.collect("2026-12-20", portal)
        self.assertEqual(portal.listed, ["2026-12-20", "2026-10-17..2026-12-19"])
        self.assertEqual((entry["health"], entry["inserted"], portal.fetched),
                         ("ok", 5, sorted(self.LATE.values())))
        self.assertEqual(self.left(entry), dict.fromkeys(
            (156787009, 156789687, 156793829, 156793830, 156793831), "not_requested"))
        self.commit_attempt(entry)
        packet = bridge.export_from_private_checkout(self.root, self.run_id)
        self.assertEqual({r["publisher_posted_date"]: int(r["source_identity"].rsplit(":", 1)[1])
                          for r in packet["records"]}, self.LATE)
        entry = self.collect("2026-12-21", portal)
        self.assertEqual(portal.fetched, [156793829, 156793830, 156793831, 156787009, 156789687])
        self.assertEqual(self.left(entry), {156789687: st.OVERSIZED_RESPONSE})

    def test_more_than_five_late_releases_are_taken_oldest_first_over_two_runs(self):
        portal = Portal({})
        self.daily(portal, "2026-11-01", "2026-11-15")
        portal.days = {"2026-11-%02d" % d: [156788000 + d] for d in range(3, 10)}
        first = self.collect("2026-11-16", portal)
        self.assertEqual(portal.fetched, [156788000 + d for d in range(3, 8)])
        self.assertEqual(self.left(first), {156788008: "not_requested", 156788009: "not_requested"})
        second = self.collect("2026-11-17", portal)
        self.assertEqual((portal.fetched, self.left(second)), ([156788008, 156788009], {}))

    def test_a_refused_range_is_asked_for_daily_then_weekly_and_costs_no_release(self):
        portal = Portal({day: [156788000 + n] for n, day in
                         enumerate(runner.days("2026-11-01", "2026-12-12"))}, {"range": 403})

        def change(day):
            if day == "2026-11-10":
                portal.days["2026-11-02"] = [156788001, 156788500]  # eight days late
            if day == "2026-12-05":
                portal.faults.clear()
        runs = self.daily(portal, "2026-11-01", "2026-12-12", change)
        red = [day for day, (entry, _, _) in runs.items() if entry["health"] == "fail"]
        self.assertEqual(red, ["2026-11-%02d" % d for d in (3, 4, 5, 12, 19, 26)] + ["2026-12-03"])
        for day in red:
            entry, searches, fetched = runs[day]
            self.assertEqual((entry["result"], entry["access_failures"], len(searches), fetched),
                             (st.AUTH_FAILURE, 1, 2, []))
            self.assertEqual([item["date"] for item in entry["days"]], [day])
        for day in ("2026-11-06", "2026-11-07", "2026-11-13"):  # one earlier day, no range
            self.assertEqual((len(runs[day][1]), ".." in "".join(runs[day][1])), (2, False))
        # Without a range the late release is found by its day's own last listing.
        self.assertEqual(self.stored()[156788500][:11], "%d" % (40000000000 + 32))
        self.assertEqual(runs["2026-12-02"][1], ["2026-12-02", "2026-11-02"])
        # The weekly try succeeds, and the range is back for good.
        self.assertEqual([day for day, (_, searches, _) in runs.items()
                          if day > "2026-12-03" and ".." in "".join(searches)],
                         ["2026-12-10", "2026-12-11", "2026-12-12"])
        self.assertEqual(len(self.stored()), 43)

    def test_a_day_listed_often_before_still_gets_its_last_listing_while_ranges_are_refused(self):
        portal = Portal({"2026-11-05": [156788001]}, {"range": 403, 156788001: "timeout"})
        runs = self.daily(portal, "2026-11-01", "2026-11-19")
        self.assertGreater(sum("2026-11-05" in searches for _, searches, _ in runs.values()), 3)
        del portal.faults[156788001]
        self.daily(portal, "2026-11-20", "2026-11-28")
        portal.days["2026-11-05"].append(156788501)  # 23 days late
        runs = self.daily(portal, "2026-11-29", "2027-01-10")
        self.assertIn(156788501, self.stored())
        # One day a run, oldest first: none is passed over for a newer one.
        alone = [day for _, searches, _ in runs.values() for day in searches[1:] if ".." not in day]
        self.assertEqual(alone, runner.days("2026-11-01", alone[-1]))

    def test_a_malformed_row_costs_only_its_own_day(self):
        portal = Portal({"2026-11-%02d" % d: [156788000 + d] for d in range(5, 15)})
        self.daily(portal, "2026-11-05", "2026-11-09")
        portal.faults["2026-11-10"] = "malformed"
        self.assertEqual(self.collect("2026-11-10", portal)["result"], st.LISTING_FAILURE)
        entry = self.collect("2026-11-11", portal)
        self.assertEqual(portal.listed, ["2026-11-11", "2026-11-05..2026-11-10", "2026-11-10"])
        self.assertEqual((entry["health"], portal.fetched), ("ok", [156788011]))
        self.assertIn("::warning::korea_dapa: earlier days could not be listed together: "
                      "2026-11-05 to 2026-11-10 (listing_failure)", runner.warnings(entry))
        # The next range starts after the day that cannot be read on its own.
        portal.days["2026-11-11"] = [156788011, 156788111]
        self.collect("2026-11-12", portal)
        self.assertEqual((portal.listed, portal.fetched), (
            ["2026-11-12", "2026-11-11", "2026-11-10"], [156788111, 156788012]))
        portal.faults.clear()
        self.collect("2026-11-13", portal)
        self.assertEqual(portal.fetched, [156788010, 156788013])
        self.collect("2026-11-14", portal)
        self.assertEqual(portal.listed, ["2026-11-14", "2026-11-05..2026-11-13"])
        self.assertEqual(len(self.stored()), 11)

    def test_a_row_that_turns_malformed_later_delays_late_releases_but_loses_none(self):
        portal = Portal({day: [156788000 + n] for n, day in
                         enumerate(runner.days("2026-11-05", "2026-12-08"))})

        def change(day):
            if day == "2026-11-09":
                portal.faults["2026-11-06"] = "malformed"
                portal.days["2026-11-05"] = [156788000, 156788500]
        runs = self.daily(portal, "2026-11-05", "2026-12-08", change)
        self.assertEqual({entry["health"] for entry, _, _ in runs.values()}, {"ok"})
        self.assertIn(156788500, runs["2026-12-05"][2])
        self.assertEqual(len(self.stored()), 35)
        self.assertEqual(runs["2026-12-07"][1], ["2026-12-07", "2026-11-07..2026-12-06", "2026-11-06"])

    def test_a_range_of_two_pages_counts_only_when_both_were_read(self):
        portal = Portal({"2026-11-%02d" % d: [156788000 + d] for d in range(1, 29)})
        self.daily(portal, "2026-11-01", "2026-11-25")
        portal.days["2026-11-02"] = [156788002, 156788102]  # on the second page
        entry = self.collect("2026-11-26", portal)
        self.assertEqual([q["form"]["pageIndex"] for q in entry["requests"] if q["form"]], ["1", "1", "2"])
        self.assertEqual(entry["range_listing"], {"start": "2026-11-01", "end": "2026-11-25",
                                                  "listing_status": "ok", "listed": 26, "pages": 2})
        self.assertEqual(portal.fetched, [156788102, 156788026])
        portal.days["2026-11-03"] = [156788003, 156788103]
        portal.faults["page 2"] = 503
        entry = self.collect("2026-11-27", portal)
        self.assertEqual((entry["health"], entry["range_listing"]["listing_status"], portal.fetched),
                         ("ok", st.FETCH_FAILURE, [156788027]))
        self.assertEqual([item["date"] for item in entry["days"]], ["2026-11-27"])  # it proves no earlier day
        portal.faults.clear()
        self.collect("2026-11-28", portal)
        self.assertEqual(portal.fetched, [156788103, 156788028])

    def test_a_range_over_the_page_limit_proves_no_day(self):
        gap = runner.days("2026-11-02", "2026-11-26")
        posted = {day: [156788000 + 10 * n + k for k in range(9)] for n, day in enumerate(gap)}  # 225
        portal = Portal({})
        self.collect("2026-11-01", portal)
        portal.days = posted
        entry = self.collect("2026-11-27", portal)
        pages = [q["form"]["pageIndex"] for q in entry["requests"]
                 if q["form"] and q["form"]["startDate"] != q["form"]["endDate"]]
        self.assertEqual(pages, [str(n) for n in range(1, 11)])
        self.assertEqual(entry["range_listing"]["listing_status"], st.LISTING_FAILURE)
        # Only the days then listed alone are proven; the rest still wait.
        self.assertEqual([item["date"] for item in entry["days"]], ["2026-11-27", "2026-11-02"])
        self.assertEqual((entry["inserted"], entry["unlisted_days"]), (5, gap[1:]))

    def test_a_run_cut_off_while_fetching_is_made_good_by_the_next(self):
        portal = Portal({"2026-11-05": [156788001]})
        self.daily(portal, "2026-11-05", "2026-11-07")
        portal.days = {"2026-11-05": [156788001, 156788002], "2026-11-06": [156788003]}
        ordinary = portal.request

        def cut_off(method, url, **kw):
            if url == release_url(156788003):
                raise KeyboardInterrupt()
            return ordinary(method, url, **kw)
        portal.request = cut_off
        with self.assertRaises(KeyboardInterrupt):
            self.collect("2026-11-08", portal)
        self.assertEqual((list(self.stored()), len(list((self.state / "ledger").iterdir()))), ([156788001], 3))
        portal.request = ordinary
        entry = self.collect("2026-11-09", portal)
        self.assertEqual((entry["inserted"], entry["duplicates"], sorted(self.stored())),
                         (2, 0, [156788001, 156788002, 156788003]))

    def test_a_release_whose_date_moves_is_stored_once_under_the_date_it_was_read_with(self):
        for fault in (None, "timeout"):  # stored before it moved; only named before it moved
            with self.subTest(fault=fault):
                self.setUp()
                portal = Portal({"2026-11-05": [156788001]}, {156788001: fault})
                self.daily(portal, "2026-11-05", "2026-11-07")
                portal.days, portal.faults = {"2026-11-07": [156788001]}, {}
                entry = self.collect("2026-11-08", portal)
                self.assertEqual((entry["health"], entry["outstanding_releases"], portal.fetched),
                                 ("ok", {}, [156788001] if fault else []))
                conn = sqlite3.connect(self.state / "shadow.db")
                self.addCleanup(conn.close)
                self.assertEqual(conn.execute("SELECT published_date FROM shadow_records").fetchall(),
                                 [("2026-11-07" if fault else "2026-11-05",)])

    def test_a_long_gap_is_taken_in_bounded_ranges_with_a_small_ledger(self):
        portal = Portal({})
        self.collect("2026-10-17", portal)
        gap = runner.days("2026-10-18", "2027-01-24")
        portal.days = {day: [156788000 + n] for n, day in enumerate(gap) if n % 5}
        entry = self.collect("2027-01-25", portal)
        self.assertEqual(portal.listed, ["2027-01-25", "2026-10-17..2027-01-16"])
        self.assertEqual((len(entry["days"]), entry["range_listing"]["pages"], entry["inserted"]), (93, 4, 5))
        self.assertEqual(entry["unlisted_days"], gap[-8:])
        written = json.dumps(entry, indent=2, ensure_ascii=False).encode()
        self.assertLess(len(written), 64000)  # the bridge reads at most 128,000
        self.collect("2027-01-26", portal)
        self.assertEqual(portal.listed[:2], ["2027-01-26", "2026-12-27..2027-01-25"])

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

    def test_a_batch_from_a_two_page_range_a_day_alone_and_its_own_day_is_signed(self):
        portal = Portal({"2026-11-%02d" % d: [156788000 + 10 * d, 156788001 + 10 * d]
                         for d in range(8, 27)}, {"2026-11-10": "malformed"})
        self.daily(portal, "2026-11-08", "2026-11-25")
        portal.faults.clear()
        portal.days["2026-11-12"].append(156788129)
        entry = self.collect("2026-11-26", portal)
        self.assertEqual(portal.listed, ["2026-11-26", "2026-11-11..2026-11-25", "2026-11-10"])
        self.assertEqual((entry["inserted"], entry["range_listing"]["pages"]), (5, 2))
        self.commit_attempt(entry)
        packet = bridge.export_from_private_checkout(self.root, self.run_id)
        self.assertEqual([r["publisher_posted_date"] for r in packet["records"]],
                         ["2026-11-10"] * 2 + ["2026-11-12"] + ["2026-11-26"] * 2)
        span = entry["range_listing"]
        for change in ({"range_listing": None}, {"range_listing": dict(span, listing_status=st.TIMEOUT)},
                       {"range_listing": dict(span, pages=3)}, {"range_listing": dict(span, pages=None)},
                       {"range_listing": dict(span, start="2026-11-13")},
                       {"range_listing": dict(span, start="2026-11-12")},  # no such search was made
                       {"range_listing": dict(span, end="2026-11-26")},
                       {"requests": [q for q in entry["requests"]
                                     if (q["form"] or {}).get("pageIndex") != "2"]},
                       {"requests": entry["requests"] * 4},
                       {"days": [d for d in entry["days"] if d["date"] != "2026-11-12"]}):
            with self.subTest(change=str(change)[:90]), self.assertRaises(bridge.DAPABridgeHold):
                self.commit_attempt(dict(entry, **change))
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

    def test_a_fresh_checkout_makes_the_public_database_before_comparing(self):
        entry = self.collect("2026-11-27", Portal({"2026-11-27": [156791001]}), commit="0" * 40)
        self.commit_attempt(entry)
        public = Path(self.root).parent / "public"
        public.mkdir()
        source = public.parent / "source.db"
        with contextlib.closing(self.public_table(source)) as conn:
            conn.execute("CREATE TABLE articles(id INTEGER PRIMARY KEY)")
            conn.commit()
        for name, content in corpus_store.split(source, run_id="t", stage="collected").items():
            (public / name).parent.mkdir(parents=True, exist_ok=True)
            (public / name).write_bytes(content)
        database = public / "pla_watch.db"
        log = io.StringIO()
        with unittest.mock.patch.object(corpus_store, "ROOT", public), \
                contextlib.redirect_stdout(log):
            code = cli.export_unpublished(argparse.Namespace(
                private_checkout=str(self.root), skip_attempt="1-1"), database)
        self.assertEqual(code, 1)
        self.assertTrue(database.is_file())
        # The stored attempt was compared; its invented collector commit holds it.
        self.assertIn("DAPA_NO_UNPUBLISHED_ATTEMPT_SIGNED; attempts_waiting=1", log.getvalue())

    def test_the_command_fails_when_a_fault_leaves_nothing_signed(self):
        head = subprocess.run(["git", "-C", str(cli.ROOT), "rev-parse", "HEAD"], check=True,
                              capture_output=True, text=True).stdout.strip()
        portal = Portal({"2026-11-27": [156791001], "2026-11-28": [156791002]})
        # One run that failed, then one good run.
        for day in portal.days:
            self.commit_attempt(self.collect(day, portal, commit=head),
                                broken=day == "2026-11-27")
        failed, good = "40000000001-1", self.run_id
        database = Path(self.root).parent / "public.db"
        conn = self.public_table(database)
        key = "k" * 40
        with tempfile.TemporaryDirectory() as temp, unittest.mock.patch.dict(
                "os.environ", {"DAPA_BRIDGE_KEY": key}), unittest.mock.patch.object(
                cli.export_unpublished, "__defaults__", (database, None)):
            def command(name, skip="1-1"):
                out = Path(temp).resolve() / name
                out.mkdir()
                log = io.StringIO()
                with contextlib.redirect_stdout(log):
                    code = cli.main(["export-unpublished",
                                     "--private-checkout", str(self.root),
                                     "--skip-attempt", skip,
                                     "--packet-output", str(out / "packet"),
                                     "--mac-output", str(out / "mac")])
                self.assertNotIn("가상", log.getvalue())
                self.assertEqual((out / "packet").exists(), (out / "mac").exists())
                return code, log.getvalue(), out
            summary = "DAPA_NO_UNPUBLISHED_ATTEMPT_SIGNED; attempts_waiting=%d; failed_run_holds=%d"
            faults = (bridge.DAPABridgeHold("dapa_original_replay_failed"),
                      subprocess.TimeoutExpired("git", 20))
            # A fault beside the failed run, twice over: red each time.
            for number, fault in enumerate(faults):
                with unittest.mock.patch.object(
                        bridge, "export_from_private_checkout", side_effect=fault):
                    code, log, out = command("fault%d" % number)
                self.assertEqual(code, 1)
                self.assertIn(summary % (2, 1), log)
                self.assertFalse((out / "packet").exists())
            # A fault before the good attempt's receipt is read does not inherit
            # the failed run's final hold. Two days in a row try both orders.
            real_git = bridge._git

            def no_commit_lookup(path, *args):
                if args[-1] == "state/private_attempts/%s.json" % good:
                    raise subprocess.TimeoutExpired("git", 20)
                return real_git(path, *args)
            for day in (1, 2):
                with unittest.mock.patch.object(bridge, "_git", no_commit_lookup), \
                        unittest.mock.patch.object(cli.export_unpublished, "__defaults__",
                                                   (database, date.fromordinal(day))):
                    code, log, out = command("early%d" % day)
                self.assertEqual(code, 1)
                self.assertIn(summary % (2, 1), log)
            # The fault is gone: the same attempt is signed and admitted.
            code, log, out = command("repaired")
            self.assertEqual(code, 0)
            self.assertIn("DAPA_UNPUBLISHED_ATTEMPT_SIGNED; attempt=%s" % good, log)
            bridge.admit(conn, json.loads(base64.b64decode((out / "packet").read_bytes())),
                         (out / "mac").read_text(), key, as_of_utc="2026-12-01T00:00:00Z")
            conn.commit()
            # Only the failed run waits. It can never be signed, so it is counted
            # and stays quiet, however often the command runs.
            for name in ("held", "held-again"):
                code, log, out = command(name)
                self.assertEqual(code, 0)
                self.assertIn(summary % (1, 1), log)
                self.assertIn("(dapa_private_run_attempt_not_eligible)", log)
                self.assertFalse((out / "packet").exists())
            # Without its own preserved receipt and a real nonzero exit status,
            # the same attempt is not final: the command fails.
            receipt = self.root / "state/private_attempts" / (failed + ".json")
            original = json.loads(receipt.read_text())
            own = "private-dapa: preserve source attempt " + failed
            missing = {k: v for k, v in original.items() if k != "collector_exit_status"}
            for number, (stored, subject) in enumerate((
                    (dict(original, run_attempt=good), own),
                    (dict(original, note="edited"), "private-dapa: edit a receipt"),
                    (missing, own),
                    (dict(original, collector_exit_status="1"), own))):
                with self.subTest(stored=stored, subject=subject):
                    receipt.write_text(json.dumps(stored))
                    subprocess.run(
                        ["git", "-C", str(self.root), "-c", "user.name=t",
                         "-c", "user.email=t@example.invalid", "commit", "-q",
                         "-m", subject, "--", str(receipt)], check=True, capture_output=True)
                    code, log, out = command("unproven%d" % number)
                    self.assertEqual(code, 1)
                    self.assertIn(summary % (1, 0), log)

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
