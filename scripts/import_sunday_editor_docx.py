"""Turn Dylan's edited Word manuscript into an offline review-only TXT candidate.

Only human-editable article paragraphs are taken from Word. Every original
record/source citation line, editorial question, header and appendix is copied
from the unmodified original and checked by validate_return. No publication,
mail, model, source rights approval, or repository writes are performed.

A returned file holding anything that would be silently dropped or wrongly kept
(see _refuse_uncarried) is refused whole. The rules for reading Word content are
those of scripts.import_brief_manuscript.
"""
from __future__ import annotations

import argparse
from io import BytesIO
import os
from pathlib import Path
import re
from urllib.parse import unquote
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from docx import Document

from scripts.import_brief_manuscript import (
    CHARACTERS, COMMENTS, FORMAT_CHANGES, REVISIONS, W, _Paragraph, _main_part,
    _name, _object, _opening, _plain_text, _read_notes, _read_styles,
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
    ("a footnote", "delete the note; put what it says in the text or in your email"),
    ("an endnote", "delete the note; put what it says in the text or in your email"),
    ("a table", "delete the table and type its words as ordinary paragraphs"),
    ("a Word field", "delete it and type the words as ordinary text"),
    ("a link whose address", "remove the link; type the web address as plain text"),
)
OTHER_REMEDY = "delete it, then type any words it held as ordinary text or put them in your email"


def _advised(problem):
    advice = next((text for start, text in REMEDIES if problem.startswith(start)), OTHER_REMEDY)
    return problem if advice is None else problem + ": " + advice


class _Draft:
    """What one DOCX holds, read with the manuscript importer's Word rules."""

    def __init__(self, word_bytes):
        if not isinstance(word_bytes, bytes) or not word_bytes or len(word_bytes) > MAX_DOCX_BYTES:
            raise ReturnValidationError("Word return must be nonempty and at most 3 MB")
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
            raise ReturnValidationError("Word return is not a valid DOCX") from exc
        except ValueError as exc:       # the shared reader's own plain message
            raise ReturnValidationError(str(exc)) from exc
        body = self.root.find(W + "body")
        if body is None:
            raise ReturnValidationError("Word return is not a valid DOCX")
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
        self.margins = [(re.search("header|footer", part)[0], element, read(element, targets))
                        for part, root, targets in margins for element in root.iter(W + "p")]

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
        end = next((n for n, style in enumerate(styles)
                    if style.startswith("Heading") and self.text[n].strip() == SOURCE_HEADING),
                   len(styles))
        return {*range(start), *range(end + 1, len(styles))}

    def linked(self):
        """(where, words, address) for every web link."""
        for index, (_, paragraph) in enumerate(self.paragraphs):
            for words, url in paragraph.runs:
                if url is not None:
                    yield self.where(index), words, url

    def where(self, index):
        if 0 <= index < len(self.text) and self.text[index].strip():
            return "in the paragraph beginning %r" % _opening(self.text[index])
        for before in range(min(index, len(self.text)) - 1, -1, -1):
            if self.text[before].strip():
                return "just after the paragraph beginning %r" % _opening(self.text[before])
        return "at the top of the document"


def _address(url):
    return unquote(url).strip().rstrip("/")


def _shows_address(words, url):
    """Whether the linked words are the address itself, so plain text loses nothing."""
    shown, target = _address(words), _address(url)
    return shown == target or target in (
        "http://" + shown, "https://" + shown, "mailto:" + shown)


def _refuse_uncarried(returned, rendered):
    """Refuse, all at once, whatever plain text would drop or wrongly keep.

    ``rendered`` is the draft as sent: its own links, labels and footer are
    expected, and everything else of those kinds came from the editor.
    """
    problems = []
    marks = {_name(e) for e in returned.root.iter()}
    for found, what in (
            (REVISIONS | FORMAT_CHANGES,
             "Word tracked changes must be accepted or rejected before intake "
             "(Review > Accept All or Reject All, then turn off Track Changes)"),
            (COMMENTS, "comments are not read: put anything you want to say in your email, "
                       "then delete each comment")):
        if marks & found:
            tags = {W + name for name in found}
            places = [returned.where(n) for n, (element, _) in enumerate(returned.paragraphs)
                      if any(e.tag in tags for e in element.iter())]
            problems.append(what + "".join("\n      " + place for place in places))

    for index, (_, paragraph) in enumerate(returned.paragraphs):
        problems += [_advised(item) + " (%s)" % returned.where(index)
                     for item in paragraph.problems]
    for before, block in returned.others:
        words = _opening(_plain_text(block))
        problems.append(_advised(_object(block)) + " (%s%s)" % (
            returned.where(before - 1), "; it reads %r" % words if words else ""))

    sent = {(words.strip(), _address(url)) for _, words, url in rendered.linked()}
    for where, words, url in returned.linked():
        if (words.strip(), _address(url)) not in sent and not _shows_address(words, url):
            problems.append(
                "a new or changed link on %r to %s, whose address would be lost: remove the "
                "link, and put the web address in your email or type it as plain text (%s)"
                % (_opening(words), url, where))

    kept = {" ".join(rendered.text[n].split()) for n in rendered.outside()}
    for index in sorted(returned.outside()):
        if returned.text[index].strip() and " ".join(returned.text[index].split()) not in kept:
            problems.append(
                "words added or changed above the title or under %r are not read: move them "
                "into the article or your email (%s)" % (SOURCE_HEADING, returned.where(index)))

    kept = {" ".join(paragraph.text.split()) for _, _, paragraph in rendered.margins}
    for kind, _, paragraph in returned.margins:
        words = " ".join(paragraph.text.split())
        problems += ["%s (in the page %s)" % (_advised(item), kind)
                     for item in paragraph.problems]
        if words and words not in kept:
            problems.append(
                "words added or changed in the page %s are not read: move them into the article "
                "or your email (%r)" % (kind, _opening(words)))

    if problems:
        raise ReturnValidationError(
            "nothing was imported. The returned Word file has content that would be lost or "
            "wrongly kept:\n  - " + "\n  - ".join(dict.fromkeys(problems)))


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
        if style == "Title":
            key = "WORKING TITLE"
        elif style == "Subtitle":
            key = "DEK"
        elif style.startswith("Heading"):
            if value == SOURCE_HEADING:
                ended = True
                current = None
                continue
            if article:
                # Subheads are free text inside the one ARTICLE section; the
                # title and dek must come first.
                if "DEK" not in result:
                    raise ReturnValidationError("unknown or altered Word section heading")
                if current != ARTICLE_KEY:
                    current = ARTICLE_KEY
                    result.setdefault(ARTICLE_KEY, [])
                if value:
                    result[ARTICLE_KEY].append("**" + value.replace("*", "") + "**")
                continue
            key = inverse.get(value)
            if key is None:
                raise ReturnValidationError("unknown or altered Word section heading")
        else:
            key = None
        if key is not None:
            if ended or key in result:
                raise ReturnValidationError("duplicate or misplaced Word manuscript heading")
            result[key] = []
            current = key
            if value not in (PROSE_TITLES.get(key), SOURCE_HEADING):
                if key in ("WORKING TITLE", "DEK"):
                    result[key].append(value)
            continue
        if article and not ended and current == "DEK" and key is None and value:
            # The first body paragraph after the dek opens the single ARTICLE.
            current = ARTICLE_KEY
            result[ARTICLE_KEY] = []
        if not ended and current and value:
            result[current].append(value)

    if list(result) != expected:
        raise ReturnValidationError("Word manuscript headings missing or reordered")
    completed = {}
    for key, paragraphs in result.items():
        text = "\n\n".join(paragraphs).strip()
        if not text or any(marker in text for marker in NO_COPY_MARKERS):
            raise ReturnValidationError("Word manuscript is empty or contains protected source markers")
        completed[key] = text
    return completed


def reconstruct_return(original, edited_word):
    """Return candidate TXT and mechanical receipt; NEVER call publish/send."""
    article = is_article_layout(editable_sections(original))
    returned = _Draft(edited_word)
    rendered = _Draft(render_editor_docx(original))
    _refuse_uncarried(returned, rendered)
    new_text = _word_sections(returned, article)
    # The DOCX projection normalizes line wrapping and Markdown emphasis.
    # Such presentation changes are NOT Dylan's edits. Compare against the
    # generated Word baseline, rather than the differently formatted TXT.
    if new_text == _word_sections(rendered, article):
        raise ReturnValidationError("no edits or editorial notes detected in Word return")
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
    print("Changed sections:", receipt["changed_sections"])
    print("Source appendix SHA-256:", receipt["appendix_sha256"])
    print("No Brief imported, approved, numbered, sent or published.")
    print("STRUCTURE ONLY: factual and citation review of the edited text has NOT been done.")
    print("Run scripts.analyze_editor_return and reconcile every changed claim against the original records.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
