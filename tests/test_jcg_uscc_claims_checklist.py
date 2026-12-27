"""jp-jcg-analysis-v5 and us-uscc-analysis-v4: the #1149 candidate-claim checklist.

Every fixture is invented text; no custody, publisher text or private reading
is used. The verifier (processing.claim_grounding, ipr-claims-v2) is unchanged:
the failure shapes the live JCG v4 and USCC v3 readings were held for still
hold with the same codes, and claims that follow each family's checklist pass
selection and the quality digest. A version bump resumes only a deterministic
pause, keeping its attempts; a pause at the attempt ceiling stays paused.
"""
import hashlib
import unittest

from analysis import japan_jcg_prompts as jcg_prompts
from analysis import singapore_daily_prompts as sg_prompts
from analysis import uscc_daily_prompts as uscc_prompts
from core.daily_sources import SOURCES
from processing import claim_grounding as cg
from processing import daily_intake as d
from processing.screening import profile_for_source
from tests.test_claim_grounding import claim, reading, span
from tests.test_english_processing_order import model, record as queue_record, run

JCG = "jp_jcg_press_en"
USCC = "us_uscc_press_en"
JCG_V5 = "jp-jcg-relevance-v1+jp-jcg-analysis-v5"
JCG_V4 = "jp-jcg-relevance-v1+jp-jcg-analysis-v4"
USCC_V4 = "us-uscc-relevance-v1+us-uscc-analysis-v4"
USCC_V5 = "us-uscc-relevance-v1+us-uscc-analysis-v5"
USCC_V6 = "us-uscc-relevance-v1+us-uscc-analysis-v6"
USCC_V3 = "us-uscc-relevance-v1+us-uscc-analysis-v3"

# A JCG-shaped release: an exercise dated by a weekday range across two
# months, a passage with a quantity and no date, and a planned event.
JCG_BODY = (
    "The JCG patrol vessel Sample Maru conducted a joint exercise with the Examplestan "
    "Coast Guard off Fixture Island from Monday, September 28, 2026, to Friday, "
    "October 2, 2026.\n\n"
    "During the exercise, 2 vessels practiced boarding and rescue procedures together.\n\n"
    "The JCG will hold 3 seminars at Fixture Port on November 16, 2026.")
JCG_TITLE = "Joint Exercise with the Examplestan Coast Guard"

# A USCC-shaped narrative: a bare present-tense verb, a long passage that
# invites a copied run, and an ongoing activity.
USCC_BODY = (
    "A delegation of the U.S.-China Economic and Security Review Commission departs "
    "for Sample City on 3 Nov 2026.\n\n"
    "The delegation will meet fixture officials and business leaders in Sample City "
    "and Example Town.\n\n"
    "The delegation is traveling with 4 staff members during the fact-finding trip.")


def jcg_record():
    return {"source_family": JCG, "source_identity": "synthetic-jcg-v5", "title": JCG_TITLE,
            "body": JCG_BODY, "content_sha256": "5" * 64,
            "publisher_posted_date": "2026-10-05"}


def uscc_record():
    return {"source_family": USCC, "source_identity": "synthetic-uscc-v4",
            "title": "Synthetic", "body": USCC_BODY, "content_sha256": "4" * 64,
            "publisher_posted_date": "2026-11-03"}


def pid(text, body):
    for p in cg.build_pack(body)["passages"]:
        if text in p["text"]:
            assert p["kind"] == "body", p["kind"]
            return p["id"]
    raise AssertionError("no passage holds the fixture text")


def hold_code(c, rec):
    try:
        cg.verify_claim(c, cg.build_pack(rec["body"]), rec, d.source_for(rec["source_family"]))
    except d.IntakeHold as exc:
        return str(exc)
    return None


# ── JCG fixtures ─────────────────────────────────────────────────────────────

def exercise(sentence="The JCG said the patrol vessel Sample Maru conducted a joint "
                      "exercise off Fixture Island from September 28, 2026."):
    """Checklist rule 2: one date, the start of a cross-month range."""
    p = pid("conducted a joint exercise", JCG_BODY)
    return claim(sentence, "completed", "patrol vessel Sample Maru",
                 "conducted a joint exercise", p,
                 date=span("Monday, September 28, 2026", p), place=[span("Fixture Island", p)])


def drills(date=None):
    """Checklist rule 1: no date in the passage, so no date in the claim."""
    p = pid("2 vessels practiced", JCG_BODY)
    sentence = "According to the JCG, 2 vessels practiced boarding and rescue procedures."
    if date is not None:
        sentence = sentence[:-1] + " on September 28, 2026."
    return claim(sentence, "completed", "2 vessels", "vessels practiced boarding", p,
                 date=date, quantities=[span("2 vessels", p)])


def seminars(quantity="3 seminars"):
    """Checklist rule 3: a number beside a month sits inside a worded span."""
    p = pid("will hold 3 seminars", JCG_BODY)
    return claim("The JCG said it will hold 3 seminars at Fixture Port on November 16, 2026.",
                 "planned", "The JCG", "will hold 3 seminars", p,
                 date=span("November 16, 2026", p), place=[span("Fixture Port", p)],
                 quantities=[span(quantity, p)])


# ── USCC fixtures ────────────────────────────────────────────────────────────

def departs(status="completed"):
    """A bare present-tense verb: no status is supported."""
    p = pid("departs for Sample City", USCC_BODY)
    return claim("The USCC said a delegation departs for Sample City on 3 November 2026.",
                 status, "A delegation", "departs for Sample City", p,
                 date=span("3 Nov 2026", p), place=[span("Sample City", p)])


def meet(sentence="The USCC said the delegation will meet business leaders and fixture "
                  "officials in Example Town and Sample City."):
    p = pid("will meet fixture officials", USCC_BODY)
    return claim(sentence, "planned", "The delegation", "will meet fixture officials", p,
                 place=[span("Sample City", p), span("Example Town", p)],
                 participants=[span("business leaders", p)])


def traveling():
    """Checklist status rule: under_way from is + an -ing verb."""
    p = pid("is traveling", USCC_BODY)
    return claim("According to the USCC, the delegation is traveling with 4 staff members.",
                 "under_way", "The delegation", "is traveling with 4 staff members", p,
                 quantities=[span("4 staff members", p)])


class NewVersionsAreEmitted(unittest.TestCase):
    def test_jcg_v5_is_emitted_and_v1_to_v4_stay_admissible(self):
        self.assertEqual(jcg_prompts.CLAIMS_VERSION, JCG_V5)
        self.assertEqual(jcg_prompts.CLAIMS_ANALYSIS_VERSION, "jp-jcg-analysis-v5")
        self.assertIs(profile_for_source(JCG).build_analysis_messages,
                      jcg_prompts.claims_analysis_messages)
        self.assertEqual(d.emitted_prompt_version(JCG), JCG_V5)
        admissible = tuple("jp-jcg-relevance-v1+jp-jcg-analysis-v%d" % n for n in (5, 4, 3, 2, 1))
        self.assertEqual(SOURCES[JCG].prompt_versions, admissible)
        self.assertEqual(d.allowed_prompt_versions(JCG), admissible)

    def test_uscc_v6_is_emitted_and_v1_to_v5_stay_admissible(self):
        self.assertEqual(uscc_prompts.CLAIMS_VERSION, USCC_V6)
        self.assertEqual(uscc_prompts.CLAIMS_ANALYSIS_VERSION, "us-uscc-analysis-v6")
        self.assertIs(profile_for_source(USCC).build_analysis_messages,
                      uscc_prompts.claims_analysis_messages)
        self.assertEqual(d.emitted_prompt_version(USCC), USCC_V6)
        admissible = tuple("us-uscc-relevance-v1+us-uscc-analysis-v%d" % n for n in (6, 5, 4, 3, 2, 1))
        self.assertEqual(SOURCES[USCC].prompt_versions, admissible)
        self.assertEqual(d.allowed_prompt_versions(USCC), admissible)

    def test_verifier_record_count_and_call_bound_are_not_changed(self):
        policy = d.load_policy()["sources"]
        for family in (JCG, USCC):
            self.assertEqual(d.source_for(family).quality_version, "ipr-claims-v3")
            self.assertEqual(d.source_for(family).quality,
                             "processing.claim_grounding:claims_quality")
            self.assertEqual(policy[family]["max_records_per_run"], 1)
        self.assertEqual((cg.MAX_CANDIDATES, cg.MAX_SPAN_WORDS, cg.MAX_SENTENCE_WORDS),
                         (5, 12, 45))

    def test_requested_count_stays_within_what_parse_claims_accepts(self):
        for module in (jcg_prompts, uscc_prompts):
            nums = [int(n) for n in module.CLAIMS_COUNT.replace("exactly ", "").split(" or ")]
            self.assertTrue(2 <= min(nums) <= max(nums) <= cg.MAX_CANDIDATES)


class PromptText(unittest.TestCase):
    SHARED = (
        "Never cite another passage or D, even for a date",
        "set date to null and write no date in the sentence",
        "the sentence writes at most one date",
        "for a range across two months or years, use its start date alone",
        "(3 boarding drills, never 3 alone)",
        "each span has at most %d words and the sentence at most %d words"
        % (cg.MAX_SPAN_WORDS, cg.MAX_SENTENCE_WORDS),
        "under_way only when the action span has is, are, was or were followed by an -ing verb",
        "never a pronoun or a clause",
        "There is no flag in this contract",
    )

    def test_jcg_v5_asks_for_three_or_four_and_keeps_the_jcg_rules(self):
        text = jcg_prompts.claims_analysis_messages(JCG_TITLE, JCG_BODY)[0]["content"]
        self.assertIn("Propose 3 or 4 candidate claims, best first.", text)
        self.assertNotIn("between 2 and", text)
        for rule in self.SHARED + ("(MCT stays MCT)", "named only in the title",
                                   "photo captions", "other than JCG, Japan, Coast, Guard"):
            self.assertIn(rule, text)
        self.assertNotIn("USCC", text)
        self.assertNotIn("MINDEF", text)
        self.assertTrue(text.endswith("}"))

    def test_uscc_v6_asks_for_four_and_keeps_the_uscc_rules(self):
        text = uscc_prompts.claims_analysis_messages("Synthetic", USCC_BODY)[0]["content"]
        self.assertIn("Propose exactly 4 candidate claims, best first.", text)
        for rule in ("spread the four candidates across different narrative",
                     "never give more than four",
                     "different action span",
                     "Never reproduce a list of participants",
                     "at most two people, with their titles",
                     "the USCC delegation",
                     "25 words or fewer",
                     "Paraphrase rather than copy",
                     "Write USCC instead of that name",
                     # v6: exact-span short names and a repeated action word.
                     "the USCC delegation in the sentence only",
                     "Never invent a short name or abbreviation",
                     "a short_names span must appear exactly in that passage",
                     "is never a short_names span unless the passage writes it",
                     "leave short_names empty",
                     "repeats at least one content word of three or more letters from the action span exactly",
                     "so a planned sentence repeats the verb after will as well",
                     "does not support visited",
                     "rephrase and reorder what follows it"):
            self.assertIn(rule, text)
        self.assertNotIn("between 2 and", text)
        for rule in self.SHARED + (
                "exact abbreviation USCC", "Never write a possessive",
                "A bare present-tense verb such as departs, returns",
                "Economic and Security Review Commission alone is 8 words",
                "other than USCC and the opener"):
            self.assertIn(rule, text)
        self.assertNotIn("JCG", text)
        self.assertNotIn("MINDEF", text)

    def test_the_stated_length_of_the_full_name_is_what_the_excerpt_ban_counts(self):
        import re
        words = re.findall(r"\w+", SOURCES[USCC].publisher)
        self.assertEqual(len(words), 8)


class UsccV6ActionWordMatchesVerifier(unittest.TestCase):
    def test_every_verifier_function_word_is_named_as_not_counting(self):
        import re
        text = uscc_prompts.claims_checklist()
        named = text[text.index("Will, would"):text.index("never count")]
        self.assertEqual(cg._FUNCTION_WORDS - set(re.findall(r"\w+", named.lower())), set())


class PromptBytesArePinned(unittest.TestCase):
    """Changing a prompt's bytes needs a new prompt version.

    The Singapore v9 hash was computed on main before this change, so the
    shared checklist helpers left Singapore's prompt byte-identical. The
    Singapore pin is now sg-analysis-v10, which composes CHECK_ONE_DATE and
    CHECK_NUMBERS (tests/test_singapore_claims_v10.py).
    """
    BODY = ("The Coast Guard said Commander Example met officials in Tokyo on "
            "1 December 2026.\n\nIt held a drill.")
    PINNED = {
        "sg-v10": (sg_prompts, "b80e01ead266abb4f165ebed782039aeff0b13b1b479dcf91c24ea0c677b5bb3"),
        "jcg-v5": (jcg_prompts, "7441a123eb040a3462a94d3651a01e0e01b5855f09a67553f0205c1cf922d361"),
        "uscc-v6": (uscc_prompts, "574aab65ea5f209754f8a99f657eb5cd62aca28f34524fa09889006f80fb79f0"),
    }
    DEFAULT = "03d138104fd13489363a8b91c850b165fa2fed17cf65a11baa85febc003b7043"

    def test_each_emitted_claims_prompt_is_pinned(self):
        for key, (module, pinned) in self.PINNED.items():
            text = module.claims_analysis_messages("Synthetic", self.BODY)[0]["content"]
            self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), pinned, key)

    def test_the_default_shared_contract_is_unchanged(self):
        text = cg.claims_instructions("X", "'X said'", ("military_diplomacy",))
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), self.DEFAULT)


class JcgVerifierUnchanged(unittest.TestCase):
    def test_checklist_shaped_claims_pass(self):
        for c in (exercise(), drills(), seminars()):
            self.assertIsNone(hold_code(c, jcg_record()), c["sentence"])

    def test_the_9681_failure_shapes_still_hold_with_the_same_codes(self):
        rec = jcg_record()
        # C1 shape: the whole cross-month range in the sentence, one date span.
        whole_range = exercise("The JCG said the patrol vessel Sample Maru conducted a joint "
                               "exercise off Fixture Island from September 28 to October 2, "
                               "2026.")
        self.assertEqual(hold_code(whole_range, rec), "daily_quantity_or_date_unsupported")
        # A number beside a month that only a bare quantity span "covers".
        self.assertEqual(hold_code(seminars(quantity="3"), rec),
                         "daily_quantity_or_date_unsupported")
        # C2 shape: a date taken from another passage.
        other = span("Monday, September 28, 2026", pid("conducted a joint exercise", JCG_BODY))
        self.assertEqual(hold_code(drills(date=other), rec), cg.CROSS_PASSAGE)

    def test_selection_publishes_the_compliant_claims(self):
        rec = jcg_record()
        other = span("Monday, September 28, 2026", pid("conducted a joint exercise", JCG_BODY))
        rd = cg.select(rec, reading([drills(date=other), exercise(), seminars(quantity="3"),
                                     seminars()], family=JCG, version=JCG_V5,
                                    categories=("coast_guard",)))
        self.assertEqual([f["sentence"] for f in rd["facts"]],
                         [exercise()["sentence"], seminars()["sentence"]])
        self.assertRegex(cg.claims_quality(rec, rd), r"^[0-9a-f]{64}$")
        out = {"summary": rd["summary_english"], "model_flagged": False, "flag_reason": None}
        self.assertIsNone(d.source_for(JCG).output_hold(out))

    def test_a_v4_reading_is_still_selected_the_same_way(self):
        rd = cg.select(jcg_record(), reading([exercise(), drills()], family=JCG, version=JCG_V4,
                                             categories=("coast_guard",)))
        self.assertEqual(rd["prompt_version"], JCG_V4)
        self.assertRegex(cg.claims_quality(jcg_record(), rd), r"^[0-9a-f]{64}$")


class UsccVerifierUnchanged(unittest.TestCase):
    def test_checklist_shaped_claims_pass(self):
        for c in (meet(), traveling()):
            self.assertIsNone(hold_code(c, uscc_record()), c["sentence"])

    def test_the_v3_failure_shapes_still_hold_with_the_same_codes(self):
        rec = uscc_record()
        # A bare present-tense verb supports no status, whichever is claimed.
        for status in ("completed", "planned", "under_way", "announced"):
            self.assertEqual(hold_code(departs(status), rec), cg.STATUS_UNSUPPORTED, status)
        # Twelve or more copied source words, even attributed.
        copied = meet("The USCC said the delegation will meet fixture officials and business "
                      "leaders in Sample City and Example Town.")
        self.assertEqual(hold_code(copied, rec), "daily_original_excerpt_prohibited")

    def test_selection_publishes_the_compliant_claims(self):
        rec = uscc_record()
        copied = meet("The USCC said the delegation will meet fixture officials and business "
                      "leaders in Sample City and Example Town.")
        rd = cg.select(rec, reading([departs(), copied, meet(), traveling()], family=USCC,
                                    version=USCC_V6, categories=("commission_activity",)))
        self.assertEqual([f["sentence"] for f in rd["facts"]],
                         [meet()["sentence"], traveling()["sentence"]])
        self.assertRegex(cg.claims_quality(rec, rd), r"^[0-9a-f]{64}$")
        out = {"summary": rd["summary_english"], "model_flagged": False, "flag_reason": None}
        self.assertIsNone(d.source_for(USCC).output_hold(out))


class UsccV4ReturnsShapeStillHolds(unittest.TestCase):
    """The stored v4 C1 shape: a copied run that is mostly delegation members."""
    BODY = ("Members of the synthetic fixture delegation include Alpha Example, Chair, "
            "Beta Sample, Vice Chair, Gamma Fixture, Commissioner, and Delta Sample, "
            "Commissioner, who returned from Sample City.\n\n"
            "The delegation met fixture officials in Sample City.")

    def rec(self):
        return {"source_family": USCC, "source_identity": "synthetic-uscc-v4-returns",
                "title": "Synthetic", "body": self.BODY, "content_sha256": "6" * 64,
                "publisher_posted_date": "2026-11-03"}

    def copied(self):
        p = pid("Members of the synthetic", self.BODY)
        run = ("include Alpha Example, Chair, Beta Sample, Vice Chair, Gamma Fixture, "
               "Commissioner, and Delta Sample, Commissioner, who returned")
        return claim("The USCC said members of the delegation " + run + " from Sample City.",
                     "completed", "Members of the synthetic fixture delegation", "returned", p,
                     place=[span("Sample City", p)])

    def good(self):
        p = pid("The delegation met", self.BODY)
        # No "several": a quantity the passage does not give holds (13 Dec 2026).
        return claim("The USCC said the delegation met fixture officials while in Sample City.",
                     "completed", "The delegation", "met fixture officials", p,
                     place=[span("Sample City", p)])

    def test_the_copied_member_list_still_holds_the_same_code(self):
        self.assertEqual(hold_code(self.copied(), self.rec()), "daily_original_excerpt_prohibited")
        self.assertIsNone(hold_code(self.good(), self.rec()))

    def test_the_copied_claim_never_reaches_the_facts(self):
        # D2 (10 Dec 2026): the copied claim alone still holds; beside a
        # verified claim it is dropped and only the verified fact publishes.
        kw = dict(family=USCC, version=USCC_V6, categories=("commission_activity",))
        with self.assertRaises(d.IntakeHold) as ctx:
            cg.select(self.rec(), reading([self.copied()], **kw))
        self.assertEqual(str(ctx.exception), "daily_insufficient_passing_claims")
        rd = cg.select(self.rec(), reading([self.copied(), self.good()], **kw))
        self.assertEqual([f["sentence"] for f in rd["facts"]], [self.good()["sentence"]])
        self.assertRegex(cg.claims_quality(self.rec(), rd), r"^[0-9a-f]{64}$")


class PausedRecordsUnderTheAttemptPolicy(unittest.TestCase):
    """A version bump resumes a deterministic pause only; attempts are kept."""

    def prior(self, family, rec, **fields):
        version = d.digest({k: rec[k] for k in ("metadata_version_sha256", "content_sha256",
                                                "capture_sha256")})
        return {family + ":" + rec["source_identity"]: dict(
            {"version": version, "status": "paused"}, **fields)}

    def test_a_deterministic_v4_pause_resumes_on_v5_with_its_attempts(self):
        rec = queue_record(JCG, body=JCG_BODY)
        key = JCG + ":" + rec["source_identity"]
        state = self.prior(JCG, rec, attempts=3, reason="deterministic_failure_repeated",
                           quality_hold="daily_insufficient_passing_claims",
                           claim_holds=[{"claim_id": "C1",
                                         "code": "daily_quantity_or_date_unsupported"},
                                        {"claim_id": "C2", "code": cg.CROSS_PASSAGE}],
                           pause={"kind": "deterministic", "prompt_version": JCG_V4,
                                  "quality_version": "ipr-claims-v3"})
        a = model(reading([exercise(), seminars()], family=JCG, version=JCG_V5,
                          categories=("coast_guard",)))
        state = run(state, a, family=JCG, records=[rec])
        self.assertEqual(a.analyze_record.call_count, 1)
        self.assertEqual(state[key]["status"], "complete", state[key].get("quality_hold"))
        self.assertEqual(state[key]["attempts"], 3)
        self.assertEqual(state[key]["output"]["prompt_version"], JCG_V5)

    def test_a_failing_resumed_reading_counts_its_attempt(self):
        rec = queue_record(JCG, body=JCG_BODY)
        key = JCG + ":" + rec["source_identity"]
        state = self.prior(JCG, rec, attempts=4, reason="deterministic_failure_repeated",
                           pause={"kind": "deterministic", "prompt_version": JCG_V4,
                                  "quality_version": "ipr-claims-v3"})
        bad = seminars(quantity="3")
        a = model(reading([bad, bad], family=JCG, version=JCG_V5, categories=("coast_guard",)))
        state = run(state, a, family=JCG, records=[rec])
        # The fifth attempt reaches the unchanged retry budget.
        self.assertEqual((state[key]["status"], state[key]["attempts"]), ("paused", 5))
        self.assertNotIn("pause", state[key])

    def test_a_pause_at_the_attempt_ceiling_stays_paused_without_a_call(self):
        for family, body in ((JCG, JCG_BODY), (USCC, USCC_BODY)):
            rec = queue_record(family, body=body)
            state = self.prior(family, rec, attempts=5, reason="analysis_or_quality_failed",
                               quality_hold="daily_insufficient_passing_claims")
            a = model()
            self.assertEqual(run(state, a, family=family, records=[rec]), state)
            a.analyze_record.assert_not_called()


class PublisherNameTokens(unittest.TestCase):
    """processing.daily_intake.check_names: publisher words split as tokens are."""

    def code(self, sentence, evidence, family):
        try:
            d.check_names(sentence, evidence, d.source_for(family))
        except d.IntakeHold as exc:
            return str(exc)
        return None

    def test_a_hyphen_joined_publisher_word_is_exempt_where_it_occurs_whole(self):
        evidence = "The Commission met officials in Sample City."
        self.assertIsNone(self.code(
            "The USCC said the U.S.-China Economic and Security Review Commission met "
            "officials in Sample City.", evidence, USCC))
        self.assertEqual(d.publisher_compounds(SOURCES[USCC].publisher), ("U.S.-China",))

    def test_its_pieces_are_not_exempt_on_their_own(self):
        evidence = "The Commission met officials in Sample City."
        hold = "daily_name_or_office_unsupported"
        for sentence in ("The USCC said China met officials in Sample City.",
                         "The USCC said Chinese officials met in Sample City.",
                         "The USCC said U.S.-Chinese officials met in Sample City.",
                         "The USCC said the U.S.-China's officials met in Sample City."):
            self.assertEqual(self.code(sentence, evidence, USCC), hold, sentence)
        # Present in the evidence, a piece still passes as before.
        self.assertIsNone(self.code("The USCC said China met officials.",
                                    "China met officials.", USCC))

    def test_a_publisher_word_with_trailing_punctuation_is_unchanged(self):
        # "Defence," was never exempt as "Defence"; that is not widened here.
        sg = "sg_mindef_releases"
        self.assertEqual(d.publisher_compounds(SOURCES[sg].publisher), ())
        self.assertEqual(self.code("MINDEF said the Ministry of Defence, Singapore hosted it.",
                                   "The ministry hosted it.", sg),
                         "daily_name_or_office_unsupported")
        self.assertIsNone(self.code("MINDEF said the Ministry of Defence hosted it.",
                                    "The Ministry of Defence hosted it.", sg))

    def test_other_publishers_have_no_compound_parts(self):
        for family, daily in SOURCES.items():
            if family != USCC:
                self.assertEqual(d.publisher_compounds(daily.publisher), (), family)


if __name__ == "__main__":
    unittest.main()
