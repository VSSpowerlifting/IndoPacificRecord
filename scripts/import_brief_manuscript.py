"""Extract a frozen DOCX's exact text and inline links; never rewrite prose.

Paragraph indices are explicit editorial selections, zero-based. Output is an
intermediate JSON snapshot, not publication approval or a numbered Brief.

Import does not decide whether a manuscript is releasable, but it carries
weekend editorial cycle provenance forward. A DOCX written for a Saturday
provisional draft holds the cycle Brief identity in a hidden custom property
and document variable; the snapshot then carries ``editorial_cycle``, and
readiness and approval require that Brief's own Sunday reconciliation
receipt (``core.brief_editorial_cycle``), which binds this DOCX's SHA-256.
Removing the visible labels or changing the stated author does not remove
it. Import fails closed: a DOCX without that provenance needs exactly one
declaration, ``--saturday-packet`` (the cycle packet it came from) or
``--independent``, and ``--independent`` is refused while any cycle signal
remains. The snapshot is not the sidecar: copy ``editorial_cycle`` by hand
into the canonical ``briefs/<slug>.json`` with the other imported fields.

A snapshot holds plain text and web links only. Anything else in the chosen
paragraphs (a note, table, picture, comment, tracked change, citation-manager
field) stops the import, and the message names each one and where it is. A
successful import prints what it carried over and every passage it left out.
Section headings are recognized by Word's heading styles and outline levels
only, so check that no bold line in the body is meant as a heading.
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.brief_editorial_cycle import (
    DOCX_CYCLE_PROPERTY, DOCX_CYCLE_VARIABLE, PROVENANCE_KEY,
    SATURDAY_PROVISIONAL_KEYWORD, cycle_provenance, packet_identity,
)

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
CUSTOM = "{http://schemas.openxmlformats.org/officeDocument/2006/custom-properties}"
# Any of these left in the DOCX means it came from a weekend cycle draft.
VISIBLE_SIGNALS = ("SATURDAY PROVISIONAL", "Saturday's daily run",
                   SATURDAY_PROVISIONAL_KEYWORD)


def cycle_signals(archive):
    """Return (hidden cycle identities, whether any visible cycle signal remains)."""
    names = set(archive.namelist())
    identities = []
    if "docProps/custom.xml" in names:
        for prop in ET.fromstring(archive.read("docProps/custom.xml")).iter(CUSTOM + "property"):
            if prop.get("name") == DOCX_CYCLE_PROPERTY:
                identities.append("".join(prop.itertext()).strip())
    if "word/settings.xml" in names:
        for var in ET.fromstring(archive.read("word/settings.xml")).iter(W + "docVar"):
            if var.get(W + "name") == DOCX_CYCLE_VARIABLE:
                identities.append((var.get(W + "val") or "").strip())
    parts = [n for n in names if n == "docProps/core.xml"
             or (n.startswith("word/") and n.endswith(".xml"))]
    visible = any(signal in archive.read(n).decode("utf-8", "replace")
                  for n in parts for signal in VISIBLE_SIGNALS)
    return identities, visible


def cycle_identity(identities, visible, *, saturday_packet=None, independent=False):
    """Decide the manuscript's provenance; None only for a declared independent Brief."""
    if independent and saturday_packet is not None:
        raise ValueError("declare either a Saturday packet or an independent Brief, not both")
    if len(set(identities)) > 1:
        raise ValueError("DOCX cycle provenance carriers disagree")
    found = identities[0] if identities else None
    if found is not None:
        cycle_provenance(found)  # raises on a malformed identity
    if independent:
        if found is not None or visible:
            raise ValueError("DOCX carries weekend editorial cycle signals; "
                             "it cannot be imported as an independent Brief")
        return None
    if saturday_packet is not None:
        declared = packet_identity(saturday_packet)
        if declared is None:
            raise ValueError("declared Saturday packet has no single Packet: identity")
        if found is not None and found != declared:
            raise ValueError("DOCX cycle provenance is for a different Brief than the packet")
        return declared
    if found is None:
        raise ValueError("DOCX has no weekend editorial cycle provenance; declare "
                         "--saturday-packet or --independent")
    return found


# Characters Word stores as elements rather than text.
CHARACTERS = {"tab": "\t", "ptab": "\t", "cr": "\n", "noBreakHyphen": "\u2011",
              "softHyphen": "\u00ad"}
# Layout and bookkeeping that hold no words.
NO_CONTENT = {"pPr", "rPr", "sdtPr", "sdtEndPr", "smartTagPr", "customXmlPr", "proofErr",
              "bookmarkStart", "bookmarkEnd", "lastRenderedPageBreak", "permStart", "permEnd",
              "sectPr"}
WRAPPERS = {"r", "sdt", "sdtContent", "smartTag", "customXml", "dir", "bdo"}
REVISIONS = {"ins", "del", "moveFrom", "moveTo", "cellIns", "cellDel", "cellMerge"}
COMMENTS = {"commentRangeStart", "commentRangeEnd", "commentReference"}
NOTES = {"footnoteReference": ("footnote", "word/footnotes.xml"),
         "endnoteReference": ("endnote", "word/endnotes.xml")}
OBJECTS = {"drawing": "a picture or drawing", "pict": "a picture or drawing",
           "object": "an embedded object", "oMath": "an equation", "oMathPara": "an equation",
           "sym": "a special symbol", "tbl": "a table", "sdt": "a content control",
           "txbxContent": "a text box", "altChunk": "an embedded document"}
# Word raises the letters of an ordinal by itself; "5th" loses nothing as plain text.
ORDINALS = {"st", "nd", "rd", "th"}
RAISED = {"superscript": "raised text (%r); type the character itself, such as \u00b2, or "
                         "write the number out",
          "subscript": "lowered text (%r); type the character itself, such as \u2082"}
# Tracked formatting changes: the current formatting is what gets read.
FORMAT_CHANGES = {"rPrChange", "pPrChange", "sectPrChange", "tblPrChange", "tblPrExChange",
                  "tblGridChange", "trPrChange", "tcPrChange", "numberingChange"}
HYPERLINK_PART = re.compile(r'\\([lot])\s*(?:"([^"]*)"|(\S+))|\\[a-z]|"([^"]*)"|(\S+)', re.I)


def _name(element):
    """The element's name without its namespace."""
    return element.tag.rsplit("}", 1)[-1]


def _on(properties, name):
    """Whether an on/off property is set in the first of these places that names it."""
    flag = _setting(properties, name)
    return flag is not None and flag.get(W + "val") not in ("0", "false", "off")


def _setting(properties, name):
    return next((found for found in (place.find(W + name) for place in properties)
                 if found is not None), None)


def _style_chain(styles, reference, part):
    """The ``part`` properties of a named style, then of each style it builds on."""
    return _chain(styles, None if reference is None else reference.get(W + "val"), part)


def _paragraph_chain(styles, paragraph, part):
    """The same for a paragraph's style; one that names none has the document's default."""
    named = paragraph.find(W + "pPr/" + W + "pStyle")
    if named is not None:
        return _style_chain(styles, named, part)
    return _chain(styles, next((
        ident for ident, style in styles.items()
        if style.get(W + "type") == "paragraph"
        and style.get(W + "default") in ("1", "true", "on")), None), part)


def _is_heading(styles, paragraph, layout):
    """Word's own outline level decides; a file that states none is judged by style name.

    Only these two signs are read. A line that merely looks like a heading (bold
    or larger type in an ordinary style) is imported as an ordinary paragraph.
    """
    level = _setting(layout, "outlineLvl")
    if level is not None:
        return level.get(W + "val") != "9"      # 9 is Word's level for body text
    return any(re.fullmatch(r"heading [1-9]|title|subtitle", name.get(W + "val", "").lower())
               for name in _paragraph_chain(styles, paragraph, "name"))


def _chain(styles, ident, part):
    chain, seen = [], set()
    while ident in styles and ident not in seen:
        seen.add(ident)
        if styles[ident].find(W + part) is not None:
            chain.append(styles[ident].find(W + part))
        based = styles[ident].find(W + "basedOn")
        ident = None if based is None else based.get(W + "val")
    return chain


def _opening(text):
    words = " ".join(text.split())
    return words if len(words) <= 60 else words[:57].rstrip() + "..."


def _plain_text(element):
    return "".join(t.text or "" for t in element.iter(W + "t"))


def _object(element):
    """Plain name of something the snapshot cannot hold."""
    if any(_name(e) == "txbxContent" for e in element.iter()):
        return OBJECTS["txbxContent"] + " (%r)" % _opening(_plain_text(element))
    for inner in element.iter():
        if _name(inner) in OBJECTS:
            return OBJECTS[_name(inner)]
    return "a Word element this import does not know (%s)" % _name(element)


class _Paragraph:
    """One paragraph as (text, url) runs, with what it could not represent."""

    def __init__(self, element, links, notes, styles, characters=CHARACTERS):
        self.links, self.notes, self.styles = links, notes, styles
        self.characters = characters
        self.style = _paragraph_chain(styles, element, "rPr")
        self.runs, self.problems, self.internal, self.styled = [], [], 0, False
        self.unread = {}        # problem position -> the element it names
        self.fields = []        # open Word fields, outermost first
        self.linking = 0        # hyperlink elements around the current run
        self.capitals = self.highlighted = self.broken = False
        self.reformatted = any(_name(e) in FORMAT_CHANGES for e in element.iter())
        self._walk(element, None)
        if self.fields:
            self.problems.append("a Word field that continues into another paragraph")

    @property
    def text(self):
        return "".join(text for text, _ in self.runs)

    def _emit(self, text, url):
        if self.fields and not all(f["shown"] for f in self.fields):
            return              # part of a field's instruction, not of the text
        for field in self.fields:
            url = field["url"] or url
        if not text:
            return
        if self.broken:         # a page or column break between words still separates them
            self.broken = False
            before, at = self.runs[-1]
            if not (before[-1].isspace() or text[0].isspace()):
                if at is None and url is not None:
                    self.runs[-1] = (before + "\n", at)     # keep it outside the link
                else:
                    text = "\n" + text
        if self.runs and self.runs[-1][1] == url:
            self.runs[-1] = (self.runs[-1][0] + text, url)
        else:
            self.runs.append((text, url))

    def _field(self, code):
        """The web address a field links to; other fields are refused."""
        words = code.split()
        if not words or words[0].upper() != "HYPERLINK":
            self.problems.append("a Word field (%s), often made by a citation manager or a "
                                 "cross-reference; convert it to ordinary text with a web link"
                                 % (_opening(" ".join(words[:2])) or "empty"))
            return None
        target = anchor = ""
        for switch, quoted, bare, address, plain in HYPERLINK_PART.findall(
                code.split(None, 1)[1] if len(words) > 1 else ""):
            if switch.lower() == "l":
                anchor = quoted or bare
            elif not switch:
                target = target or address or plain
        return self._link(target, anchor)

    def _link(self, target, anchor):
        if not target or target.startswith("#"):
            self.internal += 1  # a jump inside the manuscript: the words stay
            return None
        return target + "#" + anchor if anchor and "#" not in target else target

    def _walk(self, parent, url):
        for element in parent:
            name = _name(element)
            if name in NO_CONTENT or name in COMMENTS or name in REVISIONS:
                continue        # comments and revisions are refused for the whole file
            if name == "r":
                self._formatting(element, bool(
                    url or self.linking or any(f["url"] for f in self.fields)))
            if name == "t":
                self._emit(element.text or "", url)
            elif name in self.characters:
                self._emit(self.characters[name], url)
            elif name == "br":
                if element.get(W + "type") in (None, "textWrapping"):
                    self._emit("\n", url)
                elif self.runs:         # written only if more words follow
                    self.broken = True
            elif name in WRAPPERS:
                self._walk(element, url)
            elif name == "hyperlink":
                ident = element.get(R + "id")
                if ident is not None and ident not in self.links:
                    self.problems.append("a link whose address is missing from the file (%r)"
                                         % _opening(_plain_text(element)))
                    ident = None
                self.linking += 1
                self._walk(element, self._link(self.links.get(ident, ""),
                                               element.get(W + "anchor") or ""))
                self.linking -= 1
            elif name == "fldSimple":
                self._walk(element, self._field(element.get(W + "instr") or "") or url)
            elif name == "instrText":
                if self.fields:
                    self.fields[-1]["code"] += element.text or ""
            elif name == "fldChar":
                self._field_mark(element.get(W + "fldCharType"))
            elif name in NOTES:
                kind, _ = NOTES[name]
                self.problems.append("%s %s (%r)" % (
                    "an" if kind == "endnote" else "a", kind, _opening(self.notes.get((kind, element.get(W + "id")), "no text found"))))
            else:
                self.unread[len(self.problems)] = element
                self.problems.append(_object(element))

    def _formatting(self, run, linked):
        """Name what plain text would change; note the emphasis it only drops."""
        character = run.findall(W + "rPr") + _style_chain(
            self.styles, run.find(W + "rPr/" + W + "rStyle"), "rPr")
        styled = character + self.style
        words = _plain_text(run)
        shown = words.strip() or any(_name(e) in ("noBreakHyphen", "softHyphen") for e in run)
        if shown and (_on(styled, "strike") or _on(styled, "dstrike")):
            self.problems.append("struck-through text (%r)" % _opening(words))
        if _on(styled, "vanish"):
            self.problems.append("hidden text (%r)" % _opening(words))
        height = _setting(styled, "vertAlign")
        height = None if height is None else height.get(W + "val")
        if height not in RAISED:        # type moved by distance reads the same way
            moved = _setting(styled, "position")
            moved = "" if moved is None else moved.get(W + "val", "")
            if re.search("[1-9]", moved):
                height = "subscript" if moved.startswith("-") else "superscript"
        if height in RAISED and words.strip() and not (
                height == "superscript" and words.strip().lower() in ORDINALS):
            self.problems.append(RAISED[height] % _opening(words))
        # Bold and underline count only when set on the words themselves, not by a
        # heading's paragraph style; a link's own underline is not emphasis.
        line = _setting(character, "u")
        underlined = (not linked and bool(words.strip()) and line is not None
                      and line.get(W + "val") != "none")
        self.styled = (self.styled or underlined or _on(character, "b")
                       or _on(styled, "i"))
        if shown:
            self.capitals = self.capitals or _on(styled, "caps") or _on(styled, "smallCaps")
            colour = _setting(styled, "highlight")
            self.highlighted = self.highlighted or (
                colour is not None and colour.get(W + "val") != "none")

    def _field_mark(self, kind):
        if kind == "begin":
            self.fields.append({"code": "", "shown": False, "url": None})
        elif not self.fields:
            self.problems.append("a Word field that began in an earlier paragraph")
        elif kind == "separate":
            self.fields[-1].update(shown=True, url=self._field(self.fields[-1]["code"]))
        elif kind == "end":
            field = self.fields.pop()
            if not field["shown"]:
                self._field(field["code"])


def _main_part(archive):
    """The part holding the text, as the package's own relationship names it."""
    if "_rels/.rels" in archive.namelist():
        for rel in ET.fromstring(archive.read("_rels/.rels")):
            if rel.get("Type", "").endswith("/officeDocument"):
                name = rel.get("Target", "").lstrip("/")
                if not re.fullmatch(r"word/[^/]+\.xml", name):
                    # Styles and notes are read from word/; elsewhere they would be missed.
                    raise ValueError("this Word file keeps its text in an unusual place (%r). "
                                     "Open it in Word and use Save As, \"Word Document (.docx)\""
                                     % name)
                return name
    return "word/document.xml"


def _read_styles(archive):
    if "word/styles.xml" not in archive.namelist():
        return {}
    return {style.get(W + "styleId"): style
            for style in ET.fromstring(archive.read("word/styles.xml")).iter(W + "style")}


def _read_margins(archive):
    """Words in page headers and footers, which are never part of the article."""
    found = []
    for part in sorted(archive.namelist()):
        kind = re.fullmatch(r"word/(header|footer)\d*\.xml", part)
        text = _plain_text(ET.fromstring(archive.read(part))) if kind else ""
        if text.strip():
            found.append("page %s: %r" % (kind[1], _opening(text)))
    return found


def _read_notes(archive):
    found = {}
    for kind, part in NOTES.values():
        if part in archive.namelist():
            for note in ET.fromstring(archive.read(part)).iter(W + kind):
                found[kind, note.get(W + "id")] = _plain_text(note)
    return found


def extract(path, *, expected_sha256, title_index, subtitle_index, body_start, body_stop,
            saturday_packet=None, independent=False, report=None):
    """``saturday_packet`` is the cycle packet's text, when the DOCX came from one.

    ``report``, when a list is given, receives the lines that tell the operator
    what was carried over and what was left out.
    """
    raw = Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("DOCX does not match frozen manuscript SHA-256")
    try:
        with ZipFile(path) as archive:
            main_part = _main_part(archive)
            doc = ET.fromstring(archive.read(main_part))
            part_rels = "word/_rels/%s.rels" % main_part.split("/")[1]
            rels = (ET.fromstring(archive.read(part_rels))
                    if part_rels in archive.namelist() else ())
            identity = cycle_identity(*cycle_signals(archive), saturday_packet=saturday_packet,
                                      independent=independent)
            notes, styles = _read_notes(archive), _read_styles(archive)
            margins = _read_margins(archive)
    except (BadZipFile, KeyError, ET.ParseError) as exc:
        raise ValueError("this is not a readable Word .docx file; save it from Word as "
                         "\"Word Document (.docx)\"") from exc
    if doc.find(W + "body") is None:
        raise ValueError("this Word file uses a format the import cannot read; save it from Word "
                         "as \"Word Document (.docx)\", not \"Strict Open XML\"")
    links = {r.attrib["Id"]: r.attrib["Target"] for r in rels
             if r.attrib.get("Type", "").endswith("/hyperlink")}

    paragraphs, others = [], []     # others: (paragraphs before it, element)
    for block in doc.find(W + "body"):
        if block.tag == W + "p":
            paragraphs.append(block)
        elif _name(block) not in NO_CONTENT:
            others.append((len(paragraphs), block))
    total = len(paragraphs)
    if not (0 <= title_index < total and 0 <= subtitle_index < total
            and 0 <= body_start < body_stop <= total):
        raise ValueError("the document has %d paragraphs, numbered 0 to %d; the title, subtitle "
                         "and body positions must fall inside it, with --body-stop one past the "
                         "last body paragraph" % (total, total - 1))

    problems, internal, styled, listed, blank = [], 0, [], [], 0
    capitals, highlighted, reformatted, line_breaks = [], [], [], []
    for marks, what in ((REVISIONS, "tracked changes: accept or reject each one"),
                        (COMMENTS, "comments: resolve and delete each one")):
        marked = {W + name for name in marks}
        if any(e.tag in marked for e in doc.iter()):
            at = [str(index) for index, element in enumerate(paragraphs)
                  if any(e.tag in marked for e in element.iter())]
            problems.append(what + (" (paragraph %s)" % ", ".join(at) if at
                                    else " (outside the ordinary paragraphs)"))

    def read(index, what):
        nonlocal internal
        paragraph = _Paragraph(paragraphs[index], links, notes, styles)
        problems.extend("%s, paragraph %d (%r): %s" % (what, index, _opening(paragraph.text), item)
                        for item in paragraph.problems)
        internal += paragraph.internal
        for seen, at in ((paragraph.styled, styled), (paragraph.capitals, capitals),
                         (paragraph.highlighted, highlighted),
                         (paragraph.reformatted, reformatted)):
            if seen:
                at.append(str(index))
        return paragraph

    heads = {}
    for what, index in (("title", title_index), ("subtitle", subtitle_index)):
        paragraph = read(index, what)
        heads[what] = paragraph.text
        if any(url for _, url in paragraph.runs):
            problems.append("%s, paragraph %d: a web link, which a %s cannot carry"
                            % (what, index, what))
    sources, first_use, body, linked, headings = {}, {}, [], 0, False
    for index in range(body_start, body_stop):
        paragraph = read(index, "body")
        if not paragraph.text.strip():
            blank += 1
            continue
        layout = paragraphs[index].findall(W + "pPr") + _paragraph_chain(
            styles, paragraphs[index], "pPr")
        if _is_heading(styles, paragraphs[index], layout):
            headings = True
            problems.append("body, paragraph %d (%r): a section heading, which would be published "
                            "as an ordinary paragraph" % (index, _opening(paragraph.text)))
        if _setting(layout, "numPr") is not None:
            listed.append(str(index))
        if "\n" in paragraph.text.strip():
            line_breaks.append(str(index))
        runs = []
        for value, url in paragraph.runs:
            run = {"text": value}
            if url is not None:
                sources.setdefault(url, "s%d" % (len(sources) + 1))
                first_use.setdefault(url, "paragraph %d, %r" % (index, _opening(value)))
                run["source"] = sources[url]
                linked += 1
            runs.append(run)
        body.append(runs)
    if not body:
        problems.append("the chosen body paragraphs are all blank")

    left_out = []
    for before, block in others:
        what = _object(block)
        if body_start <= before <= body_stop:
            problems.append("body, before paragraph %d: %s (%r)"
                            % (before, what, _opening(_plain_text(block))))
        else:
            left_out.append((before, "before paragraph %d: %s (%r)"
                             % (before, what, _opening(_plain_text(block)))))
    chosen = {title_index, subtitle_index, *range(body_start, body_stop)}
    for index, element in enumerate(paragraphs):
        if index not in chosen:
            paragraph = _Paragraph(element, links, notes, styles)
            if paragraph.text.strip() or paragraph.problems:
                left_out.append((index, "paragraph %d: %r%s" % (
                    index, _opening(paragraph.text),
                    "".join("; " + item for item in paragraph.problems))))
    if problems:
        raise ValueError(
            "nothing was imported. The manuscript has content the import cannot carry "
            "(paragraphs are counted from 0):\n  - " + "\n  - ".join(problems)
            + ("\nDelete each section heading from the Word file; do not only change its style, "
               "because it would then be published as body text. Keep its words for the page "
               "outline (docs/BRIEFS_EDITORIAL_ARCHITECTURE_V2.md, step 2). Paragraphs after it "
               "move up, so count --body-start and --body-stop again." if headings else "")
            + "\nCorrect %s in Word, as ordinary paragraphs with web links, or remove it; then "
              "save, take the new SHA-256 and import again."
            % ("anything else listed" if headings else "each"))

    result = {"title": heads["title"],
              "dek": heads["subtitle"],
              "manuscript_sha256": expected_sha256,
              "body_paragraphs": body,
              "publisher_references": [{"id": ident, "url": url} for url, ident in sources.items()]}
    if identity is not None:
        result[PROVENANCE_KEY] = cycle_provenance(identity)
    if report is not None:
        report += ["Carried over (paragraphs are counted from 0):",
                   "  title: " + result["title"], "  subtitle: " + result["dek"],
                   "  body: %d paragraph(s), first %r, last %r" % (
                       len(body), _opening("".join(r["text"] for r in body[0])),
                       _opening("".join(r["text"] for r in body[-1]))),
                   "  links: %d, to %d web address(es)" % (linked, len(sources))]
        report += ["    %s %s (first in %s)" % (ident, url, first_use[url])
                   for url, ident in sources.items()]
        report.append("  notes: 0 (a footnote or endnote in these paragraphs would stop the import)")
        if blank:
            report.append("  %d blank paragraph(s) skipped" % blank)
        if internal:
            report.append("  %d link(s) to another place in the manuscript: words kept, link dropped"
                          % internal)
        if styled:
            report.append("  bold, italic or underlined type is not carried: paragraph(s) "
                          + ", ".join(styled))
        for at, line in (
                (capitals, "type shown in capitals or small capitals is imported as typed"),
                (highlighted, "highlighted text is carried without the highlighting; check that "
                              "it is not a note to remove"),
                (reformatted, "tracked formatting changes were read as they now look")):
            if at:
                report.append("  %s: paragraph(s) %s" % (line, ", ".join(at)))
        if listed:
            report.append("  automatic bullets or numbers are not carried; type any the text "
                          "relies on: paragraph(s) "
                          + ", ".join(listed))
        if line_breaks:
            report.append("  a line break inside a paragraph (Shift+Enter) shows as a space on the "
                          "page; use Enter to start a new paragraph: paragraph(s) "
                          + ", ".join(line_breaks))
        if left_out:
            report.append("NOT imported, outside the chosen title, subtitle and body. If any of "
                          "this belongs to the article, correct the positions and import again:")
            report += ["  " + line for _, line in sorted(left_out, key=lambda item: item[0])]
        report += ["NOT imported, " + line for line in margins]
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("docx", type=Path)
    p.add_argument("--expected-sha256", required=True)
    for field in ("title-index", "subtitle-index", "body-start", "body-stop"):
        p.add_argument("--" + field, required=True, type=int)
    p.add_argument("--out", required=True, type=Path)
    origin = p.add_mutually_exclusive_group()
    origin.add_argument("--saturday-packet", type=Path,
                        help="private cycle packet .txt this DOCX was drafted from")
    origin.add_argument("--independent", action="store_true",
                        help="the manuscript was authored outside the weekend cycle")
    args = p.parse_args(argv)
    packet = (args.saturday_packet.read_text(encoding="utf-8-sig")
              if args.saturday_packet else None)
    report = []
    try:
        result = extract(args.docx, expected_sha256=args.expected_sha256,
                         title_index=args.title_index, subtitle_index=args.subtitle_index,
                         body_start=args.body_start, body_stop=args.body_stop,
                         saturday_packet=packet, independent=args.independent, report=report)
        with args.out.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except FileExistsError:
        p.exit(2, "REFUSED: %s already exists; nothing was overwritten. Choose another --out.\n"
               % args.out)
    except (OSError, ValueError) as exc:
        p.exit(2, "REFUSED: %s\n" % exc)
    print("\n".join(report + ["Wrote %s" % args.out]))


if __name__ == "__main__":
    main()
