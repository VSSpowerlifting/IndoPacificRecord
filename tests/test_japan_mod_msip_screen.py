"""Offline tests for the hold-only Japan MOD MSIP label screen.

All PDFs are SYNTHETIC, built in memory; every label GUID and name is invented.
"""
import io
import unittest
from unittest.mock import patch

from pypdf import PdfWriter
from pypdf.generic import NameObject, StreamObject

from core import japan_mod_msip_screen as screen

GUID = "00000000-1111-2222-3333-444444444444"
NAME = "Synthetic Label"


def pdf(info=None, xmp=None):
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    if info:
        writer.add_metadata(info)
    if xmp is not None:
        stream = StreamObject()
        stream.set_data(xmp)
        stream[NameObject("/Type")] = NameObject("/Metadata")
        stream[NameObject("/Subtype")] = NameObject("/XML")
        writer._root_object[NameObject("/Metadata")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def labelled(guid=GUID, name=NAME):
    prefix = "/MSIP_Label_" + guid + "_"
    return {prefix + "Enabled": "true", prefix + "Name": name,
            prefix + "SiteId": "synthetic-site"}


def xmp_element(name=NAME):
    return (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><pdfx:MSIP_Label_' + GUID.encode()
            + b'_Name>' + name.encode() + b'</pdfx:MSIP_Label_' + GUID.encode()
            + b'_Name></x:xmpmeta>')


def xmp_attribute(name=NAME):
    return (b'<rdf:Description pdfx:MSIP_Label_' + GUID.encode() + b'_Name="'
            + name.encode() + b'"/>')


class JapanModMsipScreenTests(unittest.TestCase):
    def test_allowlist_is_empty_until_founder_decision(self):
        self.assertEqual(screen.MSIP_LABEL_ALLOWLIST, {})

    def test_unlabelled_pdf_gets_no_msip_hold(self):
        self.assertIsNone(screen.msip_hold(pdf({"/Title": "synthetic"})))

    def test_any_label_holds_while_allowlist_is_empty(self):
        self.assertEqual(screen.msip_hold(pdf(labelled())),
                         "japan_mod_msip_label_not_allowlisted")

    def test_xmp_only_label_holds(self):
        self.assertEqual(screen.msip_hold(pdf(xmp=xmp_element())),
                         "japan_mod_msip_label_not_allowlisted")

    def test_allowlisted_label_in_xmp_reads_its_name_not_the_closing_tag(self):
        with patch.dict(screen.MSIP_LABEL_ALLOWLIST, {GUID: NAME}):
            self.assertIsNone(screen.msip_hold(pdf(xmp=xmp_element())))
            self.assertIsNone(screen.msip_hold(pdf(xmp=xmp_attribute())))
            self.assertIsNone(screen.msip_hold(pdf(labelled(), xmp=xmp_element())))
            self.assertEqual(
                screen.msip_hold(pdf(labelled(), xmp=xmp_element("Other"))),
                "japan_mod_msip_label_name_mismatch")
            self.assertEqual(
                screen.msip_hold(pdf(xmp=xmp_element(""))),
                "japan_mod_msip_label_name_mismatch")

    def test_allowlisted_label_with_exact_name_passes_mechanics_only(self):
        with patch.dict(screen.MSIP_LABEL_ALLOWLIST, {GUID: NAME}):
            self.assertIsNone(screen.msip_hold(pdf(labelled())))
            self.assertEqual(screen.msip_hold(pdf(labelled(name="Other"))),
                             "japan_mod_msip_label_name_mismatch")
            nameless = {k: v for k, v in labelled().items()
                        if not k.endswith("_Name")}
            self.assertEqual(screen.msip_hold(pdf(nameless)),
                             "japan_mod_msip_label_name_unresolved")
            second = {**labelled(),
                      **labelled(guid="99999999-1111-2222-3333-444444444444")}
            self.assertEqual(screen.msip_hold(pdf(second)),
                             "japan_mod_msip_label_not_allowlisted")

    def test_unrecognized_msip_key_holds(self):
        self.assertEqual(screen.msip_hold(pdf({"/MSIP_Something": "x"})),
                         "japan_mod_msip_metadata_unrecognized")

    def test_unreadable_pdf_holds(self):
        self.assertEqual(
            screen.msip_hold(b"%PDF-1.7 not really a pdf MSIP_Label_"),
            "japan_mod_msip_metadata_unreadable")
        self.assertEqual(screen.msip_hold(b""), "japan_mod_msip_pdf_bytes_invalid")
        self.assertEqual(screen.msip_hold("text"), "japan_mod_msip_pdf_bytes_invalid")

    def test_hold_codes_never_carry_label_values(self):
        code = screen.msip_hold(pdf(labelled()))
        self.assertNotIn(GUID, code)
        self.assertNotIn(NAME, code)

    def test_result_is_a_code_or_none_never_an_exception_receipt(self):
        for raw in (pdf(), pdf(labelled())):
            with self.subTest(raw_length=len(raw)):
                result = screen.msip_hold(raw)
                self.assertTrue(result is None or type(result) is str)


if __name__ == "__main__":
    unittest.main()
