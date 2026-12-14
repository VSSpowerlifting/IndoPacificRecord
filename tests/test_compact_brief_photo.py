"""Compact cover rendering must keep the original approved metadata and rights."""
from pathlib import Path
import unittest

from bs4 import BeautifulSoup
from jinja2 import Environment, FileSystemLoader, select_autoescape

TEMPLATES = Path(__file__).resolve().parents[1] / "site/preview/templates"
LONG_CAPTION = (
    "Two defense ministers hold signed documents beside the presidents during "
    "the June state visit. This historical photograph does not show the December "
    "memorandum, the subsequent meeting or its implementation."
)
DATE_NOTE = "Photographed June 1, 2026; not the reported December event."
NOTICE = "The appearance of U.S. Department of War (DoW) visual information does not imply or constitute DoW endorsement."
SOURCE = "https://example.org/photograph"
LICENSE = "https://creativecommons.org/licenses/by/4.0/"
CHANGE = "Cropped and resized by IPR."
ALT = "Defense ministers and presidents at a state visit"


class CompactBriefPhotoTest(unittest.TestCase):
    def setUp(self):
        env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape())
        self.catalogue = env.get_template("_catalogue_credit.html").module
        self.article = env.get_template("_article_media.html").module
        self.photo = {
            "caption": LONG_CAPTION, "date_note": DATE_NOTE, "depicts": "context",
            "alt": ALT, "creator": "Photographer", "creator_native": "写真家",
            "creator_native_lang": "ja", "license": "CC BY 4.0",
            "license_url": LICENSE, "source_page": SOURCE, "source_label": "Publisher",
            "change_note": CHANGE, "notice": NOTICE,
        }

    def soup(self, html):
        return BeautifulSoup(str(html), "html.parser")

    def assert_visible_credit(self, soup):
        credit = soup.select_one(".brief-photo-attribution")
        self.assertIsNotNone(credit)
        self.assertIsNone(credit.find_parent("details"))
        for value in ("Photographer", "CC BY 4.0", CHANGE, "Visual context, not evidence."):
            self.assertIn(value, credit.get_text(" ", strip=True))
        self.assertEqual({a["href"] for a in credit.select("a")}, {LICENSE, SOURCE})
        notice = soup.select_one(".brief-photo-notice")
        self.assertEqual(notice.get_text(" ", strip=True), NOTICE)
        self.assertIsNone(notice.find_parent("details"))

    def test_historical_long_caption_has_short_visible_description_and_full_details(self):
        soup = self.soup(self.catalogue.photo_credit(self.photo))
        visible = soup.select_one(".brief-photo-caption").get_text(" ", strip=True)
        self.assertIn(ALT, visible)
        self.assertIn("not the reported event", visible)
        self.assertLess(len(visible), len(LONG_CAPTION))
        details = soup.select_one("details.brief-photo-details")
        self.assertFalse(details.has_attr("open"))
        self.assertIn(LONG_CAPTION, details.get_text(" ", strip=True))
        self.assertIn(DATE_NOTE, details.get_text(" ", strip=True))
        self.assert_visible_credit(soup)

    def test_event_or_unclassified_caption_and_dates_remain_visible(self):
        for depicts in ("event", ""):
            with self.subTest(depicts=depicts):
                photo = dict(self.photo, depicts=depicts)
                soup = self.soup(self.catalogue.photo_credit(photo))
                visible = soup.select_one(".brief-photo-caption").get_text(" ", strip=True)
                self.assertIn(LONG_CAPTION, visible)
                self.assertIn(DATE_NOTE, visible)
                self.assertIsNone(soup.select_one("details"))
                self.assert_visible_credit(soup)

    def test_short_context_caption_is_retained(self):
        photo = dict(self.photo, caption="The June state visit in Manila.")
        soup = self.soup(self.catalogue.photo_credit(photo))
        self.assertIn(photo["caption"], soup.select_one(".brief-photo-caption").get_text())
        self.assertIn("Context photo", soup.select_one(".brief-photo-caption").get_text())
        self.assertIn(DATE_NOTE, soup.select_one("details").get_text())

    def test_catalogue_row_keeps_visible_credits_without_extra_caption(self):
        soup = self.soup(self.catalogue.photo_credit(self.photo, caption=False))
        self.assertIsNone(soup.select_one(".brief-photo-caption"))
        self.assertIsNone(soup.select_one("details"))
        self.assert_visible_credit(soup)
        self.assertEqual(soup.select_one("[lang=ja]").get_text(), "写真家")

    def test_opened_brief_uses_same_caption_and_keeps_notice_and_links(self):
        m = dict(self.photo, id="photo", treatment="plain", src="photo.jpg",
                 srcset="photo.webp 800w", width=800, height=600, focus="",
                 credit=[{"before": "", "text": "Photographer", "href": ""},
                         {"before": "", "text": "CC BY 4.0", "href": LICENSE, "rel": "license noopener"},
                         {"before": "", "text": "Publisher", "href": SOURCE, "rel": "noopener"}],
                 notes=(CHANGE, "Visual context, not evidence."))
        soup = self.soup(self.article.cover_figure(m))
        self.assertEqual(soup.select_one("img")["alt"], ALT)
        self.assertIn(ALT, soup.select_one(".brief-photo-caption").get_text())
        self.assertIn(LONG_CAPTION, soup.select_one("details").get_text())
        self.assert_visible_credit(soup)


if __name__ == "__main__":
    unittest.main()
