"""Offline English synthetic evidence; no official originals or model evaluation."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from processing import daily_intake as daily
from tests.test_philippines_shared_daily import record, reading


def candidate(body, sentences, family="ph_afp_articles"):
    item = record()
    item.update(body=body, title="Synthetic explanation fixture", source_family=family)
    result = reading()
    result.update(summary_english=" ".join(sentences),
                  facts=[dict(sentence=s, evidence=body) for s in sentences],
                  prompt_version="ph-relevance-v1+ph-analysis-v13")
    return item, result


class PhilippinesExplanationQuality(unittest.TestCase):
    def test_longer_sentences_retain_actor_activity_and_scope(self):
        body = ("The commander reviewed the exercise plan for 23 October. "
                "The planned activity involves 125 specialists working on maritime search.")
        sentences = (
            "According to AFP, the commander examined plans for an exercise scheduled for 23 October.",
            "AFP describes maritime search as the focus of the planned exercise involving 125 specialists.",
        )
        self.assertTrue(all(len(s.split()) > 11 for s in sentences))
        self.assertTrue(daily.quality_check(*candidate(body, sentences)))

    def test_nsc_host_can_attribute_to_actual_office_without_fixed_opening(self):
        body = ("The National Security Adviser requested a review of maritime safety procedures. "
                "The statement proposed talks on incident reporting.")
        sentences = (
            "According to the NSC website, the National Security Adviser called for maritime safety procedures to be reviewed.",
            "The NSC website describes proposed discussions about reporting incidents.",
        )
        self.assertTrue(daily.quality_check(*candidate(body, sentences, "ph_nsc_official_statements")))

    def test_longer_output_still_holds_copied_twelve_word_sequence(self):
        body = ("The commander explained that personnel will conduct maritime search exercises "
                "along the coast during the planned activity in October.")
        sentences = (
            "AFP reports that personnel will conduct maritime search exercises along the coast during the planned activity.",
            "According to AFP, the commander described exercises planned for October.",
        )
        with self.assertRaisesRegex(daily.IntakeHold, "daily_original_excerpt_prohibited"):
            daily.quality_check(*candidate(body, sentences))

    def test_longer_output_still_holds_unsupported_completion(self):
        body = ("The commander said that equipment will be delivered for the planned exercise. "
                "The exercise will focus on maritime search.")
        sentences = (
            "AFP reports that equipment was delivered to support the exercise focused on maritime search.",
            "According to AFP, the commander described a planned exercise involving maritime search.",
        )
        with self.assertRaisesRegex(daily.IntakeHold, "daily_modality_or_contradiction_hold"):
            daily.quality_check(*candidate(body, sentences))


class ModelFlagAndPassageLabels(unittest.TestCase):
    """The pipeline's own passage IDs and the model's own doubts do not publish."""

    BODY = ("The commander reviewed the relief plan on 14 November 2026. "
            "The plan sends 40 engineers to repair the coastal road.")
    SENTENCES = ("AFP reports that the commander reviewed a relief plan on 14 November 2026.",
                 "According to AFP, 40 engineers would repair the coastal road.")

    def flagged(self, reason, body=BODY, sentences=SENTENCES, **changes):
        item, result = candidate(body, sentences)
        result.update(is_significant=True, significance_reasoning=reason, flag_evidence=body)
        result.update(changes)
        return item, result

    def test_flag_that_restates_the_source_still_passes(self):
        plain = daily.quality_check(*candidate(self.BODY, self.SENTENCES))
        for reason in ("AFP reports a relief plan involving 40 engineers.",
                       # Prompt v14 asks for the ID here; pages do not print it.
                       "AFP reports a relief plan involving 40 engineers (P1).",
                       "AFP describes a future role for the engineers.",
                       "AFP calls the relief blockade inconsistent with international law."):
            with self.subTest(reason=reason):
                self.assertEqual(daily.quality_check(*self.flagged(reason)), plain)

    def test_flag_that_doubts_the_document_holds_the_explanation(self):
        for reason in ("AFP gives 14 November 2026, a future date (P1).",
                       "AFP reports a review whose date appears to be in the future.",
                       "AFP reports a review after the knowledge cutoff.",
                       "AFP reports a review with a date anomaly.",
                       "AFP published a release of uncertain authenticity.",
                       "AFP gives conflicting dates for the inspection.",
                       "AFP gives a date that appears erroneous.",
                       "AFP gives a questionable date.",
                       "AFP passages contradict each other on the engineers.",
                       "AFP gives an incorrect date for the inspection.",
                       "AFP gives two different dates for the inspection.",
                       "AFP reports a review beyond my training data.",
                       "AFP reports a review dated after the current date.",
                       "AFP reports a review beyond my knowledge.",
                       "AFP gives a date that appears to be a typo.",
                       "AFP gives a date that is likely an error.",
                       "AFP describes a review that may be fabricated."):
            with self.subTest(reason=reason):
                with self.assertRaisesRegex(daily.IntakeHold, "daily_flag_states_model_doubt"):
                    daily.quality_check(*self.flagged(reason))

    def test_doubtful_wording_printed_by_the_source_is_not_a_model_doubt(self):
        body = self.BODY + " Engineers will seek verification of the survey results."
        self.assertTrue(daily.quality_check(*self.flagged(
            "AFP reports that engineers will seek verification of a survey.", body)))

    def test_doubtful_flag_does_not_replace_an_existing_hold(self):
        for change, code in (
                (dict(flag_evidence=None), "daily_evidence_not_in_original"),
                (dict(significance_reasoning="AFP gives 15 November 2026, a future date."),
                 "daily_quantity_or_date_unsupported")):
            with self.subTest(code=code):
                with self.assertRaisesRegex(daily.IntakeHold, code):
                    daily.quality_check(*self.flagged("AFP reports a future date.", **change))

    def test_doubtful_flag_is_a_counted_attempt_and_releases_nothing(self):
        from tests.test_philippines_shared_daily import fake_analyzer, policy
        doubtful = dict(reading(), is_significant=True,
                        significance_reasoning="AFP gives 23 October, a future date (P1).",
                        flag_evidence="A routine exercise is planned for 23 October.")
        state, _ = daily.process([record()], {}, family="ph_afp_articles", policy=policy(),
                                 analyzer_factory=lambda: fake_analyzer(doubtful))
        entry = state["ph_afp_articles:afp:1"]
        self.assertEqual((entry["status"], entry["attempts"], entry["quality_hold"]),
                         ("retriable", 1, "daily_flag_states_model_doubt"))
        self.assertNotIn("output", entry)

    def test_passage_label_in_the_summary_holds(self):
        for sentence in ("According to AFP, 40 engineers would repair the coastal road (P2).",
                         "According to AFP, 40 engineers would repair the road, as described in P2."):
            with self.subTest(sentence=sentence):
                with self.assertRaisesRegex(daily.IntakeHold, "daily_passage_label_in_summary"):
                    daily.quality_check(*candidate(self.BODY, (self.SENTENCES[0], sentence)))

    def test_bracketed_label_in_any_spelling_holds(self):
        # Called directly: in a full reading the number or name check may hold first.
        for label in ("(p2)", "(P 2)", "(passage 2)", "[Passage 2]", "per passage 2",
                      "as passage P 2 states"):
            with self.subTest(label=label):
                sentence = f"According to AFP, engineers would repair the road {label}."
                with self.assertRaisesRegex(daily.IntakeHold, "daily_passage_label_in_summary"):
                    daily.check_no_passage_label(sentence, self.BODY)
                daily.check_no_passage_label(sentence, f"Engineers would repair the road {label}.")

    def test_doubt_about_the_document_in_a_summary_sentence_holds(self):
        # The summary is printed, so the rule for the flag applies there too.
        for ending in ("on a date that is likely an error", "beyond my knowledge",
                       "though the release text is garbled"):
            with self.subTest(ending=ending):
                sentence = f"According to AFP, engineers would repair the road, {ending}."
                with self.assertRaisesRegex(daily.IntakeHold, "daily_summary_states_model_doubt"):
                    daily.quality_check(*candidate(self.BODY, (self.SENTENCES[0], sentence)))

    def test_each_kind_of_document_doubt_is_recognized(self):
        for kind, texts in {
                "unreadable": ("the release text is unreadable", "the passages are garbled",
                               "a truncated document", "the article text appears corrupted",
                               "the text is cut off"),
                "wrong document": ("this appears to be the wrong document", "an unrelated release",
                                   "a different article was supplied"),
                "title and body": ("the body does not match the title", "the text doesn't match the headline",
                                   "the release is mismatched"),
                "impossible date": ("the year cannot be verified", "the timeline is inconsistent",
                                    "the review is dated to 2026, which has not yet occurred"),
                "unverified claim": ("this information is unverified",
                                     "this could not be independently verified",
                                     "it names 14 November 2026 (unverified)",
                                     "the total appears to be an error in the source"),
                "misdated": ("the date appears to be incorrect", "the date is inaccurate",
                             "the year appears to be wrong", "the release is misdated", "an incorrect year"),
                "unverified document": ("this release is unverified", "the document cannot be confirmed",
                                        "the stated figures are inconsistent",
                                        "totals inconsistent with the stated total")}.items():
            for text in texts:
                with self.subTest(kind=kind, text=text):
                    self.assertTrue(daily.document_doubts(f"AFP reports a review, but {text}.", ""))

    def test_uncertain_news_is_not_a_doubt_about_the_document(self):
        # Every number is checked against its passage, and each hold is a paid
        # attempt, so uncertainty in the news itself must pass.
        for text in ("the casualties remain unconfirmed", "casualty figures remain unconfirmed",
                     "the collision toll remains unconfirmed",
                     "the two sides gave conflicting figures on the damage",
                     "both sides gave conflicting accounts of the clash",
                     "the date of the next talks is still unconfirmed",
                     "the date for the next talks is unconfirmed",
                     "a revised date remains unconfirmed",
                     "the exercise moved to a different date", "observers will verify the ceasefire",
                     "the trucks require verification before delivery", "an anomaly in the radar feed",
                     "a discrepancy in the ammunition inventory", "the earlier report was erroneous",
                     "the turnover has not yet occurred", "inconsistent with the law of the sea",
                     "actions inconsistent with international law", "conduct inconsistent with UNCLOS",
                     "claims that contradict the arbitral ruling",
                     "a number of discrepancies found this year", "claims that remain unconfirmed to date",
                     "unconfirmed plans for next year", "corrupted maintenance files at the depot",
                     "the release of a different detainee", "the text of the wrong treaty",
                     "training data from its simulators", "the training cut-off for reservist applicants",
                     "the cut-off date for enlistment", "authentic Filipino cuisine",
                     "a joint verification mechanism for the ceasefire",
                     "to announce the date of the exercise in the future",
                     "the release of funds to the units was cut off",
                     "the release of the hostages remains incomplete",
                     "supply passages to the outpost were cut off",
                     "passages through the strait remain unverified",
                     "frigates took a different passage through the strait",
                     "the body armor does not match army specifications",
                     "DNA from the body did not match the missing sailor",
                     "soldiers found the wrong document in the convoy",
                     "the new typology of maritime threats was presented",
                     "officers checked the passports' authenticity",
                     "the two sides will hold talks on a future date"):
            with self.subTest(text=text):
                self.assertEqual(daily.document_doubts(f"According to AFP, {text}.", ""), [])

    def test_doubtful_wording_the_source_prints_may_be_summarized(self):
        body = self.BODY + " The army had announced an erroneous date for the coastal road survey."
        self.assertTrue(daily.quality_check(*candidate(body, (
            self.SENTENCES[0], "According to AFP, the survey of the road was announced with an erroneous date."))))

    def test_indonesian_and_korean_summaries_follow_the_same_rule(self):
        # Their evidence is not English. The translation is the model's own text,
        # so a doubt written there as well is still the model's.
        from processing import indonesia_quality, korea_dapa_quality
        from tests import test_dapa_daily_source as dapa, test_indonesia_shared_daily as kemhan
        for module, source, wording in (
                (indonesia_quality, kemhan, "Kemhan describes an erroneous date for a planned joint exercise."),
                (korea_dapa_quality, dapa, "DAPA describes a review of another program on an erroneous date.")):
            with self.subTest(module=module.__name__):
                reading_ = source.reading()
                module.quality_check(source.record(), reading_)
                fact = reading_["facts"][1]
                reading_["summary_english"] = reading_["summary_english"].replace(fact["sentence"], wording)
                fact["sentence"] = wording
                with self.assertRaisesRegex(daily.IntakeHold, "daily_summary_states_model_doubt"):
                    module.quality_check(source.record(), reading_)
                fact["evidence_translation"] += " It is an erroneous date."
                with self.assertRaisesRegex(daily.IntakeHold, "daily_summary_states_model_doubt"):
                    module.quality_check(source.record(), reading_)

    def test_indonesian_and_korean_summaries_hold_a_passage_label(self):
        # The source prints a 2, so the number check alone lets "passage 2" through.
        # The Indonesian check already holds "P2" as an unsupported identifier.
        from processing import indonesia_quality, korea_dapa_quality
        from tests import test_dapa_daily_source as dapa, test_indonesia_shared_daily as kemhan
        for module, source in ((indonesia_quality, kemhan), (korea_dapa_quality, dapa)):
            for label in ("(passage 2)", "(P2)")[:1 if module is indonesia_quality else 2]:
                with self.subTest(module=module.__name__, label=label):
                    item, reading_ = source.record(), source.reading()
                    fact = reading_["facts"][1]
                    evidence = fact["evidence"][:-1] + " 2."
                    item["body"] = item["body"].replace(fact["evidence"], evidence)
                    fact["evidence"], fact["evidence_translation"] = evidence, fact["evidence_translation"] + " Item 2."
                    module.quality_check(item, reading_)
                    labelled = fact["sentence"][:-1] + f" {label}."
                    reading_["summary_english"] = reading_["summary_english"].replace(fact["sentence"], labelled)
                    fact["sentence"] = labelled
                    # The model writes the translation, so a label there excuses nothing.
                    for translation in (fact["evidence_translation"], fact["evidence_translation"] + f" {label}"):
                        fact["evidence_translation"] = translation
                        with self.assertRaisesRegex(daily.IntakeHold, "daily_passage_label_in_summary"):
                            module.quality_check(item, reading_)

    def test_same_characters_printed_by_the_source_are_not_a_label(self):
        body = self.BODY + " The work costs P2 million and uses a C208 aircraft."
        self.assertTrue(daily.quality_check(*candidate(body, (
            self.SENTENCES[0], "According to AFP, the road work costs P2 million and uses a C208."))))

    def test_peso_amount_is_not_a_label(self):
        for printed in ("\u20b1500 million", "PHP500 million", "P500 million"):
            for written in ("P500 million", "P500-million", "P1.5 billion", "P25,000"):
                with self.subTest(printed=printed, written=written):
                    daily.check_no_passage_label(f"AFP said the road work costs {written}.",
                                                 f"The road work costs {printed}.")
        for label in ("(P2)", "in P2 by AFP", "P2, a million-peso contract", "per P12."):
            with self.subTest(label=label), self.assertRaises(daily.IntakeHold):
                daily.check_no_passage_label(f"AFP described the road work {label}", "The road work costs more.")


class VietnamInstitutionalAttribution(unittest.TestCase):
    def test_existing_reviewer_covers_roles_and_preserves_accepted_case(self):
        # Scripted verdicts test routing and preservation, not semantic ability.
        from core import vietnam_corpus_bridge as bridge, vietnam_daily_qa as qa
        from core.collection.vietnam_sources import VPCP
        from processing import vpcp_document as document

        page = ("Synthetic English evidence: the Government Office transmitted the Prime Minister's "
                "instructions. The Prime Minister asked the test ministry to review supplies. "
                "Provincial chairs were instructed to report violations.")
        facts = [
            dict(sentence="The Prime Minister asked the test ministry to review supplies.",
                 page=1, evidence=page, status="instructed"),
            dict(sentence="Provincial chairs were instructed to report violations.",
                 page=1, evidence=page, status="instructed"),
        ]
        cases = (
            ("The Government Office conveyed the Prime Minister's instructions. "
             "The test ministry must review supplies; provincial chairs must report violations.", True),
            ("The Government Office asked for a supply review by the test ministry. "
             "Provincial chairs must report violations.", False),
            ("The Government Office conveyed the Prime Minister's instructions. "
             "Provincial chairs must review supplies and report violations.", False),
        )
        for summary, accepted in cases:
            with self.subTest(summary=summary):
                result = dict(summary_english=summary, title_english="Synthetic supply review instruction",
                              is_significant=False, categories=["policy_document"], document_facts=facts)
                # All three pass mechanical evidence checks: the existing independent
                # review is essential for deciding who instructed whom to do what.
                self.assertEqual(document.output_failures(
                    dict(pages=[(1, page)], text_original=page), result), [])
                self.assertNotIn("E_UNATTRIBUTED", qa.output_failures(
                    dict(source_family=VPCP), "Synthetic", page, result,
                    translation_required=False, permissions={"public_ipr_analysis": True},
                    projection={"title_english": result["title_english"]}))
                analyzer = SimpleNamespace(_call=Mock(return_value="scripted reply"),
                    _parse_task_json=Mock(return_value=dict(ok=accepted, reason="Synthetic verdict")))
                verdict = bridge.model_second_pass(analyzer, VPCP)({}, "Synthetic", page, result)
                self.assertIs(verdict["ok"], accepted)
                prompt = analyzer._call.call_args.args[0][0]["content"]
                self.assertIn("Prime Minister's instructions", prompt)
                self.assertIn("ministry's responsibility to provincial", prompt)
                self.assertIn(summary, prompt)
                for fact in facts:
                    self.assertIn(fact["sentence"], prompt)
                analyzer._call.assert_called_once()


if __name__ == "__main__":
    unittest.main()
