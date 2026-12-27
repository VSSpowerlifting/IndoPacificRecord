"""Labels a first-time reader can misread, checked on a build of the real rows.

Each test fails on the pages as they were on 24 December 2026: a quoted machine
sentence that did not say whose words it reported, a list of old archive records
that did not say newer items exist, a tag reading "Analyzed" on records whose
analysis is not published, "no admitted records" on a desk with Record pages,
project vocabulary on reader pages, and a gap the Desks page left out. Later
checks cover the label on a corrected summary, the source each label names, and
claims that original text is private where the repository cannot support them.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from jinja2 import Environment, StrictUndefined

from core.reader_format import reader_date
from scripts.reconcile_db import _read_only
from tests.test_desk_rollout_contract import TRACKED_DB, DeskCase, gp
from tests.test_reader_truth import text_of


DESK_TEMPLATE = Path(__file__).resolve().parents[1] / "site/preview/templates/desk.html"

# The official host of a listed item's own link, and the name its label must use.
LABEL_NAMES = {
    "kemhan.go.id": "Kemhan",
    "kaiho.mlit.go.jp": "the Japan Coast Guard",
    "mindef.gov.sg": "MINDEF",
}

# "The original stays private", "a private copy", "private custody" and the like.
PRIVACY_CLAIM = re.compile(
    r"(?i)\b(originals?|text|titles?|HWPX|translations?|PDF)\b[^.]{0,90}\bprivate(ly)?\b"
    r"|\bprivate(ly)?\b[^.]{0,40}\b(copy|archive|custody|store|capture|originals?)\b")

# Sentences that this check leaves alone: NSC and the Vietnam Government Office.
ELSEWHERE = (
    "Checked daily in private custody under NSC's own source checks.",
    "IPR saves the official PDF privately",
    "original PDF preserved privately",
)


class ReaderLabels(DeskCase):

    def raw(self, route):
        return (self.out / route).read_text("utf-8")

    def text(self, route):
        return text_of(self.raw(route))

    def test_every_quoted_machine_sentence_names_whose_words_it_reports(self):
        for route in ("china.html", "vietnam.html", "index.html"):
            page = self.text(route)
            with self.subTest(route=route):
                self.assertNotIn("Machine summary, first sentence", page)
        for route in ("china.html", "vietnam.html"):
            rows = [r for r in re.findall(
                r'<li class="record-row.*?</li>', self.raw(route), re.S)
                if "row-summary" in r]
            self.assertTrue(rows, route)
            checked = 0
            for row in rows:
                source = text_of(re.search(r'class="row-via">(.*?)</span>', row, re.S)
                                 .group(1)).split(" · ")[0]
                ident = re.search(r'href="(?:[^"]*/)?record/(\d+)\.html"', row)
                if ident:
                    with _read_only(TRACKED_DB) as con:
                        stored = con.execute(
                            "SELECT s.display_name FROM articles a JOIN sources s "
                            "ON s.id = a.source_id WHERE a.id = ?",
                            (int(ident.group(1)),)).fetchone()[0]
                    self.assertEqual(source, stored)
                    checked += 1
                with self.subTest(route=route, source=source):
                    self.assertIn("summary of what %s says, first sentence" % source,
                                  text_of(row))
            self.assertTrue(checked, route + ": no row checked against its stored source")

    def test_every_listed_machine_explanation_is_labelled_beside_it(self):
        seen = 0
        for route in ("singapore.html", "japan.html", "indonesia.html"):
            for item in re.findall(r'<li data-machine-source=.*?</li>',
                                   self.raw(route), re.S):
                seen += 1
                link = re.findall(r'<a href="(https?://[^"]+)"', item)[-1]
                host = urlsplit(link).hostname
                name = next(n for h, n in LABEL_NAMES.items()
                            if host == h or host.endswith("." + h))
                kind = "Corrected" if "data-record-correction" in item else "Machine"
                with self.subTest(route=route, link=link):
                    self.assertIn("%s summary of what %s says" % (kind, name),
                                  text_of(item))
        self.assertGreater(seen, 0)
        # The U.S. desk has no room for a label per row (116,949 of 117,000 B
        # in the growth build), so one sentence directly above its list says it.
        page = self.text("us-indopacific.html")
        self.assertIn("Each item below is a machine summary of what the "
                      "Commission says in a press release.", page)

    def test_a_corrected_row_is_not_called_a_machine_summary(self):
        lines = [line for line in DESK_TEMPLATE.read_text("utf-8").splitlines()
                 if "summary of what" in line and "rec.published_date" in line]
        self.assertEqual(len(lines), len(LABEL_NAMES))
        env = Environment(autoescape=True, undefined=StrictUndefined)
        for line in lines:
            for correction, kind, other in ((None, "Machine", "Corrected"),
                                            ({"date": "2026-12-14"}, "Corrected", "Machine")):
                rec = {"published_date": "2026-11-25"}
                if correction:
                    rec["correction"] = correction
                html = env.from_string(line).render(rec=rec)
                with self.subTest(kind=kind, line=line.strip()[-60:]):
                    self.assertIn(kind + " summary of what", html)
                    self.assertNotIn(other + " summary of what", html)

    def test_no_page_claims_original_text_is_private(self):
        routes = list(self.desk_pages()) + ["desks.html", "coverage.html",
                                            "corpus-guide.html"]
        records = [p for p in sorted((self.out / "record").glob("*.html"))
                   if any(mark in p.read_text("utf-8") for mark in (
                       'id="page-holds"', "MINDEF's original article text",
                       "Vietnamese original"))]
        self.assertTrue(records)
        for route in routes + ["record/" + p.name for p in records]:
            page = self.text(route)
            for allowed in ELSEWHERE:
                page = page.replace(text_of(allowed), "")
            found = PRIVACY_CLAIM.search(page)
            with self.subTest(route=route):
                self.assertIsNone(found, found and page[max(0, found.start() - 80):
                                                        found.end() + 40])

    def test_a_desk_whose_newest_item_is_not_an_archive_record_says_so(self):
        flagged = []
        for desk in self.desk_pages():
            page = self.raw(desk)
            stats = text_of(page)
            record = re.search(r"Newest archive record (\d{4}-\d\d-\d\d)", stats)
            item = re.search(r"Newest published item (\d{4}-\d\d-\d\d)", stats)
            newer = bool(record and item and item.group(1) > record.group(1)
                         and 'class="desk-newest"' in page)
            with self.subTest(desk=desk):
                self.assertEqual("data-newer-items" in page, newer)
                if newer:
                    note = text_of(re.search(
                        r"<p[^>]*data-newer-items>.*?</p>", page, re.S).group(0))
                    self.assertTrue(note.endswith(
                        "and is dated %s." % reader_date(item.group(1))), note)
                    self.assertNotRegex(note, r"\b%s\b" % reader_date(record.group(1)))
            flagged += [desk] if newer else []
        self.assertIn("singapore.html", flagged)

    def desk_pages(self):
        return ("china.html", "singapore.html", "japan.html", "korea.html",
                "philippines.html", "vietnam.html", "indonesia.html",
                "us-indopacific.html")

    def test_an_unpublished_analysis_is_not_tagged_as_readable(self):
        bare = re.compile(r'class="state state--analyzed">Analyzed</span>')
        rows = re.findall(r'<li class="record-row.*?</li>', self.raw("singapore.html"), re.S)
        self.assertTrue(rows)
        for row in rows:
            self.assertNotRegex(row, bare)
        pages = 0
        for path in (self.out / "record").glob("*.html"):
            page = path.read_text("utf-8")
            if 'data-record-scope' in page or "MINDEF's original article text" not in page:
                continue
            status = re.search(r'class="record-state">(.*?)</p>', page, re.S).group(1)
            if status.startswith("Analyzed"):
                pages += 1
                self.assertEqual(status, "Analyzed, analysis not published", path.name)
        self.assertGreater(pages, 0)

    def test_a_desk_without_archive_records_does_not_deny_its_record_pages(self):
        page = self.text("indonesia.html")
        self.assertIn("IPR Record", page)
        self.assertNotIn("no admitted records", page)
        self.assertIn("This desk has no archive records.", page)

    def test_project_vocabulary_stays_off_reader_pages(self):
        for route in self.desk_pages() + ("desks.html", "coverage.html",
                                          "corpus-guide.html"):
            page = self.text(route)
            for word in (r"(?i)\bshadow\b", r"(?i)owner sign-off", r"pass_with_findings",
                         r"ok_all_duplicates"):
                with self.subTest(route=route, word=word):
                    self.assertNotRegex(page, word)

    def test_the_desks_page_states_the_gap_coverage_states(self):
        # The latest Japan result can explicitly report an unknown count.
        # Check both pages against that run. A fixed, measured count is also
        # exercised in test_japan_not_retrieved.RenderedPages.
        from bs4 import BeautifulSoup
        with _read_only(TRACKED_DB) as con:
            row = con.execute(
                "SELECT error_detail FROM source_run_results WHERE source_slug=? "
                "AND scrape_run_id=(SELECT MAX(id) FROM scrape_runs)",
                ("jp_mod_news_ja",)).fetchone()
        gap = gp.not_retrieved(row[0] if row else None)
        desks = BeautifulSoup(self.raw("desks.html"), "html.parser")
        notes = desks.select("#desk-japan [data-not-retrieved]")
        self.assertEqual(len(notes), 1 if gap else 0)
        if gap:
            coverage = BeautifulSoup(self.raw("coverage.html"), "html.parser")
            source = coverage.select_one("#run-source-jp_mod_news_ja")
            self.assertIn(gap["text"], source.get_text(" ", strip=True))
            self.assertEqual(notes[0].get_text(" ", strip=True),
                             "Japan Ministry of Defense news feed: " + gap["text"])


if __name__ == "__main__":
    unittest.main()
