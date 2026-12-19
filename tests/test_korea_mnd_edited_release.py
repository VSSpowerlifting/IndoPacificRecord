"""One edited or unreadable MND release costs only itself.

No network: a synthetic portal answers the real adapter's requests. Every
title and body here is invented.
"""
import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

import requests

from core.collection import status as st
from core.manifests import load_manifest
from scraper.sources.kr_policy_briefing import KoreaPolicyAdapter
from scripts import review_desk_shadow as reviewer
from scripts import shadow_collect_desk as runner

MANIFEST = Path(__file__).resolve().parents[1] / "shadow/kr_policy_briefing/manifest.json"
LISTING = "https://www.korea.kr/briefing/pressReleaseList.do"
ROBOTS = "https://www.korea.kr/robots.txt"
COUNTS = ("result", "health", "inserted", "duplicates", "changed_original_holds")


def release_url(news_id):
    return "https://www.korea.kr/briefing/pressReleaseView.do?newsId=%d" % news_id


def document(text):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr(zipfile.ZipInfo("Contents/section0.xml"),
                         "<root><p><run><t>%s</t></run></p></root>" % text)
    return stream.getvalue()


def after(day, number):
    return (date.fromisoformat(day) + timedelta(days=number)).isoformat()


class Response:
    def __init__(self, url, payload, ctype="text/html", status=200):
        self.url, self.payload, self.status_code = url, payload, status
        self.headers = {"Content-Type": ctype}

    def iter_content(self, size):
        for start in range(0, len(self.payload), size):
            yield self.payload[start:start + size]

    def close(self):
        pass


class Portal:
    """releases: {newsId: day}; bodies and titles override the invented defaults.

    faults: {newsId or "listing": "oversized", "no_hwpx", "timeout", "disagrees" or an HTTP status}.
    """
    trust_env = False

    def __init__(self, releases):
        self.releases, self.bodies, self.titles, self.faults = dict(releases), {}, {}, {}
        self.windows, self.fetched, self.requests = [], [], 0

    def title(self, news_id):
        return self.titles.get(news_id, "가상 제목 %d" % news_id)

    def request(self, method, url, data=None, **kwargs):
        self.requests += 1
        if url == ROBOTS:
            return Response(url, b"User-agent: *\nAllow: /\n", "text/plain")
        if url == LISTING:
            fault = self.faults.get("listing")
            return Response(url, self.listing(data).encode(),
                            status=fault if isinstance(fault, int) else 200)
        news_id = int("".join(c for c in url.split("&")[0] if c.isdigit()))
        fault = self.faults.get(news_id)
        if "download.do" in url:
            payload = (b"x" * (KoreaPolicyAdapter.ATTACHMENT_MAX_BYTES + 1) if fault == "oversized"
                       else document(self.bodies.get(news_id, "가상 본문 %d." % news_id)))
            return Response(url, payload, "application/zip")
        self.fetched.append(news_id)
        if fault == "timeout":
            raise requests.Timeout()
        return Response(url, self.article(news_id, fault).encode(),
                        status=fault if isinstance(fault, int) else 200)

    def listing(self, form):
        start, end = form["startDate"], form["endDate"]
        self.windows.append((start, end))
        ids = sorted((i for i, day in self.releases.items() if start <= day <= end),
                     key=lambda i: (self.releases[i], i), reverse=True)
        rows = "".join(
            '<a href="/briefing/pressReleaseView.do?newsId=%d&pageIndex=1"><span class="source">'
            "<span>%s</span><span>국방부</span></span><strong>%s</strong></a>"
            % (i, self.releases[i].replace("-", "."), self.title(i)) for i in ids)
        body = (rows + '<div class="paging"></div>' if ids
                else '<div class="list_type"><p class="no_data"></p></div>')
        fields = "".join('<input name="%s" value="%s">' % field for field in form.items())
        return ('<html><form id="mainForm" method="post" action="/briefing/pressReleaseList.do">'
                '%s</form><label for="A00005">국방부</label><div class="result"><strong>%d</strong>'
                "</div>%s</html>" % (fields, len(ids), body))

    def article(self, news_id, fault):
        return ('<html><head><link rel="canonical" href="%s"></head><body>'
                '<div class="view_title"><h1>%s</h1></div><div class="variety"><div class="info">'
                '<span>%s</span><a class="gotosite" href="/news/ministryNewsList.do?repCode=A00005">'
                '국방부</a></div></div><a href="/common/download.do?fileId=%d&tblKey=GMN">'
                "%s</a></body></html>"
                % (release_url(news_id), "다른 제목" if fault == "disagrees" else self.title(news_id),
                   self.releases[news_id].replace("-", "."), news_id,
                   "photo.jpg" if fault == "no_hwpx" else "document.hwpx"))


class EditedRelease(unittest.TestCase):
    DAY = "2026-12-01"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name).resolve() / "state"
        self.runs = 0

    def adapter(self, portal):
        portal.windows, portal.fetched, portal.requests = [], [], 0
        return KoreaPolicyAdapter(load_manifest(MANIFEST).sources[0],
                                  session=portal, sleeper=lambda _: None)

    def go(self, portal, day, cap=40):
        """One ordinary run; what it may never do is checked every time."""
        self.runs += 1
        before, ledgers = self.rows(), self.ledgers()
        adapter = self.adapter(portal)
        entry = runner.run("korea", self.state, date.fromisoformat(day), 6, cap,
                           run_id="r%d" % self.runs, adapter=adapter)
        self.assertLessEqual(len(portal.fetched), cap)
        # Each release once, bar the adapter's one transport retry per run.
        self.assertLessEqual(len(portal.fetched) - len(set(portal.fetched)), 1)
        self.assertIn(entry["health"], ("ok", "fail"))  # its workflow knows no other
        rows = self.rows()
        if entry["health"] == "fail":
            self.assertEqual(rows, before)
        self.assertEqual({key: rows[key] for key in before}, before)
        self.assertEqual({name: raw for name, raw in self.ledgers().items() if name in ledgers}, ledgers)
        return entry

    def rows(self):
        if not (self.state / "shadow.db").exists():
            return {}
        conn = sqlite3.connect((self.state / "shadow.db").as_uri() + "?mode=ro", uri=True)
        try:
            return {int(row[0].rsplit("=", 1)[1]): row
                    for row in conn.execute("SELECT url, * FROM shadow_records")}
        finally:
            conn.close()

    def ledgers(self):
        return {p.name: p.read_bytes() for p in (self.state / "ledger").glob("*.json")}

    def counts(self, entry):
        return tuple(entry[key] for key in COUNTS)

    def left(self, entry):
        return {int(url.rsplit("=", 1)[1]): item["reason"]
                for url, item in entry["outstanding_releases"].items()}

    def failed(self, entry):
        return {int(item["url"].rsplit("=", 1)[1]): item["status"]
                for item in entry["nonblocking_failures"]}

    def asked_on(self, portal, news_id, start, number):
        """Days from ``start`` on whose run requested ``news_id``."""
        days = []
        for step in range(number):
            entry = self.go(portal, after(start, step))
            self.assertEqual(entry["health"], "ok", entry.get("error_detail"))
            days += [after(start, step)] if news_id in portal.fetched else []
        return days

    def test_an_edit_is_held_and_the_rest_is_stored(self):
        portal = Portal({1: self.DAY, 2: self.DAY})
        self.go(portal, self.DAY)
        stored = self.rows()[1]
        portal.bodies[1] = "가상 본문 1, 고침."
        portal.releases.update({3: self.DAY, 4: after(self.DAY, 1)})  # one listed late that day
        entry = self.go(portal, after(self.DAY, 1))
        self.assertEqual(self.counts(entry), ("ok", "ok", 2, 1, 1))
        self.assertEqual((sorted(self.rows()), self.rows()[1]), ([1, 2, 3, 4], stored))
        self.assertEqual((entry["outstanding_releases"], entry["failures"]), ({}, []))
        item, = entry["changed_original_items"]
        self.assertEqual(item["source_identity"], "korea-policy:1")
        self.assertEqual(item["changed_fields"], ["text_original"])
        # The edited file is kept as evidence under its own hash.
        changed = hashlib.sha256(document(portal.bodies[1])).hexdigest()
        self.assertIn(changed, [request["capture_sha256"] for request in entry["requests"]])
        self.assertEqual((self.state / "captures" / (changed + ".bin")).read_bytes(),
                         document(portal.bodies[1]))

    def test_the_edited_text_never_reaches_the_database(self):
        portal = Portal({1: self.DAY})
        self.go(portal, self.DAY)
        portal.bodies[1] = "가상 본문 1, 고침."
        self.go(portal, after(self.DAY, 1))
        self.assertNotIn("고침".encode(), (self.state / "shadow.db").read_bytes())

    def test_replay_of_two_edits_changes_nothing_more(self):
        portal = Portal({1: self.DAY, 2: self.DAY, 3: self.DAY})
        self.go(portal, self.DAY)
        portal.bodies.update({1: "고침 하나.", 2: "고침 둘."})
        portal.titles[2] = "고친 제목"
        for _ in range(3):
            entry = self.go(portal, after(self.DAY, 1))
            self.assertEqual(self.counts(entry), (st.OK_ALL_DUPLICATES, "ok", 0, 1, 2))
            self.assertEqual(entry["outstanding_releases"], {})
        self.assertEqual(len(self.rows()), 3)

    def test_an_edit_and_missed_runs_lose_nothing(self):
        portal = Portal({1: self.DAY})
        self.go(portal, self.DAY)
        portal.bodies[1] = "가상 본문 1, 고침."
        # No run for 11 days; three releases appeared, two of them have left the window.
        portal.releases.update({2: self.DAY, 3: after(self.DAY, 3), 4: after(self.DAY, 11)})
        entry = self.go(portal, after(self.DAY, 12))
        self.assertEqual((entry["result"], entry["inserted"]), ("ok", 3))
        self.assertEqual((sorted(self.rows()), entry["unlisted_days"]), ([1, 2, 3, 4], []))
        # The next run is back to the ordinary window.
        self.go(portal, after(self.DAY, 13))
        self.assertEqual(portal.windows, [(after(self.DAY, 7), after(self.DAY, 13))])

    def test_releases_of_a_bad_period_are_collected_afterwards(self):
        portal = Portal({1: self.DAY, 2: self.DAY})
        portal.faults[1] = "disagrees"  # fails the batch for as long as it is in the window
        for step in range(7):
            entry = self.go(portal, after(self.DAY, step))
            self.assertEqual((entry["health"], entry["inserted"]), ("fail", 0))
        self.assertEqual(self.left(entry), {1: st.EXTRACTION_FAILURE, 2: "not_stored"})
        portal.releases[3] = after(self.DAY, 7)
        entry = self.go(portal, after(self.DAY, 7))
        self.assertEqual((entry["result"], entry["health"], sorted(self.rows())), ("ok", "ok", [2, 3]))
        self.assertEqual((self.left(entry), self.failed(entry)),
                         ({1: st.EXTRACTION_FAILURE}, {1: st.EXTRACTION_FAILURE}))
        portal.faults.clear()
        self.go(portal, after(self.DAY, 8))
        self.assertEqual(sorted(self.rows()), [1, 2, 3])

    def test_a_held_release_is_asked_again_after_its_window(self):
        for fault in ("oversized", "no_hwpx"):
            with self.subTest(fault), tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder).resolve() / "state"
                portal = Portal({1: self.DAY})
                portal.releases.update({100 + n: after(self.DAY, n) for n in range(45)})
                portal.faults[1] = fault
                entry = self.go(portal, self.DAY)
                self.assertEqual((entry["attachment_holds"], self.counts(entry)[:3]), (1, ("ok", "ok", 1)))
                self.assertEqual(list(self.left(entry)), [1])
                # Daily in the window, three times after it, then once a week.
                self.assertEqual(self.asked_on(portal, 1, after(self.DAY, 1), 30),
                                 [after(self.DAY, n) for n in (1, 2, 3, 4, 5, 6, 7, 8, 9, 16, 23, 30)])
                portal.faults.clear()  # the publisher corrects the file
                self.assertEqual(self.asked_on(portal, 1, after(self.DAY, 31), 10), [after(self.DAY, 37)])
                self.assertIn(1, self.rows())

    def test_ledgers_from_before_this_rule_widen_the_first_run_only(self):
        portal = Portal({1: self.DAY, 2: self.DAY})
        portal.faults[1] = "oversized"
        self.go(portal, self.DAY)
        for path in (self.state / "ledger").glob("*.json"):  # what the old collector wrote
            old = json.loads(path.read_text(encoding="utf-8"))
            for key in ("outstanding_releases", "nonblocking_failures", "unlisted_days"):
                old.pop(key, None)
            path.write_text(json.dumps(old), encoding="utf-8")
        portal.releases[3] = after(self.DAY, 20)
        portal.faults.clear()
        entry = self.go(portal, after(self.DAY, 20))
        self.assertEqual(portal.windows, [(after(self.DAY, -10), after(self.DAY, 20))])
        self.assertEqual((sorted(portal.fetched), entry["inserted"]), ([1, 3], 2))
        self.go(portal, after(self.DAY, 21))
        self.assertEqual((portal.windows, portal.fetched),
                         ([(after(self.DAY, 15), after(self.DAY, 21))], [3]))

    def test_a_backlog_shares_the_ordinary_request_cap(self):
        portal = Portal({i: self.DAY for i in range(1, 9)})
        portal.faults["listing"] = 503
        self.go(portal, self.DAY, cap=3)
        portal.faults.clear()
        portal.releases[10] = after(self.DAY, 9)
        self.go(portal, after(self.DAY, 1), cap=3)  # window over the cap: no page is fetched
        self.assertEqual(portal.fetched, [])
        got = []
        for step in range(9, 13):
            self.go(portal, after(self.DAY, step), cap=3)
            got.append(portal.fetched)
        self.assertEqual(got, [[10, 1, 2], [10, 3, 4], [10, 5, 6], [10, 7, 8]])
        self.assertEqual(len(self.rows()), 9)

    def test_a_refusal_fails_the_run_and_stops_it(self):
        for news_id, reason in ((3, "stored"), (1, "left its window")):
            with self.subTest(reason), tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder).resolve() / "state"
                portal = Portal({1: self.DAY, 2: self.DAY})
                portal.faults[1] = "oversized"
                self.go(portal, self.DAY)
                for step in range(1, 7):
                    portal.releases[2 + step] = after(self.DAY, step)
                    self.go(portal, after(self.DAY, step))
                portal.releases[20] = after(self.DAY, 7)
                portal.faults[news_id] = 403
                before = (self.state / "shadow.db").read_bytes()
                entry = self.go(portal, after(self.DAY, 7))
                self.assertEqual((entry["health"], entry["access_failures"], entry["inserted"]),
                                 ("fail", 1, 0))
                self.assertEqual(portal.fetched[-1], news_id)  # nothing was asked after it
                self.assertEqual((self.state / "shadow.db").read_bytes(), before)
                self.assertEqual(self.left(entry)[20], "not_stored")
                portal.faults.clear()
                self.go(portal, after(self.DAY, 8))
                # A refused late release waits a week; nothing else does.
                self.assertEqual(set(portal.releases) - set(self.rows()), {news_id} - {3})
                self.go(portal, after(self.DAY, 14))
                self.assertEqual(set(self.rows()), set(portal.releases))

    def test_refused_late_releases_cost_one_run_a_week_in_all(self):
        portal = Portal({n: self.DAY for n in range(1, 6)})
        portal.faults.update({n: "oversized" for n in range(1, 6)})
        for step in range(7):
            portal.releases[100 + step] = after(self.DAY, step)
            self.go(portal, after(self.DAY, step))
        portal.faults = {3: 403, 4: 403, 5: 403}  # 1 and 2 can be read now
        failed, refused, stored_on = [], [], {}
        for step in range(7, 31):
            portal.releases[100 + step] = after(self.DAY, step)
            entry = self.go(portal, after(self.DAY, step))
            failed += [step] if entry["health"] == "fail" else []
            refused += [n for n in portal.fetched if n in portal.faults]
            stored_on.update({n: step for n in self.rows() if n not in stored_on})
        # 1 and 2 were read on day 7 too, but the refusal of 3 dropped them. From
        # then on a run asks for one late release, and for none in the week after a refusal.
        self.assertEqual((failed, refused), ([7, 16, 23, 30], [3, 4, 5, 3]))
        self.assertEqual((stored_on[1], stored_on[2]), (14, 15))
        # A release of the window waits one day at most.
        self.assertLessEqual(max(stored_on[100 + step] - step for step in range(7, 30)), 1)
        self.assertEqual(self.left(entry), {3: st.AUTH_FAILURE, 4: "not_requested", 5: "not_requested",
                                            130: "not_stored"})
        portal.faults.clear()
        entry = self.go(portal, after(self.DAY, 31))
        self.assertEqual(self.left(entry), dict.fromkeys((3, 4, 5), "waiting_after_refusal"))
        for step in range(32, 40):
            self.go(portal, after(self.DAY, step))
        self.assertEqual(set(self.rows()), set(portal.releases))

    def test_a_late_release_refused_in_a_widened_run_also_waits(self):
        portal = Portal({1: self.DAY})
        self.go(portal, self.DAY)
        portal.releases.update({2: after(self.DAY, 1), 3: after(self.DAY, 12)})
        portal.faults[2] = 403
        self.assertEqual(self.go(portal, after(self.DAY, 12))["health"], "fail")
        self.assertEqual(self.asked_on(portal, 2, after(self.DAY, 13), 6), [])
        self.assertIn(3, self.rows())

    def test_late_releases_take_turns(self):
        portal = Portal({1: self.DAY})
        portal.faults.update({1: "oversized", 2: "oversized"})
        for step in range(7):
            if step == 6:
                portal.releases[2] = self.DAY  # listed on its last day, so it failed once only
            self.go(portal, after(self.DAY, step))
        got = []
        for step in range(7, 12):
            entry = self.go(portal, after(self.DAY, step), cap=1)
            got += portal.fetched
        self.assertEqual(got, [2, 1, 2, 1, 2])
        self.assertEqual([item["failures"] for item in entry["outstanding_releases"].values()], [9, 4])

    def test_a_widened_run_counts_as_a_late_try(self):
        portal = Portal({1: self.DAY})
        self.go(portal, self.DAY)
        portal.releases[2] = after(self.DAY, 1)
        portal.faults[2] = "disagrees"
        self.assertEqual(self.asked_on(portal, 2, after(self.DAY, 12), 10),
                         [after(self.DAY, n) for n in (12, 13, 14, 21)])

    def test_a_crash_costs_only_its_release(self):
        for step in ("fetch", "extract"):
            with self.subTest(step), tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder).resolve() / "state"
                portal = Portal({1: self.DAY, 2: after(self.DAY, 6)})
                portal.faults[1] = "oversized"
                self.go(portal, after(self.DAY, 6))
                portal.faults.clear()
                portal.releases[3] = after(self.DAY, 7)
                real = getattr(KoreaPolicyAdapter, step)

                def crash(adapter, item):  # 1 is late, 2 is stored
                    if getattr(item, "reference", item).url in (release_url(1), release_url(2)):
                        raise RuntimeError("parser fault")
                    return real(adapter, item)

                with mock.patch.object(KoreaPolicyAdapter, step, crash):
                    entry = self.go(portal, after(self.DAY, 7))
                self.assertEqual((entry["health"], entry["inserted"], self.failed(entry)),
                                 ("ok", 1, {1: st.EXTRACTION_FAILURE, 2: st.EXTRACTION_FAILURE}))

    def test_a_refused_listing_asks_for_nothing(self):
        portal = Portal({1: self.DAY})
        portal.faults[1] = "oversized"
        portal.releases[2] = self.DAY
        self.go(portal, self.DAY)
        portal.faults["listing"] = 403
        entry = self.go(portal, after(self.DAY, 8))
        self.assertEqual((entry["health"], entry["result"], portal.fetched, portal.requests),
                         ("fail", st.AUTH_FAILURE, [], 2))
        self.assertEqual(list(self.left(entry)), [1])

    def test_a_stored_release_that_cannot_be_read_again_costs_only_itself(self):
        portal = Portal({1: self.DAY, 2: self.DAY})
        self.go(portal, self.DAY)
        portal.releases[3] = after(self.DAY, 1)
        for fault, status, result in (("disagrees", st.EXTRACTION_FAILURE, st.OK),
                                      ("no_hwpx", st.EXTRACTION_FAILURE, st.OK_ALL_DUPLICATES),
                                      (503, st.FETCH_FAILURE, st.OK_ALL_DUPLICATES),
                                      ("timeout", st.TIMEOUT, st.OK_ALL_DUPLICATES)):
            with self.subTest(fault):
                portal.faults[1] = fault
                entry = self.go(portal, after(self.DAY, 1))
                self.assertEqual((entry["result"], entry["health"], self.failed(entry)),
                                 (result, "ok", {1: status}))
                self.assertEqual((entry["outstanding_releases"], entry["attachment_holds"]), ({}, 0))
                self.assertEqual(sum("could not be checked again" in line
                                     for line in runner.warnings(entry)), 1)
        self.assertEqual(sorted(self.rows()), [1, 2, 3])

    def test_a_run_that_could_read_nothing_is_not_healthy(self):
        portal = Portal({1: self.DAY, 2: self.DAY})
        self.go(portal, self.DAY)
        portal.faults.update({1: 503, 2: 503})
        entry = self.go(portal, after(self.DAY, 1))
        self.assertEqual((entry["health"], entry["result"], entry["error_detail"]),
                         ("fail", st.FETCH_FAILURE, "no listed release could be read; no corpus write"))

    def test_a_new_release_that_cannot_be_read_still_fails_the_batch(self):
        portal = Portal({1: self.DAY})
        self.go(portal, self.DAY)
        portal.releases.update({2: after(self.DAY, 1), 3: after(self.DAY, 1)})
        portal.faults[2] = "disagrees"
        entry = self.go(portal, after(self.DAY, 1))
        self.assertEqual((entry["health"], entry["error_detail"]),
                         ("fail", "incomplete batch; no corpus write"))
        self.assertEqual(self.left(entry), {2: st.EXTRACTION_FAILURE, 3: "not_stored"})

    def test_a_quiet_day_stays_quiet(self):
        portal = Portal({1: self.DAY, 2: self.DAY})
        portal.faults[1] = "no_hwpx"
        self.go(portal, self.DAY)
        entry = self.go(portal, after(self.DAY, 8))
        self.assertEqual((entry["result"], entry["health"], portal.fetched),
                         (st.OK_NO_PUBLICATIONS, "ok", [1]))
        # Not a hold of this window: the slot watchdog must not count it as one.
        self.assertEqual((entry["attachment_holds"], self.failed(entry)), (0, {1: st.EXTRACTION_FAILURE}))
        # The ledger still shows which files the page offers.
        self.assertEqual(entry["nonblocking_failures"][0]["observed_download_labels"], ["photo.jpg"])

    def test_without_an_edit_the_run_is_as_before(self):
        portal = Portal({1: self.DAY, 2: self.DAY})
        self.assertEqual(self.counts(self.go(portal, self.DAY)), ("ok", "ok", 2, 0, 0))
        entry = self.go(portal, after(self.DAY, 1))
        self.assertEqual(self.counts(entry), (st.OK_ALL_DUPLICATES, "ok", 0, 2, 0))
        self.assertEqual((portal.windows, portal.fetched, portal.requests),
                         ([(after(self.DAY, -5), after(self.DAY, 1))], [2, 1], 6))
        self.assertEqual((entry["nonblocking_failures"], entry["outstanding_releases"]), ([], {}))

    def main(self, portal, day, run_id):
        """runner.main() as the private workflow calls it; returns (exit code, ledger)."""
        run, adapter = runner.run, self.adapter(portal)
        with mock.patch.object(runner, "run", side_effect=lambda *a, **k: run(*a, adapter=adapter, **k)), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = runner.main(["--desk", "korea", "--state-dir", str(self.state), "--target-date", day,
                                "--lookback-days", "6", "--run-id", run_id, "--commit", "c",
                                "--event-name", "workflow_dispatch"])
        paths = list((self.state / "ledger").glob("*-" + run_id + ".json"))
        return code, json.loads(paths[0].read_text(encoding="utf-8")) if paths else None

    def test_the_exit_code_agrees_with_the_ledger(self):
        """The private commit step asserts (health == "ok") == (exit code == 0)."""
        portal = Portal({1: self.DAY, 2: self.DAY})
        self.assertEqual(self.main(portal, self.DAY, "clean")[0], 0)
        portal.bodies[1] = "가상 본문 1, 고침."
        portal.releases[3] = after(self.DAY, 1)
        code, entry = self.main(portal, after(self.DAY, 1), "edited")
        self.assertEqual((code, self.counts(entry)), (0, ("ok", "ok", 1, 1, 1)))
        portal.faults[2] = 403
        before = (self.state / "shadow.db").read_bytes(), (self.state / "clock.json").read_bytes()
        code, entry = self.main(portal, after(self.DAY, 1), "refused")
        self.assertEqual((code, entry["health"]), (1, "fail"))
        self.assertEqual(((self.state / "shadow.db").read_bytes(),
                          (self.state / "clock.json").read_bytes()), before)
        # A mistyped future day would stop retries until it passed.
        self.assertEqual(self.main(portal, "2999-01-01", "future"), (2, None))

    def test_the_reviewer_names_both_kinds(self):
        portal = Portal({1: self.DAY, 2: self.DAY, 3: self.DAY})
        self.go(portal, self.DAY)
        portal.bodies[1] = "가상 본문 1, 고침."
        portal.faults[2] = 503
        self.go(portal, after(self.DAY, 1))
        findings = reviewer.review(self.state, "korea", self.state.parent / "packet",
                                   date.fromisoformat(after(self.DAY, 1)))["findings"]
        self.assertIn("Publisher changed a stored release; stored version kept: korea-policy:1 "
                      "in attempt: r2", findings)
        self.assertIn("Stored or earlier release could not be read: %s in attempt: r2"
                      % release_url(2), findings)
        self.go(portal, after(self.DAY, 45))  # 30 days back is the limit
        findings = reviewer.review(self.state, "korea", self.state.parent / "later",
                                   date.fromisoformat(after(self.DAY, 45)))["findings"]
        self.assertIn("Days whose listing was never read: "
                      + ", ".join(after(self.DAY, n) for n in range(2, 15)), findings)


if __name__ == "__main__":
    unittest.main()
