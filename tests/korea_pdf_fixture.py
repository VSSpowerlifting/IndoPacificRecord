"""Synthetic Hangul PDFs for the Korea MND PDF-only lane (founder decision 2).

Built at test time from text written for these tests; no government PDF is
copied. Each page is one Type0 (Identity-H) font run per line with a
ToUnicode CMap, the way Korean word processors export text, and no embedded
font program. ``unicode`` overrides what a glyph maps back to, which lets a
test plant replacement or private-use characters in the extracted text.
"""
from __future__ import annotations

TITLE = "국방부, 한미 연합 방위태세 점검 회의 개최"
PAGES = (
    (
        TITLE,
        "□ 국방부는 12월 4일 서울 용산에서 한미 연합 방위태세 점검 회의를 개최하였다.",
        "ㅇ 이번 회의에서는 연합 연습 결과와 향후 훈련 계획을 함께 점검하였다.",
        "- 양측은 굳건한 연합 방위태세를 유지하기로 하였다.",
    ),
    (
        "□ 국방부 관계자는 앞으로도 긴밀한 협력을 이어 나가겠다고 밝혔다.",
        "ㅇ 회의에는 양국 국방 당국 관계자 30여 명이 참석하였다.",
        "배포일시 2026. 12. 4.(목) 담당 국방정책실",
    ),
)


def _utf16(text):
    return text.encode("utf-16-be").hex().upper()


def hangul_pdf(pages=PAGES, *, unicode=None, blank_pages=()):
    """Return PDF bytes whose text layer is ``pages`` (a tuple of line tuples).

    ``unicode`` maps a character to the string its glyph's ToUnicode entry
    claims instead; ``blank_pages`` lists 0-based pages given no content.
    """
    unicode = dict(unicode or {})
    chars = sorted({ch for page in pages for line in page for ch in line})
    cid = {ch: index + 1 for index, ch in enumerate(chars)}
    cmap_lines = [
        "/CIDInit /ProcSet findresource begin", "12 dict begin", "begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
        "/CMapName /IPR-Test-UCS def", "/CMapType 2 def",
        "1 begincodespacerange", "<0000> <FFFF>", "endcodespacerange",
    ]
    entries = ["<%04X> <%s>" % (cid[ch], _utf16(unicode.get(ch, ch))) for ch in chars]
    for start in range(0, len(entries), 100):
        chunk = entries[start:start + 100]
        cmap_lines += ["%d beginbfchar" % len(chunk), *chunk, "endbfchar"]
    cmap_lines += ["endcmap", "CMapName currentdict /CMap defineresource pop",
                   "end", "end"]
    cmap = "\n".join(cmap_lines).encode("ascii")

    objects = {}
    page_ids = []
    next_id = 7
    for number, page in enumerate(pages):
        if number in blank_pages:
            body = b""
        else:
            ops = ["BT", "/F1 11 Tf", "14 TL", "56 780 Td"]
            for line in page:
                ops.append("<%s> Tj T*" % "".join("%04X" % cid[ch] for ch in line))
            ops.append("ET")
            body = "\n".join(ops).encode("ascii")
        content_id, page_id = next_id, next_id + 1
        next_id += 2
        objects[content_id] = (b"<< /Length %d >>\nstream\n" % len(body)
                               + body + b"\nendstream")
        objects[page_id] = (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % content_id)
        page_ids.append(page_id)
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[2] = (b"<< /Type /Pages /Count %d /Kids [%s] >>"
                  % (len(page_ids), b" ".join(b"%d 0 R" % i for i in page_ids)))
    objects[3] = (b"<< /Type /Font /Subtype /Type0 /BaseFont /IPRTestGothic "
                  b"/Encoding /Identity-H /DescendantFonts [4 0 R] /ToUnicode 6 0 R >>")
    objects[4] = (b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /IPRTestGothic "
                  b"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
                  b"/FontDescriptor 5 0 R /DW 1000 /CIDToGIDMap /Identity >>")
    objects[5] = (b"<< /Type /FontDescriptor /FontName /IPRTestGothic /Flags 4 "
                  b"/FontBBox [0 -200 1000 900] /ItalicAngle 0 /Ascent 900 "
                  b"/Descent -200 /CapHeight 700 /StemV 80 >>")
    objects[6] = (b"<< /Length %d >>\nstream\n" % len(cmap) + cmap + b"\nendstream")

    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = {}
    for number in sorted(objects):
        offsets[number] = len(out)
        out += b"%d 0 obj\n" % number + objects[number] + b"\nendobj\n"
    xref = len(out)
    size = max(objects) + 1
    out += b"xref\n0 %d\n0000000000 65535 f \n" % size
    for number in range(1, size):
        out += b"%010d 00000 n \n" % offsets[number]
    out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (size, xref))
    return bytes(out)
