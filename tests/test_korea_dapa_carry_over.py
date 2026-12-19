"""Scheduled DAPA collection carries unresolved days forward, within its cap.

No network: a synthetic portal answers the real adapter's requests. Every
title and body here is invented.
"""
import io
import json
import sqlite3
import subprocess
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path

import requests

from core import korea_dapa_private_to_production as bridge
from core.collection import status as st
from core.manifests import load_manifest
from core.shadow_schedule import SOURCE_EXPLICIT, SOURCE_SCHEDULE
from scraper.sources.kr_dapa_policy_briefing import KoreaDapaPolicyAdapter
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
    """days: {"YYYY-MM-DD": [newsId, ...]}; faults: {newsId or day: name}."""
    trust_env = False

    def __init__(self, days, faults=None):
        self.days, self.faults = days, dict(faults or {})
        self.listed, self.fetched = [], []

    def request(self, method, url, data=None, **kwargs):
        if url == ROBOTS:
            return Response(url, b"User-agent: *\nAllow: /\n", "text/plain")
        if url == LISTING:
            assert method == "POST" and data["startDate"] == data["endDate"]
            day = data["startDate"]
            self.listed.append(day)
            self.fail(day)
            ids = sorted(self.days.get(day, ()), reverse=True)
            return Response(url, listing(day, ids).encode(), "text/html")
        news_id = int("".join(c for c in url.split("&")[0] if c.isdigit()))
        day = next(d for d, ids in self.days.items() if news_id in ids)
        if "download.do" in url:
            payload = document(news_id)
            if self.faults.get(news_id) == "oversized":
                payload = b"x" * 2_000_001
            return Response(url, payload, "application/zip")
        self.fetched.append(news_id)
        self.fail(news_id)
        title = "다른 제목" if self.faults.get(news_id) == "disagrees" else "가상 제목 %d" % news_id
        return Response(url, article(day, news_id, title).encode(), "text/html")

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

    def collect(self, day, portal, **kw):
        self.runs += 1
        self.run_id = "%d-1" % (40000000000 + self.runs)
        options = dict(lookback=0, cap=5, target_source=SOURCE_SCHEDULE,
                       dapa_recurring_access_authorized=True, carry_over=True)
        options.update(kw)
        portal.listed, portal.fetched = [], []
        adapter = KoreaDapaPolicyAdapter(load_manifest(MANIFEST).sources[0],
                                         session=portal, sleeper=lambda _: None)
        return runner.run("korea_dapa", self.state, date.fromisoformat(day),
                          run_id=self.run_id, commit="a" * 40, adapter=adapter, **options)

    def stored(self):
        if not (self.state / "shadow.db").exists():
            return {}
        conn = sqlite3.connect(self.state / "shadow.db")
        try:
            return {int(url.rsplit("=", 1)[1]): run for url, run in conn.execute(
                "SELECT url, first_seen_run FROM shadow_records")}
        finally:
            conn.close()

    def test_a_day_over_the_cap_is_finished_by_the_next_run(self):
        portal = Portal({"2026-12-15": list(range(156793001, 156793008)),
                         "2026-12-16": [156793100]})
        first = self.collect("2026-12-15", portal)
        self.assertEqual((first["result"], first["inserted"], first["selected"]), ("ok", 5, 5))
        self.assertEqual([c["url"] for c in first["carried"]],
                         [release_url(156793006), release_url(156793007)])
        second = self.collect("2026-12-16", portal)
        self.assertEqual((second["result"], second["inserted"]), ("ok", 3))
        self.assertEqual(portal.fetched, [156793100, 156793006, 156793007])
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
        self.assertEqual((entry["result"], entry["health"], entry["inserted"]), ("ok", "ok", 1))
        self.assertEqual([(c["url"], c["status"]) for c in entry["carried"]],
                         [(release_url(156789001), st.OVERSIZED_RESPONSE)])
        self.assertEqual(list(self.stored()), [156789002])

    def test_a_release_the_publisher_keeps_failing_is_held_after_three_attempts(self):
        portal = Portal({"2026-11-18": [156789001]}, {156789001: "oversized"})
        results = [self.collect(day, portal)["result"] for day in
                   ("2026-11-18", "2026-11-19", "2026-11-20")]
        self.assertEqual(results, [st.OVERSIZED_RESPONSE] * 3)
        fourth = self.collect("2026-11-21", portal)
        self.assertEqual((fourth["result"], portal.fetched), (st.OK_NO_PUBLICATIONS, []))
        self.assertIn([release_url(156789001)], [d.get("held") for d in fourth["days"]])
        self.collect("2026-11-22", portal)
        self.assertEqual(portal.listed, ["2026-11-22"])
        self.assertEqual(self.stored(), {})

    def test_timeouts_never_use_up_a_release(self):
        portal = Portal({"2026-11-18": [156789001]}, {156789001: "timeout"})
        for day in range(18, 24):
            self.collect("2026-11-%d" % day, portal)
        portal.faults.clear()
        self.assertEqual(self.collect("2026-11-24", portal)["inserted"], 1)

    def test_a_missed_run_is_collected_and_older_items_may_follow_newer(self):
        portal = Portal({"2026-11-28": [156791001], "2026-11-29": [156791002],
                         "2026-11-30": [156791003]})
        self.collect("2026-11-28", portal)
        self.collect("2026-11-30", portal)  # no run for the 29th
        self.assertEqual(portal.fetched, [156791003, 156791002])
        self.assertEqual(len(self.stored()), 3)
        again = self.collect("2026-12-01", portal)
        self.assertEqual((again["inserted"], portal.listed, portal.fetched),
                         (0, ["2026-12-01"], []))

    def test_a_listing_that_fails_stays_owed_and_backlog_never_outranks_today(self):
        portal = Portal({"2026-11-28": [156791001], "2026-11-29": [156791002]},
                        {"2026-11-28": "timeout"})
        self.assertEqual(self.collect("2026-11-28", portal)["result"], st.TIMEOUT)
        second = self.collect("2026-11-29", portal)
        self.assertEqual((second["result"], second["inserted"]), ("ok", 1))
        portal.faults.clear()
        self.assertEqual(self.collect("2026-11-30", portal)["inserted"], 1)

    def test_a_publisher_refusal_stops_the_run_and_loses_nothing(self):
        portal = Portal({"2026-11-28": [156791001, 156791002]})
        ordinary = portal.request

        def refuse(method, url, **kw):
            response = ordinary(method, url, **kw)
            if url == release_url(156791002):
                response.status_code = 403
            return response
        portal.request = refuse
        entry = self.collect("2026-11-28", portal)
        self.assertEqual((entry["result"], entry["health"], entry["access_failures"]),
                         (st.AUTH_FAILURE, "fail", 1))
        self.assertEqual(self.stored(), {})
        del portal.request
        self.assertEqual(self.collect("2026-11-29", portal)["inserted"], 2)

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

    def test_a_mixed_day_batch_signs_and_admits_only_listed_days(self):
        from migrations.versions import (m0008_korea_official_source_metadata as m0008,
                                         m0011_korea_dapa_metadata_source_separation as m0011,
                                         m0027_korea_official_link_original_format as m0027)
        portal = Portal({"2026-11-28": [156791001, 156791002], "2026-11-29": [156791003]},
                        {156791001: "oversized"})
        self.collect("2026-11-27", portal)
        entry = self.collect("2026-11-29", portal)
        self.assertEqual(entry["inserted"], 2)
        self.commit_attempt(entry)
        packet = bridge.export_from_private_checkout(self.root, self.run_id)
        self.assertEqual([(r["source_identity"], r["publisher_posted_date"])
                          for r in packet["records"]],
                         [("korea-dapa-policy:156791002", "2026-11-28"),
                          ("korea-dapa-policy:156791003", "2026-11-29")])
        key = "k" * 40
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        for migration in (m0008, m0011, m0027):
            migration.up(conn)
        for expected in (2, 0):  # a replayed packet adds nothing
            receipt = bridge.admit(conn, packet, bridge.sign(packet, key), key,
                                   as_of_utc="2026-11-30T00:00:00Z")
            self.assertEqual(receipt["new_official_links_admitted"], expected)
        # A row whose day the run never listed is still refused.
        entry["days"] = [d for d in entry["days"] if d["date"] != "2026-11-28"]
        self.commit_attempt(entry)
        with self.assertRaises(bridge.DAPABridgeHold):
            bridge.export_from_private_checkout(self.root, self.run_id)

    def commit_attempt(self, entry):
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
            "run_attempt": self.run_id, "collector_commit": "a" * 40, "collector_exit_status": 0,
            "public_admission_approved": False, "original_reuse_approved": False}))
        git("add", "-A")
        git("commit", "-q", "-m", "private-dapa: preserve source attempt " + self.run_id)


if __name__ == "__main__":
    unittest.main()
