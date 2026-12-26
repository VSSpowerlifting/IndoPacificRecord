"""Every published Brief shares navigable reading styles without prose edits.

This contract deliberately reads checked-in output. Rendering of source-linked
Nos. 18–19, native Nos. 15–17 and historical Nos. 1–14 is covered elsewhere.

Native Nos. 15–17 cite Singapore MINDEF records and are withheld whole by the
production rights boundary, so they are absent from the checked-in output. Their
reading structure is still verified from a build under an explicit *synthetic*
rights authority, which does not clear the real works.
"""
from collections import Counter
from pathlib import Path
import json
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from bs4 import BeautifulSoup

from core.cited_source_records import url_key

ROOT = Path(__file__).resolve().parent.parent
HISTORICAL = (
    "05-09", "05-16", "05-23", "05-30", "06-06", "06-13", "06-20",
    "06-27", "07-04", "07-11", "07-18", "08-01", "08-08", "08-15",
)
NATIVE = (
    "maritime-cooperation-2026",
    "xiangshan-security-frames-defense-ties",
    "trident-resolve-regional-scale-specific-chinese-tasks",
    "what-is-being-built-in-laos",
    "three-days-chinese-flights-six-months-japanese-scrambles",
)
WITHHELD = NATIVE[:3]
PUBLISHED = NATIVE[3:]
PAGES = tuple(ROOT / "output/the-pla-watch/posts" / ("2026-" + day + ".html")
              for day in HISTORICAL) + tuple(
    ROOT / "output/briefs" / (slug + ".html") for slug in PUBLISHED)


def _toc_ok(case, path, soup):
    case.assertEqual(len(soup.select("h1")), 1)
    case.assertIsNotNone(soup.select_one(".brief-layout"))
    case.assertIsNotNone(soup.select_one(".brief-byline"))
    toc = soup.select_one("nav.brief-toc")
    case.assertIsNotNone(toc)
    targets = [a.get("href", "")[1:] for a in toc.select('a[href^="#"]')]
    case.assertGreaterEqual(len(targets), 3)
    for target in targets:
        case.assertIsNotNone(soup.find(id=target), (path, target))


class UnifiedBriefReadingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "site" / "preview"))
        import generate_preview as gp
        cls.auth_tmp = Path(tempfile.mkdtemp(prefix="unified-reading-auth-"))
        cls.addClassCleanup(shutil.rmtree, cls.auth_tmp, ignore_errors=True)
        with mock.patch("core.mindef_public_boundary.editorial_hold", return_value=False):
            gp.build(cls.auth_tmp, gp.PUBLIC_TITLE, gp.TRACKED_DB,
                     snapshot=gp.snapshot_from_corpus(gp.TRACKED_DB))

    def test_all_sixteen_published_pages_keep_navigable_editorial_sections(self):
        self.assertEqual(len(PAGES), 16)
        for path in PAGES:
            with self.subTest(page=path.relative_to(ROOT)):
                soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
                _toc_ok(self, path, soup)

    def test_withheld_native_briefs_are_absent_from_output_but_read_well_when_authorised(self):
        for slug in WITHHELD:
            with self.subTest(slug=slug):
                self.assertFalse((ROOT / "output/briefs" / (slug + ".html")).exists())
                built = self.auth_tmp / "briefs" / (slug + ".html")
                soup = BeautifulSoup(built.read_text(encoding="utf-8"), "html.parser")
                _toc_ok(self, built, soup)

    def test_each_reference_record_link_leads_to_a_page_linking_that_reference(self):
        checked = 0
        for path in sorted((self.auth_tmp / "briefs").glob("*.html")):
            soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
            for entry in soup.select('li[id^="publisher-"]'):
                cited = url_key(entry.select_one("a.brief-record-title")["href"])
                for link in entry.select(".brief-record-meta a"):
                    with self.subTest(brief=path.stem, reference=entry["id"]):
                        self.assertEqual(link.get_text(), "IPR Record")
                        record = BeautifulSoup(
                            (path.parent / link["href"]).read_text(encoding="utf-8"),
                            "html.parser")
                        self.assertIn(cited, [url_key(a["href"])
                                              for a in record.select("a[href]")
                                              if a["href"].startswith("http")])
                        checked += 1
        self.assertGreater(checked, 0)

    def test_brief_tag_agrees_with_the_tag_on_its_cited_record(self):
        checked = Counter()
        for path in sorted((self.auth_tmp / "briefs").glob("*.html")):
            soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
            for entry in soup.select('li[id^="publisher-"]'):
                link = entry.select_one('.brief-record-meta a[href*="record/cited-"]')
                if link is None:
                    continue
                target = (path.parent / link["href"]).read_text(encoding="utf-8")
                record = BeautifulSoup(target, "html.parser")
                mark = record.select_one(".record-head .record-mark .evidence")
                if mark is None:  # a cited route that now redirects to a held Record
                    continue
                with self.subTest(brief=path.stem, reference=entry["id"]):
                    tag = entry.select_one(".brief-record-kind").get_text()
                    self.assertEqual(tag, mark.get_text())
                    byline, source_line = (
                        " ".join(node.get_text().split()) for node in (
                            entry.select_one(".brief-record-meta"),
                            record.select_one(".record-source-line")))
                    date = entry.select_one(".brief-record-meta time")
                    named = byline[len(tag):].split(date.get_text() if date else "Undated")[0]
                    stated = source_line.split("Date stated by the source:")[0]
                    stated = stated.split("Undated")[0]
                    self.assertEqual(named.strip(), stated.strip())
                    self.assertRegex(tag + " " + stated,
                                     "Issuer and publisher: |Issuer: .*Publisher: ")
                    checked["Issuer" if tag.startswith("Issuer") else tag] += 1
        self.assertEqual(set(checked),
                         {"Issuer", "Independent publication", "IPR publication"})

    def test_ipr_work_is_never_presented_as_independent(self):
        pages = [BeautifulSoup(p.read_text(encoding="utf-8"), "html.parser")
                 for p in (self.auth_tmp / "record").glob("cited-*.html")
                 if 'class="provenance"' in p.read_text(encoding="utf-8")]
        own = [p for p in pages
               if "//indopacificrecord.org/" in p.select_one("dl.provenance dd").get_text()]
        self.assertGreater(len(own), 0)
        for page in own:
            article = page.select_one("article.record-page")
            self.assertEqual(article.select_one(".record-mark .evidence").get_text(),
                             "IPR publication")
            text = " ".join(article.get_text(" ").split())
            self.assertIn("This is IPR's own earlier work. It does not independently "
                          "confirm any Brief that cites it.", text)
            self.assertNotIn("Independent publication", text)
            self.assertNotIn("independent publication", text)
        rows = json.loads((self.auth_tmp / "archive-research-index.json")
                          .read_text(encoding="utf-8"))["records"]
        own_rows = [r for r in rows if r["id"].startswith("cited:")
                    and "//indopacificrecord.org/" in r["source_url"]]
        self.assertEqual(len(own_rows), len(own))
        self.assertEqual({r["source_url"] for r in rows if r["record_type"] == "ipr_link"},
                         {r["source_url"] for r in own_rows})
        self.assertEqual([r["source_url"] for r in rows
                          if r["record_type"] == "independent_link"
                          and "//indopacificrecord.org/" in r["source_url"]], [])
        for row in own_rows:
            self.assertTrue(row["processing"].startswith("IPR publication citation metadata"),
                            row["processing"])
            self.assertNotIn("Independent-publication", row["processing"])
        archive = BeautifulSoup((self.auth_tmp / "archive.html").read_text(encoding="utf-8"),
                                "html.parser")
        self.assertEqual(archive.select_one('#f-record_type option[value="ipr_link"]')
                         .get_text(), "Link to an IPR publication")
        option = archive.select_one('#f-source option[value="Indo-Pacific Record"]')
        self.assertIn("IPR publication", option.get_text())
        self.assertNotIn("independent link", option.get_text())

    def test_unified_css_is_generated_and_uses_turquoise_not_red(self):
        source = (ROOT / "site/preview/briefs.css").read_bytes()
        output = (ROOT / "output/briefs.css").read_bytes()
        self.assertEqual(output, source)
        css = source.decode("utf-8")
        self.assertIn(".brief-layout>.brief-reading-navigation{position:sticky;", css)
        self.assertIn(".brief-layout:not(.brief-layout--structured) .brief-main>.brief-section[id]:target", css)
        self.assertIn(".brief-reading-finding{border-top:2px solid var(--accent);", css)
        self.assertIn(".brief-signal{border:0;", css)
        self.assertNotIn("var(--crimson)", css)
        self.assertNotIn("var(--crimson-ink)", css)

    def test_historical_routes_and_laos_owner_presentation_remain_distinct(self):
        historic = (ROOT / "output/analysis.html").read_text(encoding="utf-8")
        for day in HISTORICAL:
            with self.subTest(issue=day):
                self.assertIn("/the-pla-watch/posts/2026-" + day + ".html", historic)
        laos = BeautifulSoup((ROOT / "output/briefs/what-is-being-built-in-laos.html")
                             .read_text(encoding="utf-8"), "html.parser")
        self.assertIsNotNone(laos.select_one(".brief-layout--structured"))
        self.assertEqual(len(laos.select("[data-manuscript-paragraph]")), 11)
        self.assertEqual(len(laos.select(".brief-reading-section")), 5)
        for slug in WITHHELD:
            with self.subTest(native=slug):
                page = BeautifulSoup((self.auth_tmp / "briefs" / (slug + ".html"))
                                     .read_text(encoding="utf-8"), "html.parser")
                self.assertIsNone(page.select_one(".brief-layout--structured"))
                self.assertIsNotNone(page.select_one("#s-development"))


if __name__ == "__main__":
    unittest.main()
