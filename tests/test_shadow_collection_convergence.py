"""One changed, broken or briefly listed release never costs the rest of a run.

Synthetic offline contracts for the Japan Coast Guard and Kemhan collectors.
Every page here is an invented placeholder in the publisher's markup; no
publisher text, title or capture is used, and nothing contacts a source.
"""
import contextlib
import html
import io
import json
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from core import indonesia_kemhan_release_validator as validator
from core import japan_jcg_links as links
from core.collection import attempts
from core.collection import status as st
from core.manifests import load_manifest
from scraper.sources import desk_shadow_http as http
from scraper.sources import id_kemhan, jp_jcg_en
from scripts import review_desk_shadow as reviewer
from scripts import shadow_collect_desk as runner
from tests.test_japan_jcg_daily import REMOTE, policy_page

ROOT = Path(__file__).resolve().parents[1]
PROSE = ("The Japan Coast Guard held a planned search and rescue drill with a partner agency. "
         "Both agencies will review the results together after the exercise concludes. ")
MONTHS = {v: k for k, v in id_kemhan.MONTHS.items()}


class Response:
    def __init__(self, url, data, status=200, kind="text/html"):
        self.url, self.data, self.status_code = url, data, status
        self.headers = {"Content-Type": kind}

    def iter_content(self, _):
        yield self.data

    def close(self):
        pass


class Session:
    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def request(self, method, url, data, headers, **kwargs):
        self.calls.append(url)
        value = self.pages[url]
        return value if isinstance(value, Response) else Response(url, value)


def jcg_url(number):
    return "https://%s/e/topics_archive/article%d.html" % (jp_jcg_en.HOST, number)


def jcg_page(title, day, photo="cell", prose=PROSE):
    """The same release with its photograph laid out in one of two ways."""
    image = '<img src="/e/photo.jpg"><br>Synthetic photo caption'
    media = {"cell": "<table><tr><td>" + image + "</td></tr></table>",
             "plain": "<div>" + image + "</div>"}[photo]
    return ('<html><body><main><article class="main-article"><section class="topics topics-article">'
            '<h1 class="entry-title">' + html.escape(title) + "</h1><time>" + day + "</time>"
            '<div class="topics-article__main tich-text"><p>' + prose * 2 + "</p>" + media
            + "</div></section></article></main></body></html>").encode()


def jcg_site(releases, terms=None):
    """``releases`` are (number, day, page options) tuples, newest first."""
    rows, pages = "", {}
    for number, day, options in releases:
        title = "Synthetic release %d" % number
        rows += ('<dt><p class="topics-date">%s</p></dt><dd><a class="arrow-link" href="%s">%s</a></dd>'
                 % (day, jcg_url(number), title))
        pages[jcg_url(number)] = jcg_page(title, day, **options)
    robots = "https://" + jp_jcg_en.HOST + "/robots.txt"
    pages.update({
        robots: Response(robots, b"", 404, "text/plain"),
        jp_jcg_en.POLICY_URL: terms or policy_page(),
        jp_jcg_en.LISTING: ('<html><main><article class="main-article"><section class="topics has-pd">'
                            '<dl class="topics-list">' + rows
                            + "</dl></section></article></main></html>").encode()})
    return pages


def kemhan_url(day, slug):
    return "https://%s/%s/%s.html" % (id_kemhan.HOST, day.replace("-", "/"), slug)


def kemhan_date(day):
    d = date.fromisoformat(day)
    return "Senin, %d %s %d" % (d.day, MONTHS[d.month], d.year)


def kemhan_site(releases, per_page=None):
    """``releases`` are (day, slug, body) tuples, newest first."""
    rows, pages = [], {}
    for day, slug, body in releases:
        url, title = kemhan_url(day, slug), "Judul sintetis " + slug
        rows.append('<div class="listing-news"><h4><a href="%s">%s</a></h4><small>%s</small>'
                    '<a href="%s">Berita</a></div>' % (url, title, kemhan_date(day), id_kemhan.LISTING))
        pages[url] = ('<html><head><link rel="canonical" href="%s"></head><body>'
                      '<div class="def-page article"><h2>%s</h2><small>%s</small><p>%s</p></div>'
                      "</body></html>" % (url, title, kemhan_date(day), body)).encode()
    robots = "https://" + id_kemhan.HOST + "/robots.txt"
    pages[robots] = Response(robots, b"", 404, "text/plain")
    size = per_page or len(rows)
    for number, first in enumerate(range(0, len(rows), size), 1):
        address = id_kemhan.LISTING + ("/page/%d" % number if number > 1 else "")
        following = ('<li><a href="%s/page/%d">next</a></li>' % (id_kemhan.LISTING, number + 1)
                     if first + size < len(rows) else "")
        pages[address] = ("<html><body><h1>KEMENTERIAN PERTAHANAN REPUBLIK INDONESIA</h1>"
                          + "".join(rows[first:first + size])
                          + '<ul><li><a class="active">%d</a></li>%s</ul></body></html>'
                          % (number, following)).encode()
    return pages


class Case(unittest.TestCase):
    desk = None
    lookback, cap = 6, 40

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "custody" / "state"

    def go(self, pages, target, run_id, cap=None, today="2026-12-31"):
        """One run. ``today`` is the publisher's calendar day when it happens."""
        name, cls, _ = runner.DESKS[self.desk]
        source = load_manifest(ROOT / "shadow" / name / "manifest.json").sources[0]
        self.session = Session(pages)
        adapter = cls(source, session=self.session, sleeper=lambda _: None)
        with mock.patch.object(cls, "publisher_today", create=True,
                               return_value=date.fromisoformat(today)):
            return runner.run(self.desk, self.state, date.fromisoformat(target), self.lookback,
                              cap or self.cap, run_id, "collector-sha", adapter=adapter)

    def asked(self, urls):
        """Which of these pages the last run requested, in order."""
        return [url for url in self.session.calls if url in urls]

    def left(self, entry):
        return {url: item["reason"] for url, item in entry["outstanding_releases"].items()}

    def rows(self):
        if not (self.state / "shadow.db").exists():
            return {}
        with closing(sqlite3.connect(self.state / "shadow.db")) as db:
            return {r[0]: r[1:] for r in db.execute(
                "SELECT source_identity, text_original, content_sha256, capture_sha256,"
                " first_seen_run FROM shadow_records")}

    def capture(self, digest):
        return (self.state / "captures" / (digest + ".bin")).read_bytes()


class JcgChangedOriginal(Case):
    desk, lookback, cap = "japan_jcg", 9, 20
    OLD = (90013, "2026-12-08", {"photo": "cell"})
    NEW = (90013, "2026-12-08", {"photo": "plain"})
    LATER = (90017, "2026-12-10", {})

    def test_one_changed_release_is_held_and_every_other_release_is_stored(self):
        self.assertEqual(self.go(jcg_site([self.OLD]), "2026-12-09", "r1")["inserted"], 1)
        before = self.rows()
        entry = self.go(jcg_site([self.LATER, self.NEW]), "2026-12-10", "r2")
        self.assertEqual((entry["result"], entry["health"]), (st.OK, "ok"))
        self.assertEqual([entry[k] for k in ("extracted", "inserted", "duplicates",
                                             "changed_original_holds", "stored_total")],
                         [2, 1, 0, 1, 2])
        after = self.rows()
        self.assertEqual(after["jcg-en:90013"], before["jcg-en:90013"])
        self.assertIn("jcg-en:90017", after)
        item, = entry["changed_original_items"]
        _, content, capture, run = before["jcg-en:90013"]
        self.assertEqual((item["source_identity"], item["url"], item["changed_fields"]),
                         ("jcg-en:90013", jcg_url(90013), ["text_original"]))
        self.assertEqual((item["stored_content_sha256"], item["stored_capture_sha256"],
                          item["stored_first_seen_run"]), (content, capture, run))
        self.assertNotEqual(item["observed_content_sha256"], content)
        # Both versions stay as evidence: the stored one and the observed one.
        self.assertEqual(self.capture(capture), jcg_page("Synthetic release 90013", "2026-12-08"))
        self.assertEqual(self.capture(item["observed_capture_sha256"]),
                         jcg_page("Synthetic release 90013", "2026-12-08", "plain"))
        self.assertNotIn("caption", json.dumps(entry))

    def test_replay_holds_again_without_a_second_row(self):
        self.go(jcg_site([self.OLD]), "2026-12-09", "r1")
        self.go(jcg_site([self.LATER, self.NEW]), "2026-12-10", "r2")
        rows, captures = self.rows(), sorted((self.state / "captures").iterdir())
        entry = self.go(jcg_site([self.LATER, self.NEW]), "2026-12-11", "r3")
        self.assertEqual([entry[k] for k in ("result", "inserted", "duplicates",
                                             "changed_original_holds", "stored_total")],
                         [st.OK_ALL_DUPLICATES, 0, 1, 1, 2])
        self.assertEqual(self.rows(), rows)
        self.assertEqual(sorted((self.state / "captures").iterdir()), captures)

    def test_a_run_listing_only_the_changed_release_succeeds_and_writes_nothing(self):
        self.go(jcg_site([self.OLD]), "2026-12-09", "r1")
        rows = self.rows()
        entry = self.go(jcg_site([self.NEW]), "2026-12-10", "r2")
        self.assertEqual((entry["result"], entry["health"], entry["changed_original_holds"]),
                         (st.OK_ALL_DUPLICATES, "ok", 1))
        self.assertEqual(self.rows(), rows)

    def test_the_stored_version_listed_again_after_the_change_is_a_plain_duplicate(self):
        self.go(jcg_site([self.OLD]), "2026-12-09", "r1")
        self.go(jcg_site([self.NEW]), "2026-12-10", "r2")
        entry = self.go(jcg_site([self.OLD]), "2026-12-11", "r3")
        self.assertEqual((entry["duplicates"], entry["changed_original_holds"],
                          entry["changed_original_items"]), (1, 0, []))

    def test_a_missed_run_is_recovered_by_the_next_window(self):
        self.go(jcg_site([self.OLD]), "2026-12-09", "r1")
        pages = jcg_site([self.LATER, self.OLD])
        pages[jp_jcg_en.LISTING] = Response(jp_jcg_en.LISTING, b"<html></html>", 503)
        self.assertEqual(self.go(pages, "2026-12-10", "r2")["health"], "fail")
        # Two scheduled days never ran at all; the next one still reaches back.
        entry = self.go(jcg_site([self.LATER, self.OLD]), "2026-12-13", "r3")
        self.assertEqual((entry["result"], entry["inserted"], entry["duplicates"]), (st.OK, 1, 1))

    def test_a_day_with_no_release_in_the_window_is_healthy_and_empty(self):
        self.go(jcg_site([self.OLD]), "2026-12-09", "r1")
        entry = self.go(jcg_site([self.OLD]), "2027-01-30", "r2")
        self.assertEqual((entry["result"], entry["health"], entry["changed_original_holds"]),
                         (st.OK_NO_PUBLICATIONS, "ok", 0))

    def test_a_contradictory_stored_identity_still_fails_the_run(self):
        self.go(jcg_site([self.OLD]), "2026-12-09", "r1")
        with closing(sqlite3.connect(self.state / "shadow.db")) as db, db:
            db.execute("UPDATE shadow_records SET url=?", (jcg_url(1),))
        entry = self.go(jcg_site([self.LATER, self.OLD]), "2026-12-10", "r2")
        self.assertEqual((entry["result"], entry["health"], entry["inserted"]),
                         (st.ADAPTER_ERROR, "fail", 0))
        self.assertIn("human disposition required", entry["error_detail"])
        self.assertEqual(entry["changed_original_items"], [])
        self.assertEqual(len(self.rows()), 1)

    def test_reviewer_reports_the_changed_release(self):
        self.go(jcg_site([self.OLD]), "2026-12-09", "r1")
        self.go(jcg_site([self.NEW]), "2026-12-10", "r2")
        report = reviewer.review(self.state, "japan_jcg", Path(self.tmp.name) / "packet",
                                 date(2026, 12, 10))
        self.assertEqual(report["findings"], [
            "Publisher changed a stored release; stored version kept: jcg-en:90013 in attempt: r2"])

    def test_new_links_sign_beside_the_held_change_and_a_rights_hold_still_holds(self):
        quoted = (90015, "2026-12-09", {"prose": PROSE + (
            "\u201cThis quoted passage belongs to another organisation entirely and it is "
            "reproduced here at some length by the release.\u201d ")})
        self.go(jcg_site([self.OLD]), "2026-12-09", "r1")
        self.go(jcg_site([self.LATER, quoted, self.NEW]), "2026-12-10", "r2")
        repo = self.state.parent
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        for args in (["init", "-q"], ["checkout", "-q", "-b", "archive/japan-jcg"],
                     ["add", "state"], ["commit", "-qm", "synthetic"],
                     ["remote", "add", "origin", REMOTE]):
            subprocess.run(git + args, check=True)
        head = subprocess.run(git + ["rev-parse", "HEAD"], check=True, capture_output=True,
                              text=True).stdout.strip()
        holds = {r["source_identity"]: r.get("jcg_scope_hold")
                 for r in links.links_from_custody(repo, head)}
        self.assertEqual(holds, {"jcg-en:90013": None, "jcg-en:90017": None,
                                 "jcg-en:90015": "jcg_rights_item_third_party_text"})


class KemhanListedAfterWindow(Case):
    desk = "indonesia"
    IN = [("2026-12-13", "b", "Isi sintetis b."), ("2026-12-12", "a", "Isi sintetis a.")]
    SOON = [("2026-12-14", "d", "Isi sintetis d."), ("2026-12-14", "c", "Isi sintetis c.")]

    def ident(self, item):
        return "kemhan:/" + item[0].replace("-", "/") + "/" + item[1] + ".html"

    def test_a_release_listed_after_the_logical_day_is_stored_on_that_run(self):
        # The publisher delists one of the two before the next run.
        entry = self.go(kemhan_site(self.SOON + self.IN), "2026-12-13", "r1")
        self.assertEqual((entry["result"], entry["inserted"]), (st.OK, 4))
        self.assertEqual(entry["target_date"], "2026-12-13")
        self.assertEqual((entry["listing_report"]["window_end"],
                          entry["listing_report"]["listed_after_window"]), ("2026-12-13", 2))
        self.assertEqual(entry["outstanding_releases"], {})
        again = self.go(kemhan_site(self.SOON[1:] + self.IN), "2026-12-14", "r2")
        self.assertEqual((again["result"], again["inserted"], again["duplicates"]),
                         (st.OK_ALL_DUPLICATES, 0, 3))
        self.assertEqual(set(self.rows()), {self.ident(i) for i in self.SOON + self.IN})

    def test_a_broken_later_page_never_costs_the_window(self):
        pages, later = kemhan_site(self.SOON + self.IN), kemhan_url(*self.SOON[0][:2])
        pages[later] = Response(later, b"<html></html>", 404)
        entry = self.go(pages, "2026-12-13", "r1")
        self.assertEqual((entry["result"], entry["health"], entry["inserted"]), (st.OK, "partial", 3))
        self.assertEqual([(f["url"], f["detail"]) for f in entry["failures"]], [(later, "HTTP 404")])
        self.assertEqual(self.left(entry), {later: st.FETCH_FAILURE})
        self.assertEqual(set(self.rows()), {self.ident(i) for i in self.SOON[1:] + self.IN})

    def test_a_broken_later_page_never_fails_a_quiet_window(self):
        pages, later = kemhan_site(self.SOON[:1]), kemhan_url(*self.SOON[0][:2])
        pages[later] = Response(later, b"<html></html>", 404)
        entry = self.go(pages, "2026-12-13", "r1")
        self.assertEqual((entry["result"], entry["health"]), (st.OK_NO_PUBLICATIONS, "partial"))
        self.assertEqual(self.left(entry), {later: st.FETCH_FAILURE})

    def test_a_later_date_is_taken_only_up_to_the_publishers_own_day(self):
        far = ("2027-12-14", "z", "Isi sintetis z.")
        listing = kemhan_site([far, ("2026-12-15", "e", "Isi sintetis e.")] + self.SOON + self.IN)
        entry = self.go(listing, "2026-12-13", "r1", today="2026-12-14")
        self.assertEqual((entry["result"], entry["health"], entry["inserted"]), (st.OK, "ok", 4))
        ahead = [kemhan_url(*far[:2]), kemhan_url("2026-12-15", "e")]
        self.assertEqual(self.asked(ahead), [])
        self.assertEqual(entry["listing_report"]["dated_in_the_future"], ahead)

    def test_the_publishers_day_is_jakarta_time(self):
        clock = mock.Mock(wraps=http.datetime)
        adapter = id_kemhan.KemhanAdapter(
            load_manifest(ROOT / "shadow/id_kemhan/manifest.json").sources[0], session=Session({}))
        for utc, local in ((datetime(2026, 12, 13, 16, 59), "2026-12-13"),
                           (datetime(2026, 12, 13, 17, 17), "2026-12-14")):
            clock.now.return_value = utc.replace(tzinfo=timezone.utc)
            with self.subTest(utc), mock.patch.object(http, "datetime", clock):
                self.assertEqual(adapter.publisher_today().isoformat(), local)

    def test_a_listing_with_only_later_releases_stores_them(self):
        entry = self.go(kemhan_site(self.SOON), "2026-12-13", "r1")
        self.assertEqual((entry["result"], entry["inserted"]), (st.OK, 2))

    def test_a_changed_release_is_held_and_the_rest_is_stored(self):
        self.go(kemhan_site(self.IN), "2026-12-13", "r1")
        edited = [("2026-12-13", "b", "Isi sintetis b yang disunting.")] + self.IN[1:]
        entry = self.go(kemhan_site(self.SOON + edited), "2026-12-14", "r2")
        self.assertEqual([entry[k] for k in ("result", "inserted", "duplicates",
                                             "changed_original_holds")], [st.OK, 2, 1, 1])
        self.assertEqual(self.rows()[self.ident(self.IN[0])][0], "Isi sintetis b.")

    def test_other_desks_keep_their_declared_window(self):
        classes = {desk: cls for desk, (_, cls, _) in runner.DESKS.items()}
        self.assertEqual({d: c.PUBLISHER_UTC_OFFSET for d, c in classes.items()},
                         {"indonesia": 7, "japan_jcg": 9, "korea": None, "korea_dapa": None})
        self.assertEqual(runner.CHANGED_ORIGINAL_HOLD_DESKS, {"indonesia", "japan_jcg", "korea"})
        self.assertEqual(runner.RELEASE_BY_RELEASE_DESKS, {"indonesia", "japan_jcg"})


class KemhanPartialRunDownstream(Case):
    desk = "indonesia"

    def test_what_a_partial_run_stored_reaches_the_release_candidates(self):
        repo = self.state.parent
        held = validator.KEMHAN_HELD.rsplit("/", 1)[1][:-len(".html")]
        old = [("2026-10-05", "lama", "Isi sintetis lama."), ("2026-10-02", held, "Isi sintetis.")]
        new = [("2026-10-07", "rusak", "Isi sintetis rusak."), ("2026-10-07", "baik", "Isi sintetis baik.")]
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]

        def commit(subject):
            subprocess.run(git + ["add", "state"], check=True)
            subprocess.run(git + ["commit", "-qm", subject], check=True)
            return subprocess.run(git + ["rev-parse", "HEAD"], check=True, capture_output=True,
                                  text=True).stdout.strip()

        first = self.go(kemhan_site(old), "2026-10-06", "local-native-20261006-indonesia")
        self.assertEqual(first["health"], "ok")
        subprocess.run(git + ["init", "-q"], check=True)
        pin = commit("shadow(indonesia): initial native collection local-native-20261006-indonesia")
        pages, broken = kemhan_site(new + old), kemhan_url("2026-10-07", "rusak")
        pages[broken] = Response(broken, b"<html></html>", 404)
        entry = self.go(pages, "2026-10-07", "500-1")
        self.assertEqual((entry["health"], entry["inserted"]), ("partial", 1))
        head = commit("shadow(indonesia): run 500-1")
        with mock.patch.object(validator, "FROZEN_PIN", pin):
            evidence = validator.verify_history(repo, head)
        self.assertEqual((evidence["unhealthy_attempts"], evidence["stored_originals"]), (1, 3))
        packet = validator.candidate_packet(repo, head)
        self.assertEqual(packet["candidate_count"], 3)
        self.assertIn(kemhan_url("2026-10-07", "baik"), json.dumps(packet))
        self.assertNotIn(broken, json.dumps(packet))


class KemhanCap(Case):
    desk = "indonesia"

    @staticmethod
    def day(n, count, start=0):
        return [("2026-12-%02d" % n, "n%02d-%d" % (n, i), "Isi sintetis %d." % i)
                for i in range(start, start + count)]

    def test_a_busy_window_is_stored_oldest_first_and_the_rest_next_run(self):
        # The shape of run 49749428800: 41 releases in the window, cap 40.
        listing = self.day(14, 21) + self.day(13, 20)
        entry = self.go(kemhan_site(listing), "2026-12-14", "r1")
        self.assertEqual((entry["result"], entry["health"], entry["discovered"],
                          entry["selected"], entry["inserted"]), (st.OK, "ok", 41, 40, 40))
        left, = entry["outstanding_releases"]
        self.assertIn("/2026/12/14/", left)
        self.assertEqual(self.left(entry), {left: "not_requested"})
        again = self.go(kemhan_site(listing), "2026-12-15", "r2")
        self.assertEqual((again["inserted"], again["duplicates"], again["selected"],
                          again["outstanding_releases"]), (1, 39, 40, {}))
        self.assertEqual(self.asked([left]), [left])

    def test_only_releases_outside_custody_count_against_the_cap(self):
        for n in range(1, 13):
            listing = [r for d in range(n, 0, -1) for r in self.day(d, 4)]
            entry = self.go(kemhan_site(listing), "2026-12-%02d" % n, "r%d" % n, cap=5)
            self.assertEqual((entry["result"], entry["inserted"], entry["outstanding_releases"]),
                             (st.OK, 4, {}), n)
            self.assertLessEqual(entry["selected"], 5)
        self.assertEqual(len(self.rows()), 48)

    def test_an_edit_is_still_found_with_the_room_the_cap_leaves(self):
        self.go(kemhan_site(self.day(12, 2)), "2026-12-12", "r1", cap=3)
        edited = [(d, slug, body + " Disunting.") for d, slug, body in self.day(12, 2)]
        full = self.go(kemhan_site(self.day(13, 3) + edited), "2026-12-13", "r2", cap=3)
        self.assertEqual((full["inserted"], full["changed_original_holds"]), (3, 0))
        roomy = self.go(kemhan_site(self.day(13, 3) + edited), "2026-12-13", "r3", cap=3)
        self.assertEqual((roomy["duplicates"], roomy["changed_original_holds"]), (1, 2))

    def test_a_deferred_release_the_publisher_delists_is_still_collected(self):
        listing = self.day(13, 3)
        first = self.go(kemhan_site(listing), "2026-12-13", "r1", cap=2)
        left, = first["outstanding_releases"]
        # Off the listing the next day, but its page is still there.
        pages = kemhan_site(listing)
        pages[id_kemhan.LISTING] = kemhan_site(
            [r for r in listing if kemhan_url(*r[:2]) != left])[id_kemhan.LISTING]
        entry = self.go(pages, "2026-12-14", "r2")
        self.assertEqual((entry["inserted"], entry["health"], entry["outstanding_releases"]),
                         (1, "ok", {}))
        self.assertEqual(len(self.rows()), 3)

    def test_missed_runs_lose_no_outstanding_release(self):
        listing = self.day(13, 3)
        left, = self.go(kemhan_site(listing), "2026-12-13", "r1", cap=2)["outstanding_releases"]
        # The next run comes twelve days later, long after the window moved on.
        entry = self.go(kemhan_site(self.day(25, 1) + listing), "2026-12-25", "r2")
        self.assertEqual((entry["inserted"], entry["outstanding_releases"]), (2, {}))
        self.assertIn(left, self.session.calls)

    def test_a_widened_window_past_the_page_cap_keeps_the_days_it_walked(self):
        self.go(kemhan_site(self.day(1, 1)), "2026-12-01", "r1")
        # Twelve a day: ten pages of ten end inside 12 December.
        busy = [item for n in range(20, 1, -1) for item in self.day(n, 12)]
        entry = self.go(kemhan_site(busy, 10), "2026-12-20", "r2")
        self.assertEqual((entry["window_start"], entry["lookback_days"], entry["inserted"]),
                         ("2026-12-13", 7, 40))
        self.assertEqual((entry["unlisted_days"][0], entry["unlisted_days"][-1]),
                         ("2026-12-02", "2026-12-12"))
        # The four releases read of 12 December are stored; the day is still named.
        conn = sqlite3.connect(self.state / "shadow.db")
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM shadow_records"
                                      " WHERE published_date='2026-12-12'").fetchone()[0], 4)
        # The ordinary window must still be proven in full.
        busy = [item for n in range(21, 1, -1) for item in self.day(n, 18)]
        entry = self.go(kemhan_site(busy, 10), "2026-12-21", "r3")
        self.assertEqual((entry["result"], entry["error_detail"]),
                         (st.LISTING_FAILURE, "window exceeds listing-page cap"))

    def test_a_deferred_release_removed_altogether_stays_named(self):
        listing = self.day(13, 3)
        left, = self.go(kemhan_site(listing), "2026-12-13", "r1", cap=2)["outstanding_releases"]
        pages = kemhan_site([r for r in listing if kemhan_url(*r[:2]) != left])
        pages[left] = Response(left, b"<html></html>", 404)
        entries = [self.go(pages, "2026-12-%d" % n, "r%d" % n) for n in range(14, 30)]
        self.assertEqual([e["outstanding_releases"][left]["failures"] for e in entries],
                         list(range(1, 10)) + [9] * 6 + [10])
        self.assertEqual([e["outstanding_releases"][left]["reason"] for e in entries],
                         [st.FETCH_FAILURE] * 9 + ["weekly_retry"] * 6 + [st.FETCH_FAILURE])
        self.assertIs(entries[0]["outstanding_releases"][left]["listed"], False)
        self.assertEqual([e["health"] for e in entries], ["partial"] * 9 + ["ok"] * 6 + ["partial"])


class JcgOneBadRelease(Case):
    desk, lookback, cap = "japan_jcg", 9, 20
    A, B, C = (90001, "2026-12-08", {}), (90002, "2026-12-08", {}), (90003, "2026-12-09", {})

    def broken(self, releases, number, status=404, body=b"<html></html>"):
        pages = jcg_site(releases)
        pages[jcg_url(number)] = Response(jcg_url(number), body, status)
        return pages

    def test_one_missing_page_never_costs_the_others(self):
        entry = self.go(self.broken([self.C, self.B, self.A], 90001), "2026-12-09", "r1")
        self.assertEqual((entry["result"], entry["health"]), (st.OK, "partial"))
        self.assertEqual([entry[k] for k in ("selected", "retrieved", "extracted", "inserted",
                                             "fetch_failures", "extraction_failures",
                                             "access_failures")], [3, 2, 2, 2, 1, 0, 0])
        self.assertEqual(entry["failures"], [{"url": jcg_url(90001), "stage": "fetch",
                                              "status": st.FETCH_FAILURE, "detail": "HTTP 404"}])
        item = entry["outstanding_releases"][jcg_url(90001)]
        self.assertEqual((item["date"], item["listed"], item["failures"], item["reason"]),
                         ("2026-12-08", True, 1, st.FETCH_FAILURE))
        self.assertEqual(set(self.rows()), {"jcg-en:90002", "jcg-en:90003"})
        self.assertIsNone(entry["shadow_day"])
        self.assertNotIn("counts_as_qualifying_shadow_day", entry)

    def test_an_unreadable_page_never_costs_the_others(self):
        entry = self.go(self.broken([self.B, self.A], 90001, 200), "2026-12-09", "r1")
        self.assertEqual((entry["result"], entry["health"], entry["inserted"],
                          entry["extraction_failures"]), (st.OK, "partial", 1, 1))
        self.assertEqual(self.left(entry), {jcg_url(90001): st.EXTRACTION_FAILURE})

    def test_it_is_stored_when_it_recovers_after_leaving_the_window(self):
        for n in (16, 17):
            self.go(self.broken([self.B, self.A], 90001), "2026-12-%d" % n, "r%d" % n)
        entry = self.go(jcg_site([self.B, self.A]), "2026-12-20", "r20")
        self.assertEqual((entry["discovered"], entry["inserted"], entry["health"],
                          entry["outstanding_releases"]), (0, 1, "ok", {}))
        self.assertIn("jcg-en:90001", self.rows())

    def test_a_release_is_asked_for_daily_then_weekly_and_never_given_up(self):
        # In the window through the 17th, three more days after it, then once a
        # week. A quiet day or a failed listing in between changes nothing.
        for label, status, body in (("missing", 404, b"<html></html>"),
                                    ("outage", 503, b"<html></html>"),
                                    ("refused", 403, b"<html></html>"),
                                    ("unreadable", 200, b"<html></html>")):
            with self.subTest(label), tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder) / "custody" / "state"
                self.go(jcg_site([self.B]), "2026-12-09", "r0")
                asked = []
                for n in range(10, 32):
                    pages = self.broken([self.B, self.A], 90001, status, body)
                    if n == 23:
                        pages[jp_jcg_en.LISTING] = Response(jp_jcg_en.LISTING, body, 503)
                    entry = self.go(pages, "2026-12-%d" % n, "r%d" % n)
                    if self.asked([jcg_url(90001)]):
                        asked.append(n)
                    elif n != 23:
                        self.assertEqual((entry["health"], self.left(entry)),
                                         ("ok", {jcg_url(90001): "weekly_retry"}))
                self.assertEqual(asked, list(range(10, 21)) + [27])
                # Whatever the fault was, the release is stored once it ends.
                entry = self.go(jcg_site([self.B, self.A]), "2027-01-03", "fixed")
                self.assertEqual((entry["inserted"], entry["outstanding_releases"]), (1, {}))

    def test_a_parser_fixed_after_the_window_still_collects_the_release(self):
        for n in range(9, 20):
            self.go(self.broken([self.B, self.A], 90001, 200), "2026-12-%02d" % n, "r%d" % n)
        entry = self.go(jcg_site([self.B, self.A]), "2026-12-20", "r20")
        self.assertEqual((entry["discovered"], entry["inserted"], entry["health"]), (0, 1, "ok"))

    def test_a_late_run_takes_the_next_days_release_before_it_is_delisted(self):
        # Run 48503239064-1 started at 17:18 in Tokyo on the 10th for the 9th.
        late = (90010, "2026-12-10", {})
        entry = self.go(jcg_site([late, self.C]), "2026-12-09", "r1", today="2026-12-10")
        self.assertEqual((entry["inserted"], entry["listing_report"]["listed_after_window"]), (2, 1))
        self.assertIn("jcg-en:90010", self.rows())

    def test_missed_runs_widen_the_window_as_far_as_they_would_have_reached(self):
        self.go(jcg_site([self.A]), "2026-12-09", "r1")
        between = (90031, "2026-12-11", {})
        down = jcg_site([between, self.A])
        down[jp_jcg_en.LISTING] = Response(jp_jcg_en.LISTING, b"<html></html>", 503)
        self.go(down, "2026-12-12", "r2")  # read no listing, so it covers nothing
        entry = self.go(jcg_site([between, self.A]), "2026-12-21", "r3")
        self.assertEqual((entry["window_start"], entry["lookback_days"], entry["inserted"]),
                         ("2026-12-01", 20, 1))
        entry = self.go(jcg_site([between, self.A]), "2026-12-22", "r4")
        self.assertEqual(entry["lookback_days"], self.lookback)

    def test_a_release_listed_days_after_its_date_survives_missed_runs(self):
        late = (90032, "2026-12-08", {})
        for missed in range(0, 21):
            with self.subTest(missed=missed), tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder) / "custody" / "state"
                self.go(jcg_site([self.A]), "2026-12-09", "r1")
                target = date(2026, 12, 10) + timedelta(days=missed)
                self.go(jcg_site([late, self.A]), target.isoformat(), "r2")
                self.assertIn("jcg-en:90032", self.rows())

    def test_days_out_of_reach_are_named_until_a_run_lists_them(self):
        self.go(jcg_site([self.A]), "2026-12-09", "r1")
        lost = (90033, "2026-12-20", {})
        pages = jcg_site([lost, self.A])
        entry = self.go(pages, "2027-01-31", "r2")
        self.assertEqual(entry["lookback_days"], 30)
        self.assertEqual((entry["unlisted_days"][0], entry["unlisted_days"][-1]),
                         ("2026-12-10", "2026-12-31"))
        self.assertNotIn("jcg-en:90033", self.rows())
        self.assertIn("22 day(s) whose listing was never read, first 2026-12-10, last 2026-12-31",
                      " ".join(runner.warnings(entry)))
        # Still named on the next ordinary day, then closed by the manual runs.
        self.assertEqual(len(self.go(pages, "2027-02-01", "r3")["unlisted_days"]), 22)
        for number, target in enumerate(("2026-12-19", "2026-12-29", "2026-12-31")):
            self.go(pages, target, "manual%d" % number)
        self.assertIn("jcg-en:90033", self.rows())
        entry = self.go(pages, "2027-02-02", "r4")
        self.assertEqual((entry["unlisted_days"], runner.warnings(entry)), ([], []))

    def test_a_mistyped_old_target_adds_no_unlisted_days(self):
        pages = jcg_site([self.A])
        self.go(pages, "2026-12-09", "r1")
        self.go(pages, "2025-12-10", "typo")
        self.assertEqual(self.go(pages, "2026-12-10", "r2")["unlisted_days"], [])

    def test_a_failed_listing_alone_names_no_day(self):
        self.go(jcg_site([self.A]), "2026-12-09", "r1")
        down = jcg_site([self.A])
        down[jp_jcg_en.LISTING] = Response(jp_jcg_en.LISTING, b"<html></html>", 503)
        self.assertEqual(self.go(down, "2026-12-10", "r2")["unlisted_days"], [])

    def test_a_target_day_that_has_not_begun_is_refused(self):
        tomorrow = datetime.now(timezone.utc).date() + timedelta(days=1)
        err = io.StringIO()
        with mock.patch.object(runner, "run") as run, contextlib.redirect_stderr(err):
            code = runner.main(["--desk", "japan_jcg", "--state-dir", str(self.state),
                                "--target-date", tomorrow.isoformat(),
                                "--event-name", "workflow_dispatch"])
        self.assertEqual(code, 2)
        self.assertIn("has not begun", err.getvalue())
        run.assert_not_called()

    def test_a_refused_page_ends_the_fetching_and_keeps_what_was_fetched(self):
        for label, refusal in (
                ("403", Response(jcg_url(90002), b"<html></html>", 403)),
                ("challenge", Response(jcg_url(90002), b"<html><title>Just a moment</title></html>"))):
            with self.subTest(label), tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder) / "custody" / "state"
                pages = jcg_site([self.C, self.B, self.A])
                pages[jcg_url(90002)] = refusal
                entry = self.go(pages, "2026-12-09", "r1")
                self.assertEqual((entry["result"], entry["health"], entry["inserted"],
                                  entry["access_failures"]), (st.OK, "partial", 1, 1))
                self.assertEqual(self.asked([jcg_url(90003)]), [])
                self.assertEqual(set(self.left(entry)), {jcg_url(90002), jcg_url(90003)})
                # Asked for last from now on, so it cannot block the rest again.
                self.assertEqual(self.go(pages, "2026-12-10", "r2")["inserted"], 1)
                self.assertEqual(set(self.rows()), {"jcg-en:90001", "jcg-en:90003"})

    def test_a_run_that_collected_nothing_fails(self):
        for label, status, want in (("missing", 404, st.FETCH_FAILURE), ("refused", 403, st.AUTH_FAILURE)):
            with self.subTest(label), tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder) / "custody" / "state"
                entry = self.go(self.broken([self.A], 90001, status), "2026-12-09", "r1")
                self.assertEqual((entry["result"], entry["health"]), (want, "fail"))
                self.assertFalse((self.state / "shadow.db").exists())

    def test_a_refused_listing_or_robots_still_stops_the_run(self):
        robots = "https://" + jp_jcg_en.HOST + "/robots.txt"
        for label, url, response in (
                ("listing 403", jp_jcg_en.LISTING, Response(jp_jcg_en.LISTING, b"<html></html>", 403)),
                ("robots 403", robots, Response(robots, b"", 403, "text/plain")),
                ("robots refusal", robots, Response(robots, b"User-agent: *\nDisallow: /e/\n",
                                                    200, "text/plain"))):
            with self.subTest(label), tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder) / "custody" / "state"
                self.go(self.broken([self.B, self.A], 90001), "2026-12-09", "r1")
                pages = jcg_site([self.C, self.B, self.A])
                pages[url] = response
                entry = self.go(pages, "2026-12-10", "r2")
                self.assertEqual((entry["result"], entry["health"]), (st.AUTH_FAILURE, "fail"))
                self.assertEqual(self.asked([jcg_url(n) for n in (90001, 90002, 90003)]), [])
                self.assertEqual(self.left(entry), {jcg_url(90001): "not_requested"})

    @staticmethod
    def cut_off(error):
        """Stop the run after its rows are written and before they are committed."""
        store = runner.store_documents

        def stop(*args):
            store(*args)
            raise error
        return mock.patch.object(runner, "store_documents", stop)

    def test_a_run_cut_off_after_capture_is_completed_by_the_next(self):
        pages = jcg_site([self.B, self.A])
        with self.cut_off(KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.go(pages, "2026-12-09", "r1")
        self.assertEqual(self.rows(), {})
        self.assertEqual(list((self.state / "ledger").iterdir()), [])
        self.assertEqual(self.capture(http.hashlib.sha256(pages[jcg_url(90001)]).hexdigest()),
                         pages[jcg_url(90001)])
        kept = sorted((self.state / "captures").iterdir())
        entry = self.go(pages, "2026-12-09", "r2")
        self.assertEqual((entry["result"], entry["inserted"], entry["duplicates"]), (st.OK, 2, 0))
        self.assertEqual(sorted((self.state / "captures").iterdir()), kept)
        self.assertEqual(self.go(pages, "2026-12-09", "r3")["duplicates"], 2)

    def test_a_first_run_cut_off_before_any_row_leaves_usable_state(self):
        def stop(*args):
            raise KeyboardInterrupt
        pages = jcg_site([self.B, self.A])
        with mock.patch.object(runner, "store_documents", stop), self.assertRaises(KeyboardInterrupt):
            self.go(pages, "2026-12-09", "r1")
        self.assertEqual(self.go(pages, "2026-12-09", "r2")["inserted"], 2)

    def test_an_older_listing_after_a_newer_one_loses_and_repeats_nothing(self):
        self.go(self.broken([self.C, self.B, self.A], 90003), "2026-12-09", "r1")
        stale = self.broken([self.B, self.A], 90003)
        entry = self.go(stale, "2026-12-10", "r2")
        self.assertEqual((entry["result"], entry["health"], entry["inserted"], entry["duplicates"]),
                         (st.OK, "partial", 0, 2))
        self.assertIs(entry["outstanding_releases"][jcg_url(90003)]["listed"], False)
        entry = self.go(jcg_site([self.C, self.B, self.A]), "2026-12-10", "r3")
        self.assertEqual((entry["inserted"], entry["duplicates"], entry["outstanding_releases"]),
                         (1, 2, {}))

    def test_two_listing_changes_in_one_day_store_each_release_once(self):
        counts = [self.go(jcg_site(releases), "2026-12-09", "r%d" % n)["inserted"]
                  for n, releases in enumerate(([self.A], [self.B, self.A], [self.C, self.B]))]
        self.assertEqual(counts, [1, 1, 1])
        self.assertEqual({r[3] for r in self.rows().values()}, {"r0", "r1", "r2"})

    def test_a_run_that_fails_while_storing_still_names_what_it_read(self):
        with self.cut_off(ValueError("synthetic")):
            entry = self.go(jcg_site([self.A]), "2026-12-09", "r1")
        self.assertEqual((entry["result"], entry["health"]), (st.ADAPTER_ERROR, "fail"))
        self.assertEqual(self.left(entry), {jcg_url(90001): "not_stored"})

    def test_a_partial_run_reaches_the_signer_and_the_reviewer_reports_it(self):
        self.go(self.broken([self.B, self.A], 90001), "2026-12-09", "r1")
        ledger, = (self.state / "ledger").glob("*.json")
        self.assertTrue(attempts._reduce_ledger(json.loads(ledger.read_text()))["healthy"])
        report = reviewer.review(self.state, "japan_jcg", Path(self.tmp.name) / "packet",
                                 date(2026, 12, 9))
        self.assertEqual(report["findings"], [
            "Partly collected attempt: r1",
            "Listed release not in custody: " + jcg_url(90001),
            "No successful logical-day ledger: 2026-12-09"])
        repo = self.state.parent
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        for args in (["init", "-q"], ["checkout", "-q", "-b", "archive/japan-jcg"],
                     ["add", "state"], ["commit", "-qm", "synthetic"],
                     ["remote", "add", "origin", REMOTE]):
            subprocess.run(git + args, check=True)
        head = subprocess.run(git + ["rev-parse", "HEAD"], check=True, capture_output=True,
                              text=True).stdout.strip()
        self.assertEqual([(r["source_identity"], r.get("jcg_scope_hold"))
                          for r in links.links_from_custody(repo, head)], [("jcg-en:90002", None)])


class Warnings(Case):
    desk, lookback, cap = "japan_jcg", 9, 20

    def main(self, entry):
        out = io.StringIO()
        with mock.patch.object(runner, "run", return_value=entry), contextlib.redirect_stdout(out):
            code = runner.main(["--desk", "japan_jcg", "--state-dir", str(self.state),
                                "--target-date", "2026-12-10", "--event-name", "workflow_dispatch"])
        return code, [line for line in out.getvalue().splitlines() if line.startswith("::")]

    def test_a_changed_release_prints_its_address_and_fields_only(self):
        self.go(jcg_site([(90013, "2026-12-08", {"photo": "cell"})]), "2026-12-09", "r1")
        entry = self.go(jcg_site([(90013, "2026-12-08", {"photo": "plain"})]), "2026-12-10", "r2")
        self.assertEqual((entry["result"], entry["health"]), (st.OK_ALL_DUPLICATES, "ok"))
        self.assertEqual(self.main(entry), (0, [
            "::warning::japan_jcg: publisher changed a stored release, stored version kept: "
            "jcg-en:90013 " + jcg_url(90013) + " (text_original)"]))

    def test_what_a_green_run_left_behind_is_named_without_title_or_detail(self):
        good, bad = (90002, "2026-12-08", {}), (90001, "2026-12-08", {})
        self.go(jcg_site([(90000, "2026-12-07", {})]), "2026-12-08", "r0")
        pages = jcg_site([good, bad, (90000, "2026-12-07", {})])
        for number in (90001, 90000):
            pages[jcg_url(number)] = Response(jcg_url(number), b"<html></html>", 404)
        code, lines = self.main(self.go(pages, "2026-12-09", "r1"))
        self.assertEqual((code, lines), (0, [
            "::warning::japan_jcg: stored release could not be checked again: %s (fetch_failure)" % jcg_url(90000),
            "::warning::japan_jcg: 1 listed release(s) not in custody: %s (fetch_failure)" % jcg_url(90001)]))

    def test_a_clean_run_prints_no_warning(self):
        entry = self.go(jcg_site([(90013, "2026-12-08", {})]), "2026-12-09", "r1")
        self.assertEqual(self.main(entry), (0, []))


if __name__ == "__main__":
    unittest.main()
