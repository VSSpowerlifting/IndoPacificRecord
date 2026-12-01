"""Compare corpus text with rendered HTML the way the renderers escape it.

Production-corpus tests read real titles, summaries and URLs from the tracked
database and look for them in generated pages. The renderers escape that text
(Jinja/markupsafe writes ``'`` as ``&#39;``; ``html.escape`` writes
``&#x27;``; both write ``&`` as ``&amp;``). Comparing the raw database string
with page source therefore fails on the first legitimate record containing an
apostrophe, ampersand or quotation mark (Daily run 46567300056, ``afp:1458``,
"leadership's").

These helpers keep the check exactly as strict as an exact substring match:
the expected text must appear verbatim in one of the escaped forms the
renderers actually emit. ``assert_not_rendered`` is *stricter* than a raw
``assertNotIn``: a leaked string is caught in any of those forms, not only
when it happens to contain no escapable character.
"""
from __future__ import annotations

import html

from markupsafe import escape as _markup_escape


def rendered_forms(text: str) -> tuple[str, ...]:
    """Every form in which ``text`` can appear in IPR page source."""
    forms = [
        text,
        str(_markup_escape(text)),            # Jinja autoescape: &#39; &#34;
        html.escape(text, quote=True),        # &#x27; &quot;
        html.escape(text, quote=False),       # text nodes escaped without quotes
    ]
    seen: list[str] = []
    for form in forms:
        if form not in seen:
            seen.append(form)
    return tuple(seen)


def is_rendered(text: str, page: str) -> bool:
    return any(form in page for form in rendered_forms(text))


def assert_rendered(case, text: str, page: str, msg: str | None = None) -> None:
    """``case.assertIn`` that accepts the renderer's own escaping only."""
    if not is_rendered(text, page):
        case.fail(msg or "%r is not rendered in the page in any escaped form" % (text[:200],))


def assert_not_rendered(case, text: str, page: str, msg: str | None = None) -> None:
    """``case.assertNotIn`` over every escaped form the renderers emit."""
    for form in rendered_forms(text):
        if form in page:
            case.fail(msg or "%r unexpectedly rendered as %r" % (text[:200], form[:200]))
