"""ph-quality-v1 golden outputs: english_official_quality is byte-identical.

The claim-grounded verifier reuses the excerpt, whole-sentence, attribution,
number, name, completion/modality and word-limit checks by calling helpers
extracted from english_official_quality. These digests and first-hold codes
were captured from the function BEFORE that extraction (origin/main
634194fdfb), on synthetic text only, so any behaviour change for the
Philippines, the Japan Coast Guard or another ph-quality-v1 family fails here.
"""
import unittest

from processing import daily_intake as d

AFP_BODY = ("MANILA CITY, 3 Nov 2026 - The Armed Forces of the Philippines said its Fixture "
            "Command completed a joint patrol with 2 vessels near Sample Shoal on Monday.\n\n"
            "The patrol, which completed its first leg, will continue next month, according "
            "to Colonel Example Testname, "
            "spokesperson of the Fixture Command, who spoke at the camp.")
JCG_BODY = ("The Japan Coast Guard said its patrol vessel Fixturemaru rescued 3 crew members "
            "from a drifting fishing boat off Sample Island on 4 Nov.\n\n"
            "The crew members were taken to a hospital in Fixture City for examination, "
            "and the cause of the drift is under investigation by the coast guard office. "
            "The boat was later towed to port.")
E1, E2 = AFP_BODY.split("\n\n")
J1, J2 = JCG_BODY.split("\n\n")
S1 = "AFP said 2 vessels of the Fixture Command completed a joint patrol near Sample Shoal."
S2 = "According to AFP, Colonel Example Testname said the patrol will continue next month."
JS1 = "JCG said patrol vessel Fixturemaru rescued 3 crew members off Sample Island on 4 Nov."
JS2 = "According to JCG, the coast guard office is investigating why the boat drifted."
VERSIONS = {"ph_afp_articles": "ph-relevance-v1+ph-analysis-v14",
            "jp_jcg_press_en": "jp-jcg-relevance-v1+jp-jcg-analysis-v3"}


def fact(sentence, evidence):
    return {"sentence": sentence, "evidence": evidence}


def reading(facts, family="ph_afp_articles", **over):
    r = dict(passed_relevance=True, requires_translation=False,
             summary_english=" ".join(f["sentence"] for f in facts), facts=facts,
             categories=["exercises"] if family == "ph_afp_articles" else ["coast_guard"],
             is_significant=False, significance_reasoning=None, flag_evidence=None,
             model_id="synthetic-offline", prompt_version=VERSIONS[family])
    r.update(over)
    return r


def record(family="ph_afp_articles"):
    return {"source_family": family, "source_identity": "synthetic-golden",
            "title": "Synthetic golden fixture",
            "body": AFP_BODY if family == "ph_afp_articles" else JCG_BODY,
            "content_sha256": "d" * 64}


def cases():
    ok, jok = [fact(S1, E1), fact(S2, E2)], [fact(JS1, J1), fact(JS2, J2)]
    jcg = "jp_jcg_press_en"
    return {
        "afp_pass": (record(), reading(ok)),
        "afp_flag_pass": (record(), reading(ok, is_significant=True,
            significance_reasoning="AFP said the Fixture Command patrolled near Sample Shoal.",
            flag_evidence=E1)),
        "afp_dateline_caps": (record(), reading([fact(
            "AFP said the Fixture Command patrolled from Manila City with 2 vessels.", E1),
            fact(S2, E2)])),
        "jcg_pass": (record(jcg), reading(jok, family=jcg)),
        "not_relevant": (record(), reading(ok, passed_relevance=False)),
        "summary_short": (record(), reading(ok, summary_english="AFP said so.")),
        "one_fact": (record(), reading([fact(S1, E1)])),
        "coverage": (record(), reading(ok, summary_english=S1 + "  " + S2)),
        "word_limit": (record(), reading(ok, is_significant=True,
            significance_reasoning=" ".join(["AFP"] + ["word"] * 80), flag_evidence=E1)),
        "evidence_not_in_source": (record(), reading([fact(S1, E1 + " extra"), fact(S2, E2)])),
        "attribution": (record(), reading([fact(
            "The Fixture Command completed a joint patrol with 2 vessels.", E1), fact(S2, E2)])),
        "number": (record(), reading([fact(
            "AFP said the Fixture Command completed a joint patrol with 20 vessels.", E1),
            fact(S2, E2)])),
        "name": (record(), reading([fact(
            "AFP said the Fixture Command completed a joint patrol near Other Shoal.", E1),
            fact(S2, E2)])),
        "completed": (record(jcg), reading([fact(
            "JCG said patrol vessel Fixturemaru completed a rescue of 3 crew members.", J1),
            fact(JS2, J2)], family=jcg)),
        "modality": (record(), reading([fact(S1, E1), fact(
            "According to AFP, the patrol completed its first leg.", E2)])),
        "excerpt": (record(), reading([fact(
            "AFP said the patrol will continue next month according to Colonel Example "
            "Testname spokesperson of the Fixture Command.", E2), fact(S2, E2)])),
        "whole_sentence": (record(jcg), reading([fact(JS1, J1), fact(
            "According to JCG, the boat was later towed to port.", J2)], family=jcg)),
        "topic": (record(), reading(ok, categories=["south_china_sea"])),
        "provenance": (record(), reading(ok, prompt_version="ph-relevance-v1+ph-analysis-v1")),
    }


GOLDEN = {
    'afp_pass': '11ccd9f3b4c6d8f6d3292e4a9b53b62c16ab748cebc646e959e9a090e2c9a277',
    'afp_flag_pass': '11ccd9f3b4c6d8f6d3292e4a9b53b62c16ab748cebc646e959e9a090e2c9a277',
    'afp_dateline_caps': '97c4193aab152965cac1b5761f1539eb7e731e15cc11d02d2f5f26526da5ed72',
    'jcg_pass': 'c08ff7e930d0ddf4e2b9448dd7ca406a7732b52700cd3a41f4de9137a8d30192',
    'not_relevant': 'HOLD:daily_analysis_incomplete',
    'summary_short': 'HOLD:daily_summary_invalid',
    'one_fact': 'HOLD:daily_evidence_incomplete',
    'coverage': 'HOLD:daily_summary_coverage_incomplete',
    'word_limit': 'HOLD:daily_explanation_word_limit',
    'evidence_not_in_source': 'HOLD:daily_evidence_not_in_original',
    'attribution': 'HOLD:daily_attribution_missing',
    'number': 'HOLD:daily_quantity_or_date_unsupported',
    'name': 'HOLD:daily_name_or_office_unsupported',
    'completed': 'HOLD:daily_completed_action_unsupported',
    'modality': 'HOLD:daily_modality_or_contradiction_hold',
    'excerpt': 'HOLD:daily_original_excerpt_prohibited',
    'whole_sentence': 'HOLD:daily_original_sentence_prohibited',
    'topic': 'HOLD:daily_topic_unsupported',
    'provenance': 'HOLD:daily_model_provenance_incomplete',
}


def run(rec, rd):
    try:
        return d.english_official_quality(rec, rd)
    except d.IntakeHold as exc:
        return "HOLD:" + str(exc)


class EnglishQualityGolden(unittest.TestCase):
    def test_every_case_matches_the_pre_extraction_output(self):
        observed = {name: run(*case) for name, case in cases().items()}
        self.assertEqual(observed, GOLDEN)

    def test_the_cases_cover_a_pass_and_every_sentence_level_hold(self):
        holds = {v for v in GOLDEN.values() if v.startswith("HOLD:")}
        for code in ("daily_attribution_missing", "daily_quantity_or_date_unsupported",
                     "daily_name_or_office_unsupported", "daily_completed_action_unsupported",
                     "daily_modality_or_contradiction_hold", "daily_original_excerpt_prohibited",
                     "daily_original_sentence_prohibited", "daily_explanation_word_limit",
                     "daily_evidence_not_in_original", "daily_topic_unsupported",
                     "daily_model_provenance_incomplete"):
            self.assertIn("HOLD:" + code, holds)
        self.assertEqual(sum(not v.startswith("HOLD:") for v in GOLDEN.values()), 4)


if __name__ == "__main__":
    unittest.main()
