"""Offline tests for the hold-only Japan MOD MSIP label screen.

All PDFs are SYNTHETIC, built in memory; every label GUID and name is invented.
"""
import io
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


def test_allowlist_is_empty_until_founder_decision():
    assert screen.MSIP_LABEL_ALLOWLIST == {}


def test_unlabelled_pdf_gets_no_msip_hold():
    assert screen.msip_hold(pdf({"/Title": "synthetic"})) is None


def test_any_label_holds_while_allowlist_is_empty():
    assert screen.msip_hold(pdf(labelled())) == "japan_mod_msip_label_not_allowlisted"


def xmp_element(name=NAME):
    return (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><pdfx:MSIP_Label_' + GUID.encode()
            + b'_Name>' + name.encode() + b'</pdfx:MSIP_Label_' + GUID.encode()
            + b'_Name></x:xmpmeta>')


def xmp_attribute(name=NAME):
    return (b'<rdf:Description pdfx:MSIP_Label_' + GUID.encode() + b'_Name="'
            + name.encode() + b'"/>')


def test_xmp_only_label_holds():
    assert screen.msip_hold(pdf(xmp=xmp_element())) == \
        "japan_mod_msip_label_not_allowlisted"


def test_allowlisted_label_in_xmp_reads_its_name_not_the_closing_tag():
    with patch.dict(screen.MSIP_LABEL_ALLOWLIST, {GUID: NAME}):
        assert screen.msip_hold(pdf(xmp=xmp_element())) is None
        assert screen.msip_hold(pdf(xmp=xmp_attribute())) is None
        assert screen.msip_hold(pdf(labelled(), xmp=xmp_element())) is None
        assert screen.msip_hold(pdf(labelled(), xmp=xmp_element("Other"))) == \
            "japan_mod_msip_label_name_mismatch"
        assert screen.msip_hold(pdf(xmp=xmp_element(""))) == \
            "japan_mod_msip_label_name_mismatch"


def test_allowlisted_label_with_exact_name_passes_mechanics_only():
    with patch.dict(screen.MSIP_LABEL_ALLOWLIST, {GUID: NAME}):
        assert screen.msip_hold(pdf(labelled())) is None
        assert screen.msip_hold(pdf(labelled(name="Other"))) == \
            "japan_mod_msip_label_name_mismatch"
        nameless = {k: v for k, v in labelled().items() if not k.endswith("_Name")}
        assert screen.msip_hold(pdf(nameless)) == \
            "japan_mod_msip_label_name_unresolved"
        second = {**labelled(), **labelled(guid="99999999-1111-2222-3333-444444444444")}
        assert screen.msip_hold(pdf(second)) == "japan_mod_msip_label_not_allowlisted"


def test_unrecognized_msip_key_holds():
    assert screen.msip_hold(pdf({"/MSIP_Something": "x"})) == \
        "japan_mod_msip_metadata_unrecognized"


def test_unreadable_pdf_holds():
    assert screen.msip_hold(b"%PDF-1.7 not really a pdf MSIP_Label_") == \
        "japan_mod_msip_metadata_unreadable"
    assert screen.msip_hold(b"") == "japan_mod_msip_pdf_bytes_invalid"
    assert screen.msip_hold("text") == "japan_mod_msip_pdf_bytes_invalid"


def test_hold_codes_never_carry_label_values():
    code = screen.msip_hold(pdf(labelled()))
    assert GUID not in code and NAME not in code


def test_result_is_a_code_or_none_never_an_exception_receipt():
    for raw in (pdf(), pdf(labelled())):
        result = screen.msip_hold(raw)
        assert result is None or type(result) is str
