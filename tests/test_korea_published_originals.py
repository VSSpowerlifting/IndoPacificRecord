"""Synthetic exact-source Korea original page projection; zero authorizations."""
import hashlib
import json
import re
import tempfile
import unittest
from pathlib import Path

from core.korea_published_originals import (
    PublishedKoreaHold, SCHEMA, read_release_index, render_original_page,
)

RID = "156784297"
URL = ("https://www.korea.kr/briefing/pressReleaseView.do?newsId=" + RID)
CONTENT = "국방부 원문 테스트 — <script>alert('x')</script>.\n" * 12


def sha(data):
    return hashlib.sha256(data).hexdigest()


class KoreaPublishedOriginals(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.texts = self.root / "texts"
        self.texts.mkdir()
        self.index = self.root / "index.json"
        self.original = self.texts / (RID + ".txt")
        self.original.write_text(CONTENT, encoding="utf-8")
        self.row = {
            "source_identity": "korea-policy:" + RID,
            "official_url": URL,
            "publisher_posted_date": "2026-10-15",
            "source_git_commit": "a" * 40,
            "original_text_sha256": sha(CONTENT.encode()),
            "policy_sha256": "b" * 64,
            "source_html_sha256": "c" * 64,
            "release_decision_sha256": "d" * 64,
            "released_at_utc": "2026-10-15T23:00:00Z",
        }

    def write(self, records):
        self.index.write_text(json.dumps({"schema": SCHEMA, "records": records}),
                              encoding="utf-8")

    def read(self):
        return read_release_index(self.index, self.texts)

    def rejects(self, code):
        with self.assertRaisesRegex(PublishedKoreaHold, "^" + code + "$"):
            self.read()

    def test_empty_release_registry_generates_zero_original_pages(self):
        self.write([])
        self.assertEqual([], self.read())

    def test_exact_approved_source_projection_escapes_original_html(self):
        self.write([self.row])
        records = self.read()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["route"], "korea-originals/" + RID + ".html")
        markup = render_original_page(records[0])
        self.assertIn("https://www.korea.kr/guide/copyRight.do", markup)
        self.assertIn(URL, markup)
        self.assertIn("indopacificrecord.org/korea-originals/" + RID, markup)
        self.assertIn("&lt;script&gt;", markup)
        self.assertNotIn("<script>", markup)
        self.assertIn("pre lang=\"ko\"", markup)
        self.assertNotIn("<iframe", markup)
        self.assertNotIn("noindex", markup)
        self.assertNotIn(".hwpx", markup)

    def test_candidate_source_uses_shared_shell_but_remains_noindex(self):
        self.write([self.row])
        markup = render_original_page(self.read()[0], site_origin=None)
        self.assertIn('class="masthead', markup)
        self.assertIn('class="site"', markup)
        self.assertIn('href="#main"', markup)
        self.assertIn('id="main"', markup)
        self.assertIn('content="noindex, nofollow"', markup)
        self.assertNotIn('rel="canonical"', markup)
        self.assertNotIn('property="og:url"', markup)
        self.assertIn('&lt;script&gt;', markup)
        self.assertNotIn('<script', markup)

    def test_production_page_has_branded_exact_origin_and_source_escape(self):
        self.write([self.row])
        row = self.read()[0]
        markup = render_original_page(row)
        canonical = 'https://indopacificrecord.org/korea-originals/' + RID + '.html'
        self.assertIn('<link rel="canonical" href="' + canonical + '">', markup)
        self.assertIn('<meta property="og:url" content="' + canonical + '">', markup)
        self.assertNotIn('content="noindex', markup)
        self.assertIn('class="masthead', markup)
        self.assertIn('class="site"', markup)
        self.assertIn('Official defense and security texts, preserved as published', markup)
        self.assertIn(
            '<meta name="description" content="Official defense and security texts, preserved as published and analyzed in context.">',
            markup)
        self.assertIn(
            '<meta property="og:description" content="Official defense and security texts, preserved as published and analyzed in context.">',
            markup)
        self.assertIn('name="generator" content="Indo-Pacific Record — indo-pacific-record build"', markup)
        self.assertIn('href="../assets/identity/selected-ipr/ipr-accent-32.png"', markup)
        self.assertIn('href="#main"', markup)
        self.assertEqual(markup.count('&lt;script&gt;'), CONTENT.count('<script>'))
        self.assertNotIn('<script', markup)
        self.assertNotIn('.hwpx', markup)

    def test_public_renderer_rejects_noncanonical_website_origin(self):
        self.write([self.row])
        with self.assertRaisesRegex(PublishedKoreaHold, "origin_unrecognized"):
            render_original_page(self.read()[0],
                                 site_origin="https://unapproved.invalid")

    def test_source_body_hash_drift_blocks_republication(self):
        self.write([self.row])
        self.original.write_text(CONTENT + " 수정", encoding="utf-8")
        self.rejects("korea_public_original_text_hash_drift")

    def test_nonofficial_article_url_is_rejected(self):
        self.write([{**self.row, "official_url": "https://evil.invalid/article"}])
        self.rejects("korea_public_original_official_url_mismatch")

    def test_duplicate_source_identity_is_rejected(self):
        self.write([self.row, self.row])
        self.rejects("korea_public_original_identity_invalid")

    def test_noncanonical_release_time_is_rejected(self):
        self.write([{**self.row, "released_at_utc": "2026-02-30T12:00:00Z"}])
        self.rejects("korea_public_original_date_invalid")

    def test_missing_release_decision_hash_is_rejected(self):
        self.write([{**self.row, "release_decision_sha256": ""}])
        self.rejects("korea_public_original_digest_or_custody_missing")

    def test_unexpected_copyright_or_original_media_field_is_rejected(self):
        self.write([{**self.row, "hwpx_file": "original.hwpx"}])
        self.rejects("korea_public_original_row_unrecognized")

    def test_untrusted_source_script_cannot_be_exec_in_markup(self):
        self.write([self.row])
        html = render_original_page(self.read()[0])
        self.assertNotIn("<script", html)
        self.assertEqual(html.count("&lt;script&gt;"), 12)

    def test_text_cannot_be_a_symlink(self):
        self.write([self.row])
        real = self.texts / "underlying.txt"
        self.original.rename(real)
        self.original.symlink_to(real)
        self.rejects("korea_public_original_text_missing_or_oversize")


REPO = Path(__file__).resolve().parents[1]
BACKLINK = re.compile(
    r'class="korea-record-backlink" href="[.][.]/(record/[0-9]+[.]html)"')


def committed_original_page_drift(rows, pages_dir):
    """Committed released-original pages that differ from the renderer.

    Moved from the retired korea_original_text_renderer_contracts.yml. A page
    not yet rendered is skipped; a page rendered around a Record carries one
    backlink and is compared against that exact render. The former single-page
    pre-shell allowance (156784297) is gone: every committed page now matches.
    """
    problems = []
    for row in rows:
        ident = row["news_id"]
        expected = render_original_page(row)
        if (row["original_text_sha256"] not in expected
                or 'class="masthead' not in expected
                or 'href="#main"' not in expected
                or "<script" in expected or ".hwpx" in expected):
            problems.append((ident, "render_contract"))
            continue
        page = Path(pages_dir) / (ident + ".html")
        if not page.is_file():
            continue
        current = page.read_bytes()
        routes = BACKLINK.findall(current.decode("utf-8"))
        if len(routes) > 1:
            problems.append((ident, "multiple_backlinks"))
            continue
        if routes:
            expected = render_original_page(row, record_route=routes[0])
        if current != expected.encode("utf-8"):
            problems.append((ident, "byte_drift"))
    return problems


class CommittedKoreaOriginalPages(unittest.TestCase):
    def setUp(self):
        self.rows = read_release_index()
        self.pages = REPO / "output" / "korea-originals"

    def test_registry_and_texts_agree(self):
        texts = list((REPO / "research/korea_published_original_texts").glob("*.txt"))
        self.assertEqual(len(self.rows), len(texts))

    def test_committed_pages_match_renderer_exactly(self):
        self.assertEqual(committed_original_page_drift(self.rows, self.pages), [])

    def test_one_changed_byte_is_detected(self):
        present = [r for r in self.rows
                   if (self.pages / (r["news_id"] + ".html")).is_file()]
        if not present:
            self.skipTest("no committed Korea original pages")
        row = present[0]
        with tempfile.TemporaryDirectory() as tmp:
            raw = (self.pages / (row["news_id"] + ".html")).read_bytes()
            (Path(tmp) / (row["news_id"] + ".html")).write_bytes(raw + b" ")
            self.assertEqual(committed_original_page_drift([row], tmp),
                             [(row["news_id"], "byte_drift")])


if __name__ == "__main__":
    unittest.main()
