"""Adversarial source-free BIS homepage date/issuer contracts."""
import io
import json
import unittest
from contextlib import redirect_stdout
from unittest import mock
from scripts import collect_us_bis_homepage_metadata as bis
from tests.test_us_navy_first_party_access import FakeOpener, FakeResponse

CARD1 = """<li class="p-4"><div class="py-6"><span>October 2, 2026</span>
<a href="/press-release/official-first-case">Publisher-owned headline must vanish</a>
</div></li>"""
CARD2 = """<li class="p-4"><div class="py-6"><span>July 27, 2026</span>
<a href="/press-release/official-second-case">Another copyrighted headline</a>
</div></li>"""

# The two addresses BIS lists with a closing full stop, as observed in December 2026.
DOTTED = [
    ("bis-reaches-administrative-enforcement-settlement-container-manufacturing-ltd.",
     "August 24, 2026", "2026-08-24"),
    ("bis-reaches-administrative-enforcement-settlement-plexon-inc.",
     "August 14, 2026", "2026-08-14"),
]

def card(path, day):
    return CARD1.replace("/press-release/official-first-case", path).replace(
        "October 2, 2026", day)

def html(cards=CARD1 + CARD2, extra=""):
    return ("""<!doctype html><html><body><main><section class="py-8">
<ul class="grid auto-rows-max grid-cols-1 text-left">""" + cards
            + "</ul></section></main>" + extra + "</body></html>").encode()

class BISHomepageContracts(unittest.TestCase):
    def test_exact_card_provenance_metadata_only(self):
        rows = bis.extract(html(), as_of="2026-10-15")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["publisher_posted_date"], "2026-10-02")
        self.assertEqual(rows[1]["publisher_posted_date"], "2026-07-27")
        self.assertEqual(rows[0]["official_issuer"], bis.ISSUER)
        self.assertEqual(set(rows[0]), {
            "source_identity", "canonical_official_url", "publisher_posted_date",
            "official_issuer", "official_publisher", "publisher_listing_url",
        })
        self.assertNotIn("headline", json.dumps(rows).lower())
        self.assertNotIn("copyrighted", json.dumps(rows).lower())

    def test_robots_first_then_one_homepage_no_originals(self):
        fake = FakeOpener({
            bis.ROBOTS: FakeResponse(bis.ROBOTS, b"User-agent: *\nAllow: /\n"),
            bis.INDEX: FakeResponse(bis.INDEX, html()),
        })
        p = bis.collect(opener=fake, as_of="2026-10-15")
        self.assertEqual(fake.calls, [bis.ROBOTS, bis.INDEX])
        self.assertEqual(p["visible_dated_rows"], 2)
        self.assertEqual(len(p["official_listing_sha256"]), 64)
        for name in ("original_titles_copied", "bodies_copied",
                     "document_media_copied", "analysis_performed",
                     "publication_authorized_by_collector",
                     "complete_publisher_history_claimed"):
            self.assertIs(p[name], False)
        self.assertEqual(p["production_records_written"], 0)
        self.assertNotIn("Publisher-owned", json.dumps(p))

    def test_robots_denial_blocks_listing(self):
        fake = FakeOpener({bis.ROBOTS: FakeResponse(
            bis.ROBOTS, b"User-agent: *\nDisallow: /\n")})
        with self.assertRaisesRegex(bis.BISHold, "robots_disallow"):
            bis.collect(opener=fake, as_of="2026-10-15")
        self.assertEqual(fake.calls, [bis.ROBOTS])

    def test_challenge_and_invalid_robots_block_listing(self):
        for raw in (b"<html>Challenge</html>", b"Allow: /\n"):
            with self.subTest(raw=raw):
                fake = FakeOpener({bis.ROBOTS: FakeResponse(bis.ROBOTS, raw)})
                with self.assertRaises(bis.BISHold):
                    bis.collect(opener=fake, as_of="2026-10-15")
                self.assertEqual(fake.calls, [bis.ROBOTS])

    def test_wrong_host_scheme_query_fragment_encoded_path_rejected(self):
        for raw in ("https://evil.invalid/press-release/official-first-case",
                    "http://www.bis.gov/press-release/official-first-case",
                    "//evil.invalid/press-release/official-first-case",
                    "/press-release/official-first-case?download=1",
                    "/press-release/official-first-case#reference",
                    "/press-release/official%2ffirst-case",
                    "/press-release/official_first_case",
                    "/news-updates/official-first-case",
                    "/press-release/official-first-case/extra",
                    "https://www.bis.gov:443/press-release/official-first-case"):
            with self.subTest(raw=raw):
                self.assertIsNone(bis.canonical(raw))

    def test_release_addresses_ending_in_a_full_stop_are_collected(self):
        cards = CARD1 + "".join(card("/press-release/" + slug, day)
                                for slug, day, _ in DOTTED) + CARD2
        unusable = []
        rows = bis.extract(html(cards), as_of="2026-12-19", unusable=unusable)
        self.assertEqual(unusable, [])
        self.assertEqual([(r["canonical_official_url"], r["publisher_posted_date"])
                          for r in rows[1:3]],
                         [("https://www.bis.gov/press-release/" + slug, iso)
                          for slug, _, iso in DOTTED])

    def test_full_stops_only_where_an_abbreviation_puts_them(self):
        for slug in ("plexon-inc.", "example-u.s.-company", "example-co.-ltd."):
            with self.subTest(slug=slug):
                self.assertEqual(bis.canonical("/press-release/" + slug + "/"),
                                 ("https://www.bis.gov/press-release/" + slug, slug))
        for slug in ("fact-sheet.pdf", "order.html", "a.pdf/", ".", "..", "plexon..", ".plexon", "plexon-.inc", "plexon.-", "a..b"):
            with self.subTest(slug=slug):
                self.assertIsNone(bis.canonical("/press-release/" + slug))

    def test_refused_release_card_is_reported_and_costs_no_other_release(self):
        cards = (CARD1 + card("/press-release/Example_Case", "August 3, 2026")
                 + card("https://www.bis.gov/press-release/case?id=1", "No date") + CARD2)
        fake = FakeOpener({
            bis.ROBOTS: FakeResponse(bis.ROBOTS, b"User-agent: *\nAllow: /\n"),
            bis.INDEX: FakeResponse(bis.INDEX, html(cards)),
        })
        with mock.patch.object(bis, "collect", lambda real=bis.collect: real(
                opener=fake, as_of="2026-10-15")), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(bis.main(["--owner-authorized-readonly-collection"]), 0)
        lines = out.getvalue().splitlines()
        self.assertEqual([line for line in lines if line.startswith("::warning::")], [
            "::warning::BIS release card not collected, address refused: "
            "/press-release/Example_Case (dated 2026-08-03)",
            "::warning::BIS release card not collected, address refused: "
            "https://www.bis.gov/press-release/case?id=1 (dated unknown)"])
        status = json.loads(lines[-1])
        self.assertEqual((status["verified_official_link_rows"],
                          status["unusable_release_cards"]), (2, 2))

    def test_refused_release_card_holds_a_caller_that_does_not_collect_it(self):
        with self.assertRaisesRegex(bis.BISHold, "unusable_press_release_address"):
            bis.extract(html(CARD1 + card("/press-release/Example_Case", "August 3, 2026")),
                        as_of="2026-10-15")

    def test_hostile_address_cannot_break_the_report(self):
        unusable = []
        bis.extract(html(CARD1 + card("/press-release/a&#10;::error::b c" + "x" * 900,
                                      "August 3, 2026")),
                    as_of="2026-10-15", unusable=unusable)
        self.assertRegex(unusable[0]["listed_address"], r"\A[\x21-\x7e]{1,300}\Z")

    def test_unrelated_teaser_is_still_skipped_without_a_report(self):
        unusable = []
        rows = bis.extract(html(CARD1 + card("/licensing/guidance", "August 3, 2026")
                                + card("/press-releases", "No date")
                                + card("https://www.commerce.gov/news/press-releases/2026/08/case",
                                       "August 3, 2026")
                                + card("https://notbis.gov/press-release/Case", "August 3, 2026")),
                           as_of="2026-10-15", unusable=unusable)
        self.assertEqual((len(rows), unusable), (1, []))

    def test_global_date_cannot_supply_missing_card_date(self):
        broken = CARD1.replace("October 2, 2026", "No date")
        with self.assertRaisesRegex(bis.BISHold, "non_unique_or_missing"):
            bis.extract(html(broken, "<footer>October 2, 2026</footer>"),
                        as_of="2026-10-15")

    def test_neighbor_date_cannot_supply_missing_card_date(self):
        broken = CARD2.replace("July 27, 2026", "No date")
        with self.assertRaisesRegex(bis.BISHold, "non_unique_or_missing"):
            bis.extract(html(CARD1 + broken), as_of="2026-10-15")

    def test_multiple_card_dates_hold(self):
        broken = CARD1.replace("October 2, 2026",
                               "October 2, 2026 and July 27, 2026")
        with self.assertRaisesRegex(bis.BISHold, "non_unique_or_missing"):
            bis.extract(html(broken), as_of="2026-10-15")

    def test_multiple_card_release_links_hold(self):
        broken = CARD1.replace("</div></li>",
            '<a href="/press-release/different">Other</a></div></li>')
        with self.assertRaisesRegex(bis.BISHold, "multiple_press_links"):
            bis.extract(html(broken), as_of="2026-10-15")

    def test_future_invalid_and_stale_dates_hold(self):
        for wrong in ("October 16, 2026", "February 30, 2026",
                      "October 2, 2024"):
            with self.subTest(wrong=wrong):
                with self.assertRaises(bis.BISHold):
                    bis.extract(html(CARD1.replace("October 2, 2026", wrong)),
                                as_of="2026-10-15")

    def test_card_structure_drift_holds(self):
        broken = html().replace(b'class="p-4"', b'class="p-5"')
        with self.assertRaisesRegex(bis.BISHold, "structure_missing"):
            bis.extract(broken, as_of="2026-10-15")

    def test_unrelated_footer_press_link_not_collected(self):
        other = '<footer><a href="/press-release/footer-case">Outside</a></footer>'
        rows = bis.extract(html(extra=other), as_of="2026-10-15")
        self.assertEqual(len(rows), 2)
        self.assertTrue(all("footer-case" not in r["source_identity"] for r in rows))

    def test_empty_and_oversized_homepage_hold(self):
        with self.assertRaises(bis.BISHold):
            bis.extract(html("<li class='p-4'>Nothing published</li>"),
                        as_of="2026-10-15")
        with self.assertRaises(bis.BISHold):
            bis.extract(html() + b" " * bis.MAX_BYTES, as_of="2026-10-15")

    def test_bad_observation_date_holds_before_network(self):
        with self.assertRaises(bis.BISHold):
            bis.collect(opener=FakeOpener({}), as_of="tomorrow")

if __name__ == "__main__":
    unittest.main()
