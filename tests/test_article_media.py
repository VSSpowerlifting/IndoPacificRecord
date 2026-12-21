"""
Phase 3C: how an opened article presents its hero image and its neighbours.

The contract is `core.article_media` plus the two shared macros
(`_article_media.html`, `_article_nav.html`), exercised on all 18 approved
items: the 14 earlier issues rendered from their sidecars, and the 4 native
Briefs from a disposable build. Nothing here writes to `output/`.
"""
import ast
import contextlib
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bs4 import BeautifulSoup
from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "site" / "preview"))

import generate_preview as gp                                    # noqa: E402
from core import article_media as am                             # noqa: E402
from core import brief_collection as bc                          # noqa: E402
from core.brief_photography import article_cover               # noqa: E402
from core.desk_registry import load_registry                     # noqa: E402
from scripts.historical_brief_render import (next_brief_after,  # noqa: E402
                                             render_historical_brief)
from scripts.rerender_pla_watch import _build_post_context       # noqa: E402

POSTS = ROOT / "output/the-pla-watch/posts"
MEDIA = ROOT / "output/the-pla-watch/media"
TEMPLATES = ROOT / "site/preview/templates"
MANIFEST = ROOT / "site/assets/editorial/manifest.json"

#: Every published item and the treatment its hero takes (Phase 3C audit).
EXPECTED = {
    1: am.PRESERVED,     # legacy edition cover, held by 3B
    2: am.SIGNAL_VEIL, 3: am.SIGNAL_VEIL,
    4: am.PLATE,         # no image: the China Desk's editorial plate
    5: am.SIGNAL_VEIL, 6: am.SIGNAL_VEIL, 7: am.SIGNAL_VEIL,
    8: am.PHOTOGRAPH,    # liaoning-j15-recovery, CC BY 4.0
    9: am.PHOTOGRAPH,    # scarborough-shoal-iss, public domain
    10: am.PRESERVED,    # jin-class-type-094-ssbn, held by 3B
    11: am.SIGNAL_VEIL,
    12: am.PRESERVED,    # src-2026-08-01, B5
    13: am.SIGNAL_VEIL,
    14: am.PLATE,
    15: am.PRESERVED,    # a native brief's own photograph (Phase 0 §1.2)
    16: am.PLATE,
    17: am.PHOTOGRAPH,   # trident-resolve-basarnas-drone, a brief cover (PoC)
    18: am.PHOTOGRAPH,   # source-linked editorial analysis, museum aircraft context (not Ban Keun)
    19: am.PHOTOGRAPH,   # owner-approved 2023 JASDF F-15DJ context photograph
    20: am.PHOTOGRAPH,   # owner-approved 2022 HMS Tamar context photograph
    21: am.PHOTOGRAPH,   # owner-approved 2025 AMRAAM handling context photograph
    22: am.PHOTOGRAPH,   # owner-approved JS Jintsu Abukuma-class context photograph
    23: am.PHOTOGRAPH,   # owner-approved 2022 Liaoning archival context
    24: am.PHOTOGRAPH,   # owner-approved 2025 Indonesian F-16 refuelling context
    25: am.PHOTOGRAPH,   # Balikatan 25 exercise coordination center
    26: am.PHOTOGRAPH,   # conventional ROKS Ahn Jung-Geun
    27: am.PHOTOGRAPH,   # four-warship column context photograph, DVIDS 8326462
    28: am.PHOTOGRAPH,   # Vietnam Defence Expo 2024 entrance context photograph, DVIDS 8812914
    29: am.PHOTOGRAPH,   # 2026 Philippines-Viet Nam state visit context photograph, PCO via Commons
    30: am.PHOTOGRAPH,   # Taiwan F-16V training context photograph, Duncan Kirk via Flickr
    31: am.PHOTOGRAPH,   # Singapore Parliament House context photograph, Chainwit. via Commons
}

#: Han, kana and CJK punctuation: script that needs a declared language.
CJK = re.compile(r"[\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff00-\uffef]")

#: The cited article's numeric id and its photograph's, as 81.cn names them.
#: A `_wm…` suffix is the CMS's watermarked rendition of the same asset.
ARTICLE_ID = re.compile(r"/(\d{6,})\.s?html?$")
IMAGE_ID = re.compile(r"/(\d{6,})_[0-9a-f]{16,}(?:_wm[0-9a-f]+)?\.[a-z]+$", re.I)


def am_sha(path):
    from core.brief_cover import sha256_file
    return sha256_file(path)


def hero(soup):
    return soup.select_one("section.brief-hero")


def media_env():
    return Environment(loader=FileSystemLoader(str(TEMPLATES)), autoescape=True,
                       trim_blocks=True, lstrip_blocks=True)


def figure_html(m):
    return media_env().from_string(
        '{% from "_article_media.html" import article_figure %}'
        '{{ article_figure(m) }}').render(m=m)


class ArticleMediaPagesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sides = sorted((json.loads(p.read_text()) for p in POSTS.glob("*.json")),
                       key=lambda s: s["date"])
        cls.historical = {}
        with contextlib.redirect_stdout(io.StringIO()):
            bridge = next_brief_after(sides)
            for i, side in enumerate(sides):
                ctx = _build_post_context(side)
                ctx["prev_post"] = sides[i - 1] if i else None
                ctx["next_post"] = sides[i + 1] if i + 1 < len(sides) else None
                page = render_historical_brief(
                    ctx, next_brief=bridge["link"] if bridge and bridge["slug"] == side["date"] else None)
                cls.historical[side["issue_number"]] = (
                    side, ctx, page, BeautifulSoup(page, "html.parser"))

        cls.collection = bc.load_collection(gp.load_editions(ROOT), load_registry(),
                                            briefs_dir=gp.BRIEFS_SOURCE)
        cls.tmp = Path(tempfile.mkdtemp(prefix="article-media-"))
        gp.build(cls.tmp, gp.PUBLIC_TITLE, gp.TRACKED_DB,
                 snapshot=gp.snapshot_from_corpus(gp.TRACKED_DB))
        cls.native = {}
        for entry in cls.collection.briefs:
            page = (cls.tmp / "briefs" / ("%s.html" % entry["slug"])).read_text()
            cls.native[entry["issue"]] = (entry, page, BeautifulSoup(page, "html.parser"))

        # Briefs 15-17 cite Singapore MINDEF records and are withheld whole by
        # the production rights boundary. Their presentation (covers, plates,
        # navigation) is still exercised here, under an explicit *synthetic*
        # rights authority that is applied to this second build only. It does
        # not clear the real works; the real build above is what is published.
        rights = mock.patch("core.mindef_public_boundary.editorial_hold",
                            return_value=False)
        rights.start()
        try:
            cls.auth_collection = bc.load_collection(
                gp.load_editions(ROOT), load_registry(), briefs_dir=gp.BRIEFS_SOURCE)
            cls.auth_tmp = Path(tempfile.mkdtemp(prefix="article-media-auth-"))
            gp.build(cls.auth_tmp, gp.PUBLIC_TITLE, gp.TRACKED_DB,
                     snapshot=gp.snapshot_from_corpus(gp.TRACKED_DB))
        finally:
            rights.stop()
        cls.native_auth = {}
        for entry in cls.auth_collection.briefs:
            page = (cls.auth_tmp / "briefs" / ("%s.html" % entry["slug"])).read_text()
            cls.native_auth[entry["issue"]] = (entry, page, BeautifulSoup(page, "html.parser"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)
        shutil.rmtree(cls.auth_tmp, ignore_errors=True)

    HELD_ISSUES = (15, 16, 17)

    def test_all_published_items_are_covered(self):
        # The published set is the full set minus the three whole-work holds.
        self.assertEqual(sorted(self.historical) + sorted(self.native),
                         sorted(n for n in EXPECTED if n not in self.HELD_ISSUES))
        # Under synthetic authority every item exists, so the held works stay
        # accounted for rather than silently disappearing from coverage.
        self.assertEqual(sorted(self.historical) + sorted(self.native_auth),
                         sorted(EXPECTED))

    def test_held_briefs_are_absent_from_the_real_build(self):
        slugs = [self.native_auth[n][0]["slug"] for n in self.HELD_ISSUES]
        self.assertEqual(len(slugs), 3)
        for slug in slugs:
            with self.subTest(slug=slug):
                self.assertFalse((self.tmp / "briefs" / ("%s.html" % slug)).exists())
                self.assertTrue((self.auth_tmp / "briefs" / ("%s.html" % slug)).exists())
        catalogue = (self.tmp / "analysis.html").read_text()
        for slug in slugs:
            self.assertNotIn(slug, catalogue)

    def test_every_earlier_issue_takes_its_recorded_treatment(self):
        for number, (side, ctx, page, soup) in self.historical.items():
            with self.subTest(issue=number):
                veil = ctx.get("pw_veil")
                manifest = ({e["id"]: e for e in json.loads(MANIFEST.read_text())}
                            .get((veil or {}).get("id"), {}))
                kind = am.historical_article_media(
                    veil, ctx.get("cover_media_item"), manifest, root="../../")["kind"]
                self.assertEqual(kind, EXPECTED[number])
                # Without a page root the adapter never invents a plate.
                if kind == am.PLATE:
                    self.assertEqual(am.historical_article_media(
                        veil, ctx.get("cover_media_item"), manifest)["kind"], am.NONE)
                marked = [f["data-article-media"]
                          for f in soup.select("figure[data-article-media]")]
                figures = hero(soup).select("figure")
                if kind in (am.PHOTOGRAPH, am.SIGNAL_VEIL):
                    self.assertEqual(marked, [kind])
                    self.assertEqual(len(figures), 1)
                elif kind == am.PLATE:
                    # No admitted image: the head is text-led. The drawn
                    # Editorial plate is no longer shown on a reading page.
                    self.assertEqual(marked, [])
                    self.assertEqual(figures, [])
                    self.assertEqual(hero(soup).select("img, svg, picture"), [])
                else:
                    self.assertEqual(kind, am.PRESERVED)
                    self.assertEqual(marked, [])
                    self.assertEqual(len(figures), 1)
                # The head is marked as carrying a picture exactly when it does.
                self.assertEqual("brief-hero--photo" in hero(soup)["class"],
                                 bool(figures))

    def test_native_briefs_keep_their_recorded_media_treatment(self):
        for number, (entry, page, soup) in self.native_auth.items():
            with self.subTest(brief=number):
                desks = self.auth_collection.sidecars[entry["slug"]]["desks"]
                cover = None if entry.get("photo") else article_cover(entry, ROOT)
                media = am.native_article_media(entry.get("photo"), desks,
                                                root="../" if cover or not entry["source_linked"] else None,
                                                cover=cover)
                self.assertEqual(media["kind"], EXPECTED[number])
                photo = hero(soup).select("figure.brief-opening-photo")
                plate = hero(soup).select("figure[data-article-media=plate]")
                covers = hero(soup).select("figure.brief-cover[data-article-media=photograph]")
                self.assertEqual(len(photo), 1 if EXPECTED[number] == am.PRESERVED else 0)
                # The Editorial plate is no longer drawn: a Brief with no
                # admitted photograph has no picture at all.
                self.assertEqual(plate, [])
                self.assertEqual(len(covers), 1 if EXPECTED[number] == am.PHOTOGRAPH else 0)
                self.assertEqual(len(soup.select("figure[data-article-media]")),
                                 len(covers))
                if EXPECTED[number] in (am.NONE, am.PLATE):
                    self.assertEqual(hero(soup).select("figure, img, svg, picture"), [])
                    self.assertNotIn("brief-hero--photo", hero(soup)["class"])
                else:
                    self.assertEqual(len(hero(soup).select("figure")), 1)
                    self.assertIn("brief-hero--photo", hero(soup)["class"])

    def test_no18_photo_sources_resolve_from_nested_article_route(self):
        # The cover lives in root-level assets, but its HTML is in briefs/.
        # A missing ../ silently makes the published article image 404.
        figure = hero(self.native[18][2]).select_one("figure.brief-cover")
        self.assertIsNotNone(figure)
        srcs = [figure.select_one("img")["src"]]
        srcs += [part.strip().split()[0]
                 for part in figure.select_one("source")["srcset"].split(",")]
        self.assertEqual(len(srcs), 3)
        for src in srcs:
            with self.subTest(src=src):
                self.assertTrue(src.startswith("../assets/editorial/derivatives/"), src)
                candidate = (self.tmp / "briefs" / src).resolve()
                self.assertTrue(candidate.is_relative_to(self.tmp.resolve()))
                self.assertTrue(candidate.is_file(), str(candidate))

    def test_no_page_renders_an_editorial_plate(self):
        # The labelled "decorative original artwork" plate was removed by the
        # parallel-text redesign: an admitted photograph with its full credit,
        # or no picture. The adapter still resolves `plate` for an item with no
        # image; the page shows nothing for it.
        pages = ([(n, page, soup) for n, (_, _, page, soup) in self.historical.items()]
                 + [(n, page, soup) for n, (_, page, soup) in self.native_auth.items()]
                 + [(n, page, soup) for n, (_, page, soup) in self.native.items()])
        for number, page, soup in pages:
            with self.subTest(item=number):
                self.assertEqual(soup.select("figure[data-article-media=plate]"), [])
                self.assertEqual(soup.select(".article-plate, .article-plate-art"), [])
                self.assertNotIn("assets/geo/region.svg", page)
                self.assertNotIn("Editorial plate", page)
                self.assertNotIn(am.PLATE_NOTE, page)
        # The three items whose treatment is still recorded as `plate`.
        self.assertEqual(sorted(n for n, k in EXPECTED.items() if k == am.PLATE),
                         [4, 14, 16])

    def test_plate_art_is_the_receipted_regional_relief(self):
        receipt = json.loads((ROOT / "site/assets/geo/geo.receipt.json").read_text())
        self.assertEqual(receipt["symbols"]["region"], am.PLATE_VIEWBOX)
        svg = (ROOT / "site/assets" / am.PLATE_ART.split("/", 1)[1]).read_text()
        for symbol in ("region",) + tuple("region-" + d for d in am.PLATE_DESKS):
            self.assertIn('id="%s" viewBox="%s"' % (symbol, am.PLATE_VIEWBOX), svg)

    def test_held_figures_are_byte_for_byte_what_was_published(self):
        for number in (1, 10, 12):
            with self.subTest(issue=number):
                side, ctx, page, soup = self.historical[number]
                published = BeautifulSoup((POSTS / ("%s.html" % side["date"])).read_text(),
                                          "html.parser")
                self.assertEqual(str(hero(soup).select_one("figure")),
                                 str(hero(published).select_one("figure")))

    def test_signal_veil_image_is_the_cited_articles_own(self):
        for number, (side, ctx, page, soup) in self.historical.items():
            if EXPECTED[number] != am.SIGNAL_VEIL:
                continue
            with self.subTest(issue=number):
                record = json.loads((MEDIA / ("%s-source-image.json" % side["date"])).read_text())
                article = ARTICLE_ID.search(record["article_url"])
                image = IMAGE_ID.search(record["image_url"])
                self.assertIsNotNone(article)
                self.assertIsNotNone(image, record["image_url"])
                self.assertEqual(article.group(1), image.group(1))
                figure = soup.select_one("figure[data-article-media]")
                self.assertEqual([a["href"] for a in figure.select("a")],
                                 [record["article_url"]])
                self.assertEqual(figure.select_one(".article-media-kind").get_text(),
                                 "Signal Veil")

    def test_no_collector_note_reaches_any_page(self):
        notes = [json.loads(p.read_text()).get("note") or ""
                 for p in MEDIA.glob("*-source-image.json")]
        pages = ([page for _, _, page, _ in self.historical.values()]
                 + [page for _, page, _ in self.native.values()])
        for page in pages:
            self.assertNotIn("Downloaded from", page)
            for note in filter(None, notes):
                self.assertNotIn(note, page)

    def test_no_12_never_credits_the_publisher_its_legacy_note_names(self):
        side, ctx, page, soup = self.historical[12]
        record = json.loads((MEDIA / "2026-08-01-source-image.json").read_text())
        self.assertIn("PLA Daily", record["note"])   # the mismatch this guards
        figure = hero(soup).select_one("figure")
        self.assertFalse(figure.has_attr("data-article-media"))
        self.assertEqual([a["href"] for a in figure.select("a")], [record["article_url"]])
        for name in ("81.cn", "PLA Daily", "解放军报"):
            self.assertNotIn(name, figure.get_text())
            self.assertNotIn(name, str(figure))

    def test_photographs_carry_full_credit_licence_and_change_note(self):
        manifest = {e["id"]: e for e in json.loads(MANIFEST.read_text())}
        for number, veil_id in ((8, "liaoning-j15-recovery"), (9, "scarborough-shoal-iss")):
            with self.subTest(issue=number):
                entry = manifest[veil_id]
                figure = self.historical[number][3].select_one("figure[data-article-media]")
                caption = figure.figcaption.get_text()
                self.assertEqual(figure["data-editorial-id"], veil_id)
                for segment in entry["credit"].split(" · "):
                    self.assertIn(segment, caption)
                self.assertIn(am.CHANGE_NOTE, caption)
                self.assertIn(am.CONTEXT_NOTE, caption)
                self.assertIn(entry["source_page"], [a["href"] for a in figure.select("a")])
        licence = self.historical[8][3].select_one("figure[data-article-media] a[rel~=license]")
        self.assertEqual(licence["href"], "https://creativecommons.org/licenses/by/4.0")
        self.assertEqual(licence.get_text(), "CC BY 4.0")
        # A licence without a recorded deed is named, not linked.
        self.assertIsNone(self.historical[9][3].select_one("figure a[rel~=license]"))

    def test_a_brief_cover_carries_credit_licence_notice_and_treatment(self):
        entry = {e["id"]: e for e in json.loads(MANIFEST.read_text())}[
            "trident-resolve-basarnas-drone"]
        figure = hero(self.native_auth[17][2]).select_one("figure.brief-cover")
        self.assertEqual(figure["data-editorial-id"], entry["id"])
        self.assertIn("brief-cover--gradient", figure["class"])
        img = figure.select_one("img")
        self.assertEqual(img["alt"], entry["alt"])
        self.assertEqual((img["width"], img["height"]), ("1600", "1067"))
        self.assertEqual(img["src"], "../assets/editorial/derivatives/%s-1600.jpg" % entry["id"])
        caption = figure.figcaption.get_text(" ", strip=True)
        for text in (entry["caption"], entry["date_note"], entry["creator"], entry["notice"],
                     "Cropped and resized by IPR; IPR gradient overlaid.", am.CONTEXT_NOTE):
            self.assertIn(text, caption)
        links = {a.get_text(): a["href"] for a in figure.select("a")}
        self.assertEqual(links, {"Public domain": entry["license_url"],
                                 "DVIDS": entry["source_page"]})
        # The served derivatives are the recorded ones, byte for byte.
        for d in entry["derivatives"]:
            built = self.auth_tmp / "assets/editorial" / d["file"]
            self.assertEqual(am_sha(built), d["sha256"])

    def test_the_cover_reaches_only_its_brief_and_the_catalogue(self):
        def reached_in(root):
            return sorted(str(p.relative_to(root)) for p in root.rglob("*.html")
                          if "trident-resolve-basarnas-drone" in p.read_text(errors="ignore"))
        # The cover belongs to a held Brief: the real build reaches nothing.
        self.assertEqual(reached_in(self.tmp), [])
        slug = self.native_auth[17][0]["slug"]
        self.assertEqual(reached_in(self.auth_tmp),
                         sorted(["briefs/%s.html" % slug, "analysis.html"]))
        cat = BeautifulSoup((self.auth_tmp / "analysis.html").read_text(), "html.parser")
        notice = "does not imply or constitute DoW endorsement"
        # The treatment belongs only to the originally approved No.17 card,
        # but the source's DoW notice is now also required by No.14's newly
        # admitted U.S. Navy photograph. Audit notice-bearing cards against
        # their own recorded source conditions; never infer notice count from
        # the unrelated visual treatment.
        from core.catalogue_media import load_admissions
        from core.source_terms import required_notice
        records = load_admissions(repo_root=ROOT)
        by_served = {record["served"]: record for record in records.values()
                     if record.get("status") == "admitted" and record.get("served")}

        def needs_notice(node):
            record = by_served[node.select_one("img")["src"]]
            return bool(record.get("notice") or required_notice(record))

        # Every treated image carries the DoW notice exactly when its own
        # recorded source requires it. No.22's Commons photograph does not.
        treated = cat.select("[data-treatment=gradient]")
        self.assertTrue(treated)
        for node in treated:
            scope = node.find_parent(["article", "figure", "li"]) or node
            if needs_notice(node):
                self.assertIn(notice, scope.get_text())
            else:
                self.assertNotIn(notice, scope.get_text())
        # The originating DVIDS image of No.14 is served from Commons, so
        # required_notice(record) cannot infer DVIDS from that hostname.
        # Its explicitly retained originating-publisher notice still counts.
        expected = {record["issue"] for record in records.values()
                    if record.get("status") == "admitted" and
                    (record.get("notice") or required_notice(record))}
        carrying = set()
        for card in cat.select("article.brief-card"):
            issue = card.select_one(".issue-no")
            if issue is None:
                continue
            number = int(issue.get_text(strip=True).replace("No. ", ""))
            if notice in card.get_text():
                carrying.add(number)
                self.assertEqual(card.get("data-media"), "photograph")
        self.assertEqual(carrying, expected)
        # The featured lead repeats its card's notice only when its own
        # source requires one (No.22, the current lead, does not).
        lead = cat.select_one("figure.briefs-lead-photo")
        self.assertIsNotNone(lead)
        self.assertEqual(cat.get_text().count(notice),
                         len(expected) + (1 if needs_notice(lead) else 0))

    def test_native_script_in_a_photograph_credit_declares_its_language(self):
        # No. 8's credit names the Joint Staff in Japanese. Only that name is
        # tagged, from the manifest's recorded language; no script is guessed.
        figure = self.historical[8][3].select_one("figure[data-article-media=photograph]")
        tagged = figure.figcaption.select("[lang]")
        self.assertEqual([(t.name, t["lang"], t.get_text()) for t in tagged],
                         [("span", "ja", "統合幕僚監部")])
        self.assertIn("Japan Ministry of Defense, Joint Staff (統合幕僚監部)",
                      figure.figcaption.get_text())
        for number, (_, _, _, soup) in self.historical.items():
            for fig in soup.select("figure[data-article-media=photograph]"):
                with self.subTest(issue=number):
                    for text in fig.figcaption.find_all(string=CJK):
                        self.assertIsNotNone(text.find_parent(attrs={"lang": True}),
                                             "untagged script in credit: %r" % str(text))

    def test_historical_issue_links_follow_the_sidecar_order(self):
        numbers = sorted(self.historical)
        for number in numbers:
            with self.subTest(issue=number):
                nav = self.historical[number][3].select_one("nav.brief-issue-nav.historical-issue-nav")
                prev, nxt = nav.select_one("a[rel=prev]"), nav.select_one("a[rel=next]")
                self.assertEqual(prev is None, number == numbers[0])
                self.assertIsNotNone(nxt)
                if number == numbers[-1]:
                    # The newest issue's next item is the first *published*
                    # native Brief; Nos. 15-17 are withheld whole.
                    first = min(self.native)
                    self.assertEqual(nxt["href"], "../../briefs/%s.html" % self.native[first][0]["slug"])
                    self.assertIn("No. %d" % first, nxt.get_text())
                    self.assertNotIn("maritime-cooperation-2026", nxt["href"])
                    nxt = None
                for link, other in ((prev, number - 1), (nxt, number + 1)):
                    if link is None:
                        continue
                    self.assertTrue((POSTS / link["href"]).is_file(), link["href"])
                    self.assertIn("No. %d" % other, link.get_text())
                    self.assertNotIn("The PLA Watch", link.select_one(".brief-issue-nav-title").get_text())

    def test_native_issue_links_reach_published_pages(self):
        for number, (entry, page, soup) in self.native.items():
            with self.subTest(brief=number):
                nav = soup.select_one("nav.brief-issue-nav")
                for link in nav.select("a[rel=prev], a[rel=next]"):
                    target = (ROOT / "output/briefs" / link["href"]).resolve()
                    built = (self.tmp / "briefs" / link["href"]).resolve()
                    self.assertTrue(target.is_file() or built.is_file(), link["href"])
        # Published sequence: No. 18 now follows historical issue No. 14.
        prev18 = self.native[18][2].select_one("nav.brief-issue-nav a[rel=prev]")
        self.assertEqual(prev18["href"], "../the-pla-watch/posts/2026-08-15.html")
        self.assertIn("No. 14", prev18.get_text())
        for held in self.HELD_ISSUES:
            for _, page, _ in self.native.values():
                self.assertNotIn(self.native_auth[held][0]["slug"], page)
        # Full intended sequence, under the synthetic authority build.
        for number, (entry, page, soup) in self.native_auth.items():
            nav = soup.select_one("nav.brief-issue-nav")
            for link in nav.select("a[rel=prev], a[rel=next]"):
                self.assertTrue(((ROOT / "output/briefs" / link["href"]).resolve().is_file()
                                 or (self.auth_tmp / "briefs" / link["href"]).resolve().is_file()),
                                link["href"])
        prev15 = self.native_auth[15][2].select_one("nav.brief-issue-nav a[rel=prev]")
        self.assertEqual(prev15["href"], "../the-pla-watch/posts/2026-08-15.html")
        self.assertIn("No. 14", prev15.get_text())
        next17 = self.native_auth[17][2].select_one("nav.brief-issue-nav a[rel=next]")
        self.assertEqual(next17["href"], "what-is-being-built-in-laos.html")
        self.assertIn("No. 18", next17.get_text())
        prev18 = self.native_auth[18][2].select_one("nav.brief-issue-nav a[rel=prev]")
        self.assertEqual(prev18["href"], "trident-resolve-regional-scale-specific-chinese-tasks.html")
        self.assertIn("No. 17", prev18.get_text())
        next18 = self.native_auth[18][2].select_one("nav.brief-issue-nav a[rel=next]")
        self.assertEqual(next18["href"], self.native_auth[19][0]["slug"] + ".html")
        self.assertIn("No. 19", next18.get_text())
        prev19 = self.native_auth[19][2].select_one("nav.brief-issue-nav a[rel=prev]")
        self.assertEqual(prev19["href"], "what-is-being-built-in-laos.html")
        self.assertIn("No. 18", prev19.get_text())
        next19 = self.native_auth[19][2].select_one("nav.brief-issue-nav a[rel=next]")
        self.assertEqual(next19["href"], self.native_auth[20][0]["slug"] + ".html")
        self.assertIn("No. 20", next19.get_text())
        prev20 = self.native_auth[20][2].select_one("nav.brief-issue-nav a[rel=prev]")
        self.assertEqual(prev20["href"], self.native_auth[19][0]["slug"] + ".html")
        self.assertIn("No. 19", prev20.get_text())
        next20 = self.native_auth[20][2].select_one("nav.brief-issue-nav a[rel=next]")
        self.assertEqual(next20["href"], self.native_auth[21][0]["slug"] + ".html")
        self.assertIn("No. 21", next20.get_text())
        prev21 = self.native_auth[21][2].select_one("nav.brief-issue-nav a[rel=prev]")
        self.assertEqual(prev21["href"], self.native_auth[20][0]["slug"] + ".html")
        self.assertIn("No. 20", prev21.get_text())
        next21 = self.native_auth[21][2].select_one("nav.brief-issue-nav a[rel=next]")
        self.assertEqual(next21["href"], self.native_auth[22][0]["slug"] + ".html")
        self.assertIn("No. 22", next21.get_text())
        prev22 = self.native_auth[22][2].select_one("nav.brief-issue-nav a[rel=prev]")
        self.assertEqual(prev22["href"], self.native_auth[21][0]["slug"] + ".html")
        self.assertIn("No. 21", prev22.get_text())
        next22 = self.native_auth[22][2].select_one("nav.brief-issue-nav a[rel=next]")
        self.assertEqual(next22["href"], self.native_auth[23][0]["slug"] + ".html")
        next23 = self.native_auth[23][2].select_one("nav.brief-issue-nav a[rel=next]")
        self.assertEqual(next23["href"], self.native_auth[24][0]["slug"] + ".html")
        # Issue navigation follows issue numbering (founder decision,
        # 14 December 2026), although No. 29 covers an earlier week than No. 28.
        for previous in range(24, 31):
            current = previous + 1
            next_link = self.native_auth[previous][2].select_one("nav.brief-issue-nav a[rel=next]")
            self.assertEqual(next_link["href"], self.native_auth[current][0]["slug"] + ".html")
            prev_link = self.native_auth[current][2].select_one("nav.brief-issue-nav a[rel=prev]")
            self.assertEqual(prev_link["href"], self.native_auth[previous][0]["slug"] + ".html")
        self.assertIsNone(self.native_auth[31][2].select_one("nav.brief-issue-nav a[rel=next]"))


    def test_historical_pages_load_the_shared_nav_and_media_rules(self):
        # The coordinated journal release ships every historical page together
        # with its shared stylesheet; no competing inline copy is required.
        for number, (side, ctx, page, soup) in self.historical.items():
            with self.subTest(issue=number):
                sheet = soup.select_one('link[rel="stylesheet"][href="../../briefs.css"]')
                self.assertIsNotNone(sheet)
                self.assertIsNone(soup.select_one("style"))
                self.assertIsNotNone(soup.select_one('.brief-issue-nav'))
        css = (ROOT / "site/preview/briefs.css").read_text()
        self.assertIn(".brief-issue-nav{", css)
        self.assertIn(".article-media-kind{", css)


class ArticleMediaAdapterTests(unittest.TestCase):
    SOURCE = {"kind": "source", "id": "src-x", "duo": "x.jpg", "alt": "Alt",
              "mask_focus": "50% 40%", "subject": "Subject", "source_id": "src-x",
              "source_page": "https://www.81.cn/a/16400000.html",
              "credit": "Downloaded from PLA Daily / 81.cn source article"}
    CURATED = {"kind": "curated", "id": "pic", "duo": "p.jpg", "alt": "Alt",
               "subject": "", "source_page": "https://commons.wikimedia.org/wiki/File:P.jpg",
               "license": "CC BY 4.0",
               "credit": "Someone · CC BY 4.0 · via Wikimedia Commons"}

    def test_the_module_never_reads_catalogue_admissions(self):
        tree = ast.parse((ROOT / "core/article_media.py").read_text())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
                imported.update(a.name for a in node.names)
        self.assertFalse([n for n in imported if "catalogue" in n], imported)

    def test_a_source_veil_never_carries_its_collector_note(self):
        m = am.historical_article_media(self.SOURCE)
        self.assertEqual(m["kind"], am.SIGNAL_VEIL)
        self.assertNotIn("credit", m)
        self.assertNotIn("Downloaded", figure_html(m))

    def test_held_and_unknown_veils_keep_their_markup(self):
        for held in am.PRESERVED_MEDIA:
            self.assertEqual(am.historical_article_media(dict(self.CURATED, id=held))["kind"],
                             am.PRESERVED)
        self.assertEqual(am.historical_article_media(dict(self.SOURCE, kind="other"))["kind"],
                         am.PRESERVED)
        self.assertEqual(am.historical_article_media(None, {"src": "c.jpg"})["kind"],
                         am.PRESERVED)
        self.assertEqual(am.historical_article_media(None, {"src": ""})["kind"], am.NONE)

    def test_a_licence_deed_is_read_only_from_the_veils_own_entry(self):
        other = {"id": "someone-else", "license_url": "https://example.test/deed"}
        m = am.historical_article_media(self.CURATED, manifest_entry=other)
        self.assertFalse([p for p in m["credit"] if p["href"] == other["license_url"]])
        own = {"id": "pic", "license_url": "https://creativecommons.org/licenses/by/4.0"}
        m = am.historical_article_media(self.CURATED, manifest_entry=own)
        self.assertIn("license noopener nofollow", [p["rel"] for p in m["credit"]])

    def test_credit_parts_keep_every_word_and_link_licence_and_source(self):
        parts = am.credit_parts("Someone · CC BY 4.0 · via Wikimedia Commons",
                                license_name="CC BY 4.0",
                                license_url="https://creativecommons.org/licenses/by/4.0",
                                source_page="https://commons.wikimedia.org/wiki/File:P.jpg")
        self.assertEqual([p["before"] + p["text"] for p in parts],
                         ["Someone", "CC BY 4.0", "via Wikimedia Commons"])
        self.assertEqual([p["href"] for p in parts],
                         [None, "https://creativecommons.org/licenses/by/4.0",
                          "https://commons.wikimedia.org/wiki/File:P.jpg"])
        self.assertEqual(parts[1]["rel"], "license noopener nofollow")

    def test_credit_parts_add_only_a_source_link_when_no_host_is_named(self):
        parts = am.credit_parts("NASA · Public domain", license_name="Public domain",
                                source_page="https://example.test/p")
        self.assertEqual([p["text"] for p in parts], ["NASA", "Public domain", "Source"])
        self.assertEqual([p["href"] for p in parts], [None, None, "https://example.test/p"])
        self.assertEqual(am.credit_parts(""), [])

    def test_credit_parts_tag_only_a_recorded_native_name(self):
        credit = "Joint Staff (統合幕僚監部) · CC BY 4.0"
        parts = am.credit_parts(credit, native="統合幕僚監部", native_lang="ja")
        self.assertEqual(parts[0]["native"], {"pre": "Joint Staff (", "text": "統合幕僚監部",
                                              "lang": "ja", "post": ")"})
        self.assertEqual(parts[0]["text"], "Joint Staff (統合幕僚監部)")
        html = figure_html({**am.historical_article_media(dict(self.CURATED, credit=credit), None,
                            {"id": "pic", "credit_native": "統合幕僚監部",
                             "credit_native_lang": "ja"}), "src": "p.jpg"})
        self.assertIn('Joint Staff (<span lang="ja">統合幕僚監部</span>)', html)
        # No language recorded, absent, or ambiguous: nothing is tagged.
        for native, lang, text in (("統合幕僚監部", "", credit), ("幕僚", "ja", "幕僚 幕僚"),
                                   ("海上幕僚監部", "ja", credit)):
            self.assertTrue(all(p["native"] is None for p in
                                am.credit_parts(text, native=native, native_lang=lang)))

    def test_manifest_native_names_come_from_the_recorded_creator(self):
        for entry in json.loads(MANIFEST.read_text()):
            credit = entry.get("credit") or ""
            with self.subTest(entry=entry["id"]):
                if not CJK.search(credit):
                    self.assertNotIn("credit_native", entry)
                    continue
                native = entry["credit_native"]
                self.assertEqual(credit.count(native), 1)
                self.assertIn(native, entry["creator"])
                self.assertEqual(entry["credit_native_lang"], "ja")
                self.assertFalse(CJK.search(credit.replace(native, "")))

    def test_an_editorial_plate_renders_nothing_from_the_macro(self):
        # The adapter still resolves the kind and keeps only desks it knows;
        # the shared macro draws nothing for it (no figure, no relief, no label).
        plate = am.editorial_plate("../", ("singapore", "unknown", "china"))
        self.assertEqual(plate["kind"], am.PLATE)
        self.assertEqual(plate["desks"], ("singapore", "china"))
        self.assertEqual(figure_html(plate).strip(), "")

    def test_a_plate_never_replaces_an_image(self):
        cover = {"src": "cover.jpg"}
        for veil, cover_item, kind in ((self.SOURCE, None, am.SIGNAL_VEIL),
                                       (self.CURATED, None, am.PHOTOGRAPH),
                                       ({"id": "src-2026-08-01", "kind": "source"}, None, am.PRESERVED),
                                       (None, cover, am.PRESERVED)):
            self.assertEqual(am.historical_article_media(veil, cover_item, root="../../")["kind"], kind)
        self.assertEqual(am.native_article_media({"src": "p.jpg"}, ("china",), root="../")["kind"],
                         am.PRESERVED)
        self.assertEqual(am.native_article_media(None, ("china",))["kind"], am.NONE)

    def test_no_image_and_held_images_render_nothing_from_the_macro(self):
        for m in ({"kind": am.NONE}, {"kind": am.PRESERVED, "reason": "held"}):
            self.assertEqual(figure_html(m).strip(), "")


class CollectionNeighbourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.collection = bc.load_collection(gp.load_editions(ROOT), load_registry(),
                                            briefs_dir=gp.BRIEFS_SOURCE)

    def test_neighbours_follow_issue_numbering(self):
        rows = self.collection.rows
        numbers = sorted(r["entry"]["issue"] for r in rows)
        for brief in self.collection.briefs:
            n = brief["issue"]
            adj = bc.adjacent_items(self.collection, brief["slug"])
            lower = [x for x in numbers if x < n]
            higher = [x for x in numbers if x > n]
            self.assertEqual((adj["previous"] or {}).get("number"), lower[-1] if lower else None)
            self.assertEqual((adj["next"] or {}).get("number"), higher[0] if higher else None)

    def test_catalogue_runs_by_issue_number_and_collection_keeps_chronology(self):
        # The All Briefs catalogue runs by issue number (founder decision,
        # 14 December 2026). `collection.rows`, which the feed and the Archive
        # read, keep their reporting-period order: No. 28 covers a later week
        # than No. 29, so it still comes first there.
        slugs = [r["entry"]["slug"] for r in self.collection.rows]
        self.assertLess(slugs.index("viettel-vietnam-defense-industrial-ambitions"),
                        slugs.index("philippines-vietnam-military-logistics-memorandum"))
        numbers = [r["entry"]["issue"] for r in bc.catalogue_rows(self.collection.rows)]
        self.assertEqual(numbers, sorted(numbers, reverse=True))
        self.assertEqual(numbers[:3], [31, 30, 29])
        self.assertEqual(numbers[numbers.index(18) + 1], 14)
        self.assertEqual(len(numbers), len(self.collection.rows))
        nav = bc.adjacent_items(self.collection, "philippines-vietnam-military-logistics-memorandum")
        self.assertEqual(nav["previous"]["number"], 28)
        self.assertEqual(nav["next"]["number"], 30)

    def test_catalogue_puts_a_review_candidate_first_and_unnumbered_last(self):
        def row(slug, issue, review=False):
            return {"entry": {"slug": slug, "issue": issue, "is_review": review},
                    "kind": "brief"}
        rows = [row("a", 3), row("u", None), row("b", 5), row("r", None, True)]
        self.assertEqual([r["entry"]["slug"] for r in bc.catalogue_rows(rows)],
                         ["r", "b", "a", "u"])

    def test_an_unknown_slug_has_no_neighbours(self):
        self.assertEqual(bc.adjacent_items(self.collection, "not-a-brief"),
                         {"previous": None, "next": None})

    def test_display_title_drops_only_the_former_masthead(self):
        for prefix in bc.SERIES_TITLE_PREFIXES:
            self.assertEqual(bc.display_title(prefix + "Week"), "Week")
        self.assertEqual(bc.display_title("Readout: The PLA Watch: x"),
                         "Readout: The PLA Watch: x")
        self.assertEqual(bc.display_title(None), "")


class PublicationDateRecordTests(unittest.TestCase):
    """research/brief_publication_dates.json: the America/New_York date each
    published Brief first went live, from its first gh-pages deployment."""

    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(bc.PUBLICATION_DATES.read_text(encoding="utf-8"))
        cls.dates = bc.load_publication_dates()
        cls.collection = bc.load_collection(gp.load_editions(ROOT), load_registry(),
                                            briefs_dir=gp.BRIEFS_SOURCE)

    def test_no_published_brief_is_left_undated_behind_a_later_one(self):
        # A release dates itself after deployment (record_brief_publication.py),
        # so only Briefs newer than the last recorded one may wait for a date.
        numbers = {b["slug"]: b["issue"] for b in self.collection.briefs}
        newest = max(numbers[slug] for slug in self.dates)
        for slug, number in numbers.items():
            if number <= newest:
                self.assertIn(slug, self.dates, "No. %s has no publication date" % number)
        self.assertLessEqual(set(self.dates), set(numbers))

    def test_a_date_is_the_eastern_day_of_the_first_deployment(self):
        for row in self.raw["published"]:
            with self.subTest(issue=row["issue"]):
                self.assertEqual(row["published_on"],
                                 bc.publication_day(row["first_deploy_utc"]))

    def test_known_dates(self):
        self.assertEqual(self.dates["philippines-vietnam-military-logistics-memorandum"],
                         "2026-12-14")
        # First deployed on the evening of 7 November, Eastern time (8 November UTC).
        self.assertEqual(self.dates["china-western-pacific-deployment-coordination-2026"],
                         "2026-11-07")
        self.assertEqual(self.dates["singapore-indonesia-first-joint-fighter-patrol"],
                         "2026-11-07")
        # First deployed after midnight, a day after approval.
        self.assertEqual(self.dates["three-days-chinese-flights-six-months-japanese-scrambles"],
                         "2026-10-19")

    def test_a_date_that_is_not_the_deployment_day_is_refused(self):
        bad = dict(self.raw, published=[dict(self.raw["published"][0],
                                             published_on="2026-10-12")])
        path = Path(tempfile.mkdtemp(prefix="pubdates-")) / "dates.json"
        path.write_text(json.dumps(bad), encoding="utf-8")
        with self.assertRaises(bc.CollectionError):
            bc.load_publication_dates(path)


class CatalogueDatePageTests(unittest.TestCase):
    """The rendered All Briefs catalogue on Analysis."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="catalogue-dates-"))
        with contextlib.redirect_stdout(io.StringIO()):
            gp.build(cls.tmp, gp.PUBLIC_TITLE, gp.TRACKED_DB,
                     snapshot=gp.snapshot_from_corpus(gp.TRACKED_DB))
        cls.soup = BeautifulSoup((cls.tmp / "analysis.html").read_text(), "html.parser")
        cls.cards = {}
        for card in cls.soup.select("section.briefs-index article.brief-card"):
            number = card.select_one(".issue-no").get_text(strip=True)
            cls.cards[number] = card

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def text(self, number):
        return " ".join(self.cards["No. %d" % number].select_one(
            ".issue-ledger-meta").get_text(" ", strip=True).split())

    def test_cards_run_from_the_highest_issue_number(self):
        numbers = [int(c.select_one(".issue-no").get_text(strip=True)[4:])
                   for c in self.soup.select("section.briefs-index article.brief-card")]
        self.assertEqual(numbers, sorted(numbers, reverse=True))
        self.assertEqual(numbers[:3], [31, 30, 29])

    def test_publication_date_leads_and_the_period_is_kept(self):
        self.assertEqual(self.text(29), "No. 29 Published 14 December 2026 "
                         "Covers 6 December 2026 – 12 December 2026")
        self.assertEqual(self.text(28), "No. 28 Published 14 December 2026 "
                         "Covers 7 December 2026 – 13 December 2026")
        published = self.cards["No. 29"].select_one(".issue-published time")
        self.assertEqual(published["datetime"], "2026-12-14")

    def test_no_date_is_called_a_publication_date_without_a_record(self):
        self.assertEqual(self.text(23), "No. 23 Published 7 November 2026 "
                         "Covers 1 November 2026 – 7 November 2026")
        self.assertNotIn("Published", self.text(5))
        self.assertIn("Week ending", self.text(5))
        # An earlier issue's own recorded publication date.
        self.assertIn("Published 10 May 2026", self.text(1))

    def test_the_lead_states_its_publication_date(self):
        label = " ".join(self.soup.select_one(".briefs-lead .catalog-label")
                         .get_text(" ", strip=True).split())
        self.assertIn("No. 31", label)
        self.assertIn("Covers 13 December 2026 – 19 December 2026", label)
        date = bc.load_publication_dates().get("singapore-rules-on-fighting-abroad")
        if date:
            self.assertIn("Published", label)
            self.assertIsNotNone(self.soup.select_one(
                f'.briefs-lead .catalog-label time[datetime="{date}"]'))
        else:
            self.assertNotIn("Published", label)


if __name__ == "__main__":
    unittest.main()
