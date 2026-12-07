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
from urllib.parse import parse_qs, urlsplit

from core import korea_official_metadata_admission as metadata_admission
from core.collection import status as st
from core.korea_published_originals import (
    DOCUMENT_FORMAT, PublishedKoreaHold, is_pdf_derived, read_release_index,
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

    def test_owner_draft_plan_and_corpus_bridge_skip_pdf_rows(self):
        from scripts import send_korea_english_owner_drafts as owner
        from core import korea_corpus_bridge as bridge
        import inspect
        self.assertIn("is_pdf_derived(row)", inspect.getsource(owner.plan_run_with_backoff))
        self.assertIn("excluded_pdf_derived_original", inspect.getsource(bridge.plan))


if __name__ == "__main__":
    unittest.main()
