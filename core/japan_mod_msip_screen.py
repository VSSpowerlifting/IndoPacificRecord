"""Hold-only screen for Microsoft MSIP sensitivity labels in Japan MOD PDFs.

The 7 November review of the archived MOD news PDF found Microsoft
Information Protection (MSIP) sensitivity-label keys in its metadata. What a
label means for reuse is a human judgment, so the founder owns an allowlist
(decision (b) in ``docs/engineering/JAPAN_MOD_SOURCE_USE_RESOLUTION_2026-12.md``),
deferred on 5 December 2026. Until entries are recorded, every labelled PDF
holds.

This is a **hold helper, not an ``exception_replay``**. It returns a fixed hold
code or ``None``. ``None`` means only "no MSIP hold": it says nothing about
third-party text, separate terms, media or the text layer, which the
Japanese text-layer exception screen (not yet built) must decide. Nothing
here is wired to a collector, workflow or processor.

Label identifiers, names and values are compared in memory and never appear
in a hold code, a return value or a log.
"""
from __future__ import annotations

import io
import re
from typing import Dict, Optional

# Founder decision (b): lower-case label GUID -> exact label display name,
# each entry recorded with the founder's determination that the label implies
# no restriction on first-party text reuse. Empty until that decision.
MSIP_LABEL_ALLOWLIST: Dict[str, str] = {}

MAX_PDF_BYTES = 50_000_000
_GUID = r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}"
_INFO_KEY = re.compile(r"/?MSIP_Label_(" + _GUID + r")_([A-Za-z]+)\Z")
# Element form (opening tag only, so a closing tag never yields an empty name)
# or attribute form.
_XMP_NAME = re.compile(
    rb"(?:<(?:[\w.-]+:)?MSIP_Label_(" + _GUID.encode() + rb")_Name>([^<]*)<"
    rb"|[\s:]MSIP_Label_(" + _GUID.encode() + rb")_Name\s*=\s*\"([^\"]*)\")")
_XMP_GUID = re.compile(rb"MSIP_Label_(" + _GUID.encode() + rb")_")
_MARKER = b"MSIP_Label"


class _Unrecognized(Exception):
    """MSIP metadata present in a form this screen does not parse."""


def _labels(raw: bytes):
    """Return {guid: set(names)} or raise ValueError when unreadable."""
    from pypdf import PdfReader  # local: keep import cost off unrelated paths

    reader = PdfReader(io.BytesIO(raw), strict=False)
    if reader.is_encrypted:
        raise ValueError("encrypted")
    labels: Dict[str, set] = {}
    info = reader.metadata or {}
    for key in list(info.keys()):
        if "MSIP" not in str(key).upper():
            continue
        match = _INFO_KEY.fullmatch(str(key))
        if match is None:
            raise _Unrecognized()
        guid = match.group(1).lower()
        names = labels.setdefault(guid, set())
        if match.group(2) == "Name":
            names.add(str(info[key]))
    root = reader.trailer["/Root"]
    xmp = root.get("/Metadata") if hasattr(root, "get") else None
    if xmp is not None:
        data = xmp.get_object().get_data()
        for match in _XMP_GUID.finditer(data):
            labels.setdefault(match.group(1).decode().lower(), set())
        for match in _XMP_NAME.finditer(data):
            guid = match.group(1) or match.group(3)
            value = match.group(2) if match.group(1) else match.group(4)
            labels[guid.decode().lower()].add(value.decode("utf-8", "strict"))
        if _MARKER in data and not labels:
            raise _Unrecognized()
    return labels


def msip_hold(raw: bytes) -> Optional[str]:
    """Fixed hold code, or None when no MSIP label needs a founder decision."""
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_PDF_BYTES:
        return "japan_mod_msip_pdf_bytes_invalid"
    try:
        labels = _labels(raw)
    except _Unrecognized:
        return "japan_mod_msip_metadata_unrecognized"
    except Exception:  # any parser failure is a hold, never a pass
        return "japan_mod_msip_metadata_unreadable"
    if not labels and _MARKER in raw:
        # A marker the parser did not surface (e.g. an orphan object).
        return "japan_mod_msip_metadata_unrecognized"
    for guid, names in labels.items():
        allowed = MSIP_LABEL_ALLOWLIST.get(guid)
        if allowed is None:
            return "japan_mod_msip_label_not_allowlisted"
        if not names:
            return "japan_mod_msip_label_name_unresolved"
        if names != {allowed}:
            return "japan_mod_msip_label_name_mismatch"
    return None
