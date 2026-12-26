"""Offline Word-return intake; original citations and research stay immutable."""
from __future__ import annotations

import base64
from contextlib import redirect_stderr, redirect_stdout
import io
from io import BytesIO
from pathlib import Path
import re
import tempfile
import unittest
import zipfile

from docx import Document
from docx.enum.text import WD_BREAK
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn

from scripts import analyze_editor_return as analyzer
from scripts.import_sunday_editor_docx import SOURCE_HEADING, main, reconstruct_return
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
    ("table", table, "then delete the table"),
    ("picture", lambda d, p: p.add_run().add_picture(BytesIO(PNG)), "a picture or drawing"),
    ("text box", append_xml("<w:r><w:pict><w:txbxContent><w:p><w:r><w:t>Boxed</w:t></w:r></w:p>"
                            "</w:txbxContent></w:pict></w:r>"), "a text box"),
    ("footnote", footnote, "a footnote"),
    ("endnote", endnote, "an endnote"),
    ("comment", comment, "comments are not read"),
    ("equation", append_xml("<m:oMath><m:r><m:t>x</m:t></m:r></m:oMath>"), "an equation"),
    ("field", append_xml('<w:fldSimple w:instr="REF mark"><w:r><w:t>see above</w:t></w:r>'
                         "</w:fldSimple>"), "Word field REF"),
    ("symbol", append_xml('<w:r><w:sym w:font="Symbol" w:char="F0B1"/></w:r>'), "a special symbol"),
    ("content control", block_control, "technical name: content control"),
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


def article_text(candidate):
    return "\n".join(str(section) for section in editable_sections(candidate))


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


def emoji(doc, p):
    p._p.append(xml(
        '<w:r><mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/'
        'markup-compatibility/2006"><mc:Choice xmlns:w16se="http://schemas.microsoft.com/'
        'office/word/2015/wordml/symex" Requires="w16se"><w16se:symEx '
        'w16se:font="Segoe UI Emoji" w16se:char="1F60A"/></mc:Choice><mc:Fallback>'
        '<w:t>\U0001F60A</w:t></mc:Fallback></mc:AlternateContent></w:r>'))


def symbol(font_name, char):
    return append_xml('<w:r><w:sym w:font="%s" w:char="%s"/></w:r>' % (font_name, char))


def page_number(doc, p):
    footer = doc.sections[0].footer
    footer._element.append(xml(
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> PAGE </w:instrText>'
        '</w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>2</w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'))


def heading_paragraph(doc):
    return next(p for p in doc.paragraphs if p.text == SOURCE_HEADING)


class PlainMessageTests(unittest.TestCase):
    setUpClass = classmethod(UncarriedContentTests.setUpClass.__func__)
    edited = UncarriedContentTests.edited
    refusal = UncarriedContentTests.refusal

    def lines(self, message):
        return [line for line in message.split("\n  - ")[1:]]

    def test_lost_source_heading_is_refused_while_its_list_remains(self):
        def delete(doc, p):
            gone = heading_paragraph(doc)._p
            gone.getparent().remove(gone)

        def rename(doc, p):
            heading_paragraph(doc).text = "Links"

        def restyle(doc, p):
            heading_paragraph(doc).style = "Normal"

        def links_only(doc, p):
            """Heading and the sentence under it deleted; the link list stays."""
            q = heading_paragraph(doc)
            following = doc.paragraphs[[x._p for x in doc.paragraphs].index(q._p) + 1]
            for gone in (q._p, following._p):
                gone.getparent().remove(gone)

        for article in (False, True):
            for mutate in (delete, rename, restyle, links_only):
                with self.subTest(mutate.__name__, article=article):
                    message = self.refusal(self.edited(article, mutate), article)
                    self.assertIn("copy that heading line from the draft you were sent and "
                                  "paste it on a line of its own directly under the last line", message)
                    self.assertIn("then delete the heading words", message)
                    self.assertEqual(len(self.lines(message)), 1, message)

    def test_removing_the_whole_source_list_is_accepted(self):
        def remove_section(doc, p):
            seen = False
            for q in list(doc.paragraphs):
                seen = seen or q.text == SOURCE_HEADING
                if seen:
                    q._p.getparent().remove(q._p)

        for article in (False, True):
            candidate, _ = reconstruct_return(
                self.packets[article], self.edited(article, remove_section))
            self.assertNotIn("These are links cited", candidate)

    def test_own_words_linked_to_a_cited_page_are_not_taken_for_the_source_list(self):
        def relink_after_removal(doc, p):
            cited = source_links(doc)[-1]._p.find(qn("w:hyperlink"))
            target = doc.part.rels[cited.get(qn("r:id"))].target_ref
            seen = False
            for q in list(doc.paragraphs):
                seen = seen or q.text == SOURCE_HEADING
                if seen:
                    q._p.getparent().remove(q._p)
            _hyperlink(p, "the ministry said so", target)

        message = self.refusal(self.edited(False, relink_after_removal))
        self.assertIn("a new or changed link", message)
        self.assertNotIn("was deleted or changed", message)
        self.assertEqual(len(self.lines(message)), 1, message)

    def test_each_remedy_is_in_ordinary_words(self):
        cases = (
            (emoji, "an emoji or smiley ('\U0001F60A'): delete it"),
            (symbol("Wingdings", "F0E0"), "an arrow that Word made automatically from '->'"),
            (symbol("Wingdings", "F04A"), "a smiley that Word made automatically from ':)'"),
            (symbol("Arial", "00A7"), "a special symbol ('\u00a7')"),
            (symbol("Symbol", "F0B1"), "a special symbol: delete it and write it in words"),
            (page_number, "a page number that was added: delete the page number "
                          "[technical name: Word field PAGE] (in the page footer)"),
            (append_xml("<w:ruby/>"), "something Word added that cannot be read: type any words"),
        )
        for mutate, expected in cases:
            with self.subTest(expected):
                message = self.refusal(self.edited(False, mutate))
                self.assertIn(expected, message)
                self.assertEqual(len(self.lines(message)), 1, message)
                for jargon in ("AlternateContent", "a Word field", "a content control"):
                    self.assertNotIn(jargon, message.split("[")[0])

    def test_typed_footer_words_beside_a_page_number_are_still_reported(self):
        message = self.refusal(self.edited(False, page_number, footer_words))
        self.assertIn("delete the page number", message)
        self.assertIn("words added or changed in the page footer", message)

    def test_page_number_in_the_line_that_was_sent_is_one_problem(self):
        """The number in the sent footer line; then real words typed on that line too."""
        def in_line(doc, p):
            line = next(q for q in doc.sections[0].footer.paragraphs if q.text.strip())
            line._p.append(xml(
                '<w:fldSimple w:instr=" PAGE "><w:r><w:t>2</w:t></w:r></w:fldSimple>'))

        message = self.refusal(self.edited(False, in_line))
        self.assertIn("delete the page number", message)
        self.assertEqual(len(self.lines(message)), 1, message)
        message = self.refusal(self.edited(False, in_line, footer_words))
        self.assertIn("delete the page number", message)
        self.assertIn("words added or changed in the page footer", message)
        self.assertEqual(len(self.lines(message)), 2, message)

    @staticmethod
    def list_line(doc):
        """The sentence that opens the source list, just under its heading."""
        nodes = [q._p for q in doc.paragraphs]
        return doc.paragraphs[nodes.index(heading_paragraph(doc)._p) + 1]

    def follow_advice(self, data, article, last_line, leave=False):
        """Do what the message says, and only that; ``leave`` skips the last step."""
        message = self.refusal(data, article)
        self.assertEqual(len(self.lines(message)), 1, message)
        self.assertIn("directly under the last line of the article", message)
        doc = Document(BytesIO(data))
        last = next(n for n, q in enumerate(doc.paragraphs) if q.text.startswith(last_line))
        pasted = doc.paragraphs[last + 1].insert_paragraph_before(
            SOURCE_HEADING, style="Heading 2")
        for q in doc.paragraphs:
            if q._p is pasted._p or leave:
                continue
            if q.text.startswith(SOURCE_HEADING) or q.text == "Links":
                q._p.getparent().remove(q._p)
            elif q.text.endswith(SOURCE_HEADING):
                q.runs[-1].text = ""
        return WordReturnTests.save(doc)

    def lost_heading(self, article, change):
        """A returned draft without its source heading; also the article's last line."""
        seen = []

        def mutate(doc, p):
            heading = heading_paragraph(doc)
            nodes = [q._p for q in doc.paragraphs]
            before = doc.paragraphs[:nodes.index(heading._p)]
            seen.append(next(q for q in reversed(before) if q.text.strip()))
            change(doc, heading, seen[0])

        data = self.edited(article, mutate)
        return data, seen[0].text[:40]

    def test_pasting_the_heading_back_as_told_lets_the_file_in(self):
        """The advice, followed word for word, with a changed copy still in place."""
        def delete(doc, heading, last):
            heading._p.getparent().remove(heading._p)

        def rename(doc, heading, last):
            heading.text = "Links"

        def extend(doc, heading, last):
            heading.text = SOURCE_HEADING + " - check these"

        def restyle(doc, heading, last):
            heading.style = "Normal"

        def join(doc, heading, last):
            last.add_run(SOURCE_HEADING)
            heading._p.getparent().remove(heading._p)

        for article in (False, True):
            for change in (delete, rename, extend, restyle, join):
                with self.subTest(change.__name__, article=article):
                    data, last = self.lost_heading(article, change)
                    candidate, _ = reconstruct_return(
                        self.packets[article], self.follow_advice(data, article, last))
                    self.assertIn(last, candidate)
                    for stray in ("check these", "**Links**", SOURCE_HEADING,
                                  "These are links cited"):
                        self.assertNotIn(stray, article_text(candidate))
                    if change in (extend, restyle, join):
                        message = self.refusal(
                            self.follow_advice(data, article, last, leave=True), article)
                        self.assertIn(
                            "the words 'Source links for context' are still in the article"
                            if change is join else
                            "under 'Source links for context' are not read", message)

    def test_source_list_text_never_stays_in_the_article(self):
        """The list joined to the article, with and without its heading in place."""
        def join_list(doc, heading, last):
            line = self.list_line(doc)
            last.add_run(line.text)
            for gone in (line._p, heading._p):
                gone.getparent().remove(gone)

        def move_link(doc, heading, last):
            last._p.append(source_links(doc)[-1]._p.find(qn("w:hyperlink")))

        for article in (False, True):
            with self.subTest("joined", article=article):
                data, last = self.lost_heading(article, join_list)
                message = self.refusal(data, article)
                self.assertIn("1. the line that begins ", message)
                self.assertIn(last, message)
                self.assertIn("holds words from the source list, near 'These are links", message)
                # The heading pasted back, but the first step missed.
                doc = Document(BytesIO(self.follow_advice(data, article, last)))
                message = self.refusal(WordReturnTests.save(doc), article)
                self.assertIn("come from the source list, which is not part", message)
                joined = next(q for q in doc.paragraphs if q.text.startswith(last))
                self.list_line(doc).insert_paragraph_before(joined.runs[-1].text)
                joined.runs[-1].text = ""
                candidate, _ = reconstruct_return(
                    self.packets[article], WordReturnTests.save(doc))
                self.assertNotIn("These are links cited", article_text(candidate))
            with self.subTest("link", article=article):
                data, _ = self.lost_heading(article, move_link)
                message = self.refusal(data, article)
                self.assertIn("come from the source list, which is not part", message)
                self.assertEqual(len(self.lines(message)), 1, message)

    def opened(self, article):
        """An edited draft, and the last line of its article."""
        doc = Document(BytesIO(self.edited(article)))
        at = next(n for n, p in enumerate(doc.paragraphs) if p.text == SOURCE_HEADING)
        return doc, next(p for p in reversed(doc.paragraphs[:at]) if p.text.strip())

    def test_deleting_exactly_what_is_quoted_removes_all_source_text(self):
        """The editor deletes the quoted words and nothing else, round by round."""
        def reworded(text):
            return text.replace("not independently verified", "NOT YET checked")

        def unfinished(text):
            return text[:text.index("Ben will")]

        def second_half(text):
            return " " + text[text.index("Please flag"):]

        def unpunctuated(text):
            return " " + text[text.index("Ben will"):].rstrip(".")

        for article in (False, True):
            for change in (str, reworded, unfinished, second_half, unpunctuated):
                with self.subTest(change.__name__, article=article):
                    doc, last = self.opened(article)
                    source = self.list_line(doc).text
                    clean, _ = reconstruct_return(
                        self.packets[article], WordReturnTests.save(doc))
                    joined = last.add_run(change(source))
                    message = self.refusal(WordReturnTests.save(doc), article)
                    quoted = re.findall(r"'([^']+)'", message[
                        message.index("not part of the article: "):message.index(". Delete the")])
                    for words in quoted:
                        self.assertIn(words, joined.text)
                        joined.text = joined.text.replace(words, "")
                    left = joined.text.split()
                    if change is not reworded:
                        self.assertEqual(left, [])
                    candidate, _ = reconstruct_return(
                        self.packets[article], WordReturnTests.save(doc))
                    if not left:    # Every word and full stop of the editor's is kept.
                        self.assertEqual(article_text(candidate), article_text(clean))
                    self.assertEqual(
                        [n for n in range(len(left) - 4) if " ".join(left[n:n + 5]) in source], [])

    def test_short_phrases_shared_with_the_list_are_the_editors_own(self):
        """Fewer than five words in a row, and a source named in passing, are ordinary."""
        for article in (False, True):
            with self.subTest(article=article):
                doc, last = self.opened(article)
                own = (" Read it closely. Please flag any factual slips. The ministry will "
                       "check original wording. Links cited by the draft vary.")
                last.add_run(own + " See " + source_links(doc)[-1].text + ".")
                candidate, _ = reconstruct_return(
                    self.packets[article], WordReturnTests.save(doc))
                self.assertIn(own.strip(), article_text(candidate))

    def test_a_passage_is_found_beside_words_that_echo_the_list(self):
        for article in (False, True):
            for article_words in ("The claim is not independently verified.",
                                  "Neither account carries any publication approvals."):
                with self.subTest(article_words, article=article):
                    doc, last = self.opened(article)
                    last.add_run(" " + article_words + " These are links cited by")
                    message = self.refusal(WordReturnTests.save(doc), article)
                    self.assertIn("article: 'These are links cited by'. Delete", message)

    def test_lost_heading_steps_start_at_the_list_not_at_an_echo_of_it(self):
        for article in (False, True):
            with self.subTest(article=article):
                doc, _ = self.opened(article)
                body = next(p for p in doc.paragraphs if "An ordinary edit." in p.text)
                body.add_run(" They will check original wording, dates and more.")
                heading = heading_paragraph(doc)
                heading._p.getparent().remove(heading._p)
                message = self.refusal(WordReturnTests.save(doc), article)
                self.assertIn("the list includes the words 'These are links", message)

    def test_heading_words_left_behind_after_the_list_is_removed(self):
        """Nothing of the list is left but its heading, which no longer is one."""
        for article in (False, True):
            with self.subTest(article=article):
                doc, _ = self.opened(article)
                at = next(n for n, p in enumerate(doc.paragraphs) if p.text == SOURCE_HEADING)
                heading, *listed = doc.paragraphs[at:]
                heading.style = doc.styles["Normal"]
                for line in listed:
                    line._p.getparent().remove(line._p)
                self.assertIn("are still in the article",
                              self.refusal(WordReturnTests.save(doc), article))

    def test_list_lines_in_a_heading_style_stay_out_of_the_article(self):
        def join_heading(doc, heading, last):
            line = self.list_line(doc)
            heading.add_run(line.text)
            line._p.getparent().remove(line._p)

        def restyle_list(doc, p):
            for q in (self.list_line(doc), source_links(doc)[-1]):
                q.style = "Heading 2"

        for article in (False, True):
            with self.subTest(article=article):
                data, last = self.lost_heading(article, join_heading)
                doc = Document(BytesIO(self.follow_advice(data, article, last, leave=True)))
                joined = next(q for q in doc.paragraphs
                              if q.text.startswith(SOURCE_HEADING) and q.text != SOURCE_HEADING)
                joined.runs[0].text = ""
                candidate, _ = reconstruct_return(
                    self.packets[article], WordReturnTests.save(doc))
                self.assertNotIn("These are links cited", article_text(candidate))
        candidate, _ = reconstruct_return(self.packets[True], self.edited(True, restyle_list))
        self.assertNotIn("These are links cited", article_text(candidate))

    def test_heading_words_in_the_article(self):
        def own_sentence(doc, p):
            p.add_run(" The ministry gave no source links for context.")

        def with_a_note(doc, p):
            p.add_run(SOURCE_HEADING + " - check these")

        for article in (False, True):
            with self.subTest(article=article):
                candidate, _ = reconstruct_return(
                    self.packets[article], self.edited(article, own_sentence))
                self.assertIn("gave no source links for context.", article_text(candidate))
                message = self.refusal(self.edited(article, with_a_note), article)
                self.assertIn("move any words you added to them into your email", message)

    def test_words_typed_in_a_list_without_its_heading_never_reach_the_article(self):
        def on_the_first_line(doc, heading, last):
            self.list_line(doc).add_run(" ZEBRA note.")
            heading._p.getparent().remove(heading._p)

        def in_place_of_the_first_line(doc, heading, last):
            self.list_line(doc).text = "ZEBRA note."
            heading._p.getparent().remove(heading._p)

        def above_the_first_line(doc, heading, last):
            self.list_line(doc).insert_paragraph_before("ZEBRA note.")
            heading.style = "Normal"

        for article in (False, True):
            for change in (on_the_first_line, in_place_of_the_first_line, above_the_first_line):
                with self.subTest(change.__name__, article=article):
                    data, last = self.lost_heading(article, change)
                    message = self.refusal(self.follow_advice(data, article, last), article)
                    self.assertIn("under 'Source links for context' are not read", message)

    def test_a_cited_address_kept_in_the_article_is_not_taken_for_the_list(self):
        def keep_one(doc, p):
            cited = source_links(doc)[-1]._p.find(qn("w:hyperlink"))
            target = doc.part.rels[cited.get(qn("r:id"))].target_ref
            seen = False
            for q in list(doc.paragraphs):
                seen = seen or q.text == SOURCE_HEADING
                if seen:
                    q._p.getparent().remove(q._p)
            _hyperlink(p, target, target)

        for article in (False, True):
            reconstruct_return(self.packets[article], self.edited(article, keep_one))

    def test_heading_messages_say_what_is_wrong(self):
        def styled(old, new):
            def mutate(doc, p):
                next(q for q in doc.paragraphs if q.style.name == old).style = new
            return mutate

        def retitled(doc, p):
            next(q for q in doc.paragraphs if q.style.name.startswith("Heading")
                 and q.text != SOURCE_HEADING).text = "A new heading"

        def line_after_title(doc, p):
            next(q for q in doc.paragraphs if q.style.name == "Subtitle"
                 ).insert_paragraph_before("ZEBRA line")

        def split(style):
            def mutate(doc, p):
                next(q for q in doc.paragraphs if q.style.name == style
                     ).insert_paragraph_before("First half", style=style)
            return mutate

        def heading_above_subtitle(doc, p):
            next(q for q in doc.paragraphs if q.style.name == "Subtitle"
                 ).insert_paragraph_before("ZEBRA head", style="Heading 2")

        message = self.refusal(self.edited(True, heading_above_subtitle), True)
        self.assertIn("comes before the subtitle: 'ZEBRA head'", message)
        self.assertNotIn("the article,", message)
        for article in (False, True):
            with self.subTest(article=article):
                for style in ("Title", "Subtitle"):
                    self.assertIn(
                        "the %s is on more than one line" % style.lower(),
                        self.refusal(self.edited(article, split(style)), article))
                for old, gone in (("Title", "the title"), ("Subtitle", "the subtitle")):
                    message = self.refusal(self.edited(article, styled(old, "Normal")), article)
                    self.assertIn("in the Word style it had there", message)
                    self.assertIn("not found: " + gone, message)
                message = self.refusal(self.edited(article, line_after_title), article)
                self.assertIn("between the title and the subtitle ('ZEBRA line')", message)
        self.assertIn("('A new heading')", self.refusal(self.edited(False, retitled)))

    def test_an_empty_line_in_a_heading_style_is_ignored(self):
        def blank_lines(doc, p):
            for q in list(doc.paragraphs):
                if q.style.name.startswith("Heading") or q.style.name in ("Title", "Subtitle"):
                    q.insert_paragraph_before("", style=q.style.name)

        for article in (False, True):
            plain, _ = reconstruct_return(self.packets[article], self.edited(article))
            candidate, _ = reconstruct_return(
                self.packets[article], self.edited(article, blank_lines))
            self.assertEqual(candidate, plain)

    def test_untracked_words_in_a_page_header_are_refused(self):
        def header_words(doc, p):
            doc.sections[0].header.paragraphs[0].add_run("A header note.")

        for article in (False, True):
            message = self.refusal(self.edited(article, header_words), article)
            self.assertIn("words added or changed in the page header are not read", message)

    def test_changes_tracked_only_in_a_header_or_footer_are_refused(self):
        def tracked(place, tag):
            def mutate(doc, p):
                line = getattr(doc.sections[0], place).paragraphs[0]
                if tag == "w:ins" or not line.runs:
                    line._p.append(xml(
                        '<w:ins w:id="7" w:author="E"><w:r><w:t>Tracked words</w:t></w:r></w:ins>'))
                    return
                run = line.runs[0]._r
                made = element("w:del", id="7")
                run.addprevious(made)
                made.append(run)
                for text in run.iter(qn("w:t")):
                    text.tag = qn("w:delText")
            return mutate

        for article in (False, True):
            for place in ("header", "footer"):
                for tag in ("w:ins", "w:del"):
                    with self.subTest(place, tag=tag, article=article):
                        message = self.refusal(self.edited(article, tracked(place, tag)), article)
                        self.assertIn("this keeps your edits", message)
                        self.assertIn("in the page " + place, message)
                        self.assertEqual(len(self.lines(message)), 1, message)

    def test_page_wording_around_page_numbers_is_one_problem(self):
        def page_of_pages(doc, p):
            doc.sections[0].footer._element.append(xml(
                '<w:p><w:r><w:t xml:space="preserve">Page </w:t></w:r>'
                '<w:fldSimple w:instr=" PAGE "><w:r><w:t>1</w:t></w:r></w:fldSimple>'
                '<w:r><w:t xml:space="preserve"> of </w:t></w:r>'
                '<w:fldSimple w:instr=" NUMPAGES "><w:r><w:t>9</w:t></w:r></w:fldSimple></w:p>'))

        message = self.refusal(self.edited(False, page_of_pages))
        self.assertIn("delete the page number", message)
        self.assertEqual(len(self.lines(message)), 1, message)

    def test_a_box_of_words_with_a_page_number_is_named_as_a_box(self):
        def chapter_box(doc, p):
            p._p.addnext(xml(
                '<w:sdt><w:sdtContent><w:p><w:r><w:t xml:space="preserve">Chapter words </w:t>'
                '</w:r><w:fldSimple w:instr=" PAGE "><w:r><w:t>2</w:t></w:r></w:fldSimple>'
                "</w:p></w:sdtContent></w:sdt>"))

        message = self.refusal(self.edited(False, chapter_box))
        self.assertIn("type its words as ordinary paragraphs, then delete the box", message)
        self.assertIn("Chapter words", message)
        self.assertNotIn("delete the page number", message)
        self.assertEqual(len(self.lines(message)), 1, message)

    def test_a_table_is_reported_after_its_neighbour(self):
        message = self.refusal(self.edited(True, table), True)
        self.assertIn("(just after the paragraph beginning 'The Tavaran Navy", message)

    def test_outside_words_offer_both_actions_and_are_reported_once(self):
        def linked_note(doc, p):
            _hyperlink(doc.add_paragraph("See "), "this page", "https://example.gov/x")

        def struck_note(doc, p):
            doc.add_paragraph().add_run("A struck note.").font.strike = True

        for mutate in (words_after_sources, words_above_title, footer_words,
                       linked_note, struck_note):
            with self.subTest(mutate.__name__):
                message = self.refusal(self.edited(False, mutate))
                self.assertIn("into the article or your email, or undo the change", message)
                self.assertEqual(len(self.lines(message)), 1, message)
        message = self.refusal(self.edited(False, retargeted_link))
        self.assertIn("undo the change, and if you want the new address used, put it in your email", message)

    def test_a_tracked_change_is_reported_once(self):
        def tracked_heading(doc, p):
            run = heading_paragraph(doc).runs[0]._r
            run.find(qn("w:t")).tag = qn("w:delText")
            made = element("w:del", id="9")
            run.addprevious(made)
            made.append(run)

        message = self.refusal(self.edited(True, tracked_heading), True)
        self.assertIn("tracked changes", message)
        self.assertEqual(len(self.lines(message)), 1, message)

    def test_a_boxed_page_number_and_a_text_box_keep_their_own_words(self):
        boxed = append_xml(
            "<w:r><w:pict><w:txbxContent><w:p><w:fldSimple w:instr=\" PAGE \"><w:r><w:t>2</w:t>"
            "</w:r></w:fldSimple></w:p></w:txbxContent></w:pict></w:r>")
        message = self.refusal(self.edited(False, boxed))
        self.assertIn("a page number that was added", message)
        self.assertEqual(len(self.lines(message)), 1, message)
        box = next(mutate for label, mutate, _ in REFUSED if label == "text box")
        self.assertIn("a text box ('Boxed'): type its words", self.refusal(self.edited(False, box)))

    def test_hidden_runs_without_words_do_not_stop_the_file(self):
        def hidden_blank(doc, p):
            p.add_run("").font.hidden = True
            p.add_run(" ").font.hidden = True

        candidate, _ = reconstruct_return(self.packets[False], self.edited(False, hidden_blank))
        self.assertIn("An ordinary edit.", candidate)

    def test_style_based_formatting_and_hyphens(self):
        def styled(name, attribute):
            def mutate(doc, p):
                made = doc.styles.add_style(name, 2)
                setattr(made.font, attribute, True)
                p.add_run(" styled words").style = made
            return mutate

        self.assertIn("struck-through", self.refusal(self.edited(False, styled("S", "strike"))))
        self.assertIn("hidden text", self.refusal(self.edited(False, styled("H", "hidden"))))

        def marks(doc, p):
            p._p.append(element("w:moveFromRangeStart", id="1", name="move1"))
            p._p.append(xml("<w:r><w:t xml:space=\"preserve\"> Sino</w:t><w:noBreakHyphen/>"
                            "<w:t>Tavaran.</w:t></w:r>"))

        candidate, _ = reconstruct_return(self.packets[False], self.edited(False, marks))
        self.assertIn("Sino-Tavaran.", candidate)

    def test_scheme_and_host_capitals_are_not_a_changed_link(self):
        def relink(change):
            def mutate(doc, p):
                link = source_links(doc)[0]._p.find(qn("w:hyperlink"))
                url = doc.part.rels[link.get(qn("r:id"))].target_ref
                link.set(qn("r:id"), doc.part.relate_to(
                    change(url), RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
            return mutate

        def capitals(url):
            scheme, rest = url.split("://")
            host, slash, path = rest.partition("/")
            return scheme.upper() + "://" + host.upper() + slash + path

        for change in (capitals, lambda url: url + "/", lambda url: url.replace("e", "%65", 1)
                       if "e" in url.split("/", 3)[-1] else url):
            candidate, _ = reconstruct_return(
                self.packets[False], self.edited(False, relink(change)))
            self.assertIn("An ordinary edit.", candidate)
        message = self.refusal(self.edited(False, relink(lambda url: url + "/PATH")))
        self.assertIn("whose address would be lost", message)

        def typed(doc, p):
            p.add_run(" See ")
            _hyperlink(p, "WWW.Example.gov/report", "http://www.example.gov/report")

        reconstruct_return(self.packets[False], self.edited(False, typed))

    def test_marks_that_are_not_carried_are_listed_not_refused(self):
        def highlight(doc, p):
            p.add_run(" marked").font.highlight_color = 7

        def numbered(doc, p):
            following = doc.add_paragraph("Numbered point.", style="List Number")
            p._p.addnext(following._p)

        def capitals(doc, p):
            p.add_run(" loud").font.all_caps = True

        def shaded(doc, p):
            p.add_run(" shaded")._r.get_or_add_rPr().append(element("w:shd", fill="FFFF00"))

        for article in (False, True):
            plain, receipt = reconstruct_return(self.packets[article], self.edited(article))
            self.assertEqual(receipt["not_carried"], [])
            for mutate, what in ((highlight, "highlighting"), (shaded, "highlighting"),
                                 (numbered, "list numbering or bullets"),
                                 (capitals, "all-capitals formatting")):
                with self.subTest(what, article=article):
                    _, receipt = reconstruct_return(
                        self.packets[article], self.edited(article, mutate))
                    self.assertEqual(len(receipt["not_carried"]), 1, receipt)
                    self.assertTrue(receipt["not_carried"][0].startswith("not carried: " + what))
                    self.assertIn("paragraph beginning '", receipt["not_carried"][0])

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "original.txt").write_text(self.packets[False], encoding="utf-8")
            (root / "edited.docx").write_bytes(self.edited(False, highlight))
            output = io.StringIO()
            with redirect_stdout(output):
                main(["--original", str(root / "original.txt"),
                      "--edited-word", str(root / "edited.docx"),
                      "--out", str(root / "candidate.txt")])
        self.assertIn("not carried: highlighting in the paragraph beginning", output.getvalue())

    def test_tracked_change_advice_never_throws_the_edits_away(self):
        message = self.refusal(self.edited(False, wrapped("w:ins")))
        self.assertIn("reject any change you do not want, then choose Review > Accept All "
                      "(this keeps your edits) and turn off Track Changes", message)
        self.assertNotIn("Reject All", message)

    def test_analysis_of_a_word_return_says_what_was_dropped(self):
        def highlight(doc, p):
            p.add_run(" marked").font.highlight_color = 7

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "original.txt").write_text(self.packets[False], encoding="utf-8")
            (root / "edited.docx").write_bytes(self.edited(False, highlight))
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(analyzer.main([
                    "--original", str(root / "original.txt"),
                    "--edited-word", str(root / "edited.docx"),
                    "--out", str(root / "analysis.md")]), 0)
            self.assertTrue((root / "analysis.md").is_file())
        self.assertIn("not carried: highlighting in the paragraph beginning", output.getvalue())

    def test_a_highlight_alone_is_still_mentioned(self):
        document = Document(BytesIO(render_editor_docx(self.packets[True])))
        next(p for p in document.paragraphs if p.text.startswith("The Tavaran Navy")
             ).runs[0].font.highlight_color = 7
        message = self.refusal(WordReturnTests.save(document), True)
        self.assertIn("no edits", message)
        self.assertIn("not carried: highlighting", message)

    def test_five_problems_run_from_top_to_bottom(self):
        def table_at_end_of_article(doc, p):
            q = heading_paragraph(doc)
            made = doc.add_table(rows=1, cols=1)
            made.cell(0, 0).text = "A table sentence."
            q._p.addprevious(made._tbl)

        message = self.refusal(self.edited(
            True, page_number, table_at_end_of_article, emoji,
            words_above_title, words_after_sources), True)
        lines = self.lines(message)
        self.assertEqual(len(lines), 5, message)
        for line, expected in zip(lines, ("above the title", "emoji or smiley", "a table:",
                                          "under 'Source links", "page number")):
            self.assertIn(expected, line)


if __name__ == "__main__":
    unittest.main()
