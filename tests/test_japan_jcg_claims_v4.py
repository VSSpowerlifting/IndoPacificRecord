"""JCG jp-jcg-analysis-v4: claim-grounded verification (ipr-claims-v3; v2 before D2).

Synthetic offline contracts; no JCG custody text or private reading is used.
The fixture mirrors the shapes of genuine JCG English releases: an unexpanded
team acronym, a weekday month-first date range across two months, "U.S."
mid-sentence, a doubled final period, an ideographic space (U+3000) inside a
phrase, trailing photo-caption lines and a title-only name.

These tests show that the opt-in calls every ph-quality-v1 check, that a
legacy-shaped v1-v3 reading still gets the unchanged english_official_quality,
and that real substitutions (number, name, date, a copied 12-word excerpt,
status and negation) still hold.
"""
import json
import unittest
from unittest import mock

from analysis import japan_jcg_prompts as prompts
from processing import claim_grounding as cg
from processing import daily_intake as d
from tests.test_claim_grounding import claim, reading, span
from tests.test_english_processing_order import model, record as queue_record, run
from tests import test_english_quality_golden as golden

FAMILY = "jp_jcg_press_en"
V5 = "jp-jcg-relevance-v1+jp-jcg-analysis-v5"
V4 = "jp-jcg-relevance-v1+jp-jcg-analysis-v4"
V3 = "jp-jcg-relevance-v1+jp-jcg-analysis-v3"
V2 = "jp-jcg-relevance-v1+jp-jcg-analysis-v2"
V1 = "jp-jcg-relevance-v1+jp-jcg-analysis-v1"

TITLE = "Capacity Building Support for the Examplestan Sample Coast Guard (SCG) (Overview)"
BODY = ("The MCT provided capacity-building support in boarding techniques to the Sample "
        "Coast Guard (SCG) at Fixture Port. On this occasion, two JCG officers were "
        "dispatched to Fixture Port from Monday, September 14, 2026, to Friday, "
        "October 2, 2026..\n\n"
        "During the training, SCG instructors observed 3 boarding drills with U.S. coast "
        "guard officers and shared knowledge on rescue equipment.\n\n"
        "The JCG will continue to support capacity　building for coast guard agencies "
        "in the region.\n\n"
        "Group Photo\n\n"
        "(Boarding Drill)")
CATEGORIES = ("coast_guard",)


def jcg_record(body=BODY):
    return {"source_family": FAMILY, "source_identity": "synthetic-jcg", "title": TITLE,
            "body": body, "content_sha256": "f" * 64, "publisher_posted_date": "2026-10-05"}


def pid(text, body=BODY):
    for p in cg.build_pack(body)["passages"]:
        if text in p["text"]:
            return p["id"]
    raise AssertionError("no passage holds the fixture text")


P_DISPATCH = pid("two JCG officers were dispatched")
P_DRILLS = pid("observed 3 boarding drills")
P_CONTINUE = pid("will continue to support")


def dispatched(sentence="The JCG said two JCG officers were dispatched to Fixture Port on "
                        "September 14, 2026."):
    p = P_DISPATCH
    return claim(sentence, "completed", "two JCG officers",
                 "officers were dispatched to Fixture Port", p,
                 date=span("Monday, September 14, 2026", p), place=[span("Fixture Port", p)],
                 quantities=[span("two JCG officers", p)])


def drills(sentence="According to the JCG, SCG instructors observed 3 boarding drills "
                    "involving U.S. coast guard officers."):
    # Was "alongside" (the passage says "with"), which asserted a joint
    # observation the passage does not state; the 13 Dec 2026 wording
    # closure holds it. A linker keeps the passage's relation.
    p = P_DRILLS
    return claim(sentence, "completed", "SCG instructors", "SCG instructors observed", p,
                 participants=[span("U.S. coast guard officers", p)],
                 quantities=[span("3 boarding drills", p)])


def v4_reading(claims=None):
    return reading(claims or [dispatched(), drills()], family=FAMILY, version=V4,
                   categories=CATEGORIES)


def code(c, rec=None):
    rec = rec or jcg_record()
    try:
        cg.verify_claim(c, cg.build_pack(rec["body"]), rec, d.source_for(FAMILY))
    except d.IntakeHold as exc:
        return str(exc)
    return None


class Registration(unittest.TestCase):
    def test_the_claims_contract_is_emitted_and_v1_to_v4_stay_admissible(self):
        from processing.screening import profile_for_source
        # jp-jcg-analysis-v5 (the checklist, same contract) superseded v4.
        self.assertEqual(prompts.CLAIMS_VERSION, V5)
        self.assertEqual(prompts.CLAIMS_ANALYSIS_VERSION, "jp-jcg-analysis-v5")
        # The v3 builder stays importable for rollback; relevance is unchanged.
        self.assertEqual(prompts.VERSION, V3)
        self.assertEqual(prompts.RELEVANCE_VERSION, "jp-jcg-relevance-v1")
        self.assertEqual(d.allowed_prompt_versions(FAMILY), (V5, V4, V3, V2, V1))
        profile = profile_for_source(FAMILY)
        self.assertTrue(profile.claims_contract)
        self.assertIs(profile.build_analysis_messages, prompts.claims_analysis_messages)
        # The emitted pair is exactly an admitted version (provenance check).
        self.assertEqual(d.emitted_prompt_version(FAMILY), V5)
        self.assertIn(d.emitted_prompt_version(FAMILY), d.source_for(FAMILY).prompt_versions)

    def test_the_family_opts_in_to_ipr_claims_v3(self):
        source = d.source_for(FAMILY)
        self.assertEqual(source.quality, "processing.claim_grounding:claims_quality")
        self.assertEqual(source.quality_version, "ipr-claims-v3")
        self.assertTrue(source.output_check_before_signing)
        self.assertTrue(source.first_attempts_first)

    def test_the_v4_prompt_has_no_flag_and_keeps_the_jcg_rules(self):
        text = prompts.claims_analysis_messages(TITLE, BODY)[0]["content"]
        self.assertIn("There is no flag in this contract", text)
        self.assertNotIn("flag_reason", text)
        self.assertIn("'The JCG said'", text)
        self.assertIn("exact abbreviation JCG", text)
        self.assertIn("(MCT stays MCT)", text)
        self.assertIn("named only in the title", text)
        self.assertIn("photo captions", text)
        payload = json.loads(text.rsplit("\n", 1)[1])
        self.assertEqual(payload["title"], TITLE)
        self.assertEqual([p["id"] for p in payload["passages"]],
                         [p["id"] for p in cg.build_pack(BODY)["passages"]])


class FixtureClaimsPass(unittest.TestCase):
    def test_each_fixture_claim_verifies(self):
        self.assertIsNone(code(dispatched()))
        self.assertIsNone(code(drills()))

    def test_select_quality_and_the_public_attribution_check_pass(self):
        rec = jcg_record()
        rd = cg.select(rec, v4_reading())
        self.assertEqual(rd["summary_english"],
                         dispatched()["sentence"] + " " + drills()["sentence"])
        self.assertIs(rd["is_significant"], False)
        self.assertRegex(cg.claims_quality(rec, rd), r"^[0-9a-f]{64}$")
        self.assertRegex(d.quality_check(rec, rd), r"^[0-9a-f]{64}$")
        out = {"summary": rd["summary_english"], "model_flagged": False, "flag_reason": None}
        self.assertIsNone(d.source_for(FAMILY).output_hold(out))


class EveryLegacyCheckIsCalled(unittest.TestCase):
    """At least as strict: every english_official_quality check runs for v4."""

    CHECKS = ("check_summary_and_facts", "check_explanation_word_limit",
              "check_evidence_span", "check_attribution", "check_numbers", "check_names",
              "check_completion_and_modality", "check_no_excerpt",
              "check_no_original_sentence", "check_categories_and_provenance")
    # The claims path does not call these: it refuses every flag, and a passage
    # ID or a doubt is wording no cited span supports. The last test holds all.
    HELD_BY_CLAIM_RULES = ("check_no_passage_label", "check_no_document_doubt")

    def test_claims_quality_calls_every_check(self):
        rec = jcg_record()
        rd = cg.select(rec, v4_reading())
        patches = {name: mock.patch.object(d, name, wraps=getattr(d, name))
                   for name in self.CHECKS}
        legacy = mock.patch.object(d, "english_official_quality",
                                   wraps=d.english_official_quality)
        mocks = {name: p.start() for name, p in patches.items()}
        legacy_mock = legacy.start()
        try:
            cg.claims_quality(rec, rd)
        finally:
            mock.patch.stopall()
        for name, m in mocks.items():
            self.assertTrue(m.called, name)
        # The claims path is a stricter re-verification, not a substitute call.
        self.assertFalse(legacy_mock.called)

    def test_the_static_list_covers_english_official_quality(self):
        import inspect
        import re
        source = "".join(map(inspect.getsource, (d.english_official_quality, d.check_english_fact)))
        called = set(re.findall(r"\b(check_\w+)\(", source)) - {"check_english_fact"}
        self.assertEqual(called, set(self.CHECKS + self.HELD_BY_CLAIM_RULES))

    def test_claim_rules_hold_a_passage_label_a_doubt_and_any_flag(self):
        for ending in (" (P1).", " (P2).", ", as described in P2.", ", in a release of doubtful authenticity.",
                       ", on a questionable date.", ", which appears erroneous."):
            with self.subTest(ending=ending):
                self.assertEqual(code(drills(drills()["sentence"][:-1] + ending)),
                                 "daily_claim_wording_unsupported")
        rec = jcg_record()
        flagged = dict(cg.select(rec, v4_reading()), is_significant=True,
                       significance_reasoning="The JCG gives a future date.",
                       flag_evidence=rec["body"])
        with self.assertRaisesRegex(d.IntakeHold, "daily_analysis_incomplete"):
            cg.claims_quality(rec, flagged)


class LegacyReadingsAreUnchanged(unittest.TestCase):
    def test_a_v3_reading_gets_the_golden_ph_quality_v1_digest(self):
        rec, rd = golden.cases()["jcg_pass"]
        self.assertEqual(rd["prompt_version"], V3)
        self.assertEqual(cg.claims_quality(rec, rd), golden.GOLDEN["jcg_pass"])
        self.assertEqual(d.quality_check(rec, rd), golden.GOLDEN["jcg_pass"])

    def test_v3_hold_codes_are_unchanged(self):
        for name in ("completed", "whole_sentence"):
            rec, rd = golden.cases()[name]
            with self.assertRaises(d.IntakeHold) as caught:
                d.quality_check(rec, rd)
            self.assertEqual("HOLD:" + str(caught.exception), golden.GOLDEN[name], name)


class RealSubstitutionsStillHold(unittest.TestCase):
    def test_number_name_date_excerpt_status_and_negation(self):
        date_hold = "daily_quantity_or_date_unsupported"
        name_hold = "daily_name_or_office_unsupported"
        cases = (
            # Numbers.
            (drills(drills()["sentence"].replace("3 boarding", "4 boarding")), date_hold),
            (dispatched(dispatched()["sentence"].replace("14", "15")), date_hold),
            # Dates: month, year, an added date, and the cross-month range.
            (dispatched(dispatched()["sentence"].replace("September", "October")), date_hold),
            (dispatched(dispatched()["sentence"].replace("2026", "2025")), date_hold),
            (drills(drills()["sentence"].replace(".", " on September 14, 2026.")), date_hold),
            (dispatched(dispatched()["sentence"].replace(
                "on September 14, 2026", "from September 14 to October 2, 2026")), date_hold),
            # Names: an acronym, a place, an expansion and a title-only name.
            (drills(drills()["sentence"].replace("SCG", "PCG")), name_hold),
            (dispatched(dispatched()["sentence"].replace("Fixture Port", "Fixture Bay")),
             name_hold),
            (drills(drills()["sentence"].replace("SCG", "Sample Coast Guard")), name_hold),
            (drills(drills()["sentence"].replace("SCG", "Examplestan")), name_hold),
            # A copied run of 12 or more source words, even attributed.
            (drills("According to the JCG, SCG instructors observed 3 boarding drills with "
                    "U.S. coast guard officers."), "daily_original_excerpt_prohibited"),
            # Status and negation.
            (dispatched("The JCG said two JCG officers completed a dispatch to Fixture Port "
                        "on September 14, 2026."), "daily_claim_status_unsupported"),
            (dispatched("The JCG said two JCG officers were not dispatched to Fixture Port "
                        "on September 14, 2026."), "daily_claim_status_unsupported"),
            # Attribution.
            (drills("SCG instructors observed 3 boarding drills alongside U.S. coast guard "
                    "officers."), "daily_attribution_missing"),
        )
        for c, expected in cases:
            with self.subTest(sentence=c["sentence"]):
                self.assertEqual(code(c), expected)

    def test_a_substituted_claim_never_reaches_a_digest(self):
        rec = jcg_record()
        bad = drills(drills()["sentence"].replace("3 boarding", "4 boarding"))
        with self.assertRaises(d.ClaimHold) as caught:
            cg.select(rec, v4_reading([bad]))
        self.assertEqual(str(caught.exception), "daily_insufficient_passing_claims")
        self.assertEqual(caught.exception.claim_holds,
                         [{"claim_id": "C1", "code": "daily_quantity_or_date_unsupported"}])
        # D2 (10 Dec 2026): beside a passing claim the substitution is dropped,
        # never published; only the verified fact reaches the digest.
        rd = cg.select(rec, v4_reading([dispatched(), bad]))
        self.assertEqual([f["sentence"] for f in rd["facts"]], [dispatched()["sentence"]])
        self.assertNotIn("4 boarding", rd["summary_english"])
        self.assertRegex(cg.claims_quality(rec, rd), r"^[0-9a-f]{64}$")


class KnownFailClosedShapes(unittest.TestCase):
    """JCG shapes that hold rather than publish (no check is relaxed for them)."""

    def test_an_ascii_space_span_against_an_ideographic_space_holds(self):
        p = P_CONTINUE
        c = claim("The JCG said it will continue to support capacity building in the region.",
                  "planned", "The JCG", "will continue to support", p,
                  obj=span("capacity building", p))
        self.assertEqual(code(c), "daily_slot_span_unverified")

    def test_a_title_only_name_cannot_be_a_span(self):
        c = drills()
        c["participants"] = [span("Examplestan Sample Coast Guard", P_DRILLS)]
        self.assertEqual(code(c), "daily_slot_span_unverified")


class Processing(unittest.TestCase):
    def test_a_v4_reading_completes_with_the_claims_digest(self):
        rec = queue_record(FAMILY, body=BODY)
        state = run({}, model(v4_reading()), family=FAMILY, records=[rec])
        entry = state[FAMILY + ":synthetic-1"]
        self.assertEqual(entry["status"], "complete", entry.get("quality_hold"))
        self.assertEqual(entry["output"]["prompt_version"], V4)
        self.assertIs(entry["output"]["model_flagged"], False)
        self.assertEqual(entry["output"]["quality_sha256"],
                         cg.claims_quality(rec, cg.select(rec, v4_reading())))

    def test_an_output_without_word_bounded_attribution_is_held_before_signing(self):
        # "MJCG" carries the label as a substring (check_attribution passes) but
        # not as a word, so public admission would hold it: not signed here.
        body = BODY.replace("JCG", "MJCG").replace("During the training",
                                                   "During the MJCG training")
        p = pid("observed 3 boarding drills", body)
        c1 = claim("According to the MJCG, SCG instructors observed 3 boarding drills "
                   "involving U.S. coast guard officers.", "completed", "SCG instructors",
                   "SCG instructors observed", p,
                   participants=[span("U.S. coast guard officers", p)],
                   quantities=[span("3 boarding drills", p)])
        q = pid("two MJCG officers were dispatched", body)
        c2 = claim("The MJCG said two MJCG officers were dispatched to Fixture Port on "
                   "September 14, 2026.", "completed", "two MJCG officers",
                   "officers were dispatched to Fixture Port", q,
                   date=span("Monday, September 14, 2026", q),
                   place=[span("Fixture Port", q)], quantities=[span("two MJCG officers", q)])
        rec = queue_record(FAMILY, body=body)
        # Since the 13 December 2026 wording closure, a non-word label is no
        # attribution opener, so "According" and "said" are words the passage
        # lacks: each claim already holds in verification, before the output
        # check (which stays as a second barrier).
        self.assertEqual(code(c1, rec), cg.WORDING_UNSUPPORTED)
        self.assertEqual(code(c2, rec), cg.WORDING_UNSUPPORTED)
        state = run({}, model(v4_reading([c1, c2])), family=FAMILY, records=[rec])
        entry = state[FAMILY + ":synthetic-1"]
        self.assertEqual(entry["status"], "retriable")
        self.assertEqual(entry["quality_hold"], "daily_insufficient_passing_claims")
        self.assertNotIn("output", entry)

    def test_attempts_are_never_reset_by_the_version_switch(self):
        rec = queue_record(FAMILY, body=BODY)
        version = d.digest({k: rec[k] for k in ("metadata_version_sha256", "content_sha256",
                                                "capture_sha256")})
        prior = {"version": version, "attempts": 1, "status": "retriable",
                 "reason": "analysis_or_quality_failed",
                 "quality_hold": "daily_original_excerpt_prohibited"}
        bad = drills(drills()["sentence"].replace("3 boarding", "4 boarding"))
        state = run({FAMILY + ":synthetic-1": prior}, model(v4_reading([bad, bad])),
                    family=FAMILY, records=[rec])
        self.assertEqual(state[FAMILY + ":synthetic-1"]["attempts"], 2)
        # An item paused at the attempt ceiling stays paused: no model call.
        ceiling = dict(prior, attempts=5, status="paused",
                       quality_hold="daily_name_or_office_unsupported")
        a = model()
        state = run({FAMILY + ":synthetic-1": ceiling}, a, family=FAMILY, records=[rec])
        self.assertEqual(state[FAMILY + ":synthetic-1"], ceiling)
        a.analyze_record.assert_not_called()


class AnalyzerCallBound(unittest.TestCase):
    def test_the_v4_reading_uses_the_same_two_bound_calls(self):
        from processing.screening import profile_for_source
        from tests.test_english_processing_order import policy
        from tests.test_llm_usage_telemetry import (
            FakeClient, RELEVANCE_JSON, analyzer_for, text_response)
        rd = v4_reading()
        reply = json.dumps({"categories": rd["categories"],
                            "claims": [{k: v for k, v in c.items() if k != "claim_id"}
                                       for c in rd["claims"]]})
        c = FakeClient(creates=[text_response(RELEVANCE_JSON), text_response(reply)])
        a = analyzer_for(c)
        a._client.with_options = lambda **kwargs: a._client
        d.bound_private_calls(a, policy(FAMILY)["sources"][FAMILY], d.summary_tokens(FAMILY))
        result = a.analyze_record(TITLE, BODY, profile_for_source(FAMILY))
        self.assertEqual([k["max_tokens"] for k in c.create_kwargs], [500, 3500])
        # The analyzer stamps the emitted version (v5 since the checklist).
        self.assertEqual(result["prompt_version"], V5)
        self.assertIsNone(result["summary_english"])
        self.assertIs(result["is_significant"], False)
        self.assertEqual([x["claim_id"] for x in result["claims"]], ["C1", "C2"])
        self.assertIn("There is no flag in this contract",
                      c.create_kwargs[1]["messages"][0]["content"])


class ClaimsAnalysisFailure(unittest.TestCase):
    """A failed claims call is named, still held and still counted.

    analyze_desk returns only its relevance partial when the claims call fails;
    the legacy verifier used to report that as daily_summary_invalid.
    """

    def partial(self, family=FAMILY, title=TITLE, body=BODY):
        # A real analyzer run: a passing relevance reply, then an invalid
        # contract (three keys). Synthetic text only; no paid call.
        from processing.screening import profile_for_source
        from tests.test_llm_usage_telemetry import (
            FakeClient, RELEVANCE_JSON, analyzer_for, text_response)
        bad = json.dumps({"categories": list(CATEGORIES), "claims": [], "summary": "x"})
        c = FakeClient(creates=[text_response(RELEVANCE_JSON), text_response(bad)])
        a = analyzer_for(c)
        a._client.with_options = lambda **kwargs: a._client
        with self.assertLogs("analysis.analyzer", level="ERROR") as logs:
            result = a.analyze_record(title, body, profile_for_source(family))
        self.assertIn("Invalid claim-grounded contract", "\n".join(logs.output))
        self.assertIs(result["passed_relevance"], True)
        self.assertNotIn("claims", result)
        self.assertNotIn("summary_english", result)
        return result

    def test_jcg_partial_holds_with_the_named_code_and_counts_the_attempt(self):
        rec = queue_record(FAMILY, body=BODY)
        key = FAMILY + ":synthetic-1"
        partial = self.partial()
        state = run({}, model(partial), family=FAMILY, records=[rec])
        entry = state[key]
        self.assertEqual((entry["status"], entry["attempts"]), ("retriable", 1))
        self.assertEqual(entry["reason"], "analysis_or_quality_failed")
        self.assertEqual(entry["quality_hold"], "daily_claims_analysis_failed")
        for absent in ("output", "claim_holds", "failure_signature", "pause"):
            self.assertNotIn(absent, entry)
        # Not a deterministic claim hold: a repeat stays retriable and counts.
        state = run(state, model(partial), family=FAMILY, records=[rec])
        self.assertEqual((state[key]["status"], state[key]["attempts"]), ("retriable", 2))
        self.assertEqual(state[key]["quality_hold"], "daily_claims_analysis_failed")

    def test_every_claims_family_gets_the_named_code(self):
        from tests.test_claim_grounding import SG, US
        for family in (SG, US):
            with self.subTest(family=family):
                state = run({}, model(self.partial(family)), family=family,
                            records=[queue_record(family)])
                self.assertEqual(state[family + ":synthetic-1"]["quality_hold"],
                                 "daily_claims_analysis_failed")

    def test_legacy_family_and_legacy_shaped_readings_are_unchanged(self):
        # A non-claims family's partial keeps the legacy verifier's code.
        ph = "ph_nsc_official_statements"
        partial = self.partial()
        state = run({}, model(partial), family=ph, records=[queue_record(ph)])
        self.assertEqual(state[ph + ":synthetic-1"]["quality_hold"], "daily_summary_invalid")
        # A legacy-shaped (summary-bearing) reading of a claims family is
        # still routed to the legacy verifier, not to the new code.
        legacy = dict(partial, prompt_version=V3, summary_english="Invalid.",
                      categories=list(CATEGORIES), is_significant=False,
                      significance_reasoning=None)
        state = run({}, model(legacy), family=FAMILY, records=[queue_record(FAMILY, body=BODY)])
        self.assertEqual(state[FAMILY + ":synthetic-1"]["quality_hold"], "daily_summary_invalid")


if __name__ == "__main__":
    unittest.main()
