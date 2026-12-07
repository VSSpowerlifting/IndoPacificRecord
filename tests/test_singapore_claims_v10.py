"""sg-analysis-v10 and the three-record Singapore run.

Every fixture is invented text; no custody or publisher text is used. The
verifier (processing.claim_grounding, ipr-claims-v2) is unchanged: the failure
shapes of the 5 December private v8 reading (a date range across two months, an
undeclared ordinal, undeclared numerals in unit designators, a copied
hyphenated list) still hold with the same codes, and claims that follow the v10
rules pass selection and the quality digest. The committed policy now lets one
run take three records under the unchanged $0.35 worst-case reservation.
"""
import json
import unittest
from unittest import mock

from analysis import singapore_daily_prompts as prompts
from core.daily_sources import SOURCES
from processing import claim_grounding as cg
from processing import daily_intake as d
from tests.test_claim_grounding import SG_BODY, agreed, claim, hosted, reading, span
from tests.test_english_processing_order import model, policy, record, run
from tests.test_llm_usage_telemetry import FakeClient, RELEVANCE_JSON, analyzer_for, text_response

FAMILY = "sg_mindef_releases"
V9 = "sg-relevance-v2+sg-analysis-v9"
V10 = "sg-relevance-v2+sg-analysis-v10"

# A MINDEF-shaped exercise release: a numbered edition over a range that spans
# two months, then numbered units and a hyphenated list of activities.
TITLE = "Synthetic bilateral exercise fixture"
LEDE = ("The Fixture Army and the Examplestan Army conducted the 12th edition of "
        "Exercise Sample Shield at Fixture Training Area from 28 Nov to 3 Dec 2026.")
DRILLS = ("Soldiers from 7 FIR and 5 XRR took part in live-firing, close-quarters "
          "combat, night-navigation and urban-operations drills during the exercise.")
BODY = "\n".join((LEDE, DRILLS))


def exercise_record():
    return {"source_family": FAMILY, "source_identity": "synthetic-v10", "title": TITLE,
            "body": BODY, "content_sha256": "a" * 64, "publisher_posted_date": "2026-12-03"}


def pid(text):
    for p in cg.build_pack(BODY)["passages"]:
        if text in p["text"]:
            assert p["kind"] == "body", p["kind"]
            return p["id"]
    raise AssertionError("no passage holds the fixture text")


def edition(sentence="MINDEF said the Fixture Army conducted the 12th edition of "
                     "Exercise Sample Shield.", date=None, declared=True):
    p = pid("12th edition")
    return claim(sentence, "completed", "The Fixture Army", "conducted", p,
                 date=span(date, p) if date else None,
                 quantities=[span("12th edition", p)] if declared else [])


def units(sentence="MINDEF said soldiers from 7 FIR and 5 XRR took part in combat "
                   "drills.", declared=True):
    p = pid("7 FIR")
    return claim(sentence, "completed", "Soldiers from 7 FIR and 5 XRR", "took part in", p,
                 quantities=[span("7 FIR", p), span("5 XRR", p)] if declared else [])


def hold_code(c):
    try:
        cg.verify_claim(c, cg.build_pack(BODY), exercise_record(), d.source_for(FAMILY))
    except d.IntakeHold as exc:
        return str(exc)
    return None


class V10IsEmitted(unittest.TestCase):
    def test_v10_is_emitted_and_every_earlier_version_stays_admissible(self):
        self.assertEqual(prompts.CLAIMS_VERSION, V10)
        self.assertEqual(d.emitted_prompt_version(FAMILY), V10)
        allowed = d.allowed_prompt_versions(FAMILY)
        for n in range(2, 11):
            self.assertIn("sg-relevance-v2+sg-analysis-v%d" % n, allowed)
        self.assertEqual(SOURCES[FAMILY].prompt_versions[-1], V10)
        self.assertEqual(d.source_for(FAMILY).quality_version, "ipr-claims-v2")

    def test_prompt_keeps_the_v9_rules_and_adds_the_shared_date_number_and_copy_rules(self):
        text = prompts.claims_analysis_messages(TITLE, BODY)[0]["content"]
        self.assertIn("Propose 3 or 4 candidate claims, best first.", text)
        for rule in (cg.CHECK_ONE_DATE, cg.CHECK_NUMBERS + prompts.NUMBERS_ADDENDUM,
                     prompts.COPY_RULE):
            self.assertIn(rule, text)
        # v9 rules 1-5, word for word.
        self.assertIn("Never cite another passage, even for the full form of a name", text)
        self.assertIn("each span has at most %d words" % cg.MAX_SPAN_WORDS, text)
        self.assertIn("appears with the same spelling in the primary passage", text)
        self.assertIn("under_way only when the action span has is, are, was or were "
                      "followed by an -ing verb", text)
        self.assertIn("never a pronoun or a clause", text)
        self.assertIn("12th edition", text)
        self.assertIn("live-firing is two words", text)
        self.assertTrue(text.endswith("}"))
        self.assertIn('"passages": [', text)

    def test_committed_policy_takes_three_records_under_the_unchanged_ceiling(self):
        p = d.load_policy()["sources"][FAMILY]
        self.assertEqual((p["max_records_per_run"], p["max_estimated_cost_usd_per_run"]),
                         (3, 0.35))
        self.assertEqual(p["max_input_characters"], 16000)


class VerifierUnchanged(unittest.TestCase):
    def test_v10_shaped_claims_pass(self):
        for c in (edition(), units()):
            self.assertIsNone(hold_code(c), c["sentence"])

    def test_the_5_december_failure_shapes_still_hold_with_the_same_codes(self):
        # A date range across two months: only the first date is compared.
        rng = edition("MINDEF said the Fixture Army conducted the 12th edition of Exercise "
                      "Sample Shield from 28 November to 3 December 2026.",
                      date="from 28 Nov to 3 Dec 2026")
        self.assertEqual(hold_code(rng), "daily_quantity_or_date_unsupported")
        # An ordinal no quantities span covers, with no month in the sentence.
        self.assertEqual(hold_code(edition(declared=False)),
                         "daily_quantity_or_date_unsupported")
        # Numerals inside unit designators that no quantities span lists.
        self.assertEqual(hold_code(units(declared=False)),
                         "daily_quantity_or_date_unsupported")
        # The units declared, but the hyphenated list copied: 12+ words.
        copied = units("MINDEF said soldiers from 7 FIR and 5 XRR took part in live-firing, "
                       "close-quarters combat, night-navigation and urban-operations drills.")
        self.assertEqual(hold_code(copied), "daily_original_excerpt_prohibited")

    def test_selection_publishes_the_compliant_claims_and_digests(self):
        rng = edition("MINDEF said the Fixture Army conducted the 12th edition of Exercise "
                      "Sample Shield from 28 November to 3 December 2026.",
                      date="from 28 Nov to 3 Dec 2026")
        rd = cg.select(exercise_record(), reading(
            [rng, edition(), units(declared=False), units()], family=FAMILY, version=V10))
        self.assertEqual([f["sentence"] for f in rd["facts"]],
                         [edition()["sentence"], units()["sentence"]])
        self.assertRegex(cg.claims_quality(exercise_record(), rd), r"^[0-9a-f]{64}$")


class ThreeRecordRun(unittest.TestCase):
    """The committed cap with scripted readings: no model call, no custody text."""

    def test_three_of_four_never_attempted_records_run_and_the_fourth_waits(self):
        records = [record(ident="r%d" % i, content=c) for i, c in enumerate("1234")]
        a = model(*[reading([hosted(), agreed()]) for _ in range(4)])
        state = run({}, a, records=records)
        statuses = sorted(state["%s:r%d" % (FAMILY, i)]["status"] for i in range(4))
        self.assertEqual(statuses, ["complete", "complete", "complete", "pending"])
        self.assertEqual(a.analyze_record.call_count, 3)
        waiting = [v for k, v in state.items() if v["status"] == "pending"]
        self.assertEqual(waiting[0]["attempts"], 0)

    def test_never_attempted_records_take_the_slots_before_a_retriable_one(self):
        records = [record(ident="r%d" % i, content=c) for i, c in enumerate("1234")]
        r0 = records[0]
        version = d.digest({k: r0[k] for k in ("metadata_version_sha256",
                                               "content_sha256", "capture_sha256")})
        prior = {FAMILY + ":r0": {"version": version, "attempts": 1, "status": "retriable",
                                  "reason": "analysis_or_quality_failed"}}
        a = model(*[reading([hosted(), agreed()]) for _ in range(3)])
        state = run(prior, a, records=records)
        self.assertEqual(state[FAMILY + ":r0"]["attempts"], 1)
        self.assertEqual(state[FAMILY + ":r0"]["status"], "retriable")
        for i in (1, 2, 3):
            self.assertEqual(state["%s:r%d" % (FAMILY, i)]["status"], "complete")


def padded(chars):
    """SG_BODY with invented body passages before the boilerplate, to ``chars``."""
    filler = ("The Fixture Navy and the Examplestan Navy held a bilateral exercise in "
              "waters off Fixture Island, with ships and aircraft from both sides "
              "taking part in drills.")
    extra = []
    while len(SG_BODY) + sum(len(x) + 1 for x in extra) < chars:
        extra.append(filler)
    return SG_BODY.replace("More Resources", "\n".join(extra) + "\nMore Resources")


class ReservationUnderTheRealGuard(unittest.TestCase):
    """The unchanged per-call guard, with the v10 prompt, on a scripted client."""

    def claims_json(self):
        rd = reading([hosted(), agreed()])
        return json.dumps({"categories": rd["categories"],
                           "claims": [{k: v for k, v in c.items() if k != "claim_id"}
                                      for c in rd["claims"]]})

    def process(self, chars, n=3):
        client = FakeClient(creates=[text_response(RELEVANCE_JSON),
                                     text_response(self.claims_json())] * n)
        a = analyzer_for(client)
        a._client.with_options = lambda **kwargs: a._client
        records = [record(ident="r%d" % i, body=padded(chars), content=c)
                   for i, c in zip(range(n), "123")]
        # No analyzer_factory: process() builds the Analyzer and applies the
        # real bound_private_calls reservation, as the private workflow does.
        with mock.patch("analysis.analyzer.Analyzer", return_value=a), \
                mock.patch("analysis.usage.build_run_record", return_value={}):
            state, _ = d.process(records, {}, family=FAMILY, policy=policy(FAMILY))
        return [state["%s:r%d" % (FAMILY, i)] for i in range(n)], client

    def test_two_typical_releases_fit_one_run_and_the_third_waits(self):
        # About 5,000 characters, the size of most backlog releases. At the
        # 3,500-token claims ceiling (2 of 3 readings truncated at 2,200 on
        # 6 Dec) the $0.35 reservation holds two; the third waits for the
        # next run without using an attempt.
        entries, client = self.process(5000)
        self.assertEqual([e["status"] for e in entries], ["complete", "complete", "pending"],
                         [e.get("quality_hold") for e in entries])
        self.assertNotIn("attempts", {k for k, v in entries[2].items() if v})
        self.assertEqual(len(client.create_kwargs), 4)
        self.assertEqual([k["max_tokens"] for k in client.create_kwargs], [500, 3500] * 2)

    def test_only_claim_grounded_families_get_the_larger_ceiling(self):
        from analysis.analyzer import CLAIMS_MAX_TOKENS
        self.assertEqual(CLAIMS_MAX_TOKENS, 3500)
        for family in ("sg_mindef_releases", "jp_jcg_press_en", "us_uscc_press_en"):
            self.assertEqual(d.summary_tokens(family), CLAIMS_MAX_TOKENS, family)
        for family in ("ph_afp_articles", "id_kemhan_news"):
            self.assertEqual(d.summary_tokens(family), 2200, family)

    def test_larger_releases_fail_closed_to_the_next_run_without_an_attempt(self):
        # About 12,000 characters each: the ceiling cannot hold three.
        entries, _ = self.process(12000)
        self.assertEqual(entries[0]["status"], "complete", entries[0].get("quality_hold"))
        self.assertIn("pending", [e["status"] for e in entries])
        for e in entries:
            if e["status"] == "pending":
                self.assertEqual(e["attempts"], 0)


if __name__ == "__main__":
    unittest.main()
