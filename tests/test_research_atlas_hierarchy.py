"""Rendered Atlas hierarchy and provenance, without touching production state."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "site" / "preview"))
import generate_preview as gp  # noqa: E402
from core.desk_registry import load_registry  # noqa: E402


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ResearchAtlasHierarchy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="research-atlas-"))
        cls.out = cls.tmp / "site"
        cls.db_before = digest(gp.TRACKED_DB)
        cls.registry_before = digest(ROOT / "desks" / "registry.json")
        cls.output_before = digest(ROOT / "output" / "index.html")
        gp.build(cls.out, gp.PUBLIC_TITLE, gp.TRACKED_DB,
                 snapshot=gp.snapshot_from_corpus(gp.TRACKED_DB),
                 legacy_routes=True)
        cls.index = json.loads((cls.out / "corpus-index.json").read_text())

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def html(self, route):
        return (self.out / route).read_text(encoding="utf-8")

    def test_shared_navigation_and_breadcrumbs(self):
        # The record's navigation item and breadcrumb root read "Records"
        # since 2026-09-27 ("Atlas" was an unexplained name for the same
        # destination; the address, archive.html, is unchanged).
        for route in ("index.html", "archive.html", "analysis.html",
                      "coverage.html", "desks.html", "sources.html"):
            with self.subTest(route=route):
                self.assertIn('href="archive.html"', self.html(route))
                self.assertIn('>Records</a>', self.html(route))
                self.assertNotIn('>Atlas</a>', self.html(route))
        record_id = self.index["records"][0][0]
        record = self.html("record/%d.html" % record_id)
        self.assertIn('aria-label="Breadcrumb"', record)
        crumb = record.split('aria-label="Breadcrumb"', 1)[1]
        self.assertLess(crumb.index('>Records</a>'),
                        crumb.index('>Record %d</span>' % record_id))
        source = next(s for s in self.index["sources"] if s["desk"])
        source_page = self.html("source/%s.html" % source["code"])
        self.assertIn(source["desk"]["route"], source_page)
        self.assertIn('aria-current="page"', source_page)

    def test_atlas_spine_uses_declared_states_and_snapshot(self):
        # The desk line is rendered where desk coverage is the subject —
        # Records, Coverage, Desks — rather than repeated above every page.
        # Home names the desks contributing public records and links to full scope.
        from bs4 import BeautifulSoup
        snapshot = gp.snapshot_from_corpus(gp.TRACKED_DB)
        ledger = BeautifulSoup(self.html("coverage.html"), "html.parser")
        states = [s.get_text(strip=True) for s in ledger.select(".desk-ledger .desk-state")]
        self.assertEqual(len(states), len(load_registry().public_entries))
        for route in ("archive.html", "coverage.html", "desks.html"):
            page = self.html(route)
            with self.subTest(route=route):
                # The Desks page is the directory itself: its tally, snapshot
                # line and one summary per desk replace the repeated spine.
                if route != "desks.html":
                    self.assertIn('aria-label="Desk collection status"', page)
                self.assertIn(snapshot["date"], page)
                # One state per desk, the same on every page that states it.
                for state in states:
                    self.assertIn(state, page)
        soup = BeautifulSoup(self.html("index.html"), "html.parser")
        # Home shows the region one row per desk: each desk the Archive holds
        # official material for names itself with its counts, kind by kind, and
        # a note says where the records are concentrated and links to scope.
        home = soup.select_one(".home-newest")
        # The selectivity caveat is the colophon's standing sentence on every
        # page; the desks section says where the records are concentrated and
        # links to the full scope.
        self.assertIn("Coverage is selective.",
                      " ".join(soup.select_one("footer.site .footer-standing").get_text(" ").split()))
        note = " ".join(home.select_one(".home-desks-note").get_text(" ").split())
        shown = home.select(".records-desks > .records-day")
        public_desks = [d for d in gp.PublicView(gp.TRACKED_DB).desk_directory() if d.record_count]
        # home.html prints the clause only while China holds a majority.
        china = next(d for d in public_desks if d.route == "china.html")
        majority = china.record_count * 2 > len(gp.load_corpus(gp.TRACKED_DB)["corpus"])
        if majority:
            self.assertIn("most of the archive records come from Chinese sources", note)
        else:
            self.assertNotIn("come from Chinese sources", note)
        index = json.loads(self.html("archive-research-index.json"))["records"]
        kinds = ("archive_record", "preserved_original", "machine_explanation", "official_link")
        held = [d for d in load_registry().public_entries
                if any(r["record_type"] in kinds and d.slug in r["desks"] for r in index)]
        self.assertEqual([li.select_one(".desk-cell > a").get("href") for li in shown],
                         [d.route for d in held])
        self.assertIn("%d of %d desks have published official material"
                      % (len(held), len(load_registry().public_entries)), note)
        counts = {d.route: d.record_count for d in public_desks}
        for li, desk in zip(shown, held):
            cell = " ".join(li.select_one(".desk-cell").get_text(" ").split())
            self.assertTrue(cell.startswith(desk.name + " "), cell)
            if desk.route in counts:
                self.assertIn("{:,} archive record".format(counts[desk.route]), cell)
            else:
                self.assertNotIn("archive record", cell)
        self.assertTrue(home.select('.home-desks-note a[href="coverage.html"]'))
        self.assertIn("Paused — collection stopped", self.html("desks.html"))
        self.assertIn("Planned — nothing collected", self.html("desks.html"))

    def test_listing_and_search_resolve_desk_through_source(self):
        self.assertEqual(self.index["fields"],
                         ["id", "date", "source", "state", "title_en", "title_orig"])
        for source in self.index["sources"]:
            self.assertIsNotNone(source["desk"])
            self.assertTrue((self.out / source["desk"]["route"]).is_file())
        # The same source join is now resolved once by the snapshot adapter.
        research = json.loads((self.out / "archive-research-index.json").read_text())
        records = {r['id']: r for r in research['records']}
        for row in self.index['records']:
            ident = 'record:' + str(row[0])
            desk = self.index['sources'][row[2]]['desk']
            self.assertEqual(research['display'][ident]['desk_route'], desk['route'])
            self.assertEqual(records[ident]['desks'], [desk['code']])
        for source in self.index["sources"]:
            self.assertTrue(source["desk"]["code"])
        self.assertTrue(any('href="china.html"' in p.read_text(encoding="utf-8")
                            for p in self.out.glob("week-*.html")))

    def test_analysis_is_one_briefs_publication_with_drafts_withheld(self):
        # One publication (DECISION_LOG 2026-09-30): the masthead and the
        # latest Brief, the one catalog that also holds the earlier issues,
        # the labeling key, and the collection tables as closing reference.
        # There is no separate archive section.
        page = self.html("analysis.html")
        headings = [page.index(label) for label in
                    ('id="briefs-title"', 'id="briefs-lead-title"',
                     'id="briefs-published"', 'id="briefs-method"',
                     'id="collections-and-desks"')]
        self.assertEqual(headings, sorted(headings))
        self.assertIn("Draft Briefs are withheld", page)
        self.assertNotIn('id="legacy-archive"', page)
        self.assertNotIn('id="every-issue"', page)

    def test_public_citations_name_the_multi_desk_corpus(self):
        guide = self.html("corpus-guide.html")
        self.assertIn("Records archive, snapshot of", guide)
        self.assertNotIn("China Desk Corpus", guide)
        singapore = next(row for row in self.index["records"]
                         if self.index["sources"][row[2]]["code"] ==
                         "sg_mindef_releases")
        record = self.html("record/%d.html" % singapore[0])
        self.assertIn("Indo-Pacific Record, Record %d" % singapore[0],
                      record)
        self.assertNotIn("China Desk Corpus", record)

    def test_source_chart_counts_stored_records_and_links_to_evidence(self):
        source_page = self.html("sources.html")
        counts = Counter(self.index["sources"][row[2]]["code"]
                         for row in self.index["records"])
        self.assertIn("does not measure an institution's output", source_page)
        self.assertIn("records assigned to that source", source_page)
        self.assertIn('href="corpus-guide.html#scope"', source_page)
        self.assertNotIn("first-writer-wins", self.html("corpus-guide.html"))
        self.assertIn("%s stored, deduplicated records" %
                      format(len(self.index["records"]), ","), source_page)
        for slug, count in counts.items():
            with self.subTest(source=slug):
                self.assertIn('href="source/%s.html"' % slug, source_page)
                self.assertRegex(source_page,
                                 r'class="contribution-value">%s\b' %
                                 format(count, ","))

    def test_long_reader_pages_link_to_real_sections(self):
        record_route = "record/%d.html" % self.index["records"][0][0]
        for route in ("coverage.html", "methodology.html", "sources.html",
                      "desks.html", record_route):
            page = self.html(route)
            with self.subTest(route=route):
                nav = re.search(r'<nav class="reader-contents[" ].*?</nav>',
                                page, re.S)
                self.assertIsNotNone(nav)
                for target in re.findall(r'href="#([^"]+)"', nav.group()):
                    self.assertIn('id="%s"' % target, page)

    def test_accessibility_and_local_table_scrolling(self):
        css = (self.out / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".table-scroll { max-width: 100%;", css)
        self.assertIn("overflow-x: auto", css)
        self.assertIn("focus-visible", css)
        self.assertIn("prefers-reduced-motion: reduce", css)
        self.assertIn("min-height: 44px", css)
        for route in ("index.html", "archive.html", "analysis.html",
                      "coverage.html", "desks.html", "sources.html"):
            page = self.html(route)
            with self.subTest(route=route):
                self.assertEqual(len(re.findall(r"<h1\b", page)), 1)
                self.assertIn('<main id="main"', page)
                self.assertIn('aria-label="Primary"', page)

    def test_deterministic_render_and_no_state_mutation(self):
        second = self.tmp / "second"
        gp.build(second, gp.PUBLIC_TITLE, gp.TRACKED_DB,
                 snapshot=gp.snapshot_from_corpus(gp.TRACKED_DB),
                 legacy_routes=True)
        for route in ("index.html", "archive.html", "analysis.html",
                      "record/%d.html" % self.index["records"][0][0],
                      "corpus-index.json"):
            with self.subTest(route=route):
                self.assertEqual(digest(self.out / route), digest(second / route))
        self.assertEqual(self.db_before, digest(gp.TRACKED_DB))
        self.assertEqual(self.registry_before,
                         digest(ROOT / "desks" / "registry.json"))
        self.assertEqual(self.output_before, digest(ROOT / "output" / "index.html"))


if __name__ == "__main__":
    unittest.main()
