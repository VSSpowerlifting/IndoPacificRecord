"""Queue order, call bound, deterministic pause/resume and USCC output check.

Synthetic text and scripted test doubles only: no model call, no custody text.
"""
import json
import unittest
from unittest import mock

from processing import claim_grounding as cg
from processing import daily_intake as d
from tests.test_claim_grounding import (
    SG, SG_BODY, SG_TITLE, SG_V10, US, US_V3, agreed, claim, hosted, reading, span)
from tests.test_llm_usage_telemetry import FakeClient, RELEVANCE_JSON, analyzer_for, text_response

US_BODY = ("The U.S.-China Economic and Security Review Commission delegation visited "
           "Sample City from 3 to 5 Nov 2026.\n\n"
           "The U.S.-China Economic and Security Review Commission will hold a public "
           "hearing on fixture supply chains on 12 Dec 2026.")


def record(family=SG, ident="synthetic-1", body=SG_BODY, content="b"):
    return {"source_family": family, "source_identity": ident,
            "metadata_version_sha256": "a" * 64, "content_sha256": content * 64,
            "capture_sha256": "c" * 64, "source_git_commit": "d" * 40,
            "source_run": "synthetic-run", "title": SG_TITLE, "body": body,
            "publisher_posted_date": "2026-11-06"}


def policy(family):
    p = d.load_policy()
    p["sources"][family].update(private_model_processing=True,
                                public_machine_explanation=True, unattended_release=True)
    return p


def model(*readings):
    a = mock.Mock()
    a.analyze_record.side_effect = list(readings)
    a.usage.rows.return_value = []
    return a


def failing():
    """Two candidates that both fail attribution: a deterministic claim hold."""
    bad = agreed("The two ministers agreed to deepen cooperation between their armed forces.")
    return reading([bad, bad])


def run(state, a, family=SG, records=None, cap=None):
    p = policy(family)
    if cap is not None:  # one slot, to show which record takes it
        p["sources"][family]["max_records_per_run"] = cap
    with mock.patch("analysis.usage.build_run_record", return_value={}):
        result, _ = d.process(records or [record(family)], state, family=family,
                              policy=p, analyzer_factory=lambda: a)
    return result


class ClaimsLane(unittest.TestCase):
    def test_a_passing_claims_reading_completes_with_the_claims_digest(self):
        rd = reading([hosted(), agreed()])
        state = run({}, model(rd))
        entry = state[SG + ":synthetic-1"]
        self.assertEqual(entry["status"], "complete")
        out = entry["output"]
        self.assertEqual(out["summary"], hosted()["sentence"] + " " + agreed()["sentence"])
        self.assertEqual(out["prompt_version"], SG_V10)
        self.assertIs(out["model_flagged"], False)
        selected = cg.select(record(), rd)
        self.assertEqual(out["quality_sha256"], cg.claims_quality(record(), selected))

    def test_identical_claim_failure_pauses_without_a_model_call_then_resumes(self):
        key = SG + ":synthetic-1"
        a = model(failing(), failing(), failing())
        state = run({}, a)
        self.assertEqual((state[key]["status"], state[key]["attempts"]), ("retriable", 1))
        self.assertEqual(state[key]["quality_hold"], "daily_insufficient_passing_claims")
        self.assertEqual(state[key]["claim_holds"],
                         [{"claim_id": "C1", "code": "daily_attribution_missing"},
                          {"claim_id": "C2", "code": "daily_attribution_missing"}])
        state = run(state, a)
        self.assertEqual((state[key]["status"], state[key]["attempts"]), ("paused", 2))
        self.assertEqual(state[key]["reason"], "deterministic_failure_repeated")
        self.assertEqual(state[key]["pause"], {"kind": "deterministic", "prompt_version": SG_V10,
                                               "quality_version": "ipr-claims-v3"})
        state = run(state, a)  # same prompt and verifier: no model call
        self.assertEqual(a.analyze_record.call_count, 2)
        self.assertEqual((state[key]["status"], state[key]["attempts"]), ("paused", 2))
        with mock.patch.object(d, "emitted_prompt_version",
                               return_value="sg-relevance-v2+sg-analysis-v11"):
            state = run(state, a)  # a new prompt version resumes; attempts kept
        self.assertEqual(a.analyze_record.call_count, 3)
        self.assertEqual((state[key]["status"], state[key]["attempts"]), ("retriable", 3))

    def test_a_v2_pause_with_one_passing_claim_resumes_and_publishes_one_fact(self):
        # D2 (10 Dec 2026): the 6dec26-nr shape (C1 passed, C2 failed) was
        # paused under ipr-claims-v2; the verifier bump to v3 resumes it, it
        # spends one more attempt (never reset) and publishes only C1.
        key = SG + ":synthetic-1"
        version = d.digest({k: record()[k] for k in ("metadata_version_sha256",
                                                     "content_sha256", "capture_sha256")})
        prior = {key: {"version": version, "attempts": 2, "status": "paused",
                       "reason": "deterministic_failure_repeated",
                       "quality_hold": "daily_insufficient_passing_claims",
                       "claim_holds": [{"claim_id": "C2", "code": "daily_attribution_missing"}],
                       "pause": {"kind": "deterministic", "prompt_version": SG_V10,
                                 "quality_version": "ipr-claims-v2"}}}
        bad = agreed("The two ministers agreed to deepen cooperation between their armed forces.")
        a = model(reading([hosted(), bad]))
        state = run(prior, a)
        self.assertEqual(a.analyze_record.call_count, 1)
        self.assertEqual(state[key]["status"], "complete", state[key].get("quality_hold"))
        self.assertGreaterEqual(state[key]["attempts"], 2)
        self.assertNotIn(bad["sentence"], state[key]["output"]["summary"])

    def test_the_attempt_ceiling_still_pauses_and_is_never_reset(self):
        key = SG + ":synthetic-1"
        version = d.digest({k: record()[k] for k in ("metadata_version_sha256",
                                                     "content_sha256", "capture_sha256")})
        prior = {key: {"version": version, "attempts": 4, "status": "paused",
                       "reason": "deterministic_failure_repeated",
                       "pause": {"kind": "deterministic", "prompt_version": "old",
                                 "quality_version": "ipr-claims-v3"}}}
        state = run(prior, model(failing()))
        self.assertEqual((state[key]["status"], state[key]["attempts"]), ("paused", 5))
        self.assertEqual(state[key]["reason"], "analysis_or_quality_failed")

    def test_a_non_claim_failure_carries_no_signature_and_never_pauses_early(self):
        key = SG + ":synthetic-1"
        partial = {k: v for k, v in failing().items() if k != "claims"}
        a = model(partial, partial)
        state = run(run({}, a), a)
        self.assertEqual((state[key]["status"], state[key]["attempts"]), ("retriable", 2))
        self.assertNotIn("failure_signature", state[key])

    def test_a_different_failure_signature_does_not_pause(self):
        key = SG + ":synthetic-1"
        # Both candidates fail, with codes other than failing()'s attribution
        # hold (D2: one passing candidate would now publish).
        swapped = hosted(hosted()["sentence"].replace("Sample", "Other"))
        other = reading([swapped, swapped])
        a = model(failing(), other)
        state = run(run({}, a), a)
        self.assertEqual((state[key]["status"], state[key]["attempts"]), ("retriable", 2))


class QueueOrder(unittest.TestCase):
    def test_singapore_tries_a_never_attempted_version_first(self):
        first, second = record(ident="newest"), record(ident="older", content="e")
        version = d.digest({k: first[k] for k in ("metadata_version_sha256",
                                                  "content_sha256", "capture_sha256")})
        state = {SG + ":newest": {"version": version, "attempts": 1, "status": "retriable",
                                  "reason": "analysis_or_quality_failed"}}
        a = model(reading([hosted(), agreed()]))
        state = run(state, a, records=[first, second], cap=1)
        self.assertEqual(state[SG + ":older"]["status"], "complete")
        self.assertEqual(state[SG + ":newest"]["attempts"], 1)

    def test_order_only_opt_ins(self):
        for family in (SG, "ph_afp_articles", "id_kemhan_news", US, "jp_jcg_press_en"):
            self.assertTrue(d.source_for(family).first_attempts_first, family)


class UsccOutputCheckBeforeSigning(unittest.TestCase):
    def claims(self, opener):
        pack = cg.build_pack(US_BODY)
        p1, p2 = pack["passages"][0]["id"], pack["passages"][1]["id"]
        return [
            claim(opener + " said its delegation visited Sample City from 3 to 5 November "
                  "2026.", "completed", "delegation", "visited Sample City", p1,
                  date=span("from 3 to 5 Nov 2026", p1)),
            # Active voice from the passage: the wording closure reads "held"
            # as a word the passage lacks ("will hold"), a known false hold.
            claim("According to " + opener[0].lower() + opener[1:] + ", the Review Commission "
                  "will hold a public hearing on 12 December 2026 on fixture supply chains.",
                  "planned",
                  "Review Commission", "will hold a public hearing", p2,
                  date=span("12 Dec 2026", p2)),
        ]

    def test_full_name_attribution_is_a_retriable_hold_not_a_signed_output(self):
        full = "The U.S.-China Economic and Security Review Commission"
        rd = reading(self.claims(full), version=US_V3, categories=("commission_activity",))
        state = run({}, model(rd), family=US, records=[record(US, body=US_BODY)])
        entry = state[US + ":synthetic-1"]
        self.assertEqual(entry["status"], "retriable")
        self.assertEqual(entry["quality_hold"], "daily_us_uscc_flag_or_attribution_held")
        self.assertNotIn("output", entry)

    def test_one_full_name_claim_still_holds_on_the_attribution_check(self):
        # D2: a one-claim reading must still name the issuer by its label.
        for one in (self.claims("The U.S.-China Economic and Security Review Commission")[:1],
                    self.claims("The U.S.-China Economic and Security Review Commission")[1:]):
            rd = reading(one, version=US_V3, categories=("commission_activity",))
            state = run({}, model(rd), family=US, records=[record(US, body=US_BODY)])
            entry = state[US + ":synthetic-1"]
            self.assertEqual(entry["status"], "retriable")
            self.assertEqual(entry["quality_hold"], "daily_us_uscc_flag_or_attribution_held")
            self.assertNotIn("output", entry)

    def test_one_labelled_claim_completes(self):
        rd = reading(self.claims("The USCC")[:1], version=US_V3, categories=("commission_activity",))
        state = run({}, model(rd), family=US, records=[record(US, body=US_BODY)])
        entry = state[US + ":synthetic-1"]
        self.assertEqual(entry["status"], "complete", entry.get("quality_hold"))
        self.assertEqual(entry["output"]["prompt_version"], US_V3)

    def test_usccs_label_completes(self):
        rd = reading(self.claims("The USCC"), version=US_V3, categories=("commission_activity",))
        state = run({}, model(rd), family=US, records=[record(US, body=US_BODY)])
        entry = state[US + ":synthetic-1"]
        self.assertEqual(entry["status"], "complete", entry.get("quality_hold"))
        self.assertEqual(entry["output"]["prompt_version"], US_V3)


class AnalyzerCallBound(unittest.TestCase):
    def claims_json(self):
        rd = reading([hosted(), agreed()])
        return json.dumps({"categories": rd["categories"],
                           "claims": [{k: v for k, v in c.items() if k != "claim_id"}
                                      for c in rd["claims"]]})

    def test_the_claims_reading_uses_the_same_two_calls(self):
        from processing.screening import profile_for_source
        c = FakeClient(creates=[text_response(RELEVANCE_JSON), text_response(self.claims_json())])
        a = analyzer_for(c)
        a._client.with_options = lambda **kwargs: a._client
        d.bound_private_calls(a, policy(SG)["sources"][SG], d.summary_tokens(SG))
        result = a.analyze_record(SG_TITLE, SG_BODY, profile_for_source(SG))
        self.assertEqual([k["max_tokens"] for k in c.create_kwargs], [500, 3500])
        self.assertEqual(result["prompt_version"], SG_V10)
        self.assertIsNone(result["summary_english"])
        self.assertIs(result["is_significant"], False)
        self.assertEqual([x["claim_id"] for x in result["claims"]], ["C1", "C2"])
        prompt = c.create_kwargs[1]["messages"][0]["content"]
        self.assertNotIn("Back to top", prompt)
        self.assertNotIn("flag_reason", prompt)

    def test_a_third_call_is_refused_by_the_unchanged_bound(self):
        from processing.screening import profile_for_source
        c = FakeClient(creates=[text_response(RELEVANCE_JSON), text_response("{}"),
                                text_response(self.claims_json())])
        a = analyzer_for(c)
        a._client.with_options = lambda **kwargs: a._client
        d.bound_private_calls(a, policy(SG)["sources"][SG], d.summary_tokens(SG))
        with mock.patch("analysis.analyzer.FALLBACK_MODEL", "claude-haiku-5-5"):
            with self.assertRaisesRegex(d.IntakeHold, "daily_private_call_bound"):
                a.analyze_record(SG_TITLE, SG_BODY, profile_for_source(SG))
        self.assertEqual(len(c.create_kwargs), 2)


if __name__ == "__main__":
    unittest.main()
