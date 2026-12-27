"""Korea MND PDF-only releases (founder decision 2, 7 December 2026).

An MND release with no HWPX and exactly one PDF labelled [국방부 보도자료]
is collected from that PDF under a whole-document Korean extraction rule.
Offline only: release pages are public fixture markup relabelled in memory,
and every PDF is synthetic (tests/korea_pdf_fixture.py).
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from core import korea_official_metadata_admission as metadata_admission
from core.collection import status as st
from core import korea_published_originals as registry
from core.korea_published_originals import (
    DOCUMENT_FORMAT, URL_PREFIX, PublishedKoreaHold, is_pdf_derived,
    read_release_index, render_original_page,
)
from processing import pdf_text
from processing.pdf_text import (
    INCOMPLETE_PAGES, KOREAN_PDF_TEXT_RULE, MALFORMED, UNRELIABLE_TEXT,
    extract_korean_pdf_text, korean_lines, screen_korean_text,
)
from scraper.sources.kr_dapa_policy_briefing import KoreaDapaPolicyAdapter
from scraper.sources.kr_policy_briefing import (
    KoreaPolicyAdapter, NO_HWPX_ATTACHMENT, NoHwpxAttachment,
    PDF_BODY_SCOPE, PDF_ORIGINAL_TEXT_HELD, mnd_pdf_original,
)
from scripts import stage_korea_production_candidates as stage
from scripts.audit_korea_source_fidelity import source_compare
from scripts.private_country_desk_reader import ReaderHold, _row as reader_row
from tests import test_korea_corpus_bridge as bridge_tests
from tests.korea_pdf_fixture import PAGES, TITLE, hangul_pdf
from tests.test_indonesia_korea_shadow import (
    KR_ATTACHMENT_CAP, KR_LISTING, TARGET, Case, Response, adapter, download_links,
    korea_pair, oversized, pdf_zip_only, runner, two_release_listing,
)

DOWNLOAD = "https://www.korea.kr/common/download.do?fileId=%s&tblKey=GMN"
PDF_LABEL = "261204 [국방부 보도자료] synthetic release_게시.pdf"
ZIP_LABEL = "[국방부 보도사진] synthetic release photos.zip"


def mnd_pdf_page(page, pdf_label=PDF_LABEL, zip_label=ZIP_LABEL):
    """The observed MND PDF-only pattern on public fixture markup."""
    text = pdf_zip_only(page).decode("utf-8")
    text = text.replace("synthetic release_게시.pdf", pdf_label, 1)
    text = text.replace("synthetic release photos.zip", zip_label, 1)
    return text.encode("utf-8")


def release_title(page, url):
    probe, _ = adapter("korea")
    try:
        probe.metadata(page.decode("utf-8"), url)
    except NoHwpxAttachment as missing:
        return missing.title
    raise AssertionError("fixture page still publishes an HWPX")


def release_pdf(title, **options):
    return hangul_pdf(((title,) + PAGES[0][1:], PAGES[1]), **options)


class Selection(unittest.TestCase):
    def test_pdf_beside_photo_zip_selects_the_marked_pdf(self):
        links = [(DOWNLOAD % "1", PDF_LABEL), (DOWNLOAD % "2", ZIP_LABEL)]
        self.assertEqual(mnd_pdf_original(links), (DOWNLOAD % "1", PDF_LABEL))
        self.assertEqual(mnd_pdf_original(list(reversed(links))),
                         (DOWNLOAD % "1", PDF_LABEL))

    def test_the_label_is_read_with_or_without_its_space(self):
        """newsId 156795363 (24 December 2026) printed the label without it."""
        for label in ("261224 [국방부보도자료] synthetic release.pdf",
                      "261224 [국방부  보도자료] synthetic release.pdf",
                      "261224 [국방부\u00a0보도자료 ] synthetic release.pdf"):
            with self.subTest(label):
                links = [(DOWNLOAD % "1", label),
                         (DOWNLOAD % "2", "261224 [국방부보도사진] synthetic release.JPG")]
                self.assertEqual(mnd_pdf_original(links), (DOWNLOAD % "1", label))

    def test_zero_or_several_matches_keep_the_hold(self):
        for name, links in (
            ("unmarked PDF", [(DOWNLOAD % "1", "synthetic release_게시.pdf"),
                              (DOWNLOAD % "2", ZIP_LABEL)]),
            ("ZIP only", [(DOWNLOAD % "2", ZIP_LABEL)]),
            ("marked ZIP", [(DOWNLOAD % "2", "[국방부 보도자료] 사진.zip")]),
            ("marked HWP", [(DOWNLOAD % "3", "[국방부 보도자료] 원문.hwp")]),
            ("photo-marked PDF", [(DOWNLOAD % "4", "[국방부 보도사진] 사진.pdf")]),
            ("two marked PDFs", [(DOWNLOAD % "1", PDF_LABEL),
                                 (DOWNLOAD % "5", "[국방부 보도자료] 다른 판본.pdf")]),
            ("two marked PDFs, one without the space",
             [(DOWNLOAD % "1", PDF_LABEL),
              (DOWNLOAD % "5", "[국방부보도자료] 다른 판본.pdf")]),
            ("photo PDF without the space", [(DOWNLOAD % "4", "[국방부보도사진] 사진.pdf")]),
            ("Defense Media Agency", [(DOWNLOAD % "6", "[국방홍보원 보도자료] 협약.pdf")]),
            ("Cyber Operations Command", [(DOWNLOAD % "7", "[사이버작전사 보도자료] 협약.pdf")]),
            ("no brackets", [(DOWNLOAD % "8", "국방부 보도자료.pdf")]),
            ("no links", []),
        ):
            with self.subTest(name):
                self.assertIsNone(mnd_pdf_original(links))

    def test_selected_link_must_meet_the_document_contract(self):
        with self.assertRaisesRegex(ValueError, "unexpected document link"):
            mnd_pdf_original([("https://www.korea.kr/x.pdf", PDF_LABEL)])

    def test_only_mnd_takes_the_pdf_lane(self):
        self.assertIs(KoreaPolicyAdapter.PDF_ORIGINALS, True)
        self.assertIs(KoreaDapaPolicyAdapter.PDF_ORIGINALS, False)


class KoreanPdfRule(unittest.TestCase):
    def test_synthetic_hangul_pdf_extracts_every_line_in_order(self):
        result = extract_korean_pdf_text(hangul_pdf(), title=TITLE)
        self.assertEqual(result.status, pdf_text.OK, result.detail)
        self.assertEqual(result.text, "\n".join(PAGES[0] + PAGES[1]))
        self.assertEqual((result.page_count, result.pages_with_text), (2, 2))
        self.assertEqual([n for n, _ in result.pages], [1, 2])

    def test_any_blank_page_holds_the_whole_document(self):
        result = extract_korean_pdf_text(hangul_pdf(blank_pages=(1,)), title=TITLE)
        self.assertEqual(result.status, INCOMPLETE_PAGES)
        self.assertEqual((result.text, result.pages), ("", ()))

    def test_replacement_and_private_use_glyphs_are_held(self):
        for name, mapping in (("U+FFFD", {"국": "\ufffd"}),
                              ("BMP private use", {"국": "\ue000"}),
                              ("supplementary private use", {"국": "\U000f02b1"}),
                              ("lone conjoining jamo", {"국": "\u1100"})):
            with self.subTest(name):
                result = extract_korean_pdf_text(hangul_pdf(unicode=mapping), title=TITLE)
                self.assertEqual(result.status, UNRELIABLE_TEXT)
                self.assertEqual(result.text, "")

    def test_wrong_title_and_non_pdf_bytes_are_held(self):
        result = extract_korean_pdf_text(hangul_pdf(), title="해군 함정 진수식 거행")
        self.assertEqual(result.status, UNRELIABLE_TEXT)
        self.assertIn("title", result.detail)
        self.assertEqual(extract_korean_pdf_text(b"PK\x03\x04", title=TITLE).status,
                         MALFORMED)

    def test_unicode_version_independent_screen(self):
        body = "\n".join(PAGES[0] + PAGES[1])
        # U+1FAE8 is unassigned in Python 3.9's Unicode 13 tables and assigned
        # in later ones; the screen must give one answer on both interpreters.
        self.assertIsNone(pdf_text._forbidden_character(body + "\U0001FAE8"))
        for ch in ("\ufdd0", "\ufdef", "\ufffe", "\uffff", "\U0001fffe",
                   "\U0010ffff"):
            with self.subTest(hex(ord(ch))):
                self.assertEqual(pdf_text._forbidden_character(body + ch),
                                 "noncharacter")
        self.assertEqual(pdf_text._forbidden_character(body + "\x07"),
                         "control or surrogate character")

    def test_screens_on_strings(self):
        body = "\n".join(PAGES[0] + PAGES[1])
        self.assertIsNone(screen_korean_text(body, TITLE))
        self.assertIn("floor", screen_korean_text("국방부 발표", "국방부 발표"))
        spaced = "\n".join(" ".join(line) for line in PAGES[0] + PAGES[1])
        self.assertIn("character-spaced", screen_korean_text(spaced, TITLE))
        latin = body + "\n" + "Synthetic English appendix line. " * 40
        self.assertIn("Hangul share", screen_korean_text(latin, TITLE))
        self.assertIn("control", screen_korean_text(body + "\x07", TITLE))

    def test_decomposed_jamo_compose_under_nfc_and_pass(self):
        mapping = {"국": "\u1100\u116e\u11a8"}
        result = extract_korean_pdf_text(hangul_pdf(unicode=mapping), title=TITLE)
        self.assertEqual(result.status, pdf_text.OK, result.detail)
        self.assertEqual(result.text, "\n".join(PAGES[0] + PAGES[1]))

    def test_lines_are_nfc_tidied_and_never_reflowed(self):
        decomposed = "\u1100\u1161 \u3000 나\r\n\n  다\u00ad라 "
        self.assertEqual(korean_lines(decomposed), ["가 나", "다라"])


class Collection(Case):
    """The private collector lane, end to end through the shadow runner."""

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "state"
        (self.kept, self.kept_document, _), (self.held, _, held_page) = korea_pair()
        self.held_page = held_page
        self.page = mnd_pdf_page(held_page)
        self.pdf_url, self.zip_url = download_links(self.page)
        self.title = release_title(self.page, self.held)

    def korea(self, run_id, mutations):
        a, session = adapter("korea", dict({KR_LISTING: two_release_listing()}, **mutations))
        entry = runner.run("korea", self.state, TARGET, 4, run_id=run_id,
                           commit="collector-sha", adapter=a)
        return entry, [url for _, url, _ in session.calls]

    def stored(self, url):
        with sqlite3.connect(self.state / "shadow.db") as db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT * FROM shadow_records WHERE url=?", (url,)).fetchone()
        return None if row is None else dict(row)

    def test_marked_pdf_is_collected_replayed_and_staged_as_pdf(self):
        pdf = release_pdf(self.title)
        entry, called = self.korea("pdf-1", {
            self.held: Response(self.held, self.page),
            self.pdf_url: Response(self.pdf_url, pdf, ctype="application/pdf")})
        self.assertEqual((entry["result"], entry["health"]), (st.OK, "ok"))
        self.assertEqual((entry["inserted"], entry["attachment_holds"]), (2, 0))
        self.assertEqual(called.count(self.pdf_url), 1)
        self.assertNotIn(self.zip_url, called)
        row = self.stored(self.held)
        meta = json.loads(row["metadata_json"])
        self.assertEqual(meta["body_scope"], PDF_BODY_SCOPE)
        self.assertEqual(meta["pdf_text_rule"], KOREAN_PDF_TEXT_RULE)
        self.assertEqual(meta["document_url"], self.pdf_url)
        self.assertEqual(meta["document_label"], PDF_LABEL)
        self.assertEqual(meta["pdf_page_count"], 2)
        self.assertTrue(meta["pdf_library"].startswith("pypdf "))
        self.assertEqual(meta["document_capture_sha256"], hashlib.sha256(pdf).hexdigest())
        self.assertEqual(row["text_original"],
                         "\n".join(((self.title,) + PAGES[0][1:]) + PAGES[1]))
        # The PDF itself is kept privately under its SHA-256 like any capture.
        capture = self.state / "captures" / (meta["document_capture_sha256"] + ".bin")
        self.assertEqual(capture.read_bytes(), pdf)
        # The HWPX release beside it is unchanged.
        self.assertEqual(json.loads(self.stored(self.kept)["metadata_json"])["body_scope"],
                         "published_hwpx_text")

        # Independent replay from the archived PDF must match exactly.
        record = dict(row, metadata=meta)
        proof = source_compare(record, self.state)
        self.assertEqual(proof["machine_fidelity"], "PASS", proof["findings"])
        self.assertEqual((proof["hwpx_sha256"], proof["pdf_sha256"], proof["document_format"]),
                         (None, meta["document_capture_sha256"], "pdf"))
        tampered = dict(record, text_original=row["text_original"] + "\n추가 문장",
                        content_sha256=hashlib.sha256(
                            (row["text_original"] + "\n추가 문장").encode()).hexdigest())
        self.assertIn("PDF re-extracted text differs from stored Korean text",
                      source_compare(tampered, self.state)["findings"])
        stale = dict(record, metadata=dict(meta, pdf_text_rule="ipr-korean-pdf-text/0"))
        self.assertEqual(source_compare(stale, self.state)["machine_fidelity"], "FAIL")
        dapa = dict(record, source_slug="kr_policy_dapa_releases")
        self.assertIn("wrong source family", source_compare(dapa, self.state)["findings"])

        # Staging carries the PDF hash under its own key, never as an HWPX.
        staged = stage._normalized(row)
        self.assertNotIn("original_hwpx_sha256", staged)
        self.assertEqual((staged["original_document_format"], staged["original_pdf_sha256"],
                          staged["pdf_text_rule"]),
                         ("pdf", meta["document_capture_sha256"], KOREAN_PDF_TEXT_RULE))
        hwpx_staged = stage._normalized(self.stored(self.kept))
        self.assertIn("original_hwpx_sha256", hwpx_staged)
        self.assertNotIn("original_document_format", hwpx_staged)
        with self.assertRaisesRegex(stage.IntakeHold, "korea_pdf_text_rule_mismatch"):
            stage._normalized(dict(row, metadata_json=json.dumps(
                dict(meta, pdf_text_rule=None), ensure_ascii=False)))
        with self.assertRaises(stage.IntakeHold):
            stage._normalized(dict(row, source_slug="kr_policy_dapa_releases"))

        # The official-link admission authenticates the PDF version exactly,
        # then leaves it out of its HWPX-pinned table.
        sid = row["source_identity"]
        candidate = dict(staged, editorial_exception=None)
        metadata_admission._authenticate_pdf_candidate(
            candidate, sid, candidate["publisher_posted_date"])
        with self.assertRaisesRegex(metadata_admission.MetadataHold,
                                    "candidate_version_cannot_be_authenticated"):
            metadata_admission._authenticate_pdf_candidate(
                dict(candidate, original_pdf_sha256="0" * 64), sid,
                candidate["publisher_posted_date"])

        # The private reader accepts the scope only with the current rule.
        reader_row(row, "kr_policy_mnd_releases", "a" * 40)
        with self.assertRaisesRegex(ReaderHold, "PDF original extraction rule"):
            reader_row(dict(row, metadata_json=json.dumps(
                dict(meta, pdf_text_rule="other"), ensure_ascii=False)),
                "kr_policy_mnd_releases", "a" * 40)

    def test_fidelity_packet_assigns_pdf_review_with_its_own_digest(self):
        from datetime import date
        from scripts import audit_korea_source_fidelity as audit
        pdf = release_pdf(self.title)
        self.korea("pdf-packet", {
            self.held: Response(self.held, self.page),
            self.pdf_url: Response(self.pdf_url, pdf, ctype="application/pdf")})
        rows = []
        for url in (self.held, self.kept):
            row = self.stored(url)
            rows.append(dict(row, metadata=json.loads(row["metadata_json"])))
        with patch.object(audit, "chain_findings", return_value=[]):
            report, assignment = audit.make_packet(
                self.state, {"findings": [], "missing_successful_days": []},
                rows, [], date(2026, 12, 7), "a" * 40, "b" * 40)
        self.assertEqual(report["machine_hwp_original_parity"], "PASS")
        pdf_check, hwpx_check = assignment["source_review_assignments"]
        self.assertEqual((pdf_check["document_format"], pdf_check["pdf_sha256"],
                          pdf_check["hwpx_sha256"]),
                         ("pdf", hashlib.sha256(pdf).hexdigest(), None))
        self.assertIsNone(pdf_check["original_pdf_visually_compared"])
        self.assertNotIn("original_hwpx_visually_compared", pdf_check)
        # The HWPX assignment keeps exactly its established shape.
        self.assertNotIn("document_format", hwpx_check)
        self.assertNotIn("pdf_sha256", hwpx_check)
        self.assertIsNone(hwpx_check["original_hwpx_visually_compared"])
        self.assertRegex(hwpx_check["hwpx_sha256"], "^[0-9a-f]{64}$")

    def test_encrypted_pdf_is_held_and_named_encrypted_without_decryption(self):
        import io
        from pypdf import PdfReader, PdfWriter
        writer = PdfWriter(clone_from=PdfReader(io.BytesIO(release_pdf(self.title))))
        # An empty user password: readable by anyone, still never decrypted.
        writer.encrypt(user_password="", owner_password="owner", algorithm="RC4-128")
        buffer = io.BytesIO()
        writer.write(buffer)
        pdf = buffer.getvalue()
        entry, _ = self.korea("pdf-encrypted", {
            self.held: Response(self.held, self.page),
            self.pdf_url: Response(self.pdf_url, pdf, ctype="application/pdf")})
        item, = entry["attachment_hold_items"]
        self.assertEqual((item["hold_reason"], item["extraction_status"]),
                         (PDF_ORIGINAL_TEXT_HELD, pdf_text.ENCRYPTED))
        self.assertIn("encrypted", item["detail"])
        self.assertEqual(item["document_capture_sha256"], hashlib.sha256(pdf).hexdigest())
        self.assertIsNone(self.stored(self.held))
        # The persisted run ledger carries the same operator-reportable status.
        ledger, = (self.state / "ledger").glob("*-pdf-encrypted.json")
        held, = json.loads(ledger.read_text(encoding="utf-8"))["attachment_hold_items"]
        self.assertEqual(held["extraction_status"], "encrypted")

    def test_unreliable_pdf_text_is_a_typed_hold_with_no_text(self):
        pdf = release_pdf(self.title, unicode={"국": "\ue000"})
        entry, called = self.korea("pdf-hold", {
            self.held: Response(self.held, self.page),
            self.pdf_url: Response(self.pdf_url, pdf, ctype="application/pdf")})
        self.assertEqual((entry["result"], entry["health"]), (st.OK, "ok"))
        self.assertEqual((entry["inserted"], entry["attachment_holds"]), (1, 1))
        item, = entry["attachment_hold_items"]
        self.assertEqual((item["component"], item["hold_reason"], item["extraction_status"]),
                         ("pdf_attachment", PDF_ORIGINAL_TEXT_HELD, UNRELIABLE_TEXT))
        self.assertEqual(item["document_capture_sha256"], hashlib.sha256(pdf).hexdigest())
        self.assertEqual((item["document_url"], item["document_label"]),
                         (self.pdf_url, PDF_LABEL))
        self.assertEqual(item["extraction_rule"], KOREAN_PDF_TEXT_RULE)
        self.assertEqual((item["attachments_requested"], item["body_stored"]), (True, False))
        self.assertEqual(item["source_identity"],
                         "korea-policy:" + parse_qs(urlsplit(self.held).query)["newsId"][0])
        self.assertIsNone(self.stored(self.held))
        self.assertNotIn(self.zip_url, called)
        self.assertTrue((self.state / "captures" /
                         (item["document_capture_sha256"] + ".bin")).is_file())

    def test_pdf_typed_response_without_signature_is_held_unparsed(self):
        entry, _ = self.korea("pdf-magic", {
            self.held: Response(self.held, self.page),
            self.pdf_url: Response(self.pdf_url, b"<html>not a pdf</html>",
                                   ctype="application/pdf")})
        item, = entry["attachment_hold_items"]
        self.assertEqual((item["hold_reason"], item["extraction_status"]),
                         (PDF_ORIGINAL_TEXT_HELD, MALFORMED))
        self.assertIsNone(self.stored(self.held))

    def test_non_document_content_type_fails_the_batch(self):
        entry, _ = self.korea("pdf-ctype", {
            self.held: Response(self.held, self.page),
            self.pdf_url: Response(self.pdf_url, release_pdf(self.title),
                                   ctype="text/html; charset=UTF-8")})
        self.assertEqual(entry["health"], "fail")
        self.assertFalse((self.state / "shadow.db").exists())

    def test_hwpx_request_still_refuses_application_pdf(self):
        entry, _ = self.korea("hwpx-ctype", {
            self.held: Response(self.held, self.page),
            self.pdf_url: Response(self.pdf_url, release_pdf(self.title),
                                   ctype="application/pdf"),
            self.kept_document: Response(self.kept_document, release_pdf(self.title),
                                         ctype="application/pdf")})
        self.assertEqual(entry["health"], "fail")
        self.assertFalse((self.state / "shadow.db").exists())

    def test_oversized_pdf_is_held_as_a_pdf_attachment(self):
        entry, _ = self.korea("pdf-big", {
            self.held: Response(self.held, self.page),
            self.pdf_url: oversized(self.pdf_url, ctype="application/pdf")})
        self.assertEqual((entry["result"], entry["attachment_holds"]), (st.OK, 1))
        item, = entry["attachment_hold_items"]
        self.assertEqual((item["component"], item["status"], item["refused_content_type"]),
                         ("pdf_attachment", st.OVERSIZED_RESPONSE, "application/pdf"))
        self.assertEqual(item["refused_declared_content_length"], KR_ATTACHMENT_CAP + 1)
        self.assertIsNone(self.stored(self.held))

    def test_ambiguous_or_unmarked_pdf_keeps_the_no_hwpx_hold(self):
        for name, page in (
            ("unmarked", mnd_pdf_page(self.held_page, pdf_label="synthetic release_게시.pdf")),
            ("two marked", mnd_pdf_page(self.held_page,
                                        zip_label="[국방부 보도자료] 판본 2.pdf")),
        ):
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder) / "state"
                entry, called = self.korea("nohwpx-" + name.replace(" ", "-"),
                                           {self.held: Response(self.held, page)})
                item, = entry["attachment_hold_items"]
                self.assertEqual((item["hold_reason"], item["attachments_requested"]),
                                 (NO_HWPX_ATTACHMENT, False))
                for link in download_links(page):
                    self.assertNotIn(link, called)


class ReleaseIndexAndModelLanes(unittest.TestCase):
    def index(self, folder, marker):
        root = Path(folder)
        originals = root / "originals"
        originals.mkdir()
        text = "\n".join(PAGES[0] + PAGES[1]).encode("utf-8")
        (originals / "156792298.txt").write_bytes(text)
        record = {
            "source_identity": "korea-policy:156792298",
            "official_url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156792298",
            "publisher_posted_date": "2026-12-04", "source_git_commit": "a" * 40,
            "original_text_sha256": hashlib.sha256(text).hexdigest(),
            "policy_sha256": "b" * 64, "source_html_sha256": "c" * 64,
            "release_decision_sha256": "d" * 64, "released_at_utc": "2026-12-08T00:00:00Z",
        }
        if marker is not None:
            record[DOCUMENT_FORMAT] = marker
        index = root / "index.json"
        index.write_text(json.dumps({"schema": "ipr-korea-public-original-text-index/1",
                                     "records": [record]}), encoding="utf-8")
        return index, originals

    def test_marker_is_read_only_with_the_value_pdf(self):
        with tempfile.TemporaryDirectory() as folder:
            rows = read_release_index(*self.index(folder, "pdf"))
            self.assertTrue(is_pdf_derived(rows[0]))
        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(is_pdf_derived(read_release_index(*self.index(folder, None))[0]))
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(PublishedKoreaHold):
                read_release_index(*self.index(folder, "hwpx"))

    def test_pdf_derived_original_never_reaches_a_model(self):
        from scripts import draft_korea_english_analysis as drafting
        from core.korea_english_publication import KoreaEnglishHold

        class NoModel:
            def __getattr__(self, name):
                raise AssertionError("model client touched")

        with tempfile.TemporaryDirectory() as folder:
            source, = read_release_index(*self.index(folder, "pdf"))
            with self.assertRaisesRegex(KoreaEnglishHold, "pdf_derived"):
                drafting.draft(source, client=NoModel())

    def test_owner_draft_plan_skips_only_the_pdf_row(self):
        from scripts import send_korea_english_owner_drafts as owner
        hwpx = {"source_identity": "korea-policy:156990011",
                "original_text_sha256": "1" * 64,
                "official_url": URL_PREFIX + "156990011",
                "publisher_posted_date": "2026-10-06",
                "text_original": "국방부 공식 발표 내용 " * 10}
        pdf = dict(hwpx, source_identity="korea-policy:156990010",
                   official_url=URL_PREFIX + "156990010",
                   original_text_sha256="2" * 64, **{DOCUMENT_FORMAT: "pdf"})
        with tempfile.TemporaryDirectory() as folder:
            ledger = Path(folder) / "receipts.json"
            ledger.write_text(json.dumps({"schema": owner.SCHEMA, "delivered": []}))
            with patch.object(owner, "read_release_index", return_value=[pdf, hwpx]), \
                    patch.object(owner, "public_registry", return_value=[]):
                selected, _, held, deferred, backoff = owner.plan_run_with_backoff(ledger)
        self.assertEqual([r["source_identity"] for r in selected],
                         ["korea-policy:156990011"])
        self.assertEqual((held, deferred, backoff), ([], [], []))


class CorpusBridgePdfExclusion(bridge_tests.BridgeCase):
    def test_pdf_marked_index_row_is_excluded_and_hwpx_control_admitted(self):
        from core import korea_corpus_bridge as bridge
        bridge_tests.activate(self.conn)
        for rec in self.records:
            bridge_tests.admit_metadata(self.conn, rec)
        marked = sorted(r["source_identity"] for r in self.records)[0]
        self.write_index([dict(r, **{DOCUMENT_FORMAT: "pdf"})
                          if r["source_identity"] == marked else r
                          for r in self.records])
        decisions = {d["source_identity"]: d for d in bridge.plan(
            self.conn, index=self.index, original_dir=self.dir, excluded={})}
        self.assertEqual((decisions[marked]["action"], decisions[marked]["reason"]),
                         ("excluded", "excluded_pdf_derived_original"))
        controls = [d for ident, d in decisions.items() if ident != marked]
        self.assertEqual(len(controls), 3)
        self.assertTrue(all(d["action"] == "admit" for d in controls), controls)


class StandingWriterPdfMarker(unittest.TestCase):
    """admit_korea_standing_original_texts: the marker is written, kept, exact."""

    def setUp(self):
        from scripts import admit_korea_standing_original_texts as sut
        from tests import test_korea_standing_original_texts as standing
        self.sut, self.fx = sut, standing
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.index = self.root / "published.json"
        self.texts = self.root / "published"
        self.texts.mkdir()
        (self.texts / "156784297.txt").write_bytes(standing.RAW)
        self.index.write_text(json.dumps({"schema": registry.SCHEMA, "records": [
            standing.entry(standing.OLD_ID, date="2026-10-06")]}))
        self.packet = {
            "source_git_commit": "e" * 40, "source_original_count": 14,
            "records": [{"source_identity": ident, "publisher_posted_date": "2026-10-06",
                         "original_text_sha256": standing.sha(standing.RAW),
                         "editorial_exception": None}
                        for ident in sorted(standing.BASE_IDS)]}
        self.formats = {}
        formats = self.formats

        class Adapter(standing.Adapter):
            def __init__(self, checkout, identity):
                super().__init__(checkout, identity)
                self.original_document_format = formats.get(identity, "hwpx")

        self.adapter = Adapter

    def add(self, identity, *, pdf):
        item = {"source_identity": identity, "publisher_posted_date": "2026-10-16",
                "original_text_sha256": self.fx.sha(self.fx.RAW),
                "editorial_exception": None}
        if pdf:
            item[DOCUMENT_FORMAT] = "pdf"
        self.packet["records"].append(item)
        self.packet["source_original_count"] = len(self.packet["records"])

    def run_admit(self):
        with patch.object(self.sut, "qualify_standing_text", side_effect=self.fx.qualify):
            return self.sut.admit_eligible(
                self.root, index=self.index, original_dir=self.texts,
                context={"scope": self.sut.SCOPE, "run_id": "38830631398"},
                adapter_type=self.adapter, exception_type=self.fx.Exceptions,
                policy_replay=self.fx.policy, packet=self.packet,
                historical_ids=self.fx.BASE_IDS, ancestor=lambda *_: True)

    def stored_rows(self):
        return {r["source_identity"]: r for r in
                json.loads(self.index.read_text(encoding="utf-8"))["records"]}

    def test_pdf_candidate_is_marked_and_the_marker_survives_a_rewrite(self):
        self.formats[self.fx.NEW] = "pdf"
        self.add(self.fx.NEW, pdf=True)
        self.assertEqual(self.run_admit()["new_original_texts"], 1)
        rows = self.stored_rows()
        self.assertEqual(rows[self.fx.NEW][DOCUMENT_FORMAT], "pdf")
        self.assertNotIn(DOCUMENT_FORMAT, rows[self.fx.OLD_ID])
        # A second run admits an HWPX original, rewriting the whole index.
        self.add(self.fx.SECOND, pdf=False)
        self.assertEqual(self.run_admit()["new_original_texts"], 1)
        rows = self.stored_rows()
        self.assertEqual(rows[self.fx.NEW][DOCUMENT_FORMAT], "pdf")
        self.assertNotIn(DOCUMENT_FORMAT, rows[self.fx.SECOND])
        self.assertNotIn(DOCUMENT_FORMAT, rows[self.fx.OLD_ID])
        read = {r["source_identity"]: r for r in read_release_index(self.index, self.texts)}
        self.assertEqual({i for i, r in read.items() if is_pdf_derived(r)}, {self.fx.NEW})

    def test_format_mismatch_aborts_the_run_before_any_write(self):
        for packet_pdf, adapter_format in ((True, "hwpx"), (False, "pdf")):
            with self.subTest(packet_pdf=packet_pdf):
                self.setUp()
                before = self.index.read_bytes()
                self.formats[self.fx.NEW] = adapter_format
                self.add(self.fx.NEW, pdf=packet_pdf)
                with self.assertRaisesRegex(self.sut.AutoTextHold,
                                            "candidate_original_format_mismatch"):
                    self.run_admit()
                self.assertEqual(self.index.read_bytes(), before)
                self.assertFalse((self.texts / "156990001.txt").exists())

    def test_published_row_cannot_move_between_pdf_and_hwpx_lanes(self):
        self.formats[self.fx.NEW] = "pdf"
        self.add(self.fx.NEW, pdf=True)
        self.run_admit()
        before = self.index.read_bytes()
        self.formats.clear()
        self.add(self.fx.SECOND, pdf=False)
        with self.assertRaisesRegex(self.sut.AutoTextHold,
                                    "previously_published_korea_original_changed"):
            self.run_admit()
        self.assertEqual(self.index.read_bytes(), before)
        self.assertFalse((self.texts / "156990002.txt").exists())

    def test_capacity_estimate_counts_the_marker_bytes(self):
        self.formats[self.fx.NEW] = "pdf"
        self.add(self.fx.NEW, pdf=True)
        initial = self.index.read_bytes()
        self.run_admit()
        written = len(self.index.read_bytes())
        marker = len(',"%s":"pdf"' % DOCUMENT_FORMAT)
        for limit, admitted in ((written, 1), (written - 1, 0),
                                (written - marker, 0)):
            with self.subTest(limit=limit):
                self.index.write_bytes(initial)
                new_text = self.texts / "156990001.txt"
                if new_text.exists():
                    new_text.unlink()
                with patch.object(registry, "INDEX_MAX_BYTES", limit):
                    result = self.run_admit()
                self.assertEqual(result["new_original_texts"], admitted)
                if not admitted:
                    self.assertEqual(result["status"], self.sut.CAPACITY_HOLD)
                    self.assertEqual(self.index.read_bytes(), initial)
                    self.assertFalse(new_text.exists())


class OwnerWriterPdfMarker(unittest.TestCase):
    """admit_korea_original_text: the owner-dispatched path, same contract."""

    IDENT = "korea-policy:156784297"
    TEXT = ("국방부 원문 비공개 가상 테스트. 정부 발표 내용은 확인되지 않았다.\n" * 12).encode()
    EVENT = {"actor": "VSSpowerlifting", "repository": "VSSpowerlifting/IndoPacificRecord",
             "run_id": "38830631398", "scope": "korea_kogl_type1_verbatim_text_only"}

    def setUp(self):
        from scripts import admit_korea_original_text as admit
        self.admit_module = admit
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.index = self.root / "published.json"
        self.originals = self.root / "originals"
        self.originals.mkdir()
        self.sha = hashlib.sha256(self.TEXT).hexdigest()
        prior = []
        for number, pdf in ((156800000, True), (156800001, False)):
            (self.originals / ("%d.txt" % number)).write_bytes(self.TEXT)
            row = {"source_identity": "korea-policy:%d" % number,
                   "official_url": URL_PREFIX + str(number),
                   "publisher_posted_date": "2026-10-14", "source_git_commit": "a" * 40,
                   "original_text_sha256": self.sha, "policy_sha256": "b" * 64,
                   "source_html_sha256": "d" * 64, "release_decision_sha256": "e" * 64,
                   "released_at_utc": "2026-10-15T00:00:00Z"}
            if pdf:
                row[DOCUMENT_FORMAT] = "pdf"
            prior.append(row)
        self.index.write_bytes(registry.index_payload(prior))
        self.format = "pdf"

    def run_admit(self):
        case, admit, text, sha = self, self.admit_module, self.TEXT, self.sha
        source = {"desk": "korea", "source_family": "kr_policy_mnd_releases",
                  "source_identity": self.IDENT, "official_url": URL_PREFIX + "156784297",
                  "source_git_commit": "a" * 40, "source_capture_sha256": "c" * 64,
                  "publisher_posted_date": "2026-10-15", "language": "ko"}

        class Adapter:
            def __init__(self, checkout, identity):
                self.source = source
                self.original_document_format = case.format

            def read_original_text_private(self):
                return text

            def item_license_replay(self, source, kind):
                return True

            def source_replay(self, source):
                return {}

        class Exceptions:
            def __init__(self, adapter):
                self.last_screen = {"none": True}

        with patch.object(admit, "KoreaArchivedMarkAdapter", Adapter), \
                patch.object(admit, "KoreaTextOnlyExceptionReplay", Exceptions), \
                patch.object(admit, "CurrentKoreaPolicyReplay",
                             lambda: lambda policy: {"publisher_policy_sha256": "b" * 64}), \
                patch.object(admit, "qualify_standing_text", lambda *a, **k: {
                    "original_text_matches_authenticated_capture": True}):
            return admit.admit(self.root, self.IDENT, sha, owner_event=self.EVENT,
                               index=self.index, originals_dir=self.originals)

    def stored_rows(self):
        return {r["source_identity"]: r for r in
                json.loads(self.index.read_text(encoding="utf-8"))["records"]}

    def test_pdf_original_is_marked_and_prior_markers_are_preserved(self):
        self.assertEqual(self.run_admit()["added_public_source_records"], 1)
        rows = self.stored_rows()
        self.assertEqual(rows[self.IDENT][DOCUMENT_FORMAT], "pdf")
        self.assertEqual(rows["korea-policy:156800000"][DOCUMENT_FORMAT], "pdf")
        self.assertNotIn(DOCUMENT_FORMAT, rows["korea-policy:156800001"])
        self.assertEqual(self.run_admit()["status"], "EXISTING_EXACT_ORIGINAL_VERIFIED")

    def test_hwpx_original_gets_no_marker_and_prior_pdf_marker_survives(self):
        self.format = "hwpx"
        self.run_admit()
        rows = self.stored_rows()
        self.assertNotIn(DOCUMENT_FORMAT, rows[self.IDENT])
        self.assertEqual(rows["korea-policy:156800000"][DOCUMENT_FORMAT], "pdf")

    def test_retry_with_a_changed_format_aborts_without_writing(self):
        self.run_admit()
        before = self.index.read_bytes()
        self.format = "hwpx"
        with self.assertRaisesRegex(self.admit_module.OriginalAdmissionHold,
                                    "candidate_original_format_mismatch"):
            self.run_admit()
        self.assertEqual(self.index.read_bytes(), before)

    def test_capacity_estimate_counts_the_marker_bytes(self):
        initial = self.index.read_bytes()
        self.run_admit()
        written = len(self.index.read_bytes())
        new_text = self.originals / "156784297.txt"
        for limit, ok in ((written, True), (written - 1, False)):
            with self.subTest(limit=limit):
                self.index.write_bytes(initial)
                if new_text.exists():
                    new_text.unlink()
                with patch.object(registry, "INDEX_MAX_BYTES", limit):
                    if ok:
                        self.run_admit()
                    else:
                        with self.assertRaisesRegex(
                                self.admit_module.OriginalAdmissionHold,
                                "public_original_registry_budget_exceeded"):
                            self.run_admit()
                        self.assertEqual(self.index.read_bytes(), initial)
                        self.assertFalse(new_text.exists())


class PublicAttribution(unittest.TestCase):
    """The original page says where PDF-derived text came from."""

    HWPX_SENTENCE = (
        "     English translations, photographs, HWPX attachments and other media"
        " are not included.\n"
        "     The Korean text is presented without editorial changes.</p>")

    def test_pdf_page_names_its_pdf_provenance_and_hwpx_page_does_not(self):
        text = "\n".join(PAGES[0] + PAGES[1])
        base = {"source_identity": "korea-policy:156792298", "news_id": "156792298",
                "route": "korea-originals/156792298.html",
                "official_url": URL_PREFIX + "156792298",
                "publisher_posted_date": "2026-12-04",
                "original_text_sha256": hashlib.sha256(text.encode()).hexdigest(),
                "text_original": text}
        hwpx = render_original_page(base)
        pdf = render_original_page(dict(base, **{DOCUMENT_FORMAT: "pdf"}))
        self.assertEqual(hwpx.count(self.HWPX_SENTENCE), 1)
        self.assertNotIn("PDF", hwpx)
        self.assertNotIn("HWPX", pdf)
        start = pdf.index("     The Korean text was machine-extracted")
        end = pdf.index("photographs and other media are not included.</p>") + len(
            "photographs and other media are not included.</p>")
        sentence = " ".join(pdf[start:end].split())
        self.assertEqual(sentence, (
            "The Korean text was machine-extracted from the text layer of the "
            "official MND press-release PDF published on Korea Policy Briefing. "
            "Its line breaks are kept and its spacing and Unicode form are "
            "normalised; it is otherwise presented without editorial changes. "
            "The PDF itself, English translations, photographs and other media "
            "are not included.</p>"))
        # The only difference between the two pages is that one sentence.
        self.assertEqual(hwpx, pdf[:start] + self.HWPX_SENTENCE + pdf[end:])


def pdf_links_packet(ids, pdf_ids):
    """A verified packet whose `pdf_ids` rows are MND PDF-only releases."""
    from tests import test_korea_official_metadata_auto_admission as links
    packet = links.packet(ids)
    for record in packet["records"]:
        ident = record["source_identity"]
        if ident.partition(":")[2] not in pdf_ids:
            continue
        pdf_sha = record.pop("original_hwpx_sha256")
        record.update(original_document_format="pdf", original_pdf_sha256=pdf_sha,
                      pdf_text_rule=KOREAN_PDF_TEXT_RULE)
        record["candidate_version_sha256"] = hashlib.sha256(
            metadata_admission.canon({
                "source_identity": ident,
                "source_url": metadata_admission.PREFIX + ident[13:],
                "published_date": record["publisher_posted_date"],
                "original_text_sha256": record["original_text_sha256"],
                "publisher_html_sha256": record["publisher_html_sha256"],
                "original_document_format": "pdf",
                "original_pdf_sha256": pdf_sha,
                "pdf_text_rule": KOREAN_PDF_TEXT_RULE,
            })).hexdigest()
    return packet


class PdfOnlyOfficialLinks(unittest.TestCase):
    """An official link does not depend on the original's file format."""

    IDS = ["156785161", "156799901", "156799902", "156799903", "156799904",
           "156799905"]

    def setUp(self):
        from tests.test_korea_official_metadata_auto_admission import migrate
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "scratch.sqlite"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        migrate(self.db)

    def admit(self, packet):
        result = metadata_admission.admit(
            self.db, packet, metadata_admission.read_policy(),
            as_of_utc="2026-12-19T20:00:00Z")
        self.db.commit()
        return result

    def test_pdf_only_release_gets_its_link_and_the_exception_stays_held(self):
        from core.korea_official_live_links import load_live_korea_official_links
        packet = pdf_links_packet(self.IDS, {"156785161", "156799905"})
        result = self.admit(packet)
        self.assertEqual(result["new_official_links_admitted"], 5)
        self.assertEqual(result["explicit_exception_held"], 1)
        self.assertEqual(result["new_official_links_admitted"]
                         + result["explicit_exception_held"],
                         len(packet["records"]))
        linked = {r["source_identity"]
                  for r in load_live_korea_official_links(self.path)}
        self.assertIn("korea-policy:156799905", linked)
        self.assertNotIn("korea-policy:156785161", linked)

    def test_pdf_hash_is_recorded_as_a_pdf_and_never_as_an_hwpx(self):
        self.admit(pdf_links_packet(self.IDS, {"156799905"}))
        rows = dict((r[0], r[1:]) for r in self.db.execute(
            "SELECT source_identity,original_document_format,"
            "original_hwpx_sha256,original_pdf_sha256 "
            "FROM korea_official_source_records"))
        self.assertEqual(rows["korea-policy:156799905"], ("pdf", None, "4" * 64))
        self.assertEqual(rows["korea-policy:156799901"], ("hwpx", "4" * 64, None))

    def test_replay_adds_nothing_and_a_changed_pdf_is_refused(self):
        packet = pdf_links_packet(self.IDS, {"156799905"})
        self.admit(packet)
        again = self.admit(packet)
        self.assertEqual((again["new_official_links_admitted"],
                          again["unchanged_official_links"]), (0, 5))
        # A release first seen without its PDF row is linked by a later run.
        later = pdf_links_packet(self.IDS + ["156799906"],
                                 {"156799905", "156799906"})
        self.assertEqual(self.admit(later)["new_official_links_admitted"], 1)
        # An older packet replayed afterwards removes nothing.
        self.assertEqual(self.admit(packet)["new_official_links_admitted"], 0)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM korea_official_source_records").fetchone()[0], 6)
        packet["records"][-1]["original_pdf_sha256"] = "8" * 64
        with self.assertRaisesRegex(metadata_admission.MetadataHold,
                                    "candidate_version_cannot_be_authenticated"):
            self.admit(packet)


class StagingReplayFailure(unittest.TestCase):
    """When no release passes, the packet fails; the code names the lane."""

    def build_with(self, body_scope):
        row = {"metadata_json": json.dumps({"body_scope": body_scope})}
        failed = {"machine_fidelity": "FAIL", "findings": ["differs"]}
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(stage, "source_contract", lambda: None), \
                patch.object(stage, "inventory", lambda *a, **k: {"original_count": 1}), \
                patch.object(stage, "_all_rows", lambda path: [row]), \
                patch.object(stage, "source_compare", lambda *a: failed), \
                patch.object(stage, "_normalized", side_effect=AssertionError("staged")):
            stage.build(str(Path(folder).resolve()))

    def test_replay_failure_holds_the_packet_under_a_lane_specific_code(self):
        with self.assertRaisesRegex(stage.IntakeHold, "^korea_original_pdf_replay_failed$"):
            self.build_with(PDF_BODY_SCOPE)
        with self.assertRaisesRegex(stage.IntakeHold, "^korea_original_hwpx_replay_failed$"):
            self.build_with("published_hwpx_text")


if __name__ == "__main__":
    unittest.main()
