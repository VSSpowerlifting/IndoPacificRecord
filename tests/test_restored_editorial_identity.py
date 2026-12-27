"""Contract for the restored editorial identity on the Analysis catalogue
and the Brief pages (docs/DESIGN_SYSTEM.md, "Restored editorial identity —
14 December 2026"). The homepage half is covered by the homepage veil,
relief-primitive and Briefs-band tests.

These are source checks: they pin the decisions a later edit could undo
silently (navy openings, soundings kept out from behind text, hard plates
rather than shadows, motion only when the reader allows it, a print and a
forced-colors path), not the pixels.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREVIEW = ROOT / "site" / "preview"
MARK = "Restored editorial journal, 14 December 2026"


def restored_block(name):
    css = (PREVIEW / name).read_text(encoding="utf-8")
    start = css.find(MARK)
    if start < 0:
        raise AssertionError(f"{name} has no restored editorial block")
    return css[start:]


def rule(css, selector):
    m = re.search(re.escape(selector) + r"\{([^}]*)\}", css)
    if not m:
        raise AssertionError(f"no rule for {selector}")
    return m.group(1)


class ReadingLayout(unittest.TestCase):
    """Founder review, 14 December: the folio was too narrow and floated far
    from the contents. The measure sets the folio, and the gap stays modest."""
    css = restored_block("briefs.css")

    def test_the_measure_allows_a_full_reading_line(self):
        page = rule(self.css, ".brief-page")
        m = re.search(r"--brief-measure:([\d.]+)rem", page)
        self.assertIsNotNone(m, "the restored block must set the prose measure")
        # 19px Source Serif 4 averages about 9px a character: 40-44rem keeps a
        # line between about 68 and 78 characters.
        self.assertGreaterEqual(float(m.group(1)), 40)
        self.assertLessEqual(float(m.group(1)), 44)

    def test_the_folio_follows_the_measure_and_the_gap_stays_modest(self):
        layout = rule(self.css, ".brief-page .brief-layout")
        self.assertIn("calc(var(--brief-measure) + 2 * var(--brief-inset))", layout)
        gap = re.search(r"gap:clamp\([^,]+,[^,]+,(\d+)px\)", layout)
        self.assertIsNotNone(gap, "the column gap is not a clamp")
        self.assertLessEqual(int(gap.group(1)), 56)


class OpeningsAreNavyBands(unittest.TestCase):
    def test_brief_openings_are_band_sections(self):
        for name in ("brief.html", "historical-brief.html"):
            html = (PREVIEW / "templates" / name).read_text(encoding="utf-8")
            self.assertRegex(html, r'<section class="brief-hero band[ "{]', name)

    def test_the_catalogue_head_is_a_band_section(self):
        html = (PREVIEW / "templates" / "analysis.html").read_text(encoding="utf-8")
        self.assertIn('<section class="catalog-head band"', html)


class CatalogueHead(unittest.TestCase):
    css = restored_block("briefs-catalog.css")

    def test_soundings_fill_only_the_bottom_padding(self):
        head = rule(self.css, ".page-briefs .catalog-head.band")
        pad = re.search(r"padding:1\.2rem 0 (clamp\([^)]*\))", head)
        self.assertIsNotNone(pad, "the band's bottom padding is not a clamp")
        wave = rule(self.css, ".page-briefs .catalog-head.band::before")
        self.assertIn("chart-shelf.svg", wave)
        self.assertIn(f"height:{pad.group(1)}", wave,
                      "the soundings must be no taller than the padding below the text")

    def test_the_heading_spans_the_band_and_the_feature_is_balanced(self):
        # The head is no longer a two-column grid with the whole feature on one
        # side; the latest Brief alone splits into copy and photograph.
        self.assertNotRegex(self.css, r"\.catalog-head\.band>\.wrap\{[^}]*grid-template-columns")
        lead = rule(self.css, ".catalog-head.band .briefs-lead")
        self.assertRegex(lead, r"grid-template-columns:minmax\(0,[\d.]*fr\) minmax\(0,[\d.]*fr\)")

    def test_the_lead_button_reads_on_navy(self):
        btn = rule(self.css, ".catalog-head.band .btn--primary")
        self.assertIn("background:var(--focus-band)", btn)
        self.assertIn("color:var(--band)", btn)


class Discipline(unittest.TestCase):
    blocks = {name: restored_block(name) for name in ("briefs.css", "briefs-catalog.css")}

    def test_no_shadows(self):
        for name, css in self.blocks.items():
            self.assertNotIn("box-shadow", css, name)
            self.assertNotIn("backdrop-filter", css, name)

    def test_motion_only_without_reduced_motion(self):
        for name, css in self.blocks.items():
            for m in re.finditer(r"transition|animation", css):
                before = css[:m.start()]
                self.assertGreater(
                    before.rfind("prefers-reduced-motion:no-preference"), -1,
                    f"{name}: motion outside a reduced-motion gate")

    def test_print_and_forced_colors_paths(self):
        for name, css in self.blocks.items():
            self.assertIn("@media print", css, name)
            self.assertIn("forced-colors:active", css, name)

    def test_home_stage_prints_on_white(self):
        # The navy moved from .home-open to .home-stage; print must follow it.
        home = (ROOT / "site/preview/home.css").read_text()
        print_block = home[home.index("@media print"):]
        self.assertIn(".home-stage{background:white", print_block)

    def test_print_does_not_paint_navy_behind_the_cover(self):
        # The hero's photo frame is navy on screen; on paper it must be white,
        # or a printed Brief shows a dark slab around (or instead of) the photo.
        brief = self.blocks["briefs.css"]
        print_block = brief[brief.index("@media print"):]
        self.assertIn(".brief-hero.band .brief-cover-frame{background:#fff}",
                      print_block)


if __name__ == "__main__":
    unittest.main()
