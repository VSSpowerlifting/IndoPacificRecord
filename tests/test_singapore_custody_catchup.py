"""
Singapore MINDEF private collection converges on the ministry's own listing.

No private run had looked at 30 October to 12 November 2026 when recurring
collection began on 22 November with a seven-day lookback, so 21 listed
releases were out of reach of every later run. These cases rebuild that shape
with synthetic pages: fake HTTP, temporary state, no network and no real text.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core import singapore_mindef_links as links                # noqa: E402
from core.collection import status as st                        # noqa: E402
from core.collection.attempts import _reduce_ledger             # noqa: E402
from scraper.sources import sg_mindef as sg                     # noqa: E402
import scripts.shadow_collect as runner                         # noqa: E402
from tests.test_singapore_shadow import (                       # noqa: E402
    FakeResponse, ROBOTS_ALLOW, ROBOTS_DENY)

LOOKBACK, CAP = 7, 10
#: Shape only: 21 synthetic identities over the fourteen unobserved dates.
GAP = (["30oct26-nr", "1nov26-nr", "1nov26-speech", "2nov26-mq", "3nov26-nr"]
       + ["4nov26-nr", "4nov26-pq", "4nov26-pq2", "4nov26-pq3", "4nov26-pq4"]
       + ["5nov26-nr", "5nov26-pq", "5nov26-pq2"]
       + ["6nov26-nr", "6nov26-speech", "6nov26-fs", "6nov26-fs2"]
       + ["11nov26-speech", "12nov26-nr", "12nov26-speech", "12nov26-speech2"])
RECENT = ["11dec26-nr", "16dec26-mq", "17dec26-nr"]
START = date(2026, 12, 18)


def url(slug):
    return links.canonical_url(slug)


def page(slug):
    return ("<html><h1>Synthetic release %s</h1><p>%s</p></html>"
            % (slug, "Synthetic sentence for an offline test. " * 12))


class Ministry:
    """A listing and its pages. `broken` maps a slug to the status it returns."""

    def __init__(self, slugs, broken=None, robots=ROBOTS_ALLOW, edited=None):
        self.slugs, self.broken, self.robots = list(slugs), dict(broken or {}), robots
        self.asked = []
        self.edited = dict(edited or {})        # slug -> the page it serves now

    def get(self, u, timeout=None, headers=None):
        if u == sg.ROBOTS:
            return FakeResponse(self.robots)
        if u == sg.SITEMAP:
            return FakeResponse("<urlset>%s</urlset>" % "".join(
                "<url><loc>%s</loc><lastmod>2026-12-01</lastmod></url>" % url(s)
                for s in self.slugs))
        slug = sg.release_slug(u)
        self.asked.append(slug)
        if slug in self.broken:
            return FakeResponse("", self.broken[slug], url=u)
        return FakeResponse(self.edited.get(slug, page(slug)), 200, url=u)


class CatchUpCase(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sg-catchup-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.state = self.tmp / "state"
        self.runs = 0

    def go(self, ministry, target=START, cap=CAP):
        self.runs += 1
        ministry.asked = []
        # The runner builds its own adapter, as the scheduled job does: one
        # injected here would hide the cap it hands to discovery.
        def build(src, **kw):
            return sg.SGMindefAdapter(src, session=ministry, sleeper=lambda _s: None, **kw)
        with patch.object(runner, "SGMindefAdapter", build):
            return runner.run(self.state, target, LOOKBACK, cap,
                              "%d-1" % (1000 + self.runs), "testsha")

    def held(self):
        with sqlite3.connect(str(self.state / "shadow.db")) as con:
            return {r[0] for r in con.execute("SELECT source_identity FROM shadow_records")}


class TestTheUnobservedGapCloses(CatchUpCase):

    def test_releases_older_than_the_lookback_are_collected_over_the_next_runs(self):
        ministry = Ministry(GAP + RECENT)
        days = 0
        while days < 4:
            entry = self.go(ministry, START + timedelta(days=days))
            self.assertEqual(entry["health"], "ok")
            self.assertLessEqual(len(ministry.asked), CAP)
            if days == 0:
                # Today's news is never queued behind the backlog.
                self.assertEqual(ministry.asked[:3], ["17dec26-nr", "16dec26-mq", "11dec26-nr"])
                self.assertEqual(entry["outstanding"], 14)
                self.assertEqual(entry["oldest_outstanding"], "2026-10-30")
            days += 1
            if not entry["outstanding"]:
                break
        self.assertEqual(days, 3)
        self.assertEqual(self.held(), set(GAP + RECENT))
        self.assertIsNone(entry["oldest_outstanding"])

    def test_a_replay_of_the_same_listing_inserts_and_requests_nothing_older(self):
        ministry = Ministry(GAP + RECENT)
        for _ in range(3):
            self.go(ministry)
        before = self.held()
        entry = self.go(ministry)
        self.assertEqual((entry["inserted"], entry["duplicates"], entry["result"]),
                         (0, 3, st.OK_ALL_DUPLICATES))
        self.assertEqual(sorted(ministry.asked), sorted(RECENT))
        self.assertEqual(self.held(), before)

    def test_an_older_release_first_listed_after_newer_ones_is_collected(self):
        self.go(Ministry(RECENT))
        entry = self.go(Ministry(RECENT + ["15nov26-nr"]))
        self.assertEqual(entry["inserted"], 1)
        self.assertIn("15nov26-nr", self.held())

    def test_an_outage_longer_than_the_lookback_heals_without_a_dispatch(self):
        self.go(Ministry(RECENT))
        later = ["20dec26-nr", "24dec26-nr", "9jan27-nr"]
        entry = self.go(Ministry(RECENT + later), date(2027, 1, 10))
        self.assertEqual(entry["inserted"], 3)
        self.assertEqual(entry["outstanding"], 0)

    def test_a_crowded_window_of_held_releases_never_takes_a_new_ones_place(self):
        crowded = ["%ddec26-nr%s" % (d, n) for d in (12, 13, 14, 15, 16) for n in ("", 2)]
        self.go(Ministry(crowded))
        entry = self.go(Ministry(crowded + ["12dec26-mq"]))
        self.assertEqual(entry["inserted"], 1)

    def test_a_day_with_no_news_is_healthy_and_changes_nothing(self):
        self.go(Ministry(RECENT))
        entry = self.go(Ministry(RECENT), date(2027, 1, 10))
        self.assertEqual((entry["result"], entry["health"], entry["selected"]),
                         (st.OK_NO_PUBLICATIONS, "ok", 0))


class TestWhatTheReachNeverTouches(CatchUpCase):

    def test_the_predecessor_corpus_is_never_collected_again(self):
        """Releases to 29 October are in the closed public corpus and archives."""
        ministry = Ministry(["1jul26-nr", "28oct26-nr", "29oct26-fs", "30oct26-nr"])
        self.go(ministry)
        self.assertEqual(ministry.asked, ["30oct26-nr"])

    def test_governed_speeches_and_undated_pages_stay_out(self):
        ministry = Ministry(list(sg.HELD_RELEASE_SLUGS)
                            + ["2013feb15-news-releases-00166", "17dec26-nr"])
        entry = self.go(ministry)
        self.assertEqual(ministry.asked, ["17dec26-nr"])
        self.assertEqual(entry["outstanding"], 0)

    def test_a_robots_refusal_still_stops_before_any_page(self):
        ministry = Ministry(GAP, robots=ROBOTS_DENY)
        entry = self.go(ministry)
        self.assertEqual((entry["result"], entry["health"]), (st.AUTH_FAILURE, "fail"))
        self.assertEqual(ministry.asked, [])


class TestOneBrokenPageNeverBlocksTheDesk(CatchUpCase):

    def test_an_old_page_that_will_not_load_is_outstanding_and_not_red(self):
        """A red run stops link signing and processing for every release."""
        ministry = Ministry(GAP + RECENT, broken={"4nov26-pq2": 404})
        for _ in range(4):
            entry = self.go(ministry)
            self.assertNotEqual(entry["health"], "fail")
        self.assertEqual(self.held(), set(GAP + RECENT) - {"4nov26-pq2"})
        self.assertEqual((entry["health"], entry["result"], entry["fetch_failures"],
                          entry["outstanding"], entry["oldest_outstanding"]),
                         ("partial", st.OK_ALL_DUPLICATES, 1, 1, "2026-11-04"))
        self.assertTrue(_reduce_ledger(entry)["healthy"])
        # The page comes back: collected with nobody acting.
        ministry.broken.clear()
        entry = self.go(ministry)
        self.assertEqual((entry["inserted"], entry["outstanding"], entry["health"]), (1, 0, "ok"))

    def test_a_page_inside_the_lookback_still_fails_the_run(self):
        ministry = Ministry(GAP + RECENT, broken={"17dec26-nr": 404, "4nov26-pq2": 404})
        for day in range(LOOKBACK):
            entry = self.go(ministry, START + timedelta(days=day))
            self.assertEqual((entry["result"], entry["health"]), (st.FETCH_FAILURE, "fail"))
        # Past the lookback it is still missing, still asked for, still counted.
        entry = self.go(ministry, START + timedelta(days=LOOKBACK))
        self.assertEqual((entry["health"], entry["outstanding"]), ("partial", 2))
        self.assertIn("17dec26-nr", ministry.asked)

    def test_failing_pages_give_way_to_releases_not_yet_tried(self):
        broken = {slug: 404 for slug in GAP[-CAP:]}
        ministry = Ministry(GAP, broken=broken)
        for _ in range(3):
            self.go(ministry)
        self.assertEqual(self.held(), set(GAP) - set(broken))

    def test_a_refused_recent_page_is_red_and_never_stored(self):
        ministry = Ministry(RECENT, broken={"17dec26-nr": 403})
        entry = self.go(ministry)
        self.assertEqual((entry["result"], entry["health"], entry["access_failures"],
                          entry["outstanding"]), (st.AUTH_FAILURE, "fail", 1, 1))
        # One plain request a run; a refusal is never retried within it.
        self.assertEqual(ministry.asked.count("17dec26-nr"), 1)
        self.assertNotIn("17dec26-nr", self.held())

    def test_one_refused_release_never_stops_the_desk_for_good(self):
        """Twenty days: red while it is recent, then held by name, not asked again."""
        ministry = Ministry(RECENT, broken={"17dec26-nr": 403})
        health = []
        for day in range(20):
            entry = self.go(ministry, START + timedelta(days=day))
            health.append(entry["health"])
        self.assertEqual(set(health[:LOOKBACK]), {"fail"})
        self.assertNotIn("fail", health[LOOKBACK:])
        self.assertNotIn("17dec26-nr", ministry.asked)
        self.assertEqual((entry["outstanding"], entry["outstanding_refused"]),
                         (1, [url("17dec26-nr")]))

    def test_an_old_refused_page_is_asked_for_three_times_and_then_held(self):
        ministry = Ministry(RECENT + ["12nov26-nr"], broken={"12nov26-nr": 403})
        asked = 0
        for day in range(6):
            fresh = "%ddec26-fs" % (18 + day)
            ministry.slugs.append(fresh)
            entry = self.go(ministry, START + timedelta(days=day))
            asked += ministry.asked.count("12nov26-nr")
            self.assertNotEqual(entry["health"], "fail")
            self.assertIn(fresh, self.held())
        self.assertEqual(asked, runner.REFUSALS)
        self.assertEqual(entry["outstanding_refused"], [url("12nov26-nr")])


class TestTheLedgerNamesWhatIsMissing(CatchUpCase):

    def test_a_release_removed_before_it_was_collected_stays_named(self):
        ministry = Ministry(GAP + RECENT)
        self.go(ministry)
        lost = sorted(set(GAP) - self.held())[:2]
        ministry.slugs = [s for s in ministry.slugs if s not in lost]
        for _ in range(3):
            entry = self.go(ministry)
        self.assertEqual(entry["outstanding"], 2)
        self.assertEqual(entry["outstanding_delisted"],
                         list(entry["outstanding_releases"]))
        self.assertEqual(set(entry["outstanding_releases"]), {url(s) for s in lost})

    def test_a_sitemap_missing_everything_held_is_a_broken_listing(self):
        self.go(Ministry(RECENT))
        for slugs in ([], ["28oct26-nr"], ["18dec26-nr"]):
            ministry = Ministry(slugs)
            entry = self.go(ministry)
            self.assertEqual((entry["result"], entry["health"]), (st.LISTING_FAILURE, "fail"))
            self.assertEqual(ministry.asked, [])
        self.assertEqual(self.go(Ministry(RECENT))["health"], "ok")

    def test_a_partly_truncated_sitemap_forgets_nothing(self):
        self.go(Ministry(GAP + RECENT))
        entry = self.go(Ministry(RECENT))
        self.assertEqual(entry["outstanding"], 14)
        self.assertEqual(len(entry["outstanding_delisted"]), 14)

    def test_an_unreadable_old_ledger_does_not_stop_collection(self):
        self.go(Ministry(RECENT[:1]))
        for n, text in enumerate(('{"failure_log": null}', '{"failure_log": [{}]}', "[]", "{")):
            (self.state / "ledger" / ("bad-%d.json" % n)).write_text(text, encoding="utf-8")
        entry = self.go(Ministry(RECENT))
        self.assertEqual((entry["health"], self.held()), ("ok", set(RECENT)))

    def test_an_early_manual_target_never_reaches_the_public_corpus_range(self):
        ministry = Ministry(["26oct26-nr", "28oct26-nr", "30oct26-nr"])
        self.go(ministry, date(2026, 11, 2))
        self.assertEqual(ministry.asked, ["30oct26-nr"])


class TestAnEditedReleaseLeavesAReceipt(CatchUpCase):

    SLUG = "16dec26-mq"

    def rows(self):
        with sqlite3.connect(str(self.state / "shadow.db")) as con:
            return con.execute("SELECT * FROM shadow_records ORDER BY url").fetchall()

    def refetch(self, now):
        self.go(Ministry(RECENT))
        before = self.rows()
        entry = self.go(Ministry(RECENT, edited={self.SLUG: now}))
        # Whatever the page says now, custody keeps the first capture and the
        # run is the quiet, healthy day it was.
        self.assertEqual(self.rows(), before)
        self.assertEqual((entry["result"], entry["health"], entry["inserted"], entry["duplicates"]),
                         (st.OK_ALL_DUPLICATES, "ok", 0, 3))
        self.assertEqual(entry["changed_original_holds"], len(entry["changed_original_items"]))
        return entry

    def test_changed_words_are_recorded_by_hash_and_the_first_capture_stays(self):
        entry = self.refetch(page(self.SLUG).replace("offline test", "corrected test"))
        (item,) = entry["changed_original_items"]
        self.assertEqual((item["source_identity"], item["url"], item["changed_fields"],
                          item["stored_first_seen_run"]),
                         (self.SLUG, url(self.SLUG), ["text_original"], "1001-1"))
        self.assertNotEqual(item["observed_content_sha256"], item["stored_content_sha256"])
        ledger = "".join(p.read_text(encoding="utf-8")
                         for p in (self.state / "ledger").glob("*.json"))
        self.assertIn(item["observed_content_sha256"], ledger)
        self.assertNotIn("corrected test", ledger)

    def test_a_changed_headline_is_named_as_such(self):
        entry = self.refetch(page(self.SLUG).replace("<h1>Synthetic", "<h1>Amended synthetic"))
        self.assertIn("title_original", entry["changed_original_items"][0]["changed_fields"])

    def test_a_page_that_differs_only_in_markup_is_not_a_change(self):
        entry = self.refetch(page(self.SLUG).replace(
            "<h1>", '<script nonce="synthetic">1</script><h1 class="new">'))
        self.assertEqual(entry["changed_original_items"], [])


class TestARecoveredReleaseBecomesALink(CatchUpCase):

    def test_custody_rows_sign_and_admit_once_without_any_explanation(self):
        import subprocess
        from migrations.versions import m0022_singapore_mindef_source_records as m22
        from core.daily_machine_records import load_metadata
        from processing.daily_intake import verified_source
        from tests.test_singapore_daily_completion import REMOTE
        for _ in range(3):
            self.go(Ministry(GAP + RECENT))
        git = ["git", "-C", str(self.tmp), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        for args in (["init", "-q"], ["checkout", "-q", "-b", "archive/singapore-mindef-daily"],
                     ["add", "state"], ["commit", "-qm", "synthetic"],
                     ["remote", "add", "origin", REMOTE]):
            subprocess.run(git + args, check=True)
        head = subprocess.run(git + ["rev-parse", "HEAD"], check=True, capture_output=True,
                              text=True).stdout.strip()
        key = "synthetic-link-key-" + "x" * 24
        envelope = links.sign_links(links.with_title_hash(
            verified_source(self.tmp, head, links.FAMILY)), key=key)
        self.assertNotIn("Synthetic", json.dumps(envelope))
        public = self.tmp / "public.db"
        conn = sqlite3.connect(str(public))
        self.addCleanup(conn.close)
        conn.executescript(m22.DDL)
        first = links.admit_signed_links(conn, envelope, key=key)
        again = links.admit_signed_links(conn, envelope, key=key)
        conn.commit()
        self.assertEqual(set(first["admitted"]), set(GAP + RECENT))
        self.assertEqual((again["admitted"], len(again["unchanged"])), ([], len(GAP + RECENT)))
        shown = {r["source_identity"]: r for r in load_metadata(public)}
        self.assertEqual(set(shown), set(GAP + RECENT))
        self.assertTrue(all(r["metadata_only"] for r in shown.values()))


class TestCustodyOutgrowsOneEnvelope(unittest.TestCase):
    """SYNTHETIC records past the envelope bound, signed and admitted for real."""

    KEY = "synthetic-link-key-" + "x" * 24

    def record(self, n, run, day="2026-11-01"):
        rec = links.link_from_row("synthetic-%d" % n, url("synthetic-%d" % n), day, run,
                                  links.sha256_text("capture %d" % n),
                                  links.sha256_text("content %d" % n), "Synthetic %d" % n)
        return {**rec, "content_sha256": links.sha256_text("content %d" % n),
                "capture_sha256": links.sha256_text("capture %d" % n),
                "title_sha256": links.sha256_text("Synthetic %d" % n),
                "source_git_commit": "a" * 40, "source_run": run}

    def public(self):
        from migrations.versions import m0022_singapore_mindef_source_records as m22
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.executescript(m22.DDL)
        return conn

    def send(self, conn, custody):
        return links.admit_signed_links(conn, links.sign_links(custody, key=self.KEY), key=self.KEY)

    def test_a_new_release_is_linked_after_the_bound_and_no_link_is_lost(self):
        # Run ids of different length: they must be ordered as numbers.
        custody = [self.record(n, "%d-1" % (99900 + n // 10)) for n in range(links.MAX_LINKS)]
        conn = self.public()
        self.assertEqual(len(self.send(conn, custody)["admitted"]), links.MAX_LINKS)
        # Collected last, although it is the oldest release by date.
        custody.insert(0, self.record(9001, "100000-1", day="2026-10-30"))
        receipt = self.send(conn, custody)
        self.assertEqual((receipt["admitted"], len(receipt["unchanged"]), receipt["held"]),
                         (["synthetic-9001"], links.MAX_LINKS - 1, []))
        self.assertEqual(conn.execute(
            "SELECT count(*) FROM " + links.TABLE + " WHERE public_scope='official_link_only'"
            ).fetchone()[0], links.MAX_LINKS + 1)

    def test_a_full_envelope_of_the_longest_identities_fits_its_byte_bound(self):
        custody = [self.record(n, "99999999999-99") for n in range(links.MAX_LINKS + 5)]
        for n, rec in enumerate(custody):
            rec["source_identity"] = ("%03d" % n).ljust(63, "a")
            rec["canonical_official_url"] = url(rec["source_identity"])
            rec["metadata_version_sha256"] = links.version_hash(rec)
        sent = links.sign_links(custody, key=self.KEY)["packet"]["links"]
        self.assertEqual(len(sent), links.MAX_LINKS)

    def test_a_bad_record_outside_the_envelope_still_stops_signing(self):
        custody = [self.record(n, "%d-1" % (1000 + n)) for n in range(links.MAX_LINKS + 5)]
        custody[0]["title_sha256"] = "0" * 64
        with self.assertRaisesRegex(links.LinkRefused, "singapore_link_version_mismatch"):
            links.sign_links(custody, key=self.KEY)

    def test_admission_still_refuses_more_than_one_envelope_holds(self):
        custody = [self.record(n, "1000-1") for n in range(links.MAX_LINKS + 1)]
        packet = {"schema": links.LINKS_SCHEMA, "family": links.FAMILY,
                  "links": [{k: r[k] for k in links.LINK_FIELDS} for r in custody]}
        envelope = {"packet": packet, "mac": links._mac(self.KEY, links._canonical(packet))}
        with self.assertRaisesRegex(links.LinkRefused, "singapore_link_envelope_invalid"):
            links.admit_signed_links(self.public(), envelope, key=self.KEY)


if __name__ == "__main__":
    unittest.main()
