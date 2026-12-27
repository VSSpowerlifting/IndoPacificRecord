"""What a source page says IPR reads has to be what its collector reads."""
import json
import re
import unittest
from datetime import date
from pathlib import Path

from core import uscc_offline_input

from core.collection.vietnam_sources import SOURCES
from core.collection.vietnam_government_documents import ISSUER
from core.source_scope import CHINA_SECTIONS, SOURCE_SCOPE
from processing.government_document_intake import topics
from scraper.sources import (china_mil_online, global_times_mil, id_kemhan, jp_jcg_en,
                             kr_policy_briefing, mod_china, ph_nsc, pla_daily, sg_mindef,
                             xinhua_mil)
from scripts import collect_us_treasury_press_metadata, collect_uscc_press_metadata

ROOT = Path(__file__).resolve().parents[1]


def address(url):
    return url.split("//", 1)[1].removeprefix("www.").rstrip("/")


class SourceScope(unittest.TestCase):
    def test_every_production_source_says_what_is_read(self):
        declared = {source["slug"] for path in ROOT.glob("desks/*/manifest.json")
                    for source in json.loads(path.read_text("utf-8"))["sources"]}
        self.assertEqual(set(SOURCE_SCOPE), declared)

    def test_the_china_sections_are_the_ones_the_collectors_read(self):
        for module in (pla_daily, china_mil_online, mod_china):
            slug = module.__name__.rsplit(".", 1)[1]
            with self.subTest(source=slug):
                self.assertEqual(list(CHINA_SECTIONS[slug]), list(module._SECTIONS))
                for path, name in CHINA_SECTIONS[slug].items():
                    # The collector's own label: the Chinese name, or the whole English one.
                    own = re.search(r"\((.+)\)$", name)
                    self.assertIn(own[1] if own else name, module._SECTIONS[path])
                    self.assertIn(name, SOURCE_SCOPE[slug])

    def test_each_listing_named_is_the_one_requested(self):
        for slug, url in {
            "xinhua_mil": xinhua_mil._LISTING_URL,
            "global_times_mil": global_times_mil._LISTING_URL,
            "id_kemhan_news": id_kemhan.LISTING,
            "ph_nsc_official_statements": ph_nsc.LISTING,
            "jp_jcg_press_en": "https://" + jp_jcg_en.HOST + jp_jcg_en.ARCHIVE_DIR,
            "vn_mps_foreign_affairs_vi":
                "https://" + SOURCES["vn_mps_foreign_affairs_vi"].host,
            "uscc_press_official_metadata": collect_uscc_press_metadata.INDEX,
            "us_uscc_press_en": collect_uscc_press_metadata.INDEX,
            "us_treasury_press_official_metadata": collect_us_treasury_press_metadata.INDEX,
        }.items():
            with self.subTest(source=slug):
                self.assertIn(address(url), SOURCE_SCOPE[slug])
        self.assertEqual(kr_policy_briefing.HOST, "www.korea.kr")
        self.assertIn("korea.kr", SOURCE_SCOPE["kr_policy_mnd_releases"])

    def test_the_stated_exclusions_are_what_the_collectors_do(self):
        elsewhere = "https://www.news.cn/politics/20261209/" + "a" * 32 + "/c.html"
        self.assertIsNone(xinhua_mil.canonical_url(elsewhere))
        self.assertIsNotNone(xinhua_mil.canonical_url(elsewhere.replace("politics", "milpro")))
        self.assertIsNone(jp_jcg_en.RELEASE.match("/info/topics/post-1370.html"))
        self.assertIsNotNone(jp_jcg_en.RELEASE.match("/e/topics_archive/article9668.html"))
        begin = date.fromisoformat(jp_jcg_en.PILOT_BEGIN)
        self.assertIn("releases dated before %d %s" % (begin.day, begin.strftime("%B %Y")),
                      SOURCE_SCOPE["jp_jcg_press_en"])
        self.assertEqual(len(uscc_offline_input.HELD_IDENTITIES), 3)
        self.assertIn("except three", SOURCE_SCOPE["us_uscc_press_en"])
        # Most releases read are not explained, so the text itself is never what is shown.
        self.assertIn("IPR shows none of that text.", SOURCE_SCOPE["us_uscc_press_en"])
        self.assertIn("published only as links", SOURCE_SCOPE["us_uscc_press_en"])
        self.assertEqual(global_times_mil.GlobalTimesMilScraper.PRODUCTION_LOOKBACK_DAYS, 2)
        self.assertEqual(ISSUER, "Văn phòng Chính phủ")
        self.assertEqual(topics({"subject": "Về việc nghỉ lễ"}), [])
        self.assertEqual(topics({"subject": "Về an ninh năng lượng"}), ["Energy security"])
        self.assertIsNotNone(sg_mindef.RELEASE_RE.match(
            "https://www.mindef.gov.sg/news-and-events/latest-releases/17dec26-nr/"))


if __name__ == "__main__":
    unittest.main()
