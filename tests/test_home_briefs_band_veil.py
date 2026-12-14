"""Briefs section contrast, measured at the glyphs.

The section is the navy coast band again (October 11 treatment restored
2026-12-14), with a band of chart soundings along its top; the same
glyph-pixel probe measures the runs that carry its heading, labels and
bylines over that ground.
"""
from tests import test_homepage_veil_contract as probe


class TestTheBandInTheBrowser(probe.TestTextOverTheVeilIsMeasuredAtItsGlyphs):
    RUNS = {'.home-briefs h2': 3.0, '.home-briefs .meta': 4.5,
            '.home-briefs .home-label': 4.5,
            '.home-briefs .evidence--analysis': 4.5,
            '.home-briefs .home-feature-dek': 4.5}
