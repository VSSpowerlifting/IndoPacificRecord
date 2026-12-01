"""MND contact-block extraction for oversized Korea owner drafts (offline).

Real-corpus checks read the already public tracked originals. Synthetic
fixtures use invented names and numbers only.
"""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.korea_english_publication import KoreaEnglishHold, verify_review
from core.korea_full_content_rehearsal import original_paragraphs
from core.korea_published_originals import read_release_index
from core.korea_release_footer import RULE_ID, split_contact_block
from scripts import draft_korea_english_analysis as draft
from scripts import send_korea_english_owner_drafts as sender

BUDGET = "^korea_model_input_over_bounded_budget$"
# Measured on the tracked public corpus: id -> (lines, footer span, body).
EXTRACTED = {
    "156785987": (151, (18, 151), 17),
    "156787548": (54, (24, 54), 23),
    "156787800": (53, (31, 41), 42),
    "156789950": (61, (51, 61), 50),
    "156790578": (57, (20, 57), 19),
}
# Substantive attachments keep these over the bound after extraction.
STILL_HELD = ("156790541", "156791187", "156791430")


def corpus():
    return {r["source_identity"].split(":")[1]: r for r in read_release_index()}


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


BLOCK = [
    "담당 부서", "국방정책실 정책기획관", "책임자", "국  장", "가나라",
    "(02-000-0000)", "정책기획과", "담당자", "과  장", "라 마 바",
    "(02)-000-0001",
]


def body(n=45):
    return ["□ 국방부는 %d번째 시험 문단에서 일정을 설명했다고 밝혔다." % i
            for i in range(1, n + 1)]


class SplitGrammarTests(unittest.TestCase):
    def test_synthetic_block_extracts_exact_contiguous_span(self):
        lines = body() + BLOCK
        kept, removed, rule = split_contact_block(lines)
        self.assertEqual(rule, RULE_ID)
        self.assertEqual([i for i, _ in removed], list(range(46, 57)))
        self.assertEqual([x for _, x in sorted(kept + removed)], lines)

    def test_attachment_marker_ends_block_and_is_kept(self):
        lines = body(40) + BLOCK + ["붙임 1", "사진 설명 문단"]
        kept, removed, _ = split_contact_block(lines)
        self.assertEqual(removed[-1][0], 51)
        self.assertEqual([x for _, x in kept][-2:], ["붙임 1", "사진 설명 문단"])

    def assert_none(self, lines):
        self.assertIsNone(split_contact_block(lines))

    def replaced(self, position, line):
        # Replace (not insert) so the 6-label segment limit is not the cause.
        block = list(BLOCK)
        block[position] = line
        return body() + block

    def test_prose_sentence_inside_block_returns_none(self):
        for line in ("협조를 요청했다", "문의는 아래로 연락 바랍니다.",
                     "자세한 사항은 별도 안내함."):
            self.assert_none(self.replaced(1, line))
            self.assert_none(self.replaced(7, line))

    def test_bullet_inside_block_returns_none(self):
        for glyph in "□◦∙•※▴△-":
            self.assert_none(self.replaced(1, glyph + " 정책기획관"))
            self.assert_none(self.replaced(6, glyph + "정책기획과"))

    def test_body_prose_after_block_instead_of_marker_returns_none(self):
        self.assert_none(body() + BLOCK + ["□ 국방부는 추가 일정도 함께 공개했다고 밝혔다."])

    def test_no_phone_line_returns_none(self):
        self.assert_none(body() + [x for x in BLOCK if not x.startswith("(02")])
        self.assert_none(body() + ["담당 부서", "책임자", "국  장", "가나라"])

    def test_two_separate_blocks_return_none(self):
        self.assert_none(body(20) + BLOCK + ["□ 별도 본문 문단입니다."] + BLOCK)

    def test_anchor_inside_paragraph_returns_none(self):
        self.assert_none(body() + ["담당 부서는 국방정책실이다"] + BLOCK[1:])
        self.assert_none(body() + ["※ 담당 부서"] + BLOCK[1:])

    def test_overlong_organisation_line_returns_none(self):
        lines = list(BLOCK)
        lines[1] = "국방정책실 정책기획관 국군사관학교창설추진팀 특별지원반"
        self.assertGreater(len(lines[1]), 25)
        self.assert_none(body() + lines)

    def test_missing_role_or_name_or_leading_anchor_returns_none(self):
        self.assert_none(body() + [x for x in BLOCK if x not in ("책임자", "담당자")])
        self.assert_none(BLOCK + body())
        self.assert_none(body() + ["담당 부서", "책임자", "국  장 직무대리 겸임",
                                   "(02-000-0000)"])

    def test_body_over_bound_returns_none(self):
        self.assertIsNone(split_contact_block(body(51) + BLOCK))
        self.assertIsNotNone(split_contact_block(body(50) + BLOCK))


class RealCorpusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = corpus()

    def test_five_oversized_sources_extract_to_measured_bodies(self):
        for number, (lines, span, size) in EXTRACTED.items():
            with self.subTest(number=number):
                row = self.rows[number]
                ko, kept, removed, rule = draft.model_input(row)
                self.assertEqual(len(ko), lines)
                self.assertGreater(len(ko), draft.MAX_PARA)
                self.assertEqual(rule, RULE_ID)
                self.assertEqual((removed[0][0], removed[-1][0]), span)
                self.assertEqual(len(kept), size)
                self.assertLessEqual(len(kept), draft.MAX_PARA)
                self.assertLessEqual(len(row["text_original"].encode()),
                                     draft.MAX_TEXT)
                self.assertEqual(draft.source_paragraphs(row), ko)

    def test_attachment_captions_after_block_stay_in_model_body(self):
        _, kept, _, _ = draft.model_input(self.rows["156787800"])
        self.assertEqual([i for i, _ in kept],
                         list(range(1, 31)) + list(range(42, 54)))
        self.assertTrue(kept[30][1].startswith("붙임"))

    def test_substantive_attachments_remain_held_with_same_code(self):
        for number in STILL_HELD:
            with self.subTest(number=number):
                with self.assertRaisesRegex(KoreaEnglishHold, BUDGET):
                    draft.source_paragraphs(self.rows[number])
                with self.assertRaisesRegex(KoreaEnglishHold, BUDGET):
                    draft.draft(self.rows[number], client=object())

    def test_within_bound_originals_send_byte_identical_model_payloads(self):
        checked = 0
        for row in self.rows.values():
            ko = original_paragraphs(row["text_original"])
            if len(ko) > draft.MAX_PARA:
                continue
            checked += 1
            numbered = [{"index": i, "original_sha256": sha(s), "text_ko": s}
                        for i, s in enumerate(ko, 1)]
            legacy_catalog = {}
            for index, paragraph in enumerate(ko, 1):
                for number, start in enumerate(range(0, len(paragraph), 180), 1):
                    quote = paragraph[start:start + 220].strip()
                    if len(quote) >= 8:
                        legacy_catalog["P%02dQ%03d" % (index, number)] = {
                            "index": index, "text_ko": quote}
            translations = [{"index": n["index"],
                             "original_sha256": n["original_sha256"],
                             "text_en": "x"} for n in numbered]
            expected_translation = (
                "Translate these exact numbered Korean source paragraphs into English:\n"
                + json.dumps({
                    "source_identity": row["source_identity"],
                    "source_sha256": row["original_text_sha256"],
                    "official_url": row["official_url"],
                    "paragraphs": numbered,
                }, ensure_ascii=False, separators=(",", ":")))
            expected_analysis_json = json.dumps({
                "korean_source": numbered,
                "source_quote_catalog": legacy_catalog,
                "machine_translation": translations,
                "official_url": row["official_url"],
            }, ensure_ascii=False, separators=(",", ":"))
            prompts = []

            def fake(client, *, system, prompt, max_tokens=6500):
                prompts.append(prompt)
                if len(prompts) == 1:
                    return {"translations": translations}
                raise RuntimeError("stop before analysis is admitted")
            with self.subTest(source=row["source_identity"]), \
                    patch.object(draft, "response_json", side_effect=fake):
                with self.assertRaisesRegex(RuntimeError, "^stop before"):
                    draft.draft(row, client=object())
                self.assertEqual(prompts[0], expected_translation)
                self.assertTrue(prompts[1].endswith("\n" + expected_analysis_json))
                self.assertEqual(draft.source_quote_catalog(ko), legacy_catalog)
                self.assertIsNone(sender.footer_disclosure(row))
        self.assertGreaterEqual(checked, 40)


def fake_model(row, *, translations=None, analysis=None):
    """Scripted model replies for the body-only payload (no paid call)."""
    _, kept, _, _ = draft.model_input(row)
    catalog = draft.source_quote_catalog([s for _, s in kept],
                                         indices=[i for i, _ in kept])
    ids = sorted(catalog)
    if translations is None:
        translations = [{"index": i, "original_sha256": sha(s),
                         "text_en": "English line %d." % i} for i, s in kept]
    if analysis is None:
        first, second = catalog[ids[0]], catalog[ids[-1]]
        analysis = {
            "heading_en": "A bounded reading of one official release",
            "thesis_en": "The ministry describes its own activity; nothing here corroborates it.",
            "claims": [
                {"heading_en": "Attributed statement", "analysis_en":
                 "The ministry states this in its own release text.",
                 "source_indices": [first["index"]], "source_quote_ids": [ids[0]],
                 "assessment_type": "attributed_source_interpretation"},
                {"heading_en": "Limited inference", "analysis_en":
                 "The release text alone cannot establish any outcome.",
                 "source_indices": [second["index"]], "source_quote_ids": [ids[-1]],
                 "assessment_type": "bounded_analytical_inference"},
            ],
            "limitations_en": "Single official release; no independent corroboration.",
        }
    calls = []

    def fake(client, *, system, prompt, max_tokens=6500):
        calls.append(prompt)
        return ({"translations": translations} if len(calls) == 1
                else json.loads(json.dumps(analysis)))
    return fake, calls, kept, catalog


class DraftStructureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = corpus()

    def test_merged_translations_pass_unchanged_verify_review(self):
        for number in ("156785987", "156787800"):
            with self.subTest(number=number):
                row = self.rows[number]
                fake, calls, kept, _ = fake_model(row)
                with patch.object(draft, "response_json", side_effect=fake):
                    packet, receipt = draft.draft(row, client=object())
                ko = original_paragraphs(row["text_original"])
                self.assertEqual(len(calls), 2)
                sent = json.loads(calls[0].split("\n", 1)[1])["paragraphs"]
                self.assertEqual([p["index"] for p in sent], [i for i, _ in kept])
                self.assertEqual(receipt["paragraphs"], len(ko))
                self.assertTrue(receipt["machine_only"])
                pairs = packet["translations"]
                self.assertEqual([p["index"] for p in pairs],
                                 list(range(1, len(ko) + 1)))
                body_indices = {i for i, _ in kept}
                for pair in pairs:
                    self.assertEqual(pair["original_sha256"], sha(ko[pair["index"] - 1]))
                    if pair["index"] not in body_indices:
                        self.assertEqual(pair["text_en"], draft.FOOTER_TEXT_EN)
                # The unchanged validator accepts the full packet as is.
                verify_review(packet, row, allow_machine=True)

    def test_model_returning_footer_index_is_rejected(self):
        row = self.rows["156785987"]
        _, kept, removed, _ = draft.model_input(row)
        good = [{"index": i, "original_sha256": sha(s), "text_en": "t"}
                for i, s in kept]
        footer = {"index": removed[0][0], "original_sha256": sha(removed[0][1]),
                  "text_en": "contact"}
        for bad, code in ((good + [footer], "count_invalid"),
                          (good[:-1] + [footer], "alignment_invalid")):
            fake, calls, _, _ = fake_model(row, translations=bad)
            with self.subTest(code=code), \
                    patch.object(draft, "response_json", side_effect=fake):
                with self.assertRaisesRegex(
                        KoreaEnglishHold, "^korea_machine_translation_" + code + "$"):
                    draft.draft(row, client=object())
                self.assertEqual(len(calls), 1)

    def test_analysis_citing_footer_line_is_rejected(self):
        row = self.rows["156785987"]
        _, _, removed, _ = draft.model_input(row)
        _, _, _, catalog = fake_model(row)
        footer_indices = {i for i, _ in removed}
        self.assertFalse(any(v["index"] in footer_indices for v in catalog.values()))
        shape = {
            "heading_en": "Heading for test", "thesis_en": "A thesis for testing.",
            "claims": [
                {"heading_en": "Footer claim", "analysis_en": "Cites the contact block.",
                 "source_indices": [removed[4][0]],
                 "source_quote_ids": ["P%02dQ001" % removed[4][0]],
                 "assessment_type": "attributed_source_interpretation"},
                {"heading_en": "Second claim", "analysis_en": "Another bounded claim.",
                 "source_indices": [1], "source_quote_ids": ["P01Q001"],
                 "assessment_type": "bounded_analytical_inference"},
            ],
            "limitations_en": "Testing limitations text.",
        }
        fake, calls, _, _ = fake_model(row, analysis=shape)
        with patch.object(draft, "response_json", side_effect=fake):
            with self.assertRaisesRegex(
                    KoreaEnglishHold, "^korea_machine_quote_selection_invalid$"):
                draft.draft(row, client=object())
        self.assertEqual(len(calls), 2)


class OwnerHandoffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = corpus()

    def test_queue_admits_extracted_sources_and_holds_the_rest(self):
        wanted = set(EXTRACTED) | set(STILL_HELD)
        rows = [r for n, r in self.rows.items() if n in wanted]
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "receipts.json"
            ledger.write_text(json.dumps({"schema": sender.SCHEMA, "delivered": []}))
            with patch.object(sender, "read_release_index", return_value=rows), \
                    patch.object(sender, "public_registry", return_value=[]):
                selected, _, held = sender.pending_with_budget_holds(ledger)
        self.assertEqual(sender.MAX_DRAFTS, 2)
        self.assertEqual(len(selected), 2)
        self.assertTrue({r["source_identity"].split(":")[1] for r in selected}
                        <= set(EXTRACTED))
        self.assertEqual(sorted(h["source_identity"].split(":")[1] for h in held),
                         sorted(STILL_HELD))
        self.assertEqual({h["reason_code"] for h in held},
                         {"korea_model_input_over_bounded_budget"})

    def owner_mail(self, row):
        messages = []
        sender.send_owner(row, {"review": "x"}, {"review_sha256": "b" * 64},
                          sender="ipr@example.com", recipient="owner@example.com",
                          password="unused", send=messages.append)
        return messages[0].get_body(("plain",)).get_content()

    def test_owner_email_discloses_rule_range_and_removed_digest(self):
        row = self.rows["156785987"]
        ko = original_paragraphs(row["text_original"])
        text = self.owner_mail(row)
        self.assertIn(RULE_ID, text)
        self.assertIn("original lines 18-151 (134 lines)", text)
        self.assertIn(sha("\n".join(ko[17:151])), text)

    def test_owner_email_unchanged_for_within_bound_source(self):
        row = self.rows["156784297"]
        self.assertLessEqual(len(original_paragraphs(row["text_original"])),
                             draft.MAX_PARA)
        self.assertNotIn("contact block", self.owner_mail(row))


if __name__ == "__main__":
    unittest.main()
