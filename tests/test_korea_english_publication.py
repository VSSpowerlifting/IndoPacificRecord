"""Korea reviewed English translation / analytical source-trail security."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.korea_full_content_rehearsal import original_paragraphs
from core.korea_english_publication import (
    SCHEMA, REGISTER, KoreaEnglishHold, verify_review, public_registry,
    render_translation, render_analysis,
)
from scripts import draft_korea_english_analysis as draft

ID="korea-policy:156784297"
TEXT=("국방부는 올해 연합훈련 일정을 발표했다. 군은 세부 내용을 추후 공개할 예정이다.\n"
      "정부는 이번 발표가 일정에 관한 설명이라고 밝혔다. 관련 국가는 따로 확인하지 않았다.")
SHA=hashlib.sha256(TEXT.encode()).hexdigest()


def make_source():
    return {
        "source_identity":ID,
        "original_text_sha256":SHA,
        "official_url":"https://www.korea.kr/briefing/pressReleaseView.do?newsId=156784297",
        "text_original":TEXT,
    }


def make_review():
    source=make_source()
    ko=original_paragraphs(TEXT)
    return {
        "schema":SCHEMA, "source_identity":ID, "source_sha256":SHA,
        "model_id":"claude-sonnet-4-6",
        "translations":[
            {"index":1,"original_sha256":hashlib.sha256(ko[0].encode()).hexdigest(),
             "text_en":"The ministry reported a schedule for combined military exercises."},
            {"index":2,"original_sha256":hashlib.sha256(ko[1].encode()).hexdigest(),
             "text_en":"The government described the notice as a schedule announcement."},
        ],
        "analysis":{
            "heading_en":"Limits of the ministry's exercise announcement",
            "thesis_en":"The statement establishes an official announcement but not whether activities occurred.",
            "claims":[
                {"heading_en":"An announcement, not evidence of execution",
                 "analysis_en":"The ministry describes scheduling. The text does not prove training occurred.",
                 "source_indices":[1],
                 "source_quotes_ko":["연합훈련 일정을 발표했다"],
                 "assessment_type":"bounded_analytical_inference"},
                {"heading_en":"Verification remains source-dependent",
                 "analysis_en":"The government explicitly frames the release as a statement about the timetable.",
                 "source_indices":[2],
                 "source_quotes_ko":["일정에 관한 설명이라고 밝혔다"],
                 "assessment_type":"attributed_source_interpretation"},
            ],
            "limitations_en":"No independently corroborating operational record was provided in this single release."
        },
        "review":{
            "status":"editor_approved","reviewer":"VSSpowerlifting",
            "reviewed_at_utc":"2026-10-16T02:00:00Z",
            "translation_semantics_checked":True,
            "analysis_fact_checked":True,
            "attribution_checked":True,
            "source_limitations_checked":True,
        }
    }


def model_translations(translations):
    """Simulate the model reply: only index and text_en, never a hash."""
    return {"translations": [{"index": t["index"], "text_en": t["text_en"]}
                             for t in translations]}


def model_source_ids(analysis):
    """Simulate model ID selections, not model-written Korean quotation text."""
    shape = json.loads(json.dumps(analysis, ensure_ascii=False))
    for claim in shape["claims"]:
        claim["source_quote_ids"] = [
            "P%02dQ001" % n for n in claim["source_indices"]
        ]
        del claim["source_quotes_ko"]
        del claim["source_indices"]
    return shape


class ReviewTests(unittest.TestCase):
    def test_fully_source_pinned_structure_can_be_rendered(self):
        review=make_review()
        attestation=verify_review(review,make_source())
        self.assertEqual(attestation["paragraphs"],2)
        self.assertEqual(attestation["claims"],2)
        self.assertFalse(attestation["editorial_meaning_verified_by_code"])
        a=render_translation({},review,make_source())
        b=render_analysis({},review,make_source())
        self.assertIn("Korean original",a)
        self.assertIn("claims attributed",b.lower())
        self.assertIn("연합훈련",b)
        self.assertIn("Limits of the evidence",b)

    def test_editor_approved_pages_have_ipr_shell_and_public_canonical(self):
        review, source = make_review(), make_source()
        for kind, renderer, route in (
            ("translation", render_translation,
             "korea-translations/156784297.html"),
            ("analysis", render_analysis,
             "korea-analysis/156784297.html"),
        ):
            with self.subTest(page=kind):
                html = renderer({}, review, source)
                url = "https://indopacificrecord.org/" + route
                self.assertIn('class="masthead', html)
                self.assertIn('<footer class="site">', html)
                self.assertIn('href="#main"', html)
                self.assertIn('id="main"', html)
                self.assertIn('<meta name="description" content="Official defense and security texts, preserved as published and analyzed in context.">', html)
                self.assertIn('<link rel="canonical" href="' + url + '">', html)
                self.assertIn('<meta property="og:url" content="' + url + '">', html)
                self.assertNotIn('content="noindex, nofollow"', html)
                self.assertIn(source["original_text_sha256"], html)
                self.assertIn('href="../korea-originals/156784297.html"', html)
                self.assertIn('href="' + source["official_url"] + '"', html)
                self.assertIn('rel="noopener noreferrer"', html)
                self.assertNotIn("<iframe", html)
                self.assertNotIn(".hwpx", html)

    def test_private_english_pages_remain_noindex_and_source_escaped(self):
        review, source = make_review(), make_source()
        review["translations"][0]["text_en"] = '<script>bad()</script>'
        for renderer in (render_translation, render_analysis):
            with self.subTest(renderer=renderer.__name__):
                html = renderer({}, review, source, site_origin=None)
                self.assertIn('content="noindex, nofollow"', html)
                self.assertNotIn('rel="canonical"', html)
                self.assertNotIn('property="og:url"', html)
                self.assertNotIn("<script>", html)
                self.assertNotIn(".hwpx", html)
        self.assertIn("&lt;script&gt;", render_translation({}, review, source,
                                                          site_origin=None))

    def test_reviewed_page_cannot_be_indexed_at_unapproved_origin(self):
        with self.assertRaisesRegex(KoreaEnglishHold,
                                    "korea_english_page_origin_unrecognized"):
            render_translation({}, make_review(), make_source(),
                               site_origin="https://example.invalid")
        with self.assertRaisesRegex(KoreaEnglishHold,
                                    "korea_english_page_origin_unrecognized"):
            render_analysis({}, make_review(), make_source(),
                            site_origin="https://example.invalid")

    def test_editor_review_required_for_public(self):
        r=make_review()
        r["review"]["status"]="machine_unreviewed"
        r["review"]["reviewer"]="unreviewed_machine_draft"
        for key in ("translation_semantics_checked","analysis_fact_checked",
                    "attribution_checked","source_limitations_checked"):
            r["review"][key]=False
        with self.assertRaisesRegex(KoreaEnglishHold,"editorial_attestation_missing"):
            verify_review(r,make_source())
        self.assertTrue(verify_review(r,make_source(),allow_machine=True)["machine_only"])

    def test_missing_second_paragraph_translation_blocks_publication(self):
        r=make_review()
        r["translations"].pop()
        with self.assertRaisesRegex(KoreaEnglishHold,"paragraph_count_mismatch"):
            verify_review(r,make_source())

    def test_reordered_paragraph_cannot_pass_exact_hash(self):
        r=make_review()
        r["translations"][0],r["translations"][1]=r["translations"][1],r["translations"][0]
        with self.assertRaisesRegex(KoreaEnglishHold,"translation_alignment_invalid"):
            verify_review(r,make_source())

    def test_changed_original_hash_blocks_both_outputs(self):
        r=make_review()
        with self.assertRaisesRegex(KoreaEnglishHold,"source_version_mismatch"):
            verify_review(r,{**make_source(),"original_text_sha256":"a"*64})

    def test_citation_quote_must_exist_in_its_exact_source_paragraph(self):
        r=make_review()
        r["analysis"]["claims"][0]["source_quotes_ko"]=["전혀 존재하지 않는 출처 인용"]
        with self.assertRaisesRegex(KoreaEnglishHold,"quote_not_exact_source"):
            verify_review(r,make_source())

    def test_unknown_claim_evidence_indices_rejected(self):
        r=make_review()
        r["analysis"]["claims"][0]["source_indices"]=[3]
        with self.assertRaisesRegex(KoreaEnglishHold,"claim_indices_invalid"):
            verify_review(r,make_source())

    def test_unattributed_claims_or_invalid_status_are_held(self):
        r=make_review()
        r["analysis"]["claims"][0]["assessment_type"]="independently_confirmed"
        with self.assertRaisesRegex(KoreaEnglishHold,"unsupported_analysis_type"):
            verify_review(r,make_source())

    def test_malicious_html_is_escaped_both_pages(self):
        r=make_review()
        r["translations"][0]["text_en"]="<script>evil()</script> official claim"
        r["analysis"]["claims"][0]["analysis_en"]="<img src=x onerror=alert(1)> No independent proof."
        verify_review(r,make_source())
        tr=render_translation({},r,make_source())
        an=render_analysis({},r,make_source())
        self.assertNotIn("<script>",tr)
        # Shared publication chrome legitimately contains <img> identity assets.
        # Forbid the injected element, not the standard site logo.
        self.assertNotIn("<img src=x",an)
        self.assertIn("&lt;script&gt;",tr)
        self.assertIn("&lt;img ",an)

    def test_approved_registry_empty_is_inert(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            index=base/"index.json"
            index.write_text(json.dumps({"schema":REGISTER,"releases":[]}))
            self.assertEqual(public_registry(index,base),[])

    def test_nonregistered_machine_draft_cannot_be_promoted_by_label(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            index=base/"english_index.json"
            number=ID.split(":")[1]
            review=make_review()
            p=base/(number+".json")
            p.write_text(json.dumps(review,ensure_ascii=False))
            index.write_text(json.dumps({"schema":REGISTER,"releases":[{
                "source_identity":ID,"source_sha256":SHA,
                "review_sha256":"0"*64,"owner_run_id":"38839142468",
                "released_at_utc":"2026-10-16T02:15:00Z",
            }]}))
            # Source index is deliberately empty: a fake reviewed file cannot
            # bootstrap a source original that isn't separately published.
            original_index=base/"original_index.json"
            original_index.write_text('{"schema":"ipr-korea-public-original-text-index/1","records":[]}')
            with self.assertRaisesRegex(KoreaEnglishHold,
                                        "publication_source_not_published"):
                public_registry(index,base,source_index=original_index,
                                source_dir=base)

    def test_model_json_accepts_only_complete_object_or_single_fence(self):
        self.assertEqual(draft._exact_model_json('{"translations":[]}'),
                         {"translations":[]})
        self.assertEqual(draft._exact_model_json(
            '```json\n{"translations":[]}\n```'),
            {"translations":[]})
        for raw in (
            'Here is JSON: {"translations":[]}',
            '{"translations":[]}\nExtra prose',
            '{"translations":[]}{"claims":[]}',
            '[1,2]', '{"translations":[],}',
        ):
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(KoreaEnglishHold,
                                            "korea_model_response_not_exact_json"):
                    draft._exact_model_json(raw)

    def test_model_json_retries_format_at_most_once_without_echoing_response(self):
        from types import SimpleNamespace as NS
        from unittest.mock import Mock
        client=NS(messages=NS(create=Mock(side_effect=[
            NS(stop_reason="end_turn",content=[NS(type="text",text="PRIVATE_BAD_DRAFT")]),
            NS(stop_reason="end_turn",content=[NS(type="text",text='{"ok":true}')]),
        ])))
        got=draft.response_json(client,system="source-only",prompt="ORIGINAL SOURCE")
        self.assertEqual(got,{"ok":True})
        self.assertEqual(client.messages.create.call_count,2)
        calls=client.messages.create.call_args_list
        self.assertEqual(calls[0].kwargs["max_tokens"],6500)
        self.assertEqual(calls[1].kwargs["max_tokens"],6500)
        self.assertIn("ORIGINAL SOURCE",calls[1].kwargs["messages"][0]["content"])
        self.assertNotIn("PRIVATE_BAD_DRAFT",
                         str(calls[1].kwargs["messages"]))
        self.assertIn("FORMAT RETRY",calls[1].kwargs["messages"][0]["content"])

    def test_model_json_two_malformed_responses_fail_closed(self):
        from types import SimpleNamespace as NS
        from unittest.mock import Mock
        client=NS(messages=NS(create=Mock(return_value=NS(
            stop_reason="end_turn",content=[NS(type="text",text="NOT JSON")]))))
        with self.assertRaisesRegex(KoreaEnglishHold,
                                    "^korea_model_response_not_exact_json$"):
            draft.response_json(client,system="strict",prompt="original")
        self.assertEqual(client.messages.create.call_count,2)

    def test_model_incomplete_response_never_retried_or_admitted(self):
        from types import SimpleNamespace as NS
        from unittest.mock import Mock
        client=NS(messages=NS(create=Mock(return_value=NS(
            stop_reason="max_tokens",content=[NS(type="text",text='{"ok":true}')]))))
        with self.assertRaisesRegex(KoreaEnglishHold,
                                    "korea_model_response_incomplete_or_nontext"):
            draft.response_json(client,system="strict",prompt="original")
        self.assertEqual(client.messages.create.call_count,1)

    def test_model_draft_generation_is_private_and_source_owned(self):
        source = make_source()
        review = make_review()
        calls = []
        def fake(client, *, system, prompt, max_tokens=6500):
            calls.append((system, prompt))
            return (model_translations(review["translations"])
                    if len(calls) == 1
                    else model_source_ids(review["analysis"]))
        with patch.object(draft, "response_json", side_effect=fake):
            machine, receipt = draft.draft(source, client=object())
        self.assertEqual(len(calls), 2)
        self.assertIn("source_quote_catalog", calls[1][1])
        self.assertNotIn("source_quotes_ko", calls[1][0])
        self.assertEqual(machine["review"]["status"], "machine_unreviewed")
        self.assertFalse(machine["review"]["analysis_fact_checked"])
        self.assertTrue(receipt["machine_only"])
        ko = original_paragraphs(TEXT)
        for claim in machine["analysis"]["claims"]:
            for index, quote in zip(claim["source_indices"],
                                    claim["source_quotes_ko"]):
                self.assertIn(quote, ko[index - 1])
                self.assertGreaterEqual(len(quote), 8)
                self.assertLessEqual(len(quote), 240)

    def test_invented_quote_id_stops_without_email_ready_draft(self):
        shape = make_review()
        invalid = model_source_ids(shape["analysis"])
        invalid["claims"][0]["source_quote_ids"] = ["INVENTED_ID"]
        calls = []
        def fake(client, *, system, prompt, max_tokens=6500):
            calls.append(True)
            return (model_translations(shape["translations"])
                    if len(calls) == 1 else invalid)
        with patch.object(draft, "response_json", side_effect=fake):
            with self.assertRaisesRegex(
                    KoreaEnglishHold, "^korea_machine_quote_selection_invalid$"):
                draft.draft(make_source(), client=object())
        self.assertEqual(len(calls), 3)

    def test_unknown_quote_id_holds_after_one_fixed_retry(self):
        shape = make_review()
        invalid = model_source_ids(shape["analysis"])
        invalid["claims"][0]["source_quote_ids"] = ["P09Q009"]
        calls = []
        def fake(client, *, system, prompt, max_tokens=6500):
            calls.append(prompt)
            return (model_translations(shape["translations"])
                    if len(calls) == 1 else invalid)
        with patch.object(draft, "response_json", side_effect=fake):
            with self.assertRaisesRegex(
                    KoreaEnglishHold, "^korea_machine_quote_selection_invalid$"):
                draft.draft(make_source(), client=object())
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[2], draft.ANALYSIS_RETRY_HOLDS[
            "korea_machine_quote_selection_invalid"] + calls[1])
        self.assertLessEqual(len(calls) - 1, draft.ANALYSIS_ATTEMPTS)

    def test_echoed_source_indices_are_ignored_even_when_mismatched(self):
        shape = model_source_ids(make_review()["analysis"])
        shape["claims"][0]["source_indices"] = [2]  # disagrees with P01Q001
        shape["claims"][1]["source_indices"] = "garbage"
        catalog = draft.source_quote_catalog(original_paragraphs(TEXT))
        converted = draft.resolve_quote_selections(shape, catalog)
        self.assertEqual(converted["claims"][0]["source_indices"], [1])
        self.assertEqual(converted["claims"][1]["source_indices"], [2])

    def test_index_is_derived_from_the_chosen_id(self):
        shape = model_source_ids(make_review()["analysis"])
        shape["claims"][0]["source_quote_ids"] = ["P02Q001"]
        catalog = draft.source_quote_catalog(original_paragraphs(TEXT))
        claim = draft.resolve_quote_selections(shape, catalog)["claims"][0]
        self.assertEqual(claim["source_indices"], [2])
        self.assertEqual(claim["source_quotes_ko"],
                         [catalog["P02Q001"]["text_ko"]])

    def heading_replies(self, bad_count):
        shape = make_review()
        good = model_source_ids(shape["analysis"])
        bad = json.loads(json.dumps(good))
        bad["heading_en"] = "x" * 181
        calls = []
        def fake(client, *, system, prompt, max_tokens=6500):
            calls.append(prompt)
            if len(calls) == 1:
                return model_translations(shape["translations"])
            return bad if len(calls) - 1 <= bad_count else good
        return calls, fake

    def test_long_heading_gets_one_fixed_retry(self):
        calls, fake = self.heading_replies(1)
        with patch.object(draft, "response_json", side_effect=fake):
            _, receipt = draft.draft(make_source(), client=object())
        self.assertTrue(receipt["machine_only"])
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[2], draft.ANALYSIS_RETRY_HOLDS[
            "korea_english_analysis_heading_invalid"] + calls[1])
        self.assertIn("at most 180 characters", calls[2])

    def test_long_heading_twice_holds_within_attempt_bound(self):
        calls, fake = self.heading_replies(5)
        with patch.object(draft, "response_json", side_effect=fake):
            with self.assertRaisesRegex(
                    KoreaEnglishHold, "^korea_english_analysis_heading_invalid$"):
                draft.draft(make_source(), client=object())
        self.assertEqual(len(calls), 3)
        self.assertLessEqual(len(calls) - 1, draft.ANALYSIS_ATTEMPTS)

    def test_model_cannot_inject_korean_quote_body_or_extra_fields(self):
        shape = model_source_ids(make_review()["analysis"])
        shape["claims"][0]["source_quotes_ko"] = ["UNTRUSTED_QUOTE"]
        catalog = draft.source_quote_catalog(original_paragraphs(TEXT))
        with self.assertRaisesRegex(
                KoreaEnglishHold, "^korea_machine_claim_quote_ids_invalid$"):
            draft.resolve_quote_selections(shape, catalog)

    def test_catalog_exact_windows_preserve_korean_whitespace(self):
        original = "한글  문장.  " * 44
        catalog = draft.source_quote_catalog([original, "끝"])
        self.assertGreaterEqual(len(catalog), 3)
        self.assertEqual({entry["index"] for entry in catalog.values()}, {1})
        for entry in catalog.values():
            self.assertIn(entry["text_ko"], original)
            self.assertTrue(8 <= len(entry["text_ko"]) <= 240)

    def test_hand_built_unsorted_or_repeated_indices_still_fail_validator(self):
        # The public contract is unchanged: only the model-selection step
        # normalizes; a packet that reaches verify_review unsorted is held.
        ko = original_paragraphs(TEXT)
        for indices in ([2, 1], [1, 1]):
            review = make_review()
            review["review"] = {**review["review"], "status": "machine_unreviewed"}
            review["analysis"]["claims"][0]["source_indices"] = indices
            review["analysis"]["claims"][0]["source_quotes_ko"] = [
                ko[n - 1][:20] for n in indices]
            with self.assertRaisesRegex(
                    KoreaEnglishHold, "^korea_english_claim_indices_invalid$"):
                verify_review(review, make_source(), allow_machine=True)

    def test_reordered_selection_is_sorted_with_each_quote_kept_on_its_index(self):
        shape = model_source_ids(make_review()["analysis"])
        shape["claims"][0]["source_quote_ids"] = ["P02Q001", "P01Q001"]
        catalog = draft.source_quote_catalog(original_paragraphs(TEXT))
        converted = draft.resolve_quote_selections(shape, catalog)
        claim = converted["claims"][0]
        self.assertEqual(claim["source_indices"], [1, 2])
        self.assertEqual(claim["source_quotes_ko"],
                         [catalog["P01Q001"]["text_ko"],
                          catalog["P02Q001"]["text_ko"]])
        review = make_review()
        review["review"] = {**review["review"], "status": "machine_unreviewed"}
        review["analysis"] = converted
        self.assertTrue(verify_review(review, make_source(), allow_machine=True))

    def test_exact_repeated_citation_pair_is_dropped_not_its_text(self):
        shape = model_source_ids(make_review()["analysis"])
        shape["claims"][0]["source_quote_ids"] = ["P01Q001", "P01Q001"]
        catalog = draft.source_quote_catalog(original_paragraphs(TEXT))
        claim = draft.resolve_quote_selections(shape, catalog)["claims"][0]
        self.assertEqual(claim["source_indices"], [1])
        self.assertEqual(claim["source_quotes_ko"],
                         [catalog["P01Q001"]["text_ko"]])
        self.assertEqual(claim["analysis_en"],
                         shape["claims"][0]["analysis_en"])

    def long_text_catalog(self):
        long_line = "국방부는 연합훈련 일정과 세부 계획을 발표했다. " * 12
        text = long_line + "\n" + TEXT.split("\n")[1]
        catalog = draft.source_quote_catalog(original_paragraphs(text))
        self.assertIn("P01Q002", catalog)
        return text, catalog

    def test_one_index_with_two_different_quotes_is_ambiguous_hold(self):
        _, catalog = self.long_text_catalog()
        shape = model_source_ids(make_review()["analysis"])
        shape["claims"][0]["source_quote_ids"] = ["P01Q001", "P01Q002"]
        with self.assertRaisesRegex(
                KoreaEnglishHold, "^korea_machine_claim_indices_ambiguous$"):
            draft.resolve_quote_selections(shape, catalog)

    def ambiguous_then(self, second):
        text, _ = self.long_text_catalog()
        ko = original_paragraphs(text)
        source = {**make_source(), "text_original": text,
                  "original_text_sha256": hashlib.sha256(text.encode()).hexdigest()}
        translations = [
            {"index": i, "original_sha256": hashlib.sha256(s.encode()).hexdigest(),
             "text_en": "Translated line %d." % i}
            for i, s in enumerate(ko, 1)]
        good = model_source_ids(make_review()["analysis"])
        ambiguous = json.loads(json.dumps(good))
        ambiguous["claims"][0]["source_quote_ids"] = ["P01Q001", "P01Q002"]
        calls = []
        def fake(client, *, system, prompt, max_tokens=6500):
            calls.append(prompt)
            if len(calls) == 1:
                return model_translations(translations)
            return ambiguous if len(calls) == 2 else second(good, ambiguous)
        return source, calls, fake

    def test_ambiguous_citation_gets_the_one_fresh_source_only_retry(self):
        source, calls, fake = self.ambiguous_then(lambda good, _: good)
        with patch.object(draft, "response_json", side_effect=fake):
            candidate, receipt = draft.draft(source, client=object())
        self.assertEqual(len(calls), 3)
        # Fixed prefix + the unchanged source prompt: the rejected response
        # is never echoed back to the model.
        self.assertEqual(calls[2], draft.ANALYSIS_RETRY_HOLDS[
            "korea_machine_claim_indices_ambiguous"] + calls[1])
        self.assertTrue(receipt["machine_only"])
        self.assertEqual(candidate["review"]["status"], "machine_unreviewed")

    def test_second_ambiguous_or_other_retry_hold_fails_closed(self):
        for second in (lambda _, ambiguous: ambiguous,
                       lambda good, _: {**good, "claims": [
                           {**good["claims"][0],
                            "assessment_type": "independently_verified"},
                           good["claims"][1]]}):
            source, calls, fake = self.ambiguous_then(second)
            with patch.object(draft, "response_json", side_effect=fake):
                with self.assertRaises(KoreaEnglishHold):
                    draft.draft(source, client=object())
            # Never more than one fresh retry: analysis calls stay within
            # ANALYSIS_ATTEMPTS (each response_json is at most two calls).
            self.assertEqual(len(calls), 3)

    def test_unsupported_claim_type_gets_one_source_only_retry(self):
        shape = make_review()
        invalid = model_source_ids(shape["analysis"])
        invalid["claims"][0]["assessment_type"] = "independently_verified"
        calls = []
        def fake(client, *, system, prompt, max_tokens=6500):
            calls.append((system, prompt))
            if len(calls) == 1:
                return model_translations(shape["translations"])
            return invalid if len(calls) == 2 else model_source_ids(shape["analysis"])
        with patch.object(draft, "response_json", side_effect=fake):
            candidate, receipt = draft.draft(make_source(), client=object())
        self.assertEqual(len(calls), 3)
        self.assertNotIn("independently_verified", calls[2][1])
        self.assertIn("source_quote_catalog", calls[2][1])
        self.assertTrue(receipt["machine_only"])
        self.assertEqual(candidate["review"]["status"], "machine_unreviewed")
        self.assertFalse(candidate["review"]["analysis_fact_checked"])

    def test_second_unsupported_type_still_fails_closed(self):
        shape = make_review()
        invalid = model_source_ids(shape["analysis"])
        invalid["claims"][0]["assessment_type"] = "independently_verified"
        calls = []
        def fake(client, *, system, prompt, max_tokens=6500):
            calls.append(True)
            return (model_translations(shape["translations"])
                    if len(calls) == 1 else invalid)
        with patch.object(draft, "response_json", side_effect=fake):
            with self.assertRaisesRegex(
                    KoreaEnglishHold, "^korea_english_unsupported_analysis_type$"):
                draft.draft(make_source(), client=object())
        self.assertEqual(len(calls), 3)

    def test_unrelated_invalid_analysis_never_gets_model_retry(self):
        shape = make_review()
        invalid = model_source_ids(shape["analysis"])
        invalid["thesis_en"] = ""
        calls = []
        def fake(client, *, system, prompt, max_tokens=6500):
            calls.append(True)
            return (model_translations(shape["translations"])
                    if len(calls) == 1 else invalid)
        with patch.object(draft, "response_json", side_effect=fake):
            with self.assertRaisesRegex(
                    KoreaEnglishHold, "^korea_english_thesis_invalid$"):
                draft.draft(make_source(), client=object())
        self.assertEqual(len(calls), 2)

    def test_model_draft_bogus_alignment_does_not_reach_analyst_call(self):
        r=make_review()
        r["translations"][0]["index"]=2
        calls=[]
        def fake(client,*,system,prompt,max_tokens=6500):
            calls.append(True)
            return model_translations(r["translations"])
        with patch.object(draft,"response_json",side_effect=fake):
            with self.assertRaisesRegex(KoreaEnglishHold,"machine_translation_alignment_invalid"):
                draft.draft(make_source(),client=object())
        self.assertEqual(len(calls),1)

    def test_model_omits_sha_and_python_attaches_the_expected_hashes(self):
        r=make_review()
        calls=[]
        def fake(client,*,system,prompt,max_tokens=6500):
            calls.append((system,prompt))
            if len(calls)==1:
                return model_translations(r["translations"])
            return model_source_ids(r["analysis"])
        with patch.object(draft,"response_json",side_effect=fake):
            machine,_=draft.draft(make_source(),client=object())
        self.assertNotIn("original_sha256",calls[0][0])
        ko=original_paragraphs(TEXT)
        self.assertEqual(
            [(t["index"],t["original_sha256"]) for t in machine["translations"]],
            [(i,hashlib.sha256(s.encode()).hexdigest()) for i,s in enumerate(ko,1)])
        # The unchanged core validator still verifies the assembled packet.
        verify_review(machine,make_source(),allow_machine=True)

    def test_model_echoed_hash_is_rejected_as_unexpected_field(self):
        r=make_review()
        def fake(client,*,system,prompt,max_tokens=6500):
            return {"translations":r["translations"]}
        with patch.object(draft,"response_json",side_effect=fake):
            with self.assertRaisesRegex(KoreaEnglishHold,"translation_fields_invalid"):
                draft.draft(make_source(),client=object())

    def test_wrong_count_or_bad_index_sequence_holds_before_analysis(self):
        r=make_review()
        one=model_translations(r["translations"])["translations"]
        for label,bad,code in (
                ("short",one[:1],"translation_count_invalid"),
                ("extra",one+[dict(one[0])],"translation_count_invalid"),
                ("swapped",[one[1],one[0]],"translation_alignment_invalid"),
                ("duplicate",[one[0],dict(one[0])],"translation_alignment_invalid"),
                ("bool_index",[dict(one[0],index=True),one[1]],"translation_alignment_invalid")):
            calls=[]
            def fake(client,*,system,prompt,max_tokens=6500):
                calls.append(True)
                return {"translations":bad}
            with self.subTest(label=label), \
                    patch.object(draft,"response_json",side_effect=fake):
                with self.assertRaisesRegex(KoreaEnglishHold,code):
                    draft.draft(make_source(),client=object())
            self.assertEqual(len(calls),1)


if __name__=="__main__":
    unittest.main()
