"""The corpus-text helpers stay exactly as strict as a substring match."""
from __future__ import annotations

import html
import unittest

from jinja2 import Environment

from tests.rendered_text import assert_not_rendered, assert_rendered, is_rendered

HOSTILE = (
    "led AFP leadership's participation",          # Daily run 46567300056, afp:1458
    'the "Defense of Northern Luzon" phase',
    "R&D and procurement <review>",
    "Bộ Quốc phòng — Đại tướng Phan Văn Giang",
    "国防部新闻发言人",
    "’curly’ “quotes” & a trailing apostrophe'",
)


class RenderedText(unittest.TestCase):
    def test_jinja_and_html_escape_output_are_both_recognised(self):
        env = Environment(autoescape=True)
        for text in HOSTILE:
            with self.subTest(text=text):
                jinja_page = env.from_string("<p>{{ t }}</p>").render(t=text)
                attr_page = '<a title="%s">x</a>' % html.escape(text, quote=True)
                for page in (jinja_page, attr_page):
                    assert_rendered(self, text, page)
                    with self.assertRaises(AssertionError):
                        assert_not_rendered(self, text, page)

    def test_absent_or_altered_text_still_fails(self):
        for text in HOSTILE:
            with self.subTest(text=text):
                page = "<p>%s</p>" % html.escape(text[:-3] + "zzz")
                self.assertFalse(is_rendered(text, page))
                with self.assertRaises(AssertionError):
                    assert_rendered(self, text, page)
                assert_not_rendered(self, text, page)

    def test_page_is_never_unescaped_before_matching(self):
        # "&amp;" as literal text must not match a page that only decodes to it.
        self.assertFalse(is_rendered("&amp;", "<p>&</p>"))
        self.assertTrue(is_rendered("&amp;", "<p>&amp;amp;</p>"))


if __name__ == "__main__":
    unittest.main()
