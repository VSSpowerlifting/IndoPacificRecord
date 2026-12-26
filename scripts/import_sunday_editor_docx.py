"""Turn Dylan's edited Word manuscript into an offline review-only TXT candidate.

Only human-editable article paragraphs are taken from Word. Every original
record/source citation line, editorial question, header and appendix is copied
from the unmodified original and checked by validate_return. No publication,
mail, model, source rights approval, or repository writes are performed.

A returned file holding anything that would be silently dropped or wrongly kept
(see _refuse_uncarried) is refused whole. Marks that only change how words look
(see _not_carried) do not stop it; they are listed for whoever runs the import.
The rules for reading Word content are those of scripts.import_brief_manuscript.
"""
from __future__ import annotations

import argparse
from io import BytesIO
import os
from pathlib import Path
import re
import unicodedata
from urllib.parse import unquote
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from docx import Document

from scripts.import_brief_manuscript import (
    CHARACTERS, COMMENTS, FORMAT_CHANGES, REVISIONS, W, _Paragraph, _main_part,
    _name, _object, _opening, _paragraph_chain, _plain_text, _read_notes, _read_styles,
    _setting,
)
from scripts.sunday_editor_docx import render_editor_docx
from scripts.sunday_editor_readable import (
    BEGIN, APPENDIX, ARTICLE_HEADINGS, ARTICLE_KEY, HEADINGS, PROSE_TITLES,
    editable_sections, is_article_layout,
)
from scripts.validate_editorial_return import (
    ReturnValidationError, _sections, _split, validate_return,
)

MAX_DOCX_BYTES = 3_000_000
NO_COPY_MARKERS = (
    "SOURCE RECORD IDS:", "EXTERNAL SOURCE IDS:",
    "=== SOURCE APPENDIX", "=== EDITABLE MANUSCRIPT",
    "END OF UNAPPROVED WORKSHEET",
)
SOURCE_HEADING = "Source links for context"
UNKNOWN_HEADING = ("unknown or altered Word section heading: change the headings back to "
                   "the way they were in the draft you were sent")
INVALID_DOCX = ("Word return is not a valid DOCX: open it in Word and save it again as "
                "\"Word Document (.docx)\"")
# A returned draft keeps reading hyphens as it did before: an ordinary hyphen,
# and nothing for an optional one.
RETURN_CHARACTERS = {**CHARACTERS, "noBreakHyphen": "-", "softHyphen": ""}
MOVE_MARKS = {W + "move" + way + "Range" + end
              for way in ("From", "To") for end in ("Start", "End")}
# What the editor should do, by the start of the shared reader's description.
REMEDIES = (
    ("struck-through text", "delete those words, or remove the strikethrough"),
    ("hidden text", "delete it, or turn off Hidden in the Font settings"),
    ("raised text", None),      # the shared description already says what to do
    ("lowered text", None),
    ("a footnote", "put what it says in the text or in your email, then delete the note"),
    ("an endnote", "put what it says in the text or in your email, then delete the note"),
)
# Complaints about how words look, which "undo the change" already covers.
# So many words in a row shared with the source list are taken to come from it.
COPIED_WORDS = 5
LOOKS = ("struck-through text", "hidden text", "raised text", "lowered text")
OTHER_REMEDY = "type any words it held as ordinary text or put them in your email, then delete it"
# Things Word holds as objects, by the shared reader's name for them.
OBJECT_REMEDIES = (
    ("a table", "a table: type its words as ordinary paragraphs, then delete the table"),
    ("a text box", "a text box: type its words as ordinary paragraphs, then delete it"),
    ("a picture or drawing",
     "a picture or drawing: copy it into your email if you want it seen, type any words "
     "it holds as ordinary text, then delete it"),
    ("an equation", "an equation: write it out in ordinary words, then delete it"),
    ("an embedded object", "a file or chart placed inside the document: if you want it "
                           "seen, attach a second copy of this Word file that still holds it "
                           "to your email, then delete it here"),
    ("an embedded document", "another document placed inside this one: type any "
                             "words you want kept as ordinary text, then delete it"),
    ("a content control", "text held in a special Word box (such as a form box or an "
                          "automatic list): type its words as ordinary paragraphs, then "
                          "delete the box [technical name: content control]"),
)
PAGE_FIELDS = {"PAGE", "NUMPAGES", "SECTIONPAGES"}
PAGE_REMEDY = "a page number that was added: delete the page number"
# What Word's AutoCorrect makes of typed arrows and smileys (Wingdings codes).
AUTOCORRECTED = {
    0xF0E0: ("arrow", "->"), 0xF0DF: ("arrow", "<-"), 0xF0E8: ("arrow", "=>"),
    0xF0E7: ("arrow", "<="), 0xF0F3: ("arrow", "<=>"),
    0xF04A: ("smiley", ":)"), 0xF04B: ("smiley", ":|"), 0xF04C: ("smiley", ":("),
}


def _symbol(element):
    """Name an emoji or symbol and quote it when it can be read; else None."""
    for inner in element.iter():
        kind = _name(inner)
        if kind not in ("sym", "symEx"):
            continue
        given = {key.rsplit("}", 1)[-1]: value for key, value in inner.attrib.items()}
        try:
            code = int(given.get("char", ""), 16)
            character = chr(code)
        except (ValueError, OverflowError):
            code, character = None, ""
        font = given.get("font", "")
        tag = "[technical name: symbol %s %s]" % (font, given.get("char", ""))
        if kind == "sym" and font == "Wingdings" and code in AUTOCORRECTED:
            what, typed = AUTOCORRECTED[code]
            return ("%s that Word made automatically from %r: delete it and write what you "
                    "mean in words %s" % (
                        "an arrow" if what == "arrow" else "a smiley", typed, tag))
        readable = character and unicodedata.category(character)[0] in "LNPS"
        if kind == "symEx" and readable:
            return "an emoji or smiley (%r): delete it %s" % (character, tag)
        return ("a special symbol%s: delete it and write it in words %s"
                % (" (%r)" % character if readable else "", tag))
    words = _plain_text(element).strip()
    if words and len(words) <= 16 and any(unicodedata.category(c) == "So" for c in words):
        return "an emoji or smiley (%r): delete it [technical name: %s]" % (words, _name(element))
    return None


def _holds_page_number(element):
    """Whether the element is, or boxes, a page number Word fills in."""
    for inner in element.iter():
        code = (inner.text if _name(inner) == "instrText"
                else inner.get(W + "instr") if _name(inner) == "fldSimple" else None)
        words = (code or "").split()
        if words and words[0].upper() in PAGE_FIELDS:
            return True
    return False


def _page_wording(words):
    """Whether these words are only what goes around a page number, as in "Page 1 of 9"."""
    return re.fullmatch(r"(?:page|of|[\s\d/|.\u2013\u2014-])*", words, re.I) is not None


def _explain(problem, element=None):
    """One problem in ordinary words, with the one thing to do about it."""
    if element is not None:
        symbol = _symbol(element)
        if symbol and (problem.startswith("a special symbol")
                       or problem.startswith("a Word element")):
            return symbol
        # A box holding other words is named as a box, so they are not lost.
        if _holds_page_number(element) and _page_wording(_typed_words(element)):
            return PAGE_REMEDY + " [technical name: Word field PAGE]"
    for start, text in OBJECT_REMEDIES:
        if problem.startswith(start):
            # The shared name of a text box already quotes its words.
            return text.replace(start, problem, 1) if start == "a text box" else text
    if problem.startswith("a Word field"):
        found = re.match(r"a Word field \(([^\s)]+)", problem)
        name = found[1].upper() if found else ""
        technical = " [technical name: Word field%s]" % (" " + name if name else "")
        if name in PAGE_FIELDS:
            return PAGE_REMEDY + technical
        return ("text that Word fills in by itself, such as a date, cross-reference or "
                "citation: type the words yourself, then delete it" + technical)
    if problem.startswith("a Word element"):
        return ("something Word added that cannot be read: type any words it held as "
                "ordinary text, then delete it [technical name: %s]"
                % (_name(element) if element is not None else "unknown"))
    if problem.startswith("a link whose address"):
        return problem.replace("a link whose address is missing from the file",
                               "a link with no web address behind it") + ": remove the link"
    advice = next((text for start, text in REMEDIES if problem.startswith(start)), OTHER_REMEDY)
    return problem if advice is None else problem + ": " + advice


def _explained(paragraph):
    """A paragraph's problems, explained; one line only for all its fields."""
    found, fields = [], []
    for position, problem in enumerate(paragraph.problems):
        if problem == "hidden text ('')":
            continue        # nothing the editor could see or delete
        text = _explain(problem, paragraph.unread.get(position))
        if problem.startswith("a Word field"):
            fields.append(text)
        else:
            found.append((problem, text))
    if fields:          # the one that names a page number says the most
        best = next((t for t in fields if t.startswith(PAGE_REMEDY)), fields[0])
        found.append(("a Word field", best))
    return found


def _typed_words(element):
    """A paragraph's words without the ones Word filled in from a field."""
    words, depth = [], 0

    def walk(parent):
        nonlocal depth
        for child in parent:
            name = _name(child)
            if name == "fldSimple":
                continue
            if name == "fldChar":
                mark = child.get(W + "fldCharType")
                depth += 1 if mark == "begin" else -1 if mark == "end" else 0
            elif name == "t" and depth <= 0:
                words.append(child.text or "")
            else:
                walk(child)

    walk(element)
    return " ".join("".join(words).split())


class _Draft:
    """What one DOCX holds, read with the manuscript importer's Word rules."""

    def __init__(self, word_bytes):
        if not isinstance(word_bytes, bytes) or not word_bytes or len(word_bytes) > MAX_DOCX_BYTES:
            raise ReturnValidationError(
                "Word return must be nonempty and at most 3 MB: delete any pictures and "
                "save the file again")
        try:
            with ZipFile(BytesIO(word_bytes)) as archive:
                entries = archive.infolist()
                if (len(entries) > 200 or sum(item.file_size for item in entries) > 30_000_000
                        or "word/document.xml" not in archive.namelist()):
                    raise ReturnValidationError("Word return exceeds safe XML extraction limits")
                main_part = _main_part(archive)
                self.root = ET.fromstring(archive.read(main_part))
                links = self._links(archive, main_part)
                notes, styles = _read_notes(archive), _read_styles(archive)
                margins = [(part, ET.fromstring(archive.read(part)), self._links(archive, part))
                           for part in sorted(archive.namelist())
                           if re.fullmatch(r"word/(header|footer)\d*\.xml", part)]
            self.document = Document(BytesIO(word_bytes))
        except (BadZipFile, KeyError, ET.ParseError) as exc:
            raise ReturnValidationError(INVALID_DOCX) from exc
        except ValueError as exc:       # the shared reader's own plain message
            raise ReturnValidationError(str(exc)) from exc
        body = self.root.find(W + "body")
        if body is None:
            raise ReturnValidationError(INVALID_DOCX)
        for parent in list(self.root.iter()):
            for child in [c for c in parent if c.tag in MOVE_MARKS]:
                parent.remove(child)

        def read(element, targets):
            return _Paragraph(element, targets, notes, styles, RETURN_CHARACTERS)

        self.paragraphs, self.others = [], []   # others: (paragraphs before it, element)
        for block in body:
            if block.tag == W + "p":
                self.paragraphs.append((block, read(block, links)))
            elif _name(block) not in COMMENTS | REVISIONS | {
                    "sectPr", "bookmarkStart", "bookmarkEnd", "proofErr",
                    "permStart", "permEnd"}:
                self.others.append((len(self.paragraphs), block))
        # python-docx lists the same body paragraphs in the same order.
        self.text = [paragraph.text for _, paragraph in self.paragraphs]
        self.styles = styles
        self.margins = []
        self.margin_roots = [(re.search("header|footer", part)[0], root)
                             for part, root, _ in margins]
        for part, root, targets in margins:
            # Paragraphs inside a text box belong to the box, which is reported itself.
            nested = {inner for outer in root.iter(W + "p")
                      for inner in outer.iter(W + "p") if inner is not outer}
            self.margins += [(re.search("header|footer", part)[0], element,
                              read(element, targets))
                             for element in root.iter(W + "p") if element not in nested]

    @staticmethod
    def _links(archive, part):
        folder, name = part.split("/")
        rels = "%s/_rels/%s.rels" % (folder, name)
        if rels not in archive.namelist():
            return {}
        return {r.get("Id"): r.get("Target", "") for r in ET.fromstring(archive.read(rels))
                if r.get("Type", "").endswith("/hyperlink")}

    def outside(self):
        """Indices of paragraphs the manuscript reader never takes words from."""
        styles = [p.style.name for p in self.document.paragraphs]
        start = styles.index("Title") if "Title" in styles else 0
        end = self.source_heading()
        end = len(styles) if end is None else end
        return {*range(start), *range(end + 1, len(styles))}

    def source_heading(self):
        """Index of the heading over the source list, or None."""
        return next((n for n, p in enumerate(self.document.paragraphs)
                     if p.style.name.startswith("Heading")
                     and self.text[n].strip() == SOURCE_HEADING), None)

    def linked(self):
        """(paragraph index, words, address) for every web link."""
        for index, (_, paragraph) in enumerate(self.paragraphs):
            for words, url in paragraph.runs:
                if url is not None:
                    yield index, words, url

    def after(self, count):
        """Where something sits that follows the first ``count`` paragraphs."""
        for before in range(min(count, len(self.text)) - 1, -1, -1):
            if self.text[before].strip():
                return "just after the paragraph beginning %r" % _opening(self.text[before])
        return "at the top of the document"

    def where(self, index):
        if 0 <= index < len(self.text) and self.text[index].strip():
            return "in the paragraph beginning %r" % _opening(self.text[index])
        return self.after(index)


def _address(url):
    """A web address for comparison: capitals matter only after the host."""
    address = unquote(url).strip().rstrip("/")
    return re.sub(r"^([A-Za-z][A-Za-z0-9+.-]*:)(//(?:[^/?#@]*@)?[^/?#]*)?",
                  lambda found: found[1].lower() + _lower_host(found[2] or ""), address)


def _lower_host(authority):
    user, at, host = authority.rpartition("@")
    return user + at + host.lower()


def _shows_address(words, url):
    """Whether the linked words are the address itself, so plain text loses nothing."""
    target = _address(url)
    return any(_address(prefix + words.strip()) == target
               for prefix in ("", "http://", "https://", "mailto:"))


def _flat(text):
    return " ".join(text.split())


def _shared_spans(line, text):
    """The passages of ``COPIED_WORDS`` whole words or more that ``text`` shares with ``line``.

    Whole words, so that a full stop the editor typed is never taken for the list's.
    """
    words, done = line.split(), 0
    for at in range(len(words) - COPIED_WORDS + 1):
        passage = None
        for end in range(at + COPIED_WORDS, len(words) + 1):
            run = " ".join(words[at:end])
            # The last word may have lost the punctuation after it.
            found = [r for r in (run, run.rstrip(".,;:"))
                     if re.search(re.escape(r) + r"(?!\w)", text)]
            if not found:
                break
            passage, last = found[0], end
        if passage and last > done:
            done = last
            yield passage


def _source_list_finder(rendered):
    """Return a search for source-list text, or None when the draft has no list."""
    heading = rendered.source_heading()
    if heading is None:
        return None
    article = [_flat(text) for text in rendered.text[:heading]]
    listed = [_flat(text) for text in rendered.text[heading + 1:] if text.strip()]
    pairs = {(index > heading, words.strip(), _address(url))
             for index, words, url in rendered.linked()}
    links = {pair[1:] for pair in pairs if pair[0] and (False, *pair[1:]) not in pairs}

    def find(paragraph):
        """(lines and passages, linked words) of the source list in this paragraph."""
        text = _flat(paragraph.text)
        if text in listed and text not in article:
            return [text], []
        spans = [span for line in listed for span in _shared_spans(line, text)
                 if not any(span in sent for sent in article)]
        linked = [words.strip() for words, url in paragraph.runs
                  if url and (words.strip(), _address(url)) in links]
        return sorted(dict.fromkeys(spans), key=text.find), list(dict.fromkeys(linked))
    return find


def _lost_source_heading(returned, rendered):
    """The source list would be read as article text if its heading is gone."""
    find = _source_list_finder(rendered)
    if find is None or returned.source_heading() is not None:
        return None
    hits = [(index, find(paragraph)[0]) for index, (_, paragraph) in enumerate(returned.paragraphs)
            if paragraph.text.strip()]
    if not any(spans for _, spans in hits):
        return None
    # The list is where its longest passage is, not where a phrase of it is echoed.
    at = max(range(len(hits)), key=lambda n: max(map(len, hits[n][1]), default=0))
    while at and hits[at - 1][1]:
        at -= 1
    index, spans = hits[at]
    text = _flat(returned.text[index])
    found = spans[0]
    steps = [
        "copy that heading line from the draft you were sent and paste it on a line of its "
        "own directly under the last line of the article. Keep its look (Word style "
        "Heading 2). The whole source list must be below it; the list includes the words "
        "%r. If you wrote those words yourself, reword them instead" % _opening(found),
        "put anything you typed in the list in your email",
        "if the old heading, or part of it, is still there, move any words you added to it "
        "into your email, then delete the heading words and keep the rest of the line"]
    if not text.startswith((found, SOURCE_HEADING)):
        steps.insert(0, "the line that begins %r holds words from the source list, near %r. If "
                        "it also holds words of the article, click just after the last of "
                        "those and press Enter, so that the list starts a new line"
                     % (_opening(text), _opening(found)))
    return index, (
        "the heading %r was deleted or changed, so the source list under it would be read "
        "as part of the article:" % SOURCE_HEADING
        + "".join("\n      %d. %s" % step for step in enumerate(steps, 1)))


def _list_text_in_article(returned, rendered):
    """Anything of the source list, or its heading, above the heading itself."""
    find = _source_list_finder(rendered)
    if find is None:
        return
    own = any(SOURCE_HEADING in _flat(text)
              for text in rendered.text[:rendered.source_heading()])
    # Without a heading the whole document is read as the article.
    for index, (_, paragraph) in enumerate(returned.paragraphs[:returned.source_heading()]):
        text = _flat(paragraph.text)
        if not own and (SOURCE_HEADING in text or text.lower() == SOURCE_HEADING.lower()):
            yield index, (
                "the words %r are still in the article: move any words you added to them into "
                "your email, then delete the heading words and keep the rest of the line. If "
                "this is your own sentence, reword it (%s)"
                % (SOURCE_HEADING, returned.where(index)))
        passages, linked = find(paragraph)
        if passages or linked:
            # Quoted in full: the editor deletes what is quoted here and no more.
            yield index, (
                "these words come from the source list, which is not part of the article: %s. "
                "Delete the words you did not write, with anything beside them that is not "
                "your article, and put what you want to say about that source in your email. "
                "Keep your own words and punctuation, and reword them if they are refused "
                "again%s (%s)"
                % (" and ".join("%r" % words for words in passages + linked),
                   ". To cite a source in the article, type its name without the link"
                   if linked else "", returned.where(index)))


def _refuse_uncarried(returned, rendered):
    """Refuse, all at once, whatever plain text would drop or wrongly keep.

    ``rendered`` is the draft as sent: its own links, labels and footer are
    expected, and everything else of those kinds came from the editor. The list
    runs from the top of the document to the bottom.
    """
    problems = []       # ((part of the page, paragraph position), message)

    def add(position, message, part=1):
        problems.append(((part, position), message))

    marks = {_name(e) for root in [returned.root, *(r for _, r in returned.margin_roots)]
             for e in root.iter()}
    for found, what in (
            (REVISIONS | FORMAT_CHANGES,
             "Word tracked changes must be accepted or rejected before the file can be read: "
             "reject any change you do not want, then choose Review > Accept All (this keeps "
             "your edits) and turn off Track Changes"),
            (COMMENTS, "comments are not read: put anything you want to say in your email, "
                       "then delete each comment")):
        if marks & found:
            tags = {W + name for name in found}
            at = [n for n, (element, _) in enumerate(returned.paragraphs)
                  if any(e.tag in tags for e in element.iter())]
            edges = [kind for kind, root in returned.margin_roots
                     if any(e.tag in tags for e in root.iter())]
            places = [returned.where(n) for n in at] + [
                "in the page " + kind for kind in dict.fromkeys(edges)]
            part = 1 if at or not edges else 0 if "header" in edges else 2
            add(at[0] if at else 0, what + "".join("\n      " + p for p in places), part)

    # A tracked change alters the words as read; accepting or rejecting it, asked
    # for above, comes first, so the same spot is not reported a second way.
    tracked = {W + name for name in REVISIONS}
    lost = None if marks & REVISIONS else _lost_source_heading(returned, rendered)
    if lost:
        add(*lost)
    elif not marks & REVISIONS:
        for problem in _list_text_in_article(returned, rendered):
            add(*problem)

    kept = {_flat(rendered.text[n]) for n in rendered.outside()}
    added = {n for n in returned.outside()
             if returned.text[n].strip() and _flat(returned.text[n]) not in kept
             and not any(e.tag in tracked for e in returned.paragraphs[n][0].iter())}
    for index in sorted(added):
        add(index, "words added or changed above the title or under %r are not read: move "
                   "the words into the article or your email, or undo the change (%s)"
                   % (SOURCE_HEADING, returned.where(index)))

    outside = returned.outside()
    for index, (_, paragraph) in enumerate(returned.paragraphs):
        for problem, message in _explained(paragraph):
            if not (index in added and problem.startswith(LOOKS)):
                add(index, "%s (%s)" % (message, returned.where(index)))
    for before, block in returned.others:
        words = _opening(_plain_text(block))
        add(before - 0.5, "%s (%s%s)" % (
            _explain(_object(block), block), returned.after(before),
            "; it reads %r" % words if words else ""))

    sent = {(words.strip(), _address(url)) for _, words, url in rendered.linked()}
    for index, words, url in returned.linked():
        if index in added:
            continue        # already covered by the words around it
        if (words.strip(), _address(url)) not in sent and not _shows_address(words, url):
            action = ("undo the change, and if you want the new address used, put it in your "
                      "email" if index in outside
                      else "remove the link, and put the web address in your email or type it "
                           "as plain text")
            add(index, "a new or changed link on %r to %s, whose address would be lost: %s (%s)"
                % (_opening(words), url, action, returned.where(index)))

    kept = {_flat(paragraph.text) for _, _, paragraph in rendered.margins}
    for kind, element, paragraph in returned.margins:
        part = 0 if kind == "header" else 2
        found = _explained(paragraph)
        words = _flat(paragraph.text)
        if any(problem == "a Word field" for problem, _ in found):
            words = _typed_words(element)   # a page number is not typed words
        changed = bool(words) and words not in kept
        if _holds_page_number(element) and _page_wording(words):
            changed = False     # "Page of" goes with the page number reported above
        if any(e.tag in tracked for e in element.iter()):
            changed = False     # reported above as a tracked change
        for problem, message in found:
            if not (changed and problem.startswith(LOOKS)):
                add(0, "%s (in the page %s)" % (message, kind), part)
        if changed:
            add(0, "words added or changed in the page %s are not read: move the words into "
                   "the article or your email, or undo the change (%r)" % (kind, _opening(words)), part)

    if problems:
        ordered = [message for _, message in sorted(problems, key=lambda item: item[0])]
        raise ReturnValidationError(
            "nothing was imported. The returned Word file has content that would be lost or "
            "wrongly kept:\n  - " + "\n  - ".join(dict.fromkeys(ordered)))


def _not_carried(returned):
    """Marks that plain text flattens: reported so a marked passage is seen, not refused."""
    lines = []
    for index, (element, paragraph) in enumerate(returned.paragraphs):
        if not paragraph.text.strip():
            continue
        layout = element.findall(W + "pPr") + _paragraph_chain(returned.styles, element, "pPr")
        numbering = _setting(layout, "numPr")
        number = None if numbering is None else numbering.find(W + "numId")
        # Some editors write highlighting as background shading.
        shaded = any(shade.get(W + "fill", "auto").lower() not in ("auto", "ffffff")
                     for shade in element.findall(".//" + W + "r/" + W + "rPr/" + W + "shd"))
        for marked, what in (
                (paragraph.highlighted or shaded, "highlighting"),
                (number is not None and number.get(W + "val") != "0",
                 "list numbering or bullets"),
                (paragraph.capitals, "all-capitals formatting")):
            if marked:
                lines.append("not carried: %s %s" % (what, returned.where(index)))
    return lines


def _missing(expected, result, early=None):
    """Say which headings are gone, since a lost Word style looks unchanged on the page.

    ``early`` is a line in a heading style found where the subtitle was due.
    """
    names = {"WORKING TITLE": "the title", "DEK": "the subtitle", ARTICLE_KEY: "the article"}
    gone = [names.get(key) or repr(PROSE_TITLES.get(key, key))
            for key in expected if key not in result and not (early and key == ARTICLE_KEY)]
    return ("Word manuscript headings missing or reordered: put the title, subtitle and "
            "headings back in the order of the draft you were sent, each in the Word style it "
            "had there (Title, Subtitle, or Heading)"
            + ("; not found: " + ", ".join(gone) if gone else "")
            + ("" if not early else
               "; this line has a heading style and comes before the subtitle: %r. If you "
               "added it, move it into the article or your email" % _opening(early)
               if "DEK" in result else
               "; the subtitle goes on the line directly under the title, in the Word style "
               "Subtitle"))


def _word_sections(draft, article=False):
    expected = (list(ARTICLE_HEADINGS) if article
                else ["WORKING TITLE", "DEK", *list(HEADINGS[2:])])
    inverse = {label: key for key, label in PROSE_TITLES.items()}
    result = {}
    current = None
    ended = False
    for paragraph, text in zip(draft.document.paragraphs, draft.text):
        style = paragraph.style.name
        value = text.strip()
        if not value:
            continue        # Enter beside a heading leaves an empty line in its style
        if style == "Title":
            key = "WORKING TITLE"
        elif style == "Subtitle":
            key = "DEK"
        elif style.startswith("Heading"):
            if value == SOURCE_HEADING:
                ended = True
                current = None
                continue
            if ended:
                continue        # below that heading nothing is read, whatever its style
            if article:
                # Subheads are free text inside the one ARTICLE section; the
                # title and dek must come first.
                if "DEK" not in result:
                    styles = {p.style.name for p in draft.document.paragraphs if p.text.strip()}
                    found = {key for key, name in (("WORKING TITLE", "Title"), ("DEK", "Subtitle"))
                             if name in styles}
                    raise ReturnValidationError(_missing(expected, found, early=value))
                if current != ARTICLE_KEY:
                    current = ARTICLE_KEY
                    result.setdefault(ARTICLE_KEY, [])
                result[ARTICLE_KEY].append("**" + value.replace("*", "") + "**")
                continue
            key = inverse.get(value)
            if key is None:
                raise ReturnValidationError(
                    "%s (%r)" % (UNKNOWN_HEADING, _opening(value)))
        else:
            key = None
        if key is not None:
            if key in ("WORKING TITLE", "DEK") and list(result)[-1:] == [key]:
                raise ReturnValidationError(
                    "the %s is on more than one line (the second begins %r): join the lines "
                    "into one. If the second line belongs to the article, move it below the "
                    "%s and set its Word style to Normal. If it is a note or another choice, "
                    "put it in your email and delete it here"
                    % ("title" if key == "WORKING TITLE" else "subtitle", _opening(value),
                       "subtitle" if article else "first heading"))
            if ended or key in result:
                raise ReturnValidationError(
                    "duplicate or misplaced Word manuscript heading: keep each heading once, "
                    "where it was in the draft you were sent (%r)" % _opening(value))
            if key == "DEK" and len(result.get("WORKING TITLE", ())) > 1:
                raise ReturnValidationError(
                    "a line was added between the title and the subtitle (%r): move it into "
                    "the article or your email" % _opening(result["WORKING TITLE"][1]))
            result[key] = []
            current = key
            if value not in (PROSE_TITLES.get(key), SOURCE_HEADING):
                if key in ("WORKING TITLE", "DEK"):
                    result[key].append(value)
            continue
        if article and not ended and current == "DEK":
            # The first body paragraph after the dek opens the single ARTICLE.
            current = ARTICLE_KEY
            result[ARTICLE_KEY] = []
        if not ended and current:
            result[current].append(value)

    if list(result) != expected:
        raise ReturnValidationError(_missing(expected, result))
    completed = {}
    for key, paragraphs in result.items():
        text = "\n\n".join(paragraphs).strip()
        if not text or any(marker in text for marker in NO_COPY_MARKERS):
            raise ReturnValidationError(
                "Word manuscript is empty or contains protected source markers: undo the "
                "change that emptied a section or added a source ID line")
        completed[key] = text
    return completed


def reconstruct_return(original, edited_word):
    """Return candidate TXT and mechanical receipt; NEVER call publish/send."""
    article = is_article_layout(editable_sections(original))
    returned = _Draft(edited_word)
    rendered = _Draft(render_editor_docx(original))
    _refuse_uncarried(returned, rendered)
    new_text = _word_sections(returned, article)
    marked = _not_carried(returned)
    # The DOCX projection normalizes line wrapping and Markdown emphasis.
    # Such presentation changes are NOT Dylan's edits. Compare against the
    # generated Word baseline, rather than the differently formatted TXT.
    if new_text == _word_sections(rendered, article):
        raise ReturnValidationError("\n".join(
            ["no edits or editorial notes detected in Word return: check that this is the "
             "edited file", *marked]))
    header, manuscript, appendix = _split(original)
    source_sections = _sections(manuscript)
    rebuilt = []
    for key, old in source_sections:
        if key in new_text:
            # Keep the exact ledger-citation lines; the editor's Word document
            # never gains authority to add IDs, alter appendices, or claim review.
            citations = [
                line for line in old.splitlines()
                if line.startswith(("SOURCE RECORD IDS:", "EXTERNAL SOURCE IDS:"))
            ]
            body = new_text[key]
            if citations:
                body += "\n" + "\n".join(citations)
        else:
            # Private editorial focus and questions are intentionally absent
            # from Dylan's Word copy and remain byte-equivalent here.
            body = old
        rebuilt.append("## " + key + "\n" + body)
    candidate = (
        header + "\n" + BEGIN + "\n" +
        "\n\n".join(rebuilt) + "\n" + appendix + "\n"
    )
    receipt = validate_return(original, candidate)
    receipt["not_carried"] = marked
    return candidate, receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", required=True, type=Path)
    parser.add_argument("--edited-word", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path,
                        help="new local private TXT; must not already exist")
    args = parser.parse_args(argv)
    if args.original.resolve() == args.out.resolve() or args.edited_word.resolve() == args.out.resolve():
        parser.error("input and output files must differ")
    try:
        original = args.original.read_text(encoding="utf-8")
        if args.edited_word.is_symlink() or not args.edited_word.is_file():
            raise ReturnValidationError("Word return must be a regular file")
        candidate, receipt = reconstruct_return(original, args.edited_word.read_bytes())
        fd = os.open(str(args.out), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(candidate)
    except (ReturnValidationError, OSError, ValueError) as exc:
        parser.exit(2, "REFUSED: " + str(exc) + "\n")
    print("Created unapproved local review-only candidate")
    for line in receipt["not_carried"]:
        print(line)
    print("Changed sections:", receipt["changed_sections"])
    print("Source appendix SHA-256:", receipt["appendix_sha256"])
    print("No Brief imported, approved, numbered, sent or published.")
    print("STRUCTURE ONLY: factual and citation review of the edited text has NOT been done.")
    print("Run scripts.analyze_editor_return and reconcile every changed claim against the original records.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
