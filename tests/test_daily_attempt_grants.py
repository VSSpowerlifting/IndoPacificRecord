"""Owner attempt grants (founder directive D2, ruling R1, 5 December 2026).

A grant raises the retry budget of one exact queued version from 5 to at most 7,
only while the family emits the named prompt version. It never resets the
stored attempt count. Synthetic records and scripted test doubles only: no
model call, no custody text, no queue mutation outside a temporary dict.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from analysis.analyzer import AnalysisError
from core import processing_state
from processing import daily_intake as d
from tests.test_english_processing_order import US_BODY, policy, record

US = "us_uscc_press_en"
V3 = "us-uscc-relevance-v1+us-uscc-analysis-v3"
V4 = "us-uscc-relevance-v1+us-uscc-analysis-v4"
V5 = "us-uscc-relevance-v1+us-uscc-analysis-v5"
V6 = "us-uscc-relevance-v1+us-uscc-analysis-v6"
DEPARTS = "uscc-press:press-release-us-china-commission-departs-fact-finding-trip-china"
RETURNS = "uscc-press:press-release-us-china-commission-returns-fact-finding-trip-china"
OTHER = "uscc-press:press-release-synthetic-other"


def rec(ident=DEPARTS, content="b"):
    return record(US, ident=ident, body=US_BODY, content=content)


def version(r):
    return d.digest({k: r[k] for k in ("metadata_version_sha256", "content_sha256",
                                       "capture_sha256")})


def grant(r, **change):
    g = {"family": US, "source_identity": r["source_identity"], "version": version(r),
         "base_budget": 5, "extra_attempts": 2, "ceiling": 7,
         "requires_prompt_version": V6, "decided": "2026-12-05",
         "owner_decision": "2026-12-05 synthetic owner grant for this test only."}
    g.update(change)
    return g


def grants(*gs):
    return {(g["family"], g["source_identity"]): g for g in gs}


def exhausted(r, attempts=5, **extra):
    """A budget pause exactly as the private queue records one (no `pause` dict)."""
    return {"version": version(r), "attempts": attempts, "status": "paused",
            "reason": "analysis_or_quality_failed",
            "quality_hold": "daily_insufficient_passing_claims", **extra}


def failing_model():
    a = mock.Mock()
    a.analyze_record.side_effect = AnalysisError("synthetic failure")
    a.usage.rows.return_value = []
    return a


def run(state, a, records, gs, prompt=V6):
    with mock.patch("analysis.usage.build_run_record", return_value={}), \
            mock.patch.object(d, "emitted_prompt_version", return_value=prompt):
        result, _ = d.process(records, state, family=US, policy=policy(US),
                              analyzer_factory=lambda: a, attempt_grants=gs)
    return result


class CommittedGrants(unittest.TestCase):
    def test_exactly_the_two_july_versions_get_two_more_attempts(self):
        gs = d.load_attempt_grants()
        self.assertEqual(set(gs), {(US, DEPARTS), (US, RETURNS)})
        self.assertEqual(gs[(US, DEPARTS)]["version"],
                         "f971a16c28f0ce04d3843228a141603b5e8d48f05233cd4232a0f99bff67d3d5")
        self.assertEqual(gs[(US, RETURNS)]["version"],
                         "446b21c913b042d1155bfa2bcf8e8cb55fc18a9f742e774f091ba6a9b2dcf4c9")
        for g in gs.values():
            self.assertEqual((g["base_budget"], g["extra_attempts"], g["ceiling"]), (5, 2, 7))
            self.assertEqual(g["decided"], "2026-12-05")
            # Active only once the repaired USCC v6 prompt is the one emitted.
            self.assertEqual(g["requires_prompt_version"], V6)
            self.assertIn("directive D2", g["owner_decision"])

    def test_the_grant_is_inactive_under_any_other_prompt_version(self):
        r = rec()
        gs = grants(grant(r))
        with mock.patch.object(d, "emitted_prompt_version", return_value=V3):
            self.assertIsNone(d.attempt_grant(gs, US, DEPARTS, version(r)))
        a = failing_model()
        key = US + ":" + DEPARTS
        state = run({key: exhausted(r)}, a, [r], gs, prompt=V3)
        a.analyze_record.assert_not_called()
        self.assertEqual(state[key], exhausted(r))


class RepointedToV6(unittest.TestCase):
    def test_committed_grants_resolve_for_v6_at_the_unchanged_ceiling(self):
        gs = d.load_attempt_grants()
        for ident in (DEPARTS, RETURNS):
            g = gs[(US, ident)]
            self.assertEqual((g["base_budget"], g["extra_attempts"], g["ceiling"]), (5, 2, 7))
            self.assertEqual(d.MAX_GRANTED_ATTEMPTS, 2)
            with mock.patch.object(d, "emitted_prompt_version", return_value=V6):
                self.assertIs(d.attempt_grant(gs, US, ident, g["version"]), g)
            for older in (V5, V4):
                with mock.patch.object(d, "emitted_prompt_version", return_value=older):
                    self.assertIsNone(d.attempt_grant(gs, US, ident, g["version"]))
            self.assertIn("directive D2", g["owner_decision"])
            self.assertEqual(g["decided"], "2026-12-05")
            # History is kept: the 7 December v4-to-v5 entry, then this one.
            self.assertEqual([(e["date"], e["previous_prompt_version"]) for e in g["repointed"]],
                             [("2026-12-07", V4), ("2026-12-08", V5)])
            self.assertIn("standing authority", g["repointed"][0]["authority"])
            self.assertIn("2026-12-08 founder approval", g["repointed"][1]["authority"])
            self.assertIn("ceiling 7", g["repointed"][1]["authority"])

    def test_the_loader_accepts_a_valid_repoint_and_rejects_malformed_ones(self):
        r = rec()
        base = grant(r, repointed=[{"date": "2026-12-07", "previous_prompt_version": V4,
                                    "authority": "synthetic engineering repair"}])
        bad = [None, [], [{"date": "2026-12-07"}],
               [{"date": "7 Dec", "previous_prompt_version": V4, "authority": "x"}],
               [{"date": "2026-12-07", "previous_prompt_version": V6, "authority": "x"}],
               [{"date": "2026-12-07", "previous_prompt_version": V4, "authority": "x",
                 "extra": 1}]]
        for value in [base["repointed"]] + bad:
            with tempfile.TemporaryDirectory() as t:
                path = Path(t) / "g.json"
                path.write_text(json.dumps({"schema": "ipr-daily-attempt-grants/1",
                                            "grants": [dict(base, repointed=value)]}))
                if value is base["repointed"]:
                    self.assertIn((US, DEPARTS), d.load_attempt_grants(path))
                else:
                    with self.assertRaises(d.IntakeHold):
                        d.load_attempt_grants(path)
        with tempfile.TemporaryDirectory() as t:  # unknown keys other than repointed
            path = Path(t) / "g.json"
            path.write_text(json.dumps({"schema": "ipr-daily-attempt-grants/1",
                                        "grants": [dict(grant(r), other=1)]}))
            with self.assertRaises(d.IntakeHold):
                d.load_attempt_grants(path)


class GrantLifecycle(unittest.TestCase):
    def test_two_further_attempts_then_paused_again_and_never_reusable(self):
        r = rec()
        key = US + ":" + DEPARTS
        gs = grants(grant(r))
        a = failing_model()
        state = run({key: exhausted(r, claim_holds=[{"claim_id": "C1", "code": "x"}])},
                    a, [r], gs)
        self.assertEqual(a.analyze_record.call_count, 1)
        self.assertEqual((state[key]["status"], state[key]["attempts"]), ("retriable", 6))
        self.assertEqual(state[key]["version"], version(r))
        self.assertEqual(state[key]["attempt_grant"],
                         {"decided": "2026-12-05", "ceiling": 7, "grant_sha256": d.digest(gs[(US, DEPARTS)])})
        state = run(state, a, [r], gs)
        self.assertEqual(a.analyze_record.call_count, 2)
        self.assertEqual((state[key]["status"], state[key]["attempts"]), ("paused", 7))
        self.assertEqual(state[key]["reason"], "analysis_or_quality_failed")
        for _ in range(3):  # the grant is spent: no further call, count stays 7
            state = run(state, a, [r], gs)
        self.assertEqual(a.analyze_record.call_count, 2)
        self.assertEqual((state[key]["status"], state[key]["attempts"]), ("paused", 7))

    def test_repeated_manual_resume_cannot_exceed_the_granted_ceiling(self):
        r = rec()
        key = US + ":" + DEPARTS
        gs = grants(grant(r))
        a = failing_model()
        state = {key: exhausted(r)}
        for _ in range(2):
            state = run(state, a, [r], gs)
        self.assertEqual((state[key]["status"], state[key]["attempts"]), ("paused", 7))
        spent = json.loads(json.dumps(state))
        # Interleave manual resumes with runs: no resume buys an eighth call.
        for _ in range(3):
            for g in (gs, {}):
                with mock.patch.object(d, "emitted_prompt_version", return_value=V6), \
                        self.assertRaisesRegex(d.IntakeHold, "daily_resume_budget_exhausted"):
                    d.resume(state, key, attempt_grants=g)
            state = run(state, a, [r], gs)
        self.assertEqual(a.analyze_record.call_count, 2)
        self.assertEqual(state, spent)

    def test_without_a_current_grant_resume_stops_at_the_base_budget(self):
        r = rec()
        key = US + ":" + DEPARTS
        for gs, prompt in (({}, V6), (grants(grant(r)), V3)):
            state = {key: exhausted(r)}
            with mock.patch.object(d, "emitted_prompt_version", return_value=prompt), \
                    self.assertRaisesRegex(d.IntakeHold, "daily_resume_budget_exhausted"):
                d.resume(state, key, attempt_grants=gs)
            self.assertEqual(state[key], exhausted(r))
        # Under a current grant an item below its ceiling may be resumed once
        # more, keeping its count; the raised ceiling still pauses it again.
        state = {key: exhausted(r)}
        with mock.patch.object(d, "emitted_prompt_version", return_value=V6):
            d.resume(state, key, attempt_grants=grants(grant(r)))
        self.assertEqual((state[key]["status"], state[key]["attempts"]), ("pending", 5))

    def test_attempts_are_never_reset_or_rewritten(self):
        r = rec()
        key = US + ":" + DEPARTS
        gs = grants(grant(r))
        seen = [5]
        state = {key: exhausted(r)}
        a = failing_model()
        for _ in range(4):
            state = run(state, a, [r], gs)
            seen.append(state[key]["attempts"])
        self.assertEqual(seen, [5, 6, 7, 7, 7])
        self.assertEqual(seen, sorted(seen))

    def test_a_deferred_granted_version_keeps_its_count_and_its_ceiling(self):
        r, other = rec(), rec(OTHER, content="e")
        key = US + ":" + DEPARTS
        gs = grants(grant(r))
        p = policy(US)
        p["sources"][US]["max_records_per_run"] = 1
        a = failing_model()
        with mock.patch("analysis.usage.build_run_record", return_value={}), \
                mock.patch.object(d, "emitted_prompt_version", return_value=V6):
            state, _ = d.process([other, r], {key: exhausted(r)}, family=US, policy=p,
                                 analyzer_factory=lambda: a, attempt_grants=gs)
        self.assertEqual((state[key]["status"], state[key]["attempts"]), ("pending", 5))
        state = run(state, a, [r], gs)
        self.assertEqual((state[key]["status"], state[key]["attempts"]), ("retriable", 6))

    def test_a_successful_granted_attempt_completes_with_its_count(self):
        r = rec()
        key = US + ":" + DEPARTS
        gs = grants(grant(r))
        a = mock.Mock()
        a.analyze_record.return_value = {"passed_relevance": False}
        a.usage.rows.return_value = []
        state = run({key: exhausted(r)}, a, [r], gs)
        self.assertEqual((state[key]["status"], state[key]["attempts"]), ("not_selected", 5))


class GrantBoundaries(unittest.TestCase):
    def test_other_identities_still_pause_at_five(self):
        r, other = rec(), rec(OTHER, content="e")
        gs = grants(grant(r))
        ko = US + ":" + OTHER
        a = failing_model()
        state = run({ko: exhausted(other)}, a, [other], gs)
        a.analyze_record.assert_not_called()
        self.assertEqual(state[ko], exhausted(other))
        state = run({ko: dict(exhausted(other, attempts=4), status="retriable")}, a, [other], gs)
        self.assertEqual((state[ko]["status"], state[ko]["attempts"]), ("paused", 5))
        self.assertNotIn("attempt_grant", state[ko])

    def test_a_changed_version_gets_no_grant(self):
        r = rec()
        changed = rec(content="f")
        key = US + ":" + DEPARTS
        gs = grants(grant(r))
        a = failing_model()
        state = run({key: exhausted(r)}, a, [changed], gs)
        a.analyze_record.assert_not_called()
        self.assertEqual(state[key]["status"], "held")
        self.assertEqual(state[key]["reason"], "source_version_changed")
        self.assertEqual(state[key]["attempts"], 5)
        self.assertIsNone(d.attempt_grant(gs, US, DEPARTS, version(changed)))

    def test_only_a_budget_pause_is_requeued(self):
        r = rec()
        key = US + ":" + DEPARTS
        gs = grants(grant(r))
        deterministic = exhausted(r, pause={"kind": "deterministic", "prompt_version": V6,
                                            "quality_version": "ipr-claims-v2"})
        deterministic["reason"] = "deterministic_failure_repeated"
        for prior in (deterministic, dict(exhausted(r), status="held", reason="x"),
                      dict(exhausted(r), status="terminal"), exhausted(r, attempts=4)):
            a = failing_model()
            state = run({key: prior}, a, [r], gs)
            a.analyze_record.assert_not_called()
            self.assertEqual(state[key]["attempts"], prior["attempts"])


class GrantValidation(unittest.TestCase):
    def load(self, value):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "grants.json"
            path.write_text(json.dumps(value))
            return d.load_attempt_grants(path)

    def test_bounds_and_no_stacking(self):
        r = rec()
        good = grant(r)
        self.assertEqual(self.load({"schema": "ipr-daily-attempt-grants/1", "grants": [good]}),
                         grants(good))
        bad = [
            grant(r, extra_attempts=3, ceiling=8),       # more than two further attempts
            grant(r, ceiling=8),                         # ceiling not base + extra
            grant(r, base_budget=7, ceiling=9),          # base is not the standing budget
            grant(r, extra_attempts=0, ceiling=5),
            grant(r, family="unknown_family"),
            grant(r, version="f971a16c"),
            grant(r, decided="5 December 2026"),
            grant(r, owner_decision="founder said so, undated"),
            {**good, "reset_attempts": True},
        ]
        for g in bad:
            with self.subTest(g=g):
                with self.assertRaises(d.IntakeHold):
                    self.load({"schema": "ipr-daily-attempt-grants/1", "grants": [g]})
        with self.assertRaises(d.IntakeHold):  # a second grant cannot stack on the first
            self.load({"schema": "ipr-daily-attempt-grants/1",
                       "grants": [good, grant(r, version="0" * 64)]})
        with self.assertRaises(d.IntakeHold):
            self.load({"schema": "ipr-daily-attempt-grants/2", "grants": [good]})

    def test_non_int_bool_and_sub_one_counts_are_rejected(self):
        r = rec()
        bad = [
            grant(r, extra_attempts=True, ceiling=6),
            grant(r, extra_attempts=1.0, ceiling=6),
            grant(r, extra_attempts="2"),
            grant(r, extra_attempts=None),
            grant(r, extra_attempts=-1, ceiling=4),
            grant(r, extra_attempts=0, ceiling=5),
            grant(r, base_budget=5.0),
            grant(r, base_budget=True, ceiling=3),
            grant(r, ceiling=7.0),
            grant(r, ceiling="7"),
            grant(r, ceiling=True, extra_attempts=True, base_budget=0),
        ]
        for g in bad:
            with self.subTest(g=g):
                with self.assertRaises(d.IntakeHold) as ctx:
                    self.load({"schema": "ipr-daily-attempt-grants/1", "grants": [g]})
                self.assertEqual(str(ctx.exception), "daily_attempt_grants_invalid")


class ClassifyBudget(unittest.TestCase):
    def test_the_standing_budget_is_unchanged_and_cannot_be_lowered(self):
        failure = processing_state.ANALYSIS_INCOMPLETE
        self.assertEqual(processing_state.RETRY_BUDGET, 5)
        self.assertTrue(processing_state.classify(attempts_before=4, has_body=True,
                                                  failure=failure).is_paused)
        raised = processing_state.classify(attempts_before=5, has_body=True,
                                           failure=failure, budget=7)
        self.assertEqual((raised.state, raised.attempts), ("retriable", 6))
        self.assertTrue(processing_state.classify(attempts_before=6, has_body=True,
                                                  failure=failure, budget=7).is_paused)
        for budget in (4, 0, "7", 7.0):
            with self.assertRaises(ValueError):
                processing_state.classify(attempts_before=1, has_body=True,
                                          failure=failure, budget=budget)


if __name__ == "__main__":
    unittest.main()

