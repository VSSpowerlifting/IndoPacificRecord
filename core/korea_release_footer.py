"""Closed-grammar extraction of the MND publisher contact block (pure, no I/O).

Korea MND press releases end with a 담당 부서 table of departments, role
labels (책임자/담당자), ranks, officials' names and telephone numbers. On
the real tracked corpus that table alone pushes some releases over the
drafter's paragraph bound, so a release would be held even though its
substantive text is short. This module recognises ONLY that table, through a
closed grammar, and returns ``None`` for anything it cannot classify
completely. A ``None`` keeps the caller's existing hold. Nothing here
rewrites, reflows or drops source text: body and footer are disjoint
``(original_1based_index, exact_line)`` lists that re-merge to the input.

Grammar (finalised against the tracked originals):

* the block starts at an exact ``담당 부서`` / ``담당부서`` line;
* the block is a run of contiguous segments, each of 1-6 non-phone lines
  followed by 1-2 telephone lines such as ``(02-748-5300)`` or
  ``(02)-748-5400``;
* every non-phone line is the anchor, a role label (책임자/담당자) or a short
  label (<=25 characters of Hangul, Latin, digits, spaces, ``()``, ``·``,
  ``/`` and CJK ideographs such as ``代``) that is not phrased as a sentence;
* every segment contains a name-shaped line (2-4 Hangul syllables, optionally
  single-space separated) and the block contains a role label;
* after the last telephone line comes the end of the text or an
  attachment/page marker line (붙임, 참고, or a bare page number). Everything
  from that marker on stays in the body that the model receives.
"""
from __future__ import annotations

import re

RULE_ID = "kr-mnd-contact-block/1"
MAX_SEGMENT_LABELS = 6
MAX_SEGMENT_PHONES = 2

ANCHOR = re.compile(r"담당 ?부서\Z")
ROLE = re.compile(r"(?:책임자|담당자)\Z")
PHONE = re.compile(
    r"(?:\(0\d{1,2}-\d{3,4}-\d{4}\)|\(0\d{1,2}\)-\d{3,4}-\d{4})\Z")
LABEL = re.compile(r"[가-힣A-Za-z0-9 ()·/一-鿿]{1,25}\Z")
NAME = re.compile(r"[가-힣](?: ?[가-힣]){1,3}\Z")
# A declarative/polite sentence ending is prose, not a table label.
SENTENCE_END = re.compile(r"[다요]\Z")
MARKER = re.compile(r"(?:붙\s*임|참\s*고)")
PAGE_NUMBER = re.compile(r"-?\s*\d{1,3}\s*(?:[-/]\s*\d{1,3}\s*)?-?\Z")


def _phone(line):
    return PHONE.fullmatch(line.strip()) is not None


def _anchor(line):
    return ANCHOR.fullmatch(line.strip()) is not None


def _label_kind(line):
    """Return 'anchor', 'role', 'name', 'label' or None (unclassified)."""
    text = line.strip()
    if ANCHOR.fullmatch(text):
        return "anchor"
    if ROLE.fullmatch(text):
        return "role"
    if not text or LABEL.fullmatch(text) is None:
        return None
    if SENTENCE_END.search(text.replace(" ", "")):
        return None
    if NAME.fullmatch(text):
        return "name"
    return "label"


def _marker(line):
    text = line.strip()
    return (MARKER.match(text) is not None
            or PAGE_NUMBER.fullmatch(text) is not None)


def _segment(lines, start):
    """Parse one segment at ``start``; return (end, kinds) or None."""
    kinds, i, n = [], start, len(lines)
    while i < n and not _phone(lines[i]):
        if len(kinds) == MAX_SEGMENT_LABELS:
            return None
        kind = _label_kind(lines[i])
        if kind is None:
            return None
        kinds.append(kind)
        i += 1
    if not kinds or i >= n:
        return None
    phones = 0
    while i < n and _phone(lines[i]) and phones < MAX_SEGMENT_PHONES:
        phones += 1
        i += 1
    if i < n and _phone(lines[i]):
        return None
    if "name" not in kinds:
        return None
    return i, kinds


def split_contact_block(paragraphs, *, max_body=50):
    """Return ``(body, footer, RULE_ID)`` or ``None``.

    ``paragraphs`` are the exact nonblank lines of the original. ``body`` and
    ``footer`` are lists of ``(original_1based_index, exact_line)``. Any
    unclassified line, a second block, prose after the block, a missing
    anchor/phone/role, or a body still longer than ``max_body`` lines returns
    ``None`` so that the caller keeps its hold.
    """
    if type(paragraphs) is not list or not all(
            type(p) is str for p in paragraphs):
        return None
    anchors = [i for i, line in enumerate(paragraphs) if _anchor(line)]
    if not anchors or anchors[0] == 0:
        return None
    start = i = anchors[0]
    kinds = []
    while True:
        parsed = _segment(paragraphs, i)
        if parsed is None:
            return None
        i, segment_kinds = parsed
        kinds.extend(segment_kinds)
        if i == len(paragraphs) or _marker(paragraphs[i]):
            break
        # Otherwise the block must continue with another full segment; a
        # failed parse (e.g. body prose after the table) returns None above.
    end = i
    if kinds[0] != "anchor" or "role" not in kinds:
        return None
    # Exactly one contiguous removed span: no anchor may remain in the body.
    if any(a < start or a >= end for a in anchors):
        return None
    body = [(k + 1, line) for k, line in enumerate(paragraphs)
            if not start <= k < end]
    footer = [(k + 1, paragraphs[k]) for k in range(start, end)]
    merged = sorted(body + footer)
    if ([line for _, line in merged] != paragraphs
            or not 1 <= len(body) <= max_body):
        return None
    return body, footer, RULE_ID
