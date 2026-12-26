"""Offline Word-return intake; original citations and research stay immutable."""
from __future__ import annotations

import base64
from contextlib import redirect_stderr
import io
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
import zipfile

from docx import Document
from docx.enum.text import WD_BREAK
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn

from scripts.import_sunday_editor_docx import main, reconstruct_return
from scripts.sunday_editor_docx import _hyperlink, render_editor_docx
from scripts.sunday_editor_readable import editable_sections, is_article_layout
from scripts.validate_editorial_return import ReturnValidationError, _split
from tests.test_sunday_editor_readable import reviewed_packet
from scripts.sunday_editorial_handoff import render_packet
from tests.briefs_narrative_fixtures import SAT, article_manuscript, scaffold


class WordReturnTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = reviewed_packet()

    def editing_copy(self):
        return Document(BytesIO(render_editor_docx(self.original)))

    @staticmethod
    def save(document):
        stream = BytesIO()
        document.save(stream)
        return stream.getvalue()

    def test_prose_edits_restore_immutable_source_references(self):
        document = self.editing_copy()
        for n, p in enumerate(document.paragraphs):
            if p.style.name == "Heading 2" and p.text == "Why it matters":
                document.paragraphs[n + 1].add_run(" This editorial qualification matters.")
                break
        else:
            self.fail("missing Why it matters section")
        candidate, receipt = reconstruct_return(self.original, self.save(document))
        self.assertEqual(receipt["review_status"], "STRUCTURAL REVIEW ONLY — UNAPPROVED")
        self.assertGreater(receipt["changed_sections"], 0)
        _, _, original_appendix = _split(self.original)
        _, _, returned_appendix = _split(candidate)
        self.assertEqual(original_appendix, returned_appendix)
        self.assertIn("This editorial qualification matters.", candidate)
        self.assertIn("EXTERNAL SOURCE IDS:", candidate)

    def test_unchanged_word_is_not_an_editorial_return(self):
        with self.assertRaisesRegex(ReturnValidationError, "no edits"):
            reconstruct_return(self.original, render_editor_docx(self.original))

    def test_deleted_or_reordered_word_heading_refused(self):
        doc = self.editing_copy()
        for p in doc.paragraphs:
            if p.style.name == "Heading 2" and p.text == "Why it matters":
                p.text = "Rewritten section label"
                break
        with self.assertRaisesRegex(ReturnValidationError, "unknown"):
            reconstruct_return(self.original, self.save(doc))

    def test_word_cannot_add_source_citation_lines(self):
        document = self.editing_copy()
        for n, p in enumerate(document.paragraphs):
            if p.style.name == "Heading 2" and p.text == "Why it matters":
                document.paragraphs[n + 1].add_run(" SOURCE RECORD IDS: 999")
                break
        with self.assertRaisesRegex(ReturnValidationError, "protected"):
            reconstruct_return(self.original, self.save(document))


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


def element(tag, /, **attributes):
    made = OxmlElement(tag)
    for key, value in attributes.items():
        made.set(qn("w:" + key), value)
    return made


def xml(fragment):
    return parse_xml("<w:wrap %s>%s</w:wrap>" % (nsdecls("w", "r", "m"), fragment))[0]


def table(doc, p):
    made = doc.add_table(rows=1, cols=1)
    made.cell(0, 0).text = "A table sentence."
    p._p.addnext(made._tbl)


def footnote(doc, p):
    p.add_run()._r.append(element("w:footnoteReference", id="2"))


def endnote(doc, p):
    p.add_run()._r.append(element("w:endnoteReference", id="2"))


def comment(doc, p):
    doc.add_comment(runs=p.runs, text="Please check.", author="editor")


def font(name):
    def mutate(doc, p):
        setattr(p.add_run(" marked words").font, name, True)
    return mutate


def moved(doc, p):
    run = p.add_run("raised")._r
    run.get_or_add_rPr().append(element("w:position", val="6"))


def wrapped(tag):
    def mutate(doc, p):
        run = p.add_run(" tracked words")._r
        made = element(tag, id="9")
        run.addprevious(made)
        made.append(run)
    return mutate


def formatting_change(doc, p):
    p.add_run("bold now")._r.get_or_add_rPr().append(element("w:rPrChange", id="9"))


def paragraph_mark_deleted(doc, p):
    properties = p._p.get_or_add_pPr()
    mark = properties.find(qn("w:rPr"))
    if mark is None:
        mark = element("w:rPr")
        properties.append(mark)
    mark.append(element("w:del", id="9"))


def append_xml(fragment):
    def mutate(doc, p):
        p._p.append(xml(fragment))
    return mutate


def block_control(doc, p):
    p._p.addnext(xml("<w:sdt><w:sdtContent><w:p><w:r><w:t>Held words.</w:t></w:r></w:p>"
                     "</w:sdtContent></w:sdt>"))


def new_link(doc, p):
    _hyperlink(p, " linked words", "https://example.gov/new-source")


def source_links(doc):
    return [p for p in doc.paragraphs if p._p.findall(qn("w:hyperlink"))]


def retargeted_link(doc, p):
    link = source_links(doc)[0]._p.find(qn("w:hyperlink"))
    link.set(qn("r:id"), doc.part.relate_to(
        "https://example.gov/other", RELATIONSHIP_TYPE.HYPERLINK, is_external=True))


def words_after_sources(doc, p):
    doc.add_paragraph("A note typed at the very end.")


def words_above_title(doc, p):
    doc.paragraphs[0].insert_paragraph_before("A note typed at the very top.")


def footer_words(doc, p):
    doc.sections[0].footer.paragraphs[0].add_run(" A footer note.")


REFUSED = (
    ("table", table, "a table: delete the table"),
    ("picture", lambda d, p: p.add_run().add_picture(BytesIO(PNG)), "a picture or drawing"),
    ("text box", append_xml("<w:r><w:pict><w:txbxContent><w:p><w:r><w:t>Boxed</w:t></w:r></w:p>"
                            "</w:txbxContent></w:pict></w:r>"), "a text box"),
    ("footnote", footnote, "a footnote"),
    ("endnote", endnote, "an endnote"),
    ("comment", comment, "comments are not read"),
    ("equation", append_xml("<m:oMath><m:r><m:t>x</m:t></m:r></m:oMath>"), "an equation"),
    ("field", append_xml('<w:fldSimple w:instr="REF mark"><w:r><w:t>see above</w:t></w:r>'
                         "</w:fldSimple>"), "a Word field"),
    ("symbol", append_xml('<w:r><w:sym w:font="Symbol" w:char="F0B1"/></w:r>'), "a special symbol"),
    ("content control", block_control, "a content control"),
    ("struck", font("strike"), "struck-through text ('marked words'): delete those words"),
    ("double struck", font("double_strike"), "struck-through text"),
    ("hidden", font("hidden"), "hidden text"),
    ("superscript", font("superscript"), "raised text"),
    ("subscript", font("subscript"), "lowered text"),
    ("moved type", moved, "raised text"),
    ("insertion", wrapped("w:ins"), "tracked changes"),
    ("deletion", wrapped("w:del"), "tracked changes"),
    ("moved from", wrapped("w:moveFrom"), "tracked changes"),
    ("moved to", wrapped("w:moveTo"), "tracked changes"),
    ("formatting change", formatting_change, "tracked changes"),
    ("paragraph mark", paragraph_mark_deleted, "tracked changes"),
    ("new link", new_link, "https://example.gov/new-source, whose address would be lost"),
    ("changed link", retargeted_link, "https://example.gov/other, whose address would be lost"),
    ("end note text", words_after_sources, "under 'Source links for context' are not read"),
    ("top text", words_above_title, "above the title"),
    ("footer", footer_words, "page footer are not read"),
)


class UncarriedContentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        legacy = reviewed_packet()
        article = render_packet(scaffold(), manuscript=article_manuscript(), as_of=SAT)
        cls.packets = {False: legacy, True: article}

    def test_fixtures_cover_both_layouts(self):
        for article, packet in self.packets.items():
            self.assertEqual(is_article_layout(editable_sections(packet)), article)

    def edited(self, article, *mutations):
        """A real rendered draft with an ordinary edit, then the mutations."""
        document = Document(BytesIO(render_editor_docx(self.packets[article])))
        start = next(n for n, p in enumerate(document.paragraphs) if p.style.name == "Subtitle")
        target = next(p for p in document.paragraphs[start + 1:]
                      if p.style.name == "Normal" and p.text)
        target.add_run(" An ordinary edit.")
        for mutate in mutations:
            mutate(document, target)
        return WordReturnTests.save(document)

    def refusal(self, data, article=False):
        with self.assertRaises(ReturnValidationError) as caught:
            reconstruct_return(self.packets[article], data)
        return str(caught.exception)

    def test_each_kind_is_refused_in_both_layouts(self):
        for article in (False, True):
            for label, mutate, expected in REFUSED:
                with self.subTest(label, article=article):
                    self.assertIn(expected, self.refusal(self.edited(article, mutate), article))

    def test_message_names_the_paragraph(self):
        message = self.refusal(self.edited(True, font("strike")), True)
        self.assertIn("in the paragraph beginning 'The Tavaran Navy has spent", message)

    def test_every_problem_is_reported_together(self):
        def lose_heading(doc, p):
            next(q for q in doc.paragraphs if q.style.name == "Title").style = "Normal"

        message = self.refusal(self.edited(
            False, table, font("strike"), new_link, comment, lose_heading))
        for expected in ("a table", "struck-through", "new-source", "comments"):
            self.assertIn(expected, message)

    def test_ordinary_edits_moves_and_deletions_are_accepted(self):
        for article in (False, True):
            with self.subTest(article=article):
                def rearrange(doc, p):
                    # Move the first word to the end, and delete the next paragraph.
                    first, rest = p.runs[0].text.split(" ", 1)
                    p.runs[0].text = rest
                    p.add_run(" " + first)
                    following = doc.paragraphs[[q._p for q in doc.paragraphs].index(p._p) + 1]
                    if following.style.name == "Normal" and following.text:
                        following._p.getparent().remove(following._p)
                    extra = p.insert_paragraph_before("A new opening paragraph.")
                    extra.add_run(" 5")
                    extra.add_run("th").font.superscript = True
                    extra.add_run().add_break(WD_BREAK.LINE)

                candidate, _ = reconstruct_return(
                    self.packets[article], self.edited(article, rearrange))
                self.assertIn("An ordinary edit.", candidate)
                self.assertIn("A new opening paragraph. 5th", candidate)

    def test_deleting_an_original_link_is_handled_as_before(self):
        def delete_link(doc, p):
            gone = source_links(doc)[0]._p
            gone.getparent().remove(gone)

        for article in (False, True):
            with self.subTest(article=article):
                candidate, _ = reconstruct_return(
                    self.packets[article], self.edited(article, delete_link))
                plain, _ = reconstruct_return(self.packets[article], self.edited(article))
                self.assertEqual(candidate, plain)
                document = Document(BytesIO(render_editor_docx(self.packets[article])))
                delete_link(document, None)
                with self.assertRaisesRegex(ReturnValidationError, "no edits"):
                    reconstruct_return(self.packets[article], WordReturnTests.save(document))

    def test_an_address_typed_as_text_may_be_a_link(self):
        def typed(doc, p):
            p.add_run(" See ")
            _hyperlink(p, "www.example.gov/report", "http://www.example.gov/report")

        candidate, _ = reconstruct_return(self.packets[False], self.edited(False, typed))
        self.assertIn("See www.example.gov/report", candidate)

    def test_word_resave_noise_is_not_refused(self):
        """What Word adds by itself when an editor only types words."""
        def noise(doc, p):
            p._p.insert(1, element("w:proofErr", type="spellStart"))
            p._p.append(element("w:bookmarkStart", id="0", name="_GoBack"))
            p._p.append(element("w:bookmarkEnd", id="0"))
            p._p.append(xml('<w:hyperlink w:history="1"/>'))
            p._p.append(xml(
                '<w:smartTag w:uri="urn:x" w:element="place"><w:smartTagPr/><w:r w:rsidR="00AB12CD">'
                '<w:rPr><w:noProof/><w:lang w:val="en-US"/></w:rPr>'
                '<w:t xml:space="preserve"> Wrapped place words.</w:t></w:r></w:smartTag>'))
            p._p.append(xml("<w:r><w:rPr><w:strike w:val=\"0\"/><w:vanish w:val=\"0\"/></w:rPr>"
                            "<w:lastRenderedPageBreak/></w:r>"))

        source = self.edited(False, noise)
        word = "application/vnd.openxmlformats-officedocument.wordprocessingml.%s+xml"
        relation = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/%s"
        separators = "".join(
            '<w:footnote w:type="%s" w:id="%d"><w:p><w:r><w:%s/></w:r></w:p></w:footnote>'
            % (kind, number, kind) for number, kind in
            ((-1, "separator"), (0, "continuationSeparator")))
        parts = {"comments": "<w:comments %s/>" % nsdecls("w"),
                 "footnotes": "<w:footnotes %s>%s</w:footnotes>" % (nsdecls("w"), separators)}
        output = BytesIO()
        with zipfile.ZipFile(BytesIO(source)) as before, zipfile.ZipFile(output, "w") as after:
            for item in before.infolist():
                data = before.read(item.filename)
                for name in parts:
                    if item.filename == "[Content_Types].xml":
                        data = data.replace(b"</Types>", (
                            '<Override PartName="/word/%s.xml" ContentType="%s"/></Types>'
                            % (name, word % name)).encode())
                    elif item.filename == "word/_rels/document.xml.rels":
                        data = data.replace(b"</Relationships>", (
                            '<Relationship Id="rIdNoise%s" Type="%s" Target="%s.xml"/>'
                            "</Relationships>" % (name, relation % name, name)).encode())
                after.writestr(item, data)
            for name, content in parts.items():
                after.writestr("word/%s.xml" % name, content)
        candidate, _ = reconstruct_return(self.packets[False], output.getvalue())
        self.assertIn("An ordinary edit. Wrapped place words.", candidate)

    def test_command_line_exits_2_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "original.txt").write_text(self.packets[False], encoding="utf-8")
            (root / "edited.docx").write_bytes(self.edited(False, table))
            errors = io.StringIO()
            with redirect_stderr(errors), self.assertRaises(SystemExit) as caught:
                main(["--original", str(root / "original.txt"),
                      "--edited-word", str(root / "edited.docx"),
                      "--out", str(root / "candidate.txt")])
            self.assertEqual(caught.exception.code, 2)
            self.assertIn("REFUSED: nothing was imported", errors.getvalue())
            self.assertFalse((root / "candidate.txt").exists())


if __name__ == "__main__":
    unittest.main()
