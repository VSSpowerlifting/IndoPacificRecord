"""One changed or briefly listed release never costs the rest of a run.

Synthetic offline contracts for the Japan Coast Guard and Kemhan collectors.
Every page here is an invented placeholder in the publisher's markup; no
publisher text, title or capture is used, and nothing contacts a source.
"""
import html
import json
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path

from core import japan_jcg_links as links
from core.collection import status as st
from core.manifests import load_manifest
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


def kemhan_site(releases):
    """``releases`` are (day, slug, body) tuples, newest first."""
    rows, pages = "", {}
    for day, slug, body in releases:
        url, title = kemhan_url(day, slug), "Judul sintetis " + slug
        rows += ('<div class="listing-news"><h4><a href="%s">%s</a></h4><small>%s</small>'
                 '<a href="%s">Berita</a></div>' % (url, title, kemhan_date(day), id_kemhan.LISTING))
        pages[url] = ('<html><head><link rel="canonical" href="%s"></head><body>'
                      '<div class="def-page article"><h2>%s</h2><small>%s</small><p>%s</p></div>'
                      "</body></html>" % (url, title, kemhan_date(day), body)).encode()
    robots = "https://" + id_kemhan.HOST + "/robots.txt"
    pages.update({
        robots: Response(robots, b"", 404, "text/plain"),
        id_kemhan.LISTING: ("<html><body><h1>KEMENTERIAN PERTAHANAN REPUBLIK INDONESIA</h1>" + rows
                            + '<ul><li><a class="active">1</a></li></ul></body></html>').encode()})
    return pages


class Case(unittest.TestCase):
    desk = None
    lookback, cap = 6, 40

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "custody" / "state"

    def go(self, pages, target, run_id, cap=None):
        name, cls, _ = runner.DESKS[self.desk]
        source = load_manifest(ROOT / "shadow" / name / "manifest.json").sources[0]
        self.session = Session(pages)
        adapter = cls(source, session=self.session, sleeper=lambda _: None)
        return runner.run(self.desk, self.state, date.fromisoformat(target), self.lookback,
                          cap or self.cap, run_id, "collector-sha", adapter=adapter)

    def rows(self):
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
        entry = self.go(jcg_site([self.OLD]), "2026-12-30", "r2")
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
        self.assertNotIn("deferred_urls", entry)
        again = self.go(kemhan_site(self.SOON[1:] + self.IN), "2026-12-14", "r2")
        self.assertEqual((again["result"], again["inserted"], again["duplicates"]),
                         (st.OK_ALL_DUPLICATES, 0, 3))
        self.assertEqual(set(self.rows()), {self.ident(i) for i in self.SOON + self.IN})

    def test_later_releases_never_push_a_window_over_the_cap(self):
        entry = self.go(kemhan_site(self.SOON + self.IN), "2026-12-13", "r1", cap=3)
        self.assertEqual((entry["result"], entry["discovered"], entry["selected"],
                          entry["inserted"]), (st.OK, 4, 3, 3))
        left = [u for u in (kemhan_url(*i[:2]) for i in self.SOON) if u not in self.session.calls]
        self.assertEqual(entry["deferred_urls"], left)
        self.assertEqual(len(left), 1)
        nxt = self.go(kemhan_site(self.SOON + self.IN), "2026-12-14", "r2")
        self.assertEqual((nxt["inserted"], nxt["stored_total"]), (1, 4))

    def test_a_window_over_the_cap_still_fetches_no_body(self):
        entry = self.go(kemhan_site(self.SOON + self.IN), "2026-12-13", "r1", cap=1)
        self.assertEqual((entry["result"], entry["selected"]), (st.LISTING_FAILURE, 0))
        self.assertEqual(len(self.session.calls), 2)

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
        self.assertEqual({d for d, c in classes.items() if c.TAKE_LISTED_AFTER_WINDOW}, {"indonesia"})
        self.assertEqual(runner.CHANGED_ORIGINAL_HOLD_DESKS, {"indonesia", "japan_jcg"})


if __name__ == "__main__":
    unittest.main()
