"""Home opening contrast at actual glyph pixels.

The opening is set on the stable homepage photograph (the U.S. Navy Reagan
CSG and JMSDF formation) under the IPR gradient (founder direction,
2026-11-16; the Signal Veil stays retired). The
screenshot-difference method and the WCAG floors measure every text run the
opening carries, over the photograph, at the pixels its glyphs cover. One
test holds that the only picture there is that governed, credited photograph.
"""
from __future__ import annotations
import json
import shutil
import sys
import tempfile
import threading
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "site" / "preview"))
import generate_preview as gp                                    # noqa: E402
TRACKED_DB = REPO_ROOT / "pla_watch.db"
CSS = REPO_ROOT / "site" / "preview" / "home.css"
AA_BODY = 4.5
AA_LARGE = 3.0
def _luminance(rgb) -> float:
    def channel(value):
        value /= 255.0
        return (value / 12.92 if value <= 0.03928
                else ((value + 0.055) / 1.055) ** 2.4)
    r, g, b = (channel(v) for v in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b
def contrast(a, b) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)
WIDTHS = (320, 375, 700, 701, 768, 820, 900, 1024, 1100, 1280, 1600, 1920)


class VeilCase(unittest.TestCase):
    """One build, served over loopback, shared by every measurement."""

    @classmethod
    def setUpClass(cls):
        if not TRACKED_DB.exists():
            raise unittest.SkipTest("production database not present")
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:                       # pragma: no cover
            raise unittest.SkipTest("playwright is not installed")
        cls.tmp = Path(tempfile.mkdtemp(prefix="veil-"))
        # Registered at once so the directory is removed even if setUpClass fails later.
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.out = cls.tmp / "build"
        gp.build(cls.out, gp.PUBLIC_TITLE, TRACKED_DB,
                 snapshot=gp.snapshot_from_corpus(TRACKED_DB))
        class Quiet(SimpleHTTPRequestHandler):
            # One line per asset per viewport is several hundred lines of CI
            # output that says only that the server worked.
            def log_message(self, *args):
                pass

        handler = partial(Quiet, directory=str(cls.out))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever,
                                      daemon=True)
        cls.thread.start()
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @property
    def url(self) -> str:
        return "http://127.0.0.1:%d/index.html" % self.port
class TestTextOverTheVeilIsMeasuredAtItsGlyphs(VeilCase):
    """
    The measurement that nearly did not happen. Every run below sits on the
    navy band: the masthead, or the opening that continues it.
    """

    #: selector -> the floor it must clear. `.claim` and the title as published
    #: are display type and take the large-text floor; everything else takes
    #: body.
    RUNS = {".claim": AA_LARGE, ".home-dek": AA_BODY,
            ".home-search label": AA_BODY, ".home-open-note": AA_BODY,
            ".home-photo-label": AA_BODY, ".home-photo-credit p + p": AA_BODY,
            ".publication-status span:last-child": AA_BODY,
            ".nav-desktop>a": AA_BODY}

    #: Below this many differing pixels the mask did not find a glyph, which
    #: means the probe measured nothing and must not report a pass.
    MIN_GLYPH_PIXELS = 200

    def glyph_contrast(self, page, selector):
        """Worst contrast over the pixels this run's glyphs actually cover."""
        page.locator(selector).first.scroll_into_view_if_needed()
        info = page.evaluate(
            "(s) => { const e = document.querySelector(s); if (!e) return null;"
            " const r = e.getBoundingClientRect();"
            " const cs = getComputedStyle(e);"
            " return {color: cs.color, size: parseFloat(cs.fontSize),"
            "         weight: cs.fontWeight, x: r.x, y: r.y,"
            "         w: r.width, h: r.height}; }", selector)
        if not info or info["w"] < 1 or info["h"] < 1:
            return None
        clip = {"x": info["x"], "y": info["y"],
                "width": info["w"], "height": info["h"]}
        with_text = page.screenshot(clip=clip)
        page.add_style_tag(content="%s{color:transparent !important}" % selector)
        page.wait_for_timeout(80)
        without_text = page.screenshot(clip=clip)
        page.evaluate(
            "() => { const s = [...document.querySelectorAll('style')].pop();"
            " if (s) s.remove(); }")

        from PIL import Image
        import io
        a = Image.open(io.BytesIO(with_text)).convert("RGB")
        b = Image.open(io.BytesIO(without_text)).convert("RGB")
        self.assertEqual(a.size, b.size)
        fg = [int(v) for v in
              info["color"].replace("rgba(", "").replace("rgb(", "")
              .rstrip(")").split(",")[:3]]
        pa, pb = a.load(), b.load()
        worst, count = 99.0, 0
        for y in range(a.size[1]):
            for x in range(a.size[0]):
                p, q = pa[x, y], pb[x, y]
                # The glyph CORE, not its antialiased edge: an edge pixel is a
                # blend of ink and ground and is not required to clear AA.
                if (abs(p[0] - q[0]) + abs(p[1] - q[1])
                        + abs(p[2] - q[2])) <= 90:
                    continue
                count += 1
                ratio = contrast(fg, q)
                if ratio < worst:
                    worst = ratio
        return {"worst": worst, "pixels": count, "size": info["size"],
                "weight": info["weight"]}

    def test_every_text_run_over_the_veil_clears_its_floor_at_its_glyphs(self):
        # The gradient changes shape at 700px and between 701 and 1100px,
        # and the copy column moves against the photograph at every width, so
        # the sweep covers each band and its edges, not just phone and desktop.
        for width in WIDTHS:
            context = self.browser.new_context(
                viewport={"width": width, "height": 900},
                device_scale_factor=2)
            page = context.new_page()
            try:
                page.goto(self.url, wait_until="networkidle")
                page.evaluate(
                    "() => document.documentElement.classList.add('no-anim')")
                page.wait_for_timeout(120)
                for selector, floor in sorted(self.RUNS.items()):
                    if selector.startswith(".nav-desktop") and width <= 900: continue
                    result = self.glyph_contrast(page, selector)
                    with self.subTest(width=width, run=selector):
                        self.assertIsNotNone(
                            result, "%s did not render at %d"
                                    % (selector, width))
                        self.assertGreaterEqual(
                            result["pixels"], self.MIN_GLYPH_PIXELS,
                            "%s: only %d glyph pixels sampled — the mask found "
                            "no text, so this is not a measurement"
                            % (selector, result["pixels"]))
                        self.assertGreaterEqual(
                            result["worst"], floor,
                            "%s at %d measures %.2f:1 on its ground "
                            "(floor %.1f, %d glyph pixels)."
                            % (selector, width, result["worst"], floor,
                               result["pixels"]))
            finally:
                context.close()

    def test_the_title_search_is_in_the_first_screen_on_a_phone(self):
        """The photograph must not push the search off a phone's or tablet's
        first screen: the input and its button sit wholly inside the viewport."""
        for width, height in ((320, 568), (360, 640), (375, 667), (375, 812), (414, 736),
                              (768, 1024), (820, 1180),
                              (768, 800), (820, 800), (860, 768), (900, 800)):
            context = self.browser.new_context(viewport={"width": width, "height": height})
            page = context.new_page()
            try:
                page.goto(self.url, wait_until="networkidle")
                boxes = page.evaluate(
                    "() => ['#home-q', '.home-search button'].map(s => {"
                    " const r = document.querySelector(s).getBoundingClientRect();"
                    " return {sel: s, top: r.top, bottom: r.bottom}; })")
                for box in boxes:
                    with self.subTest(viewport=(width, height), control=box["sel"]):
                        self.assertGreaterEqual(box["top"], 0)
                        self.assertLessEqual(box["bottom"], height,
                                             "%s ends at %.1f in a %dpx-tall screen"
                                             % (box["sel"], box["bottom"], height))
            finally:
                context.close()

    def test_finder_layout_does_not_request_the_mutable_home_stylesheet(self):
        home = (self.out / "index.html").read_text(encoding="utf-8")
        self.assertIn("<style>" + CSS.read_text(encoding="utf-8") + "</style>", home)
        self.assertEqual((self.out / "home.css").read_bytes(), CSS.read_bytes())
        for width in (375, 1280):
            with self.subTest(width=width):
                with self.browser.new_page(
                    viewport={"width": width, "height": 900},
                    java_script_enabled=False,
                ) as page:
                    page.route("**/home.css", lambda route: route.fulfill(
                        content_type="text/css",
                        body=".home-finder{background:transparent;display:block}",
                    ))
                    page.goto(self.url)
                    finder = page.locator(".home-finder")
                    self.assertEqual(finder.evaluate("(el) => getComputedStyle(el).display"), "grid")
                    self.assertEqual(finder.evaluate("(el) => getComputedStyle(el).backgroundColor"),
                                     "rgb(243, 242, 236)")
                    self.assertNotIn("home.css", page.locator("link[rel=stylesheet]")
                                     .evaluate_all("(links) => links.map(link => link.getAttribute('href'))"))

    def test_search_focus_draws_the_rule_and_respects_reduced_motion(self):
        for preference, duration in (("no-preference", "0.24s"), ("reduce", "0s")):
            with self.subTest(preference=preference):
                with self.browser.new_page(reduced_motion=preference) as page:
                    page.goto(self.url)
                    field = page.locator("#home-q")
                    field.focus()
                    self.assertTrue(field.evaluate("(el) => el === document.activeElement"))
                    finder = page.locator(".home-finder")
                    rule = "(el) => getComputedStyle(el, '::after')"
                    self.assertEqual(finder.evaluate(rule + ".transitionDuration"), duration)
                    page.wait_for_function(
                        "() => getComputedStyle(document.querySelector('.home-finder'), '::after')"
                        ".transform === 'matrix(1, 0, 0, 1, 0, 0)'"
                    )
                    field.blur()
                    page.wait_for_function(
                        "() => getComputedStyle(document.querySelector('.home-finder'), '::after')"
                        ".transform === 'matrix(0, 0, 0, 1, 0, 0)'"
                    )

    #: The October 11 material art the restored homepage lays on the finder
    #: and the Briefs band (restored 2026-12-14): paper and navy textures and
    #: the chart-sounding band. Drawn by IPR, decorative, never a picture.
    MATERIAL = ("assets/material/chart-paper.png", "assets/material/navy-paper.png",
                "assets/material/chart-shelf.svg")

    def test_the_only_picture_is_the_credited_homepage_photograph(self):
        """One image, the stable homepage photograph (founder direction, 16
        November), its gradient its only overlay, its full credit beneath, and
        no record mark or record link in the opening. Every other background
        layer in the opening and the Briefs band is IPR's material art."""
        hero = gp.home_hero(REPO_ROOT)
        self.assertIsNotNone(hero, "the homepage photograph did not verify")
        context = self.browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        try:
            page.goto(self.url, wait_until="networkidle")
            found = page.evaluate(
                "() => ({"
                " layers: [...document.querySelectorAll("
                "'.masthead, .home-open, .home-open *, #analysis, #analysis *')]"
                ".map(e => ({name: e.className || e.tagName, bg: [null, '::before', '::after']"
                ".map(p => getComputedStyle(e, p).backgroundImage)"
                ".filter(b => b !== 'none')}))"
                ".filter(e => e.bg.length),"
                " images: [...document.querySelectorAll('.home-open img')]"
                ".map(i => ({src: i.getAttribute('src'), current: i.currentSrc,"
                " loaded: i.complete && i.naturalWidth > 0})),"
                " other: document.querySelectorAll("
                "'.home-open canvas, .home-open svg, .home-open video, .pacific-photo, "
                ".home-coast-band').length,"
                " marks: document.querySelectorAll('.home-open .evidence').length,"
                " records: document.querySelectorAll('.home-open a[href^=\"record/\"]').length,"
                " credit: (document.querySelector('#home-photo-credit') || {}).textContent || ''})")
            photo = [l for l in found["layers"] if l["name"] == "home-photo"]
            self.assertEqual(len(photo), 1, found["layers"])
            self.assertEqual(len(photo[0]["bg"]), 1)
            self.assertTrue(photo[0]["bg"][0].startswith("linear-gradient("), photo)
            self.assertNotIn("url(", photo[0]["bg"][0])
            import re as _re
            for layer in found["layers"]:
                if layer["name"] == "home-photo":
                    continue
                urls = _re.findall(r'url\("?([^")]+)"?\)', " ".join(layer["bg"]))
                self.assertTrue(urls, layer)
                for url in urls:
                    self.assertTrue(url.endswith(self.MATERIAL), (layer["name"], url))
            self.assertEqual(found["other"], 0)
            self.assertEqual(found["marks"], 0)
            self.assertEqual(found["records"], 0)
            self.assertEqual(len(found["images"]), 1, found["images"])
            image = found["images"][0]
            routes = [v["route"] for v in hero["variants"]]
            self.assertEqual(image["src"], hero["src"]["route"])
            self.assertTrue(any(image["current"].endswith(r) for r in routes), image["current"])
            self.assertTrue(image["loaded"])
            credit = " ".join(found["credit"].split())
            for part in ("Illustrative photograph, not a record.", hero["caption"],
                         hero["creator"], hero["license"], "Wikimedia Commons",
                         "Cropped and resized by IPR; IPR gradient overlaid.",
                         "Visual context, not evidence."):
                self.assertIn(" ".join(part.split()), credit)
        finally:
            context.close()

if __name__ == "__main__":
    unittest.main()
