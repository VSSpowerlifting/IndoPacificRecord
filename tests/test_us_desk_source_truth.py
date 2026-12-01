"""The U.S. Desk's coverage claims must follow the admitted link families.

Recovered from #736 and adapted to main's template. Only two self-contained
template panels are rendered, with synthetic row lists: no production SQLite,
source network, Pages or release side effects. A final check keeps the
registry copy corrected from #940 from regressing to retired claims.
"""
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from bs4 import BeautifulSoup
from jinja2 import Environment, StrictUndefined

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "site/preview/templates/desk.html"

STATS_START = ("{% elif desk.slug == 'us-indopacific' and uscc_official_links"
               " | default([]) %}\n<dl class=\"stat-rows\">")
STATS_END = "{% elif desk.slug == 'korea' and not korea_preview"
LIMITS_START = "{% if display_limits %}\n<h2>Limits of this desk, stated plainly</h2>"
LIMITS_END = "{% if desk.slug == 'china' %}\n<h2>China Desk analysis</h2>"


def fragment(start, end, *, as_if=False, close=""):
    source = TEMPLATE.read_text(encoding="utf-8")
    begin = source.index(start)
    body = source[begin:source.index(end, begin)]
    if as_if:
        body = "{% if" + body[len("{% elif"):]
    return Environment(autoescape=True, undefined=StrictUndefined).from_string(body + close)


def render_panels(uscc=10, treasury=0, bis=0, pacom=0, machine=0,
                  slug="us-indopacific"):
    fields = {
        "desk": SimpleNamespace(slug=slug),
        "uscc_official_links": [{}] * uscc,
        "us_treasury_official_links": [{}] * treasury,
        "us_bis_authenticated_links": [{}] * bis,
        "us_pacom_official_links": [{}] * pacom,
        "daily_machine_records": [{}] * machine,
        "display_limits": ["Fallback desk limit"],
    }
    stats = fragment(STATS_START, STATS_END, as_if=True,
                     close="\n{% endif %}").render(**fields)
    limits = fragment(LIMITS_START, LIMITS_END).render(**fields)
    text = lambda html: " ".join(
        BeautifulSoup(html, "html.parser").get_text(" ", strip=True).split())
    return BeautifulSoup(stats, "html.parser"), text(stats), text(limits)


class USDeskSourceTruthTests(unittest.TestCase):
    def test_uscc_only_never_claims_treasury_or_bis(self):
        _, stats, limits = render_panels(uscc=10)
        self.assertIn("official link metadata from the USCC press listing;", limits)
        self.assertNotIn("Treasury", limits)
        self.assertNotIn("BIS", limits)
        self.assertNotIn("Collected official Commerce BIS metadata links", stats)
        self.assertNotIn("Collected official Treasury metadata links", stats)

    def test_treasury_rows_are_named_in_the_coverage_claim(self):
        _, stats, limits = render_panels(uscc=10, treasury=10)
        self.assertIn("from the USCC and Treasury press listings;", limits)
        self.assertNotIn("press listing;", limits.replace("listings;", ""))
        self.assertIn("Collected official Treasury metadata links", stats)
        self.assertNotIn("Collected official Commerce BIS metadata links", stats)
        self.assertNotIn("bounded sample", limits)

    def test_bis_rows_add_a_count_and_the_bounded_homepage_scope(self):
        soup, stats, limits = render_panels(uscc=10, treasury=48, bis=5)
        numbers = [dd.get_text(strip=True) for dd in soup.select("dt + dd")]
        self.assertEqual(numbers[:3], ["10", "48", "5"])
        self.assertIn("from the USCC, Treasury and Commerce BIS press listings;", limits)
        self.assertIn("bounded sample of current homepage press cards", limits)
        self.assertIn("None of these feeds collects a PACOM", stats)

    def test_the_retired_uscc_only_claim_is_gone(self):
        for case in ({"uscc": 10}, {"uscc": 10, "treasury": 1, "bis": 1}):
            with self.subTest(**case):
                _, stats, limits = render_panels(**case)
                self.assertNotIn("covers the official USCC press listing only", limits)
                self.assertNotIn("Admitted USCC entries", limits)
                self.assertNotIn("USCC metadata rows", stats)

    def test_no_military_or_original_backed_family_is_implied(self):
        _, stats, limits = render_panels(uscc=10, treasury=10, bis=5, pacom=9)
        self.assertIn("no U.S. military or command source is collected", limits)
        self.assertIn("fixed reference list; no PACOM original is held", limits)
        self.assertIn("Direct PACOM site access is blocked", limits)
        self.assertIn("not original documents, photographs, summaries or IPR analysis", limits)
        self.assertIn("Admitted U.S. source-body articles None", stats)

    def test_private_uscc_text_collection_is_disclosed(self):
        # us_uscc_press_en runs a private collector over USCC narrative text,
        # so the limits must describe public output, never claim that only
        # link metadata is collected.
        for case in ({"uscc": 10}, {"uscc": 10, "treasury": 1, "bis": 1, "machine": 1}):
            with self.subTest(**case):
                _, _, limits = render_panels(**case)
                self.assertIn("Public output is limited to official link metadata", limits)
                self.assertIn("USCC English press-release text is collected by a "
                              "separate private collector", limits)
                self.assertNotIn("Automatic collection covers", limits)
                self.assertNotIn("listing only", limits)
                self.assertNotIn("listings only", limits)

    def test_public_output_names_released_explanations(self):
        _, _, without = render_panels(uscc=10, machine=0)
        self.assertIn("official link metadata from the USCC press listing;", without)
        _, _, with_records = render_panels(uscc=10, machine=1)
        self.assertIn("press listing, plus independently written USCC machine "
                      "explanations;", with_records)

    def test_pacom_sentence_needs_the_pacom_reference_list(self):
        _, _, limits = render_panels(uscc=10, pacom=0)
        self.assertNotIn("fixed reference list", limits)

    def test_no_machine_explanation_claim_without_released_records(self):
        _, _, without = render_panels(uscc=10, machine=0)
        self.assertNotIn("machine explanation", without.lower())
        _, _, with_records = render_panels(uscc=10, machine=1)
        self.assertIn("USCC machine explanations are independently written",
                      with_records)
        self.assertNotIn("summaries", with_records)

    def test_other_desk_keeps_its_own_limits(self):
        _, stats, limits = render_panels(slug="china")
        self.assertEqual(stats, "")
        self.assertIn("Fallback desk limit", limits)
        self.assertNotIn("press listing", limits)


class RegistryStatusCopyTests(unittest.TestCase):
    """Copy that contradicted admitted rows on main (1 December 2026)."""

    @classmethod
    def setUpClass(cls):
        registry = json.loads((ROOT / "desks/registry.json").read_text(encoding="utf-8"))
        cls.desks = {row["slug"]: row for row in registry["desks"]}

    def copy(self, slug):
        desk = self.desks[slug]
        return " ".join([desk["status_explanation"], *desk["limits"]])

    def test_japan_copy_no_longer_denies_admitted_jcg_output(self):
        text = self.copy("japan")
        for retired in ("Japan remains shadow-only",
                        "Nothing from either source family is admitted",
                        "no daily continuity, production admission",
                        "JCG's separate manual Day 0",
                        "Nothing collected in shadow reaches the production database"):
            self.assertNotIn(retired, text)
        self.assertIn("No source is fetched in production.", self.desks["japan"]["limits"][0])

    def test_jcg_limit_describes_admitted_output_not_admitted_text(self):
        limit = self.desks["japan"]["limits"][2]
        self.assertNotIn("covers its English press-release HTML text only", limit)
        self.assertIn("limited to signed official links and machine explanations "
                      "derived from its English press-release HTML text", limit)
        self.assertIn("No original title, article body or document text",
                      self.desks["japan"]["limits"][0])

    def test_indonesia_copy_no_longer_denies_machine_explanations(self):
        limit = self.desks["indonesia"]["limits"][0]
        self.assertNotIn("model analysis", limit)
        # The operational canary reads this exact sentence from gh-pages.
        self.assertIn("Fifteen Berita and two Siaran Pers first-party links "
                      "are available for navigation", limit)
        self.assertIn("no admitted public corpus records", limit)
        self.assertIn("machine explanations",
                      self.desks["indonesia"]["status_explanation"])

    def test_us_status_is_scoped_to_pacom(self):
        text = self.desks["us-indopacific"]["status_explanation"]
        self.assertNotIn("Declared scope only", text)
        self.assertIn("refers to U.S. Pacific Command", text)
        self.assertIn("fixed reference list with no collected originals", text)


if __name__ == "__main__":
    unittest.main()
