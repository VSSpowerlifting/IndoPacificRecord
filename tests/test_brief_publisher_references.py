"""Regression coverage for source-linked Brief citation capacity and page locators."""
import copy
import html
import unittest

from core.brief_source_linked import (
    CHECKS, fingerprint, manuscript_html_errors, safe_publisher_url,
    validate_source_linked,
)


def fixture(count=32):
    sources = [
        {
            "id": f"s{i}", "url": f"https://example.org/report/{i}#page={i}",
            "publisher": "Fixture publisher", "issuer": "Fixture issuer",
            "date": "2026-12-19", "lang": "en", "original_title": f"Report {i}",
            "independence": "official", "temporal_role": "in-window",
            "verification": {"method": "publisher", "locator": "Synthetic test fixture"},
        }
        for i in range(1, count + 1)
    ]
    runs = [{"text": f"Reference {i}. ", "source": f"s{i}"}
            for i in range(1, count + 1)]
    value = {
        "evidence_type": "source-linked-editorial-v1",
        "title": "Fixture", "dek": "Synthetic test only", "author_name": "Fixture",
        "desks": [], "source_trail": [], "coverage_by_desk": {},
        "week_start": "2026-12-13", "week_ending": "2026-12-19",
        "manuscript_sha256": "a" * 64, "publisher_references": sources,
        "body_paragraphs": [runs],
        "paragraph_support": [{"kind": "reporting", "sources": [r["id"] for r in sources]}],
    }
    attestation = {
        "reviewed_by": "Simulated fixture only", "reviewed_on": "2026-12-21",
        "reference": "Synthetic test only", "fingerprint": fingerprint(value),
    }
    value["editorial_review"] = dict(attestation, checks={k: True for k in CHECKS})
    value["policy_ruling"] = dict(attestation)
    return value


class PublisherReferenceTests(unittest.TestCase):
    def test_large_reference_sets_keep_all_source_and_release_checks(self):
        for count in (1, 20, 21, 32, 64):
            with self.subTest(count=count):
                value = fixture(count)
                self.assertEqual(validate_source_linked(value), [])
                self.assertEqual(validate_source_linked(value, release=True), [])
        value = fixture(0)
        self.assertTrue(validate_source_linked(value))

    def test_larger_lists_do_not_relax_per_reference_guards(self):
        for change, expected in (
            (lambda v: v["publisher_references"][-1].update(url=v["publisher_references"][0]["url"]),
             "publisher URL must be unique safe HTTPS"),
            (lambda v: v["publisher_references"][-1].update(id="s1"),
             "publisher reference identity is invalid or duplicated"),
            (lambda v: v["publisher_references"][-1].update(original_title=""),
             "release requires verified original reference metadata: s32"),
            (lambda v: v["publisher_references"][-1]["verification"].update(method="unresolved"),
             "release requires verified original reference metadata: s32"),
            (lambda v: v["publisher_references"][-1].update(date="2026-12-22"),
             "publisher reference has incorrect chronology"),
            (lambda v: v["body_paragraphs"][0].pop(),
             "every publisher reference must be cited in manuscript prose"),
            (lambda v: v["paragraph_support"][-1]["sources"].append("missing"),
             "paragraph support needs explicit evidence and analytical distinction"),
        ):
            with self.subTest(expected=expected):
                value = fixture()
                change(value)
                self.assertIn(expected, validate_source_linked(value, release=True))

    def test_page_locator_is_precise_and_full_url_stays_bound(self):
        for url in (
            "https://example.org/report.pdf#page=39",
            "https://example.org/download?id=123&lang=en#page=7",
            "https://example.org/File/123#page=1",
            "https://example.org/report.pdf",
        ):
            self.assertTrue(safe_publisher_url(url), url)
        for url in (
            "https://example.org/x#section",
            "https://example.org/x#page=0",
            "https://example.org/x#page=-1",
            "https://example.org/x#page=01",
            "https://example.org/x#page=",
            "https://example.org/x#page=%31",
            "https://example.org/x#page=1&other=2",
            "https://example.org/x#page=1#page=2",
            "https://example.org/x#",
            "http://example.org/x#page=1",
            "https://u:p@example.org/x#page=1",
            "https://example.org:443/x#page=1",
            "https://example.org/x#page=1\" onmouseover=\"x",
        ):
            self.assertFalse(safe_publisher_url(url), url)
        value = fixture()
        page = '<section id="s-article"><p data-manuscript-paragraph="1">' + "".join(
            '<a href="%s" data-source="%s">%s</a>' %
            (html.escape(s["url"], quote=True), s["id"], html.escape(r["text"]))
            for s, r in zip(value["publisher_references"], value["body_paragraphs"][0])
        ) + "</p></section>"
        self.assertEqual(manuscript_html_errors(value, page), [])
        self.assertTrue(manuscript_html_errors(value, page.replace("#page=32", "#page=31")))
        changed = copy.deepcopy(value)
        changed["publisher_references"][-1]["url"] = "https://example.org/report/32#page=33"
        problems = validate_source_linked(changed, release=True)
        self.assertIn("release requires exact-version human editorial/source/rights review", problems)
        self.assertIn("release requires explicit owner source-linked evidence policy ruling", problems)


if __name__ == "__main__":
    unittest.main()
