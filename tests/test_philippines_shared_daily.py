"""Synthetic offline contracts; no source access, paid calls or publication."""
import copy
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from processing import daily_intake as d
from processing.screening import PHILIPPINES_PROFILE, UNSUPPORTED_PROFILE, profile_for_source, profile_for_desk


def policy():
    p = d.load_policy()
    p["sources"]["ph_afp_articles"].update(private_model_processing=True,
        public_machine_explanation=True, unattended_release=True,
        owner_decision="synthetic test policy only")
    return p


def record():
    body = "A routine exercise is planned for 23 October. The announcement does not establish that training has taken place."
    return dict(source_family="ph_afp_articles", source_identity="afp:1",
        metadata_version_sha256="a" * 64, content_sha256=hashlib.sha256(body.encode()).hexdigest(),
        capture_sha256="b" * 64, source_git_commit="c" * 40, source_run="123-1",
        title="Synthetic source fixture", body=body,
        canonical_official_url="https://www.afp.mil.ph/news/synthetic-test",
        publisher_posted_date="2026-10-19", official_issuer="ph_afp",
        official_publisher="ph_afp", official_republisher=None, first_seen_run="123-1")


def reading():
    first = "AFP reports an exercise planned for 23 October."
    second = "AFP describes planned activity without reporting its outcome."
    return dict(passed_relevance=True, requires_translation=False,
        summary_english=first + " " + second,
        facts=[dict(sentence=first, evidence="A routine exercise is planned for 23 October."),
               dict(sentence=second, evidence="The announcement does not establish that training has taken place.")],
        is_significant=False, categories=["exercises"], significance_reasoning=None,
        model_id="synthetic-model", prompt_version="ph-relevance-v1+ph-analysis-v10")


def fake_analyzer(reply=None):
    a = Mock()
    a.analyze_record.return_value = reading() if reply is None else reply
    a.usage.rows.return_value = []
    return a


OPENING = "CAMP SAMPLE, Example City -- The Armed Forces of the Philippines (AFP) conducted "
LEDE_EVIDENCE = (OPENING + "Fixture Landing Drills (FLD) with 2 ships of the Sample Navy on 23 October, "
                 "at Cape Fixture, to strengthen readiness.")
LEDE = ("The AFP conducted Fixture Landing Drills with 2 ships of the Sample Navy on 23 October, "
        "according to the AFP.")
TAIL_EVIDENCE = "The Fixture Command will hold a further drill next month at the camp."
TAIL = "AFP said the command will hold another drill next month."
BAD_TAIL = "AFP said the command will hold 9 drills next month."


def lede_record(evidence=LEDE_EVIDENCE, rest=TAIL_EVIDENCE):
    body = evidence + "\n\n" + rest
    return dict(record(), body=body, content_sha256=hashlib.sha256(body.encode()).hexdigest())


def two_facts(lede=LEDE, tail=BAD_TAIL, evidence=LEDE_EVIDENCE, **over):
    return dict(reading(), summary_english=lede + " " + tail,
                facts=[dict(sentence=lede, evidence=evidence),
                       dict(sentence=tail, evidence=TAIL_EVIDENCE)], **over)


def run_lede(reply, state=None, item=None):
    state, _ = d.process([item or lede_record()], state or {}, family="ph_afp_articles", policy=policy(),
                         analyzer_factory=lambda: fake_analyzer(reply))
    return state["ph_afp_articles:afp:1"]


def lede_hold(printed, said, rest=TAIL_EVIDENCE):
    """The hold on "The AFP conducted <said>" cited to a passage that prints <printed>; None if published."""
    evidence = OPENING + printed
    entry = run_lede(two_facts(lede="The AFP conducted %s, according to the AFP." % said, evidence=evidence),
                     item=lede_record(evidence, TAIL_EVIDENCE + "\n\n" + rest))
    return None if "output" in entry else entry["quality_hold"]


class AfpLedeAlone(unittest.TestCase):
    def test_both_facts_passing_is_unchanged(self):
        both = two_facts(tail=TAIL)
        entry = run_lede(both)
        self.assertEqual(entry["output"]["summary"], LEDE + " " + TAIL)
        self.assertEqual(entry["output"]["quality_sha256"],
                         d.english_official_quality(lede_record(), both))

    def test_a_passing_lede_is_published_alone_under_the_new_version(self):
        both = two_facts()
        entry = run_lede(both)
        self.assertEqual(entry["status"], "complete")
        self.assertEqual(entry["attempts"], 0)
        self.assertEqual(entry["output"]["summary"], LEDE)
        self.assertEqual(entry["output"]["quality_sha256"], d.digest({
            "source": lede_record()["content_sha256"], "facts": both["facts"][:1],
            "version": "ph-quality-v2"}))
        d.validate_output(entry["output"], "ph_afp_articles", policy()["sources"]["ph_afp_articles"])

    def test_attribution_may_stand_at_either_end(self):
        claim = "the Armed Forces of the Philippines conducted Fixture Landing Drills with 2 ships of the Sample Navy"
        for sentence in ("AFP reported that " + claim + ".", "The AFP states that " + claim + ".",
                         "The" + claim[3:] + ", according to an AFP public-affairs release.",
                         "According to the AFP website, " + claim + "."):
            # The passage stops at "on", so these words alone are not its statement.
            with self.subTest(sentence=sentence):
                self.assertEqual(run_lede(two_facts(lede=sentence))["quality_hold"],
                                 "daily_lede_not_in_opening_statement")
                whole = sentence.replace("Sample Navy", "Sample Navy on 23 October")
                self.assertEqual(run_lede(two_facts(lede=whole))["output"]["summary"], whole)

    def test_only_the_listed_attribution_forms_are_removed(self):
        for closer in (" intelligence assessment.", " release confirming sabotage."):
            with self.subTest(closer=closer):
                self.assertNotIn("output", run_lede(two_facts(lede=LEDE[:-1] + closer)))

    def test_substitutions_in_a_lone_lede_hold(self):
        for name, old, new in (
                ("number", "2 ships", "3 ships"), ("date", "23 October", "24 October"),
                ("month", "23 October", "23 November"), ("name", "Sample Navy", "Other Navy"),
                ("actor", "The AFP conducted", "The Sample Navy conducted"),
                ("tense", "conducted", "conducts"), ("status", "conducted", "will conduct"),
                ("negation", "conducted", "did not conduct"),
                ("cause", "on 23 October,", "on 23 October because of a dispute,"),
                ("scope", "2 ships", "all 2 ships"),
                ("unsupported outcome", "on 23 October,", "on 23 October, securing the area,"),
                ("passage id", "on 23 October,", "on 23 October (P1),"),
                ("bare passage id", "on 23 October,", "on 23 October per P1,"),
                ("model doubt", "on 23 October,", "on 23 October (unverified),")):
            with self.subTest(name):
                entry = run_lede(two_facts(lede=LEDE.replace(old, new, 1)))
                self.assertNotIn("output", entry)
                self.assertEqual(entry["status"], "retriable")

    def test_a_lone_lede_repeats_the_opening_words_in_order(self):
        # Every word of each false sentence is in the passage it cites.
        for name, printed, true, false in (
                ("swapped counts", "Fixture Landing Drills with 2 ships and 3 boats.",
                 "Fixture Landing Drills with 2 ships and 3 boats",
                 "Fixture Landing Drills with 3 ships and 2 boats"),
                ("place of another action", "drills at Cape One and talks at Cape Fixture.",
                 "drills at Cape One and talks at Cape Fixture", "drills at Cape Fixture"),
                ("place of the dateline", "Fixture Landing Drills on 23 October, to strengthen readiness.",
                 "Fixture Landing Drills on 23 October", "Fixture Landing Drills at Camp Sample, Example City"),
                ("place of a later sentence", "Fixture Landing Drills on 23 October. A parade followed at Cape Two.",
                 "Fixture Landing Drills on 23 October", "Fixture Landing Drills on 23 October at Cape Two"),
                ("home of a unit", "Fixture Landing Drills with marines based at Cape Fixture.",
                 "Fixture Landing Drills with marines based at Cape Fixture",
                 "Fixture Landing Drills with marines at Cape Fixture"),
                ("rehearsal", "a rehearsal of Fixture Landing Drills on 23 October.",
                 "a rehearsal of Fixture Landing Drills on 23 October", "Fixture Landing Drills on 23 October"),
                ("part of a number", "2 of 5 drills with the Sample Fleet.",
                 "2 of 5 drills with the Sample Fleet", "5 drills with the Sample Fleet"),
                ("upper bound", "Fixture Landing Drills with up to 2 ships.",
                 "Fixture Landing Drills with up to 2 ships", "Fixture Landing Drills with 2 ships"),
                ("rank", "Fixture Landing Drills with Brigadier General Testname.",
                 "Fixture Landing Drills with Brigadier General Testname",
                 "Fixture Landing Drills with General Testname"),
                ("cut at of", "the opening of Fixture Landing Drills.",
                 "the opening of Fixture Landing Drills", "the opening"),
                ("cut at and", "Fixture Landing Drills and staff talks at Cape Fixture.",
                 "Fixture Landing Drills and staff talks at Cape Fixture", "Fixture Landing Drills"),
                ("cut at an abbreviation", "Fixture Landing Drills at Camp Gen. Testname.",
                 "Fixture Landing Drills at Camp Gen. Testname", "Fixture Landing Drills at Camp Gen")):
            with self.subTest(name):
                self.assertIsNone(lede_hold(printed, true))
                self.assertEqual(lede_hold(printed, false), "daily_lede_not_in_opening_statement")

    def test_here_means_the_place_of_the_dateline(self):
        printed = "Fixture Landing Drills on 23 October, here, marking a milestone."
        said = "Fixture Landing Drills on 23 October at Camp Sample, Example City"
        self.assertIsNone(lede_hold(printed, said))
        self.assertEqual(lede_hold(printed.replace("here", "there"), said),
                         "daily_lede_not_in_opening_statement")

    def test_a_doubted_or_undone_action_holds_a_lone_lede(self):
        said, printed = "Fixture Landing Drills on 23 October", "Fixture Landing Drills on 23 October, "
        for after in ("reportedly at Cape Two.", "but it ended early.", "with no ships present.", "with a partial crew.",
                      "in a simulated landing.", "to test troops, in a simulated landing.",
                      "the first of the planned series.", "which some officials disputed."):
            with self.subTest(after=after):
                self.assertEqual(lede_hold(printed + after, said), "daily_modality_or_contradiction_hold")
        for rest in ("The drills were later cancelled.", "An earlier version of this report was incorrect."):
            with self.subTest(rest=rest):
                self.assertIsNone(lede_hold(printed + "at Cape Two.", said))
                self.assertEqual(lede_hold(printed + "at Cape Two.", said, rest),
                                 "daily_modality_or_contradiction_hold")

    def test_what_an_exercise_prepares_for_is_no_doubt_that_it_happened(self):
        self.assertIsNone(lede_hold("Fixture Landing Drills on 23 October to test the response to simulated "
                                    "unrest and potential threats.", "Fixture Landing Drills on 23 October"))

    def test_a_lede_with_another_passage_as_evidence_holds(self):
        self.assertNotIn("output", run_lede(two_facts(evidence=TAIL_EVIDENCE)))
        self.assertNotIn("output", run_lede(two_facts(evidence=LEDE_EVIDENCE + " Invented.")))

    def test_only_the_lede_is_ever_released_alone(self):
        second_only = two_facts(lede=LEDE.replace("2 ships", "3 ships"), tail=TAIL)
        neither = two_facts(lede=LEDE.replace("2 ships", "3 ships"))
        for reply in (second_only, neither):
            entry = run_lede(reply)
            self.assertNotIn("output", entry)
            self.assertEqual(entry["quality_hold"], "daily_quantity_or_date_unsupported")

    def test_a_document_doubt_or_failing_flag_still_holds_the_whole_reading(self):
        doubted = two_facts(tail="AFP said the release text of 9 drills is garbled.")
        self.assertNotIn("output", run_lede(doubted))
        flagged = two_facts(is_significant=True, flag_evidence=LEDE_EVIDENCE,
                            significance_reasoning="AFP cited 7 ships.")
        self.assertNotIn("output", run_lede(flagged))

    def test_the_lone_verifier_checks_its_own_lede(self):
        # A recovery calls the verifier on a reading selected earlier.
        lede = LEDE.replace("2 ships", "3 ships")
        selected = dict(two_facts(), summary_english=lede, lede_only=True,
                        facts=[dict(sentence=lede, evidence=LEDE_EVIDENCE)])
        with self.assertRaisesRegex(d.IntakeHold, "daily_quantity_or_date_unsupported"):
            d.quality_check(lede_record(), selected)

    def test_a_printed_passage_label_still_holds(self):
        # Two facts may repeat a label the release prints; one alone may not.
        self.assertEqual(lede_hold("Fixture Landing Drills in Annex (P1).", "Fixture Landing Drills in Annex (P1)"),
                         "daily_passage_label_in_summary")

    def test_a_single_fact_the_model_returned_still_holds(self):
        one = two_facts()
        one.update(summary_english=LEDE, facts=one["facts"][:1])
        self.assertEqual(run_lede(one)["quality_hold"], "daily_evidence_incomplete")

    def test_spent_attempts_are_kept_and_nsc_is_unchanged(self):
        held = run_lede(two_facts(lede=LEDE.replace("2 ships", "3 ships")))
        entry = run_lede(two_facts(), {"ph_afp_articles:afp:1": held})
        self.assertEqual((entry["status"], entry["attempts"]), ("complete", 1))
        nsc = d.source_for("ph_nsc_official_statements")
        self.assertIsNone(nsc.select)
        self.assertEqual(nsc.quality_version, "ph-quality-v1")

    def test_the_page_shows_one_sentence_and_names_no_missing_fact(self):
        from jinja2 import Environment, FileSystemLoader
        env = Environment(loader=FileSystemLoader(str(
            Path(__file__).resolve().parents[1] / "site/preview/templates")), autoescape=True)
        env.filters["reader_date"] = str
        output = run_lede(two_facts())["output"]
        page = env.get_template("_machine_explanation.html").render(
            record=dict(output, source_label="AFP", published_date="2026-10-19",
                        url="https://www.afp.mil.ph/news/synthetic-test"), display_title="t")
        self.assertIn('<div class="interpretation"><p>' + LEDE + "</p></div>", page)
        self.assertNotIn("9 drills", page)
        self.assertNotIn("<li></li>", page)


class SharedDaily(unittest.TestCase):
    def test_afp_place_normalization_requires_the_full_cited_dateline(self):
        item = record()
        result = reading()
        first = result["facts"][0]
        dateline = "CAMP EXAMPLE, District One - "
        item["body"] = dateline + item["body"]
        first["evidence"] = dateline + first["evidence"]
        for place, hold in (
            ("Camp Example", None),
            ("Camp Other", "daily_name_or_office_unsupported"),
            ("Example Camp", "daily_name_or_office_unsupported"),
            ("Example Camp near Camp Example", "daily_name_or_office_unsupported"),
            ("Camp Example-based facilities", "daily_name_or_office_unsupported"),
        ):
            with self.subTest(place=place):
                first["sentence"] = "AFP reports an exercise planned at " + place + " for 23 October."
                result["summary_english"] = " ".join(fact["sentence"] for fact in result["facts"])
                if hold:
                    with self.assertRaisesRegex(d.IntakeHold, hold):
                        d.quality_check(item, result)
                else:
                    d.quality_check(item, result)

    def test_geographic_topic_requires_explicit_source_support(self):
        r = record()
        reading = fake_analyzer().analyze_record(r["title"], r["body"], None)
        reading["categories"] = ["south_china_sea"]
        with self.assertRaisesRegex(d.IntakeHold, "daily_topic_unsupported"):
            d.quality_check(r, reading)
        r["body"] += " The source also names the West Philippine Sea."
        d.quality_check(r, reading)

    def test_explicit_profiles_and_fail_closed_fallback(self):
        for slug in ("ph_afp_articles", "ph_nsc_official_statements"):
            self.assertIs(profile_for_source(slug), PHILIPPINES_PROFILE)
        for slug in ("unknown-source", None):
            self.assertIs(profile_for_source(slug), UNSUPPORTED_PROFILE)
        for desk in (None, "unknown", "vietnam"):
            self.assertIs(profile_for_desk(desk), UNSUPPORTED_PROFILE)
        self.assertEqual(profile_for_desk("korea").desk_id, "korea")
        self.assertFalse(profile_for_desk("korea").daily_queue)
        self.assertFalse(PHILIPPINES_PROFILE.translates)
        self.assertFalse(PHILIPPINES_PROFILE.daily_queue)

    def test_real_shared_analyzer_routes_english_without_translation(self):
        from analysis.analyzer import Analyzer
        a = Analyzer.__new__(Analyzer)
        r = reading()
        reply = dict(summary=r["summary_english"], flag=False, flag_reason=None,
                     categories=r["categories"], facts=r["facts"], flag_evidence=None)
        with patch.object(a, "_call", side_effect=[json.dumps(dict(score=.9, reasoning="Synthetic relevance.")), json.dumps(reply)]) as call, \
             patch.object(a, "translate", side_effect=AssertionError("translation prohibited")), \
             patch.object(a, "categorize", side_effect=AssertionError("China categories prohibited")):
            result = a.analyze_record(record()["title"], record()["body"], PHILIPPINES_PROFILE)
        self.assertEqual(result["categories"], ["exercises"])
        self.assertEqual(result["facts"], r["facts"])
        self.assertFalse(result["requires_translation"])
        self.assertIn("Philippines", call.call_args_list[0].kwargs["system"][0]["text"])
        self.assertIsNone(result["text_english"])

    def test_passage_references_supply_exact_original_evidence(self):
        from analysis.analyzer import Analyzer
        from analysis.philippines_prompts import analysis_messages, evidence_passages
        item = record()
        passages = evidence_passages(item["body"])
        self.assertEqual(len(passages), 1)
        self.assertEqual(passages[0][1], item["body"])
        self.assertIn('"passages"', analysis_messages(item["title"], item["body"])[0]["content"])
        source_reply = reading()
        reply = dict(summary=source_reply["summary_english"], flag=False,
                     flag_reason=None, flag_evidence_id=None,
                     categories=source_reply["categories"],
                     facts=[{"sentence": f["sentence"], "evidence_id": "P1"}
                            for f in source_reply["facts"]])
        a = Analyzer.__new__(Analyzer)
        with patch.object(a, "_call", side_effect=[
                json.dumps(dict(score=.9, reasoning="Synthetic relevance.")),
                json.dumps(reply)]):
            result = a.analyze_record(item["title"], item["body"], PHILIPPINES_PROFILE)
        self.assertEqual([f["evidence"] for f in result["facts"]], [item["body"]] * 2)
        self.assertNotIn("evidence_id", json.dumps(result))
        self.assertTrue(d.quality_check(item, result))

    def test_unknown_passage_reference_fails_closed(self):
        from analysis.analyzer import Analyzer
        source_reply = reading()
        reply = dict(summary=source_reply["summary_english"], flag=False,
                     flag_reason=None, flag_evidence_id=None,
                     categories=source_reply["categories"],
                     facts=[{"sentence": f["sentence"], "evidence_id": "P999"}
                            for f in source_reply["facts"]])
        a = Analyzer.__new__(Analyzer)
        a._usage = Mock()  # usage is a read-only property on Analyzer
        with patch.object(a, "_call", side_effect=[
                json.dumps(dict(score=.9, reasoning="Synthetic relevance.")),
                json.dumps(reply)]):
            result = a.analyze_record(record()["title"], record()["body"],
                                      PHILIPPINES_PROFILE)
        self.assertTrue(result["passed_relevance"])
        self.assertNotIn("summary_english", result)
        a.usage.mark_failed.assert_called_once()

    def test_long_paragraph_windows_are_exact_bounded_original_spans(self):
        from analysis.philippines_prompts import evidence_passages
        body = ("A source describes planned maritime security cooperation and "
                "emphasizes that no delivery has occurred. " * 20)
        passages = evidence_passages(body)
        self.assertGreater(len(passages), 2)
        self.assertEqual([ref for ref, _ in passages],
                         ["P" + str(i + 1) for i in range(len(passages))])
        self.assertTrue(all(20 <= len(span) <= 480 and span in body
                            for _, span in passages))

    def test_long_paragraph_passages_keep_whole_neighbouring_sentences(self):
        from analysis.philippines_prompts import evidence_passages
        lead = "6 November 2026 The service inaugurated its Training Command today."
        officer = ("Maj. Gen. A. B. Synthetic officiated at the ceremony at Example Camp, "
                   "which senior commanders attended.")
        filler = "A later synthetic sentence describes training domains and schools. " * 9
        body = lead + " " + officer + " " + filler.strip()
        passages = [span for _, span in evidence_passages(body)]
        # The dateline and the officiating sentence are citable as ONE passage,
        # and a rank or initial full stop does not split the officer's name.
        self.assertTrue(passages[0].startswith(lead + " " + officer))
        self.assertTrue(all(span in body and 20 <= len(span) <= 480 for span in passages))
        self.assertTrue(all(span[-1] in ".!?" for span in passages))
        # Consecutive passages share a whole sentence; none starts mid-sentence.
        for before, after in zip(passages, passages[1:]):
            self.assertIn(after.split(". ")[0], before)
        # One sentence beyond the limit is still citable in exact bounded spans.
        long_sentence = "The synthetic statement lists " + "another named item, " * 40 + "and ends."
        spans = [span for _, span in evidence_passages(long_sentence)]
        self.assertGreater(len(spans), 1)
        self.assertTrue(all(span in long_sentence and len(span) <= 480 for span in spans))

    def test_version_thirteen_requests_specific_independent_explanations(self):
        from analysis.philippines_prompts import analysis_messages
        from processing.screening import PHILIPPINES_PROFILE
        prompt = analysis_messages(record()["title"], record()["body"])[0]["content"]
        self.assertEqual(PHILIPPINES_PROFILE.analysis_prompt_version, "ph-analysis-v15")
        self.assertIn("no fixed per-sentence length", prompt)
        self.assertIn("at most 90 words", prompt)
        self.assertIn("NSC hosting does not establish authorship", prompt)
        self.assertIn("Do not force a why-it-matters sentence", prompt)
        self.assertIn("announcement, proposal, instruction", prompt)
        self.assertIn("sequences of 12 source words", prompt)
        self.assertIn("rephrase facts", prompt)

    def test_reading_call_gets_the_publication_date_and_keeps_ids_out_of_prose(self):
        for family in ("ph_afp_articles", "ph_nsc_official_statements"):
            item = dict(record(), source_family=family)
            content = d.profile_for_record(item).build_analysis_messages(
                item["title"], item["body"])[0]["content"]
            prompt, payload = content.rsplit("\n", 1)
            self.assertEqual(json.loads(payload)["publication_date"],
                             item["publisher_posted_date"])
            self.assertIn("do not state it unless the cited passage does", prompt)
            self.assertNotIn("attribution and its passage ID", prompt)
            self.assertIn("never in summary, sentence or flag_reason", prompt)
            self.assertIn("no reason to flag or doubt the text", prompt)
            self.assertIn("set flag_evidence_id null", prompt)
        # The queue sends that profile; other desks keep the registered object.
        a = fake_analyzer()
        d.process([record()], {}, family="ph_afp_articles", policy=policy(),
                  analyzer_factory=lambda: a)
        sent = a.analyze_record.call_args.args[2]
        self.assertIn('"publication_date": "%s"' % record()["publisher_posted_date"],
                      sent.build_analysis_messages("Synthetic", record()["body"])[0]["content"])
        for family in d.SOURCES:
            if not family.startswith("ph_"):
                self.assertIs(d.profile_for_record({"source_family": family}),
                              profile_for_source(family))

    def test_new_prompt_version_reopens_no_exhausted_record(self):
        old = dict(reading(), summary_english="AFP said so.",
                   prompt_version="ph-relevance-v1+ph-analysis-v14")
        state = {}
        for _ in range(12):
            state, _usage = d.process([record()], state, family="ph_afp_articles",
                                      policy=policy(), analyzer_factory=lambda: fake_analyzer(old))
        before = dict(state["ph_afp_articles:afp:1"])
        self.assertNotEqual(before["status"], "retriable")
        a = fake_analyzer()
        state, _usage = d.process([record()], state, family="ph_afp_articles",
                                  policy=policy(), analyzer_factory=lambda: a)
        a.analyze_record.assert_not_called()
        self.assertEqual(state["ph_afp_articles:afp:1"], before)

    def test_version_thirteen_preserves_legacy_public_outputs(self):
        for version in ("ph-relevance-v1+ph-analysis-v10",
                        "ph-relevance-v1+ph-analysis-v11",
                        "ph-relevance-v1+ph-analysis-v12",
                        "ph-relevance-v1+ph-analysis-v13",
                        "ph-relevance-v1+ph-analysis-v14",
                        "ph-relevance-v1+ph-analysis-v15"):
            good = reading()
            good["prompt_version"] = version
            state, _ = d.process([record()], {}, family="ph_afp_articles",
                                 policy=policy(),
                                 analyzer_factory=lambda: fake_analyzer(good))
            self.assertEqual(state["ph_afp_articles:afp:1"]["status"], "complete")
            signed = d.sign_outputs(state, family="ph_afp_articles",
                                    policy=policy(), key="synthetic-key-" * 4)
            self.assertEqual(signed["packet"]["records"][0]["prompt_version"],
                             version)

    def test_public_validator_accepts_governed_v13_and_rejects_future_versions(self):
        for family in ("ph_afp_articles", "ph_nsc_official_statements"):
            p = policy()["sources"][family]
            state, _ = d.process([record()], {}, family="ph_afp_articles",
                                 policy=policy(), analyzer_factory=fake_analyzer)
            approved = dict(state["ph_afp_articles:afp:1"]["output"])
            approved["source_family"] = family
            approved["policy_sha256"] = d.policy_binding(p)
            for version in ("ph-relevance-v1+ph-analysis-v10",
                            "ph-relevance-v1+ph-analysis-v11",
                            "ph-relevance-v1+ph-analysis-v12",
                            "ph-relevance-v1+ph-analysis-v13",
                            "ph-relevance-v1+ph-analysis-v14",
                            "ph-relevance-v1+ph-analysis-v15"):
                with self.subTest(family=family, version=version):
                    d.validate_output(dict(approved, prompt_version=version), family, p)
            with self.subTest(family=family, version="unapproved"):
                with self.assertRaisesRegex(d.IntakeHold, "daily_output_incomplete"):
                    d.validate_output(dict(approved,
                        prompt_version="ph-relevance-v1+ph-analysis-v16"), family, p)

    def test_unsupported_profile_never_dispatches(self):
        from analysis.analyzer import Analyzer, AnalysisError
        a = Analyzer.__new__(Analyzer)
        with patch.object(a, "analyze") as call:
            with self.assertRaises(AnalysisError):
                a.analyze_record("x", "y", UNSUPPORTED_PROFILE)
        call.assert_not_called()

    def test_legacy_relevance_helper_cannot_bypass_private_intake(self):
        from processing.relevance import llm_relevance_check
        a = Mock()
        for slug in (*d.REFS, "unknown-source"):
            result = llm_relevance_check([dict(source_slug=slug, title_original="x", text_original="y")], a)
            self.assertEqual(result[0][1], 0.0)
        a.score_relevance.assert_not_called()

    def test_default_rights_stop_before_analyzer_construction(self):
        factory = Mock(side_effect=AssertionError("paid call"))
        p = policy(); p["sources"]["ph_afp_articles"]["private_model_processing"] = False
        state, usage = d.process([record()], {}, family="ph_afp_articles", policy=p, analyzer_factory=factory)
        self.assertEqual(state["ph_afp_articles:afp:1"]["reason"], "model_rights_held")
        self.assertEqual(usage, [])
        factory.assert_not_called()

    def test_owner_excluded_trial_never_processes_or_signs(self):
        r = record(); r["source_identity"] = "afp:1418"
        factory = Mock(side_effect=AssertionError("excluded paid call"))
        state, usage = d.process([r], {}, family="ph_afp_articles", policy=policy(), analyzer_factory=factory)
        self.assertEqual(state["ph_afp_articles:afp:1418"]["reason"], "owner_excluded_source_identity")
        self.assertEqual(usage, [])
        factory.assert_not_called()
        envelope = d.sign_outputs(state, family="ph_afp_articles", policy=policy(), key="k"*32)
        self.assertEqual(envelope["packet"]["records"], [])

    def test_shared_private_model_guard_bounds_calls_and_cost(self):
        from config import RELEVANCE_MODEL
        p = policy()["sources"]["ph_afp_articles"]
        a = Mock(); underlying = a._call
        d.bound_private_calls(a, p)
        a._call([], task="relevance", model=RELEVANCE_MODEL, max_tokens=500)
        a._call([], task="summary", max_tokens=2200)
        with self.assertRaisesRegex(d.IntakeHold, "call_bound"):
            a._call([], task="summary", max_tokens=2200)
        self.assertEqual(underlying.call_count, 2)
        a = Mock(); client = a._client; underlying = a._call
        d.bound_private_calls(a, p)
        client.with_options.assert_called_once_with(max_retries=0)
        with self.assertRaisesRegex(d.IntakeHold, "spend_bound"):
            a._call([{"content": "x"*400000}], task="relevance", model=RELEVANCE_MODEL, max_tokens=500)
        underlying.assert_not_called()

    def test_afp_standing_rights_do_not_cover_republished_material(self):
        r = record(); r["official_republisher"] = "third_party"
        factory = Mock(side_effect=AssertionError("rights-held paid call"))
        state, _ = d.process([r], {}, family="ph_afp_articles", policy=policy(), analyzer_factory=factory)
        self.assertEqual(state["ph_afp_articles:afp:1"]["reason"], "source_rights_not_first_party")
        factory.assert_not_called()

    def test_ninety_word_limit_includes_flag_explanation(self):
        r = reading()
        r.update(is_significant=True, significance_reasoning="AFP " + "word "*90)
        with self.assertRaisesRegex(d.IntakeHold, "explanation_word_limit"):
            d.quality_check(record(), r)

    def test_numeric_evidence_ignores_sentence_punctuation_but_not_value(self):
        source = "An exercise is planned for 23 October 2026 and involves 125 specialists."
        item = record(); item.update(body=source, content_sha256=hashlib.sha256(source.encode()).hexdigest())
        r = reading()
        first = "AFP reports an exercise planned for 23 October 2026."
        second = "AFP describes plans involving 125 specialists."
        r.update(summary_english=first + " " + second,
                 facts=[dict(sentence=s, evidence=source) for s in (first, second)])
        self.assertTrue(d.quality_check(item, r))
        second = second.replace("125", "25")
        r.update(summary_english=first + " " + second,
                 facts=[dict(sentence=s, evidence=source) for s in (first, second)])
        with self.assertRaisesRegex(d.IntakeHold, "quantity_or_date_unsupported"):
            d.quality_check(item, r)

    def test_quiet_nsc_is_a_noop(self):
        state, usage = d.process([], {}, family="ph_nsc_official_statements", policy=d.load_policy())
        self.assertEqual((state, usage), ({}, []))

    def test_passing_machine_record_is_unattended_and_replayable(self):
        a = fake_analyzer()
        state, _ = d.process([record()], {}, family="ph_afp_articles", policy=policy(), analyzer_factory=lambda: a)
        self.assertEqual(state["ph_afp_articles:afp:1"]["status"], "complete")
        replay, _ = d.process([record()], state, family="ph_afp_articles", policy=policy(), analyzer_factory=lambda: a)
        self.assertEqual(state, replay)
        self.assertEqual(a.analyze_record.call_count, 1)
        serialized = json.dumps(state)
        self.assertNotIn(record()["body"], serialized)
        self.assertNotIn(record()["title"], serialized)
        self.assertNotIn('"facts"', serialized)

    def test_revision_holds_without_paid_calls(self):
        state, _ = d.process([record()], {}, family="ph_afp_articles", policy=policy(), analyzer_factory=fake_analyzer)
        r = record(); r["content_sha256"] = "e" * 64
        factory = Mock(side_effect=AssertionError("paid call"))
        state, _ = d.process([r], state, family="ph_afp_articles", policy=policy(), analyzer_factory=factory)
        self.assertEqual(state["ph_afp_articles:afp:1"]["reason"], "source_version_changed")

    def test_absent_and_oversize_original_text_hold_under_distinct_reasons(self):
        p = policy()
        empty = dict(record(), body="  \n ", content_sha256=hashlib.sha256(b"").hexdigest())
        big = dict(record(), source_identity="afp:2",
                   body="x" * (p["sources"]["ph_afp_articles"]["max_input_characters"] + 1))
        factory = Mock(side_effect=AssertionError("paid call"))
        state, usage = d.process([empty, big], {}, family="ph_afp_articles", policy=p,
                                 analyzer_factory=factory)
        self.assertEqual((usage, factory.call_count), ([], 0))
        self.assertEqual({k: (v["status"], v["reason"], v["attempts"]) for k, v in state.items()},
                         {"ph_afp_articles:afp:1": ("held", "original_text_absent", 0),
                          "ph_afp_articles:afp:2": ("held", "original_input_bound", 0)})
        # Both stay held and signed as held: neither resumes nor publishes.
        replay, _ = d.process([empty, big], state, family="ph_afp_articles", policy=p,
                              analyzer_factory=factory)
        self.assertEqual(replay, state)
        envelope = d.sign_outputs(state, family="ph_afp_articles", policy=p, key="synthetic-key-"*4)
        self.assertEqual((envelope["packet"]["records"], envelope["packet"]["held"]),
                         ([], ["afp:1", "afp:2"]))
        # An entry recorded under the earlier shared reason is left exactly as it is.
        legacy = {"ph_afp_articles:afp:1": dict(state["ph_afp_articles:afp:1"],
                                                reason="original_input_bound")}
        again, _ = d.process([empty], legacy, family="ph_afp_articles", policy=p,
                             analyzer_factory=factory)
        self.assertEqual(again, legacy)

    def test_missing_source_withdraws_only_affected_output(self):
        p = policy()
        state, _ = d.process([record()], {}, family="ph_afp_articles", policy=p, analyzer_factory=fake_analyzer)
        state, _ = d.process([], state, family="ph_afp_articles", policy=p)
        envelope = d.sign_outputs(state, family="ph_afp_articles", policy=p, key="synthetic-key-"*4)
        self.assertEqual(envelope["packet"]["records"], [])
        self.assertEqual(envelope["packet"]["held"], ["afp:1"])

    def test_failed_analysis_retries_then_pauses_reversibly(self):
        from analysis.analyzer import AnalysisError
        a = fake_analyzer(); a.analyze_record.side_effect = AnalysisError("synthetic failure")
        state = {}
        for _ in range(8):
            state, _ = d.process([record()], state, family="ph_afp_articles", policy=policy(), analyzer_factory=lambda: a)
        self.assertEqual(a.analyze_record.call_count, 5)
        self.assertEqual(state["ph_afp_articles:afp:1"]["status"], "paused")
        paused_attempts = state["ph_afp_articles:afp:1"]["attempts"]
        self.assertEqual(paused_attempts, 5)
        # At its ceiling a resume would buy a paid attempt on every call:
        # it is refused, however often it is tried, and nothing changes.
        before = json.loads(json.dumps(state))
        for _ in range(3):
            with self.assertRaisesRegex(d.IntakeHold, "daily_resume_budget_exhausted"):
                d.resume(state, "ph_afp_articles:afp:1", attempt_grants={})
        self.assertEqual(state, before)
        for _ in range(3):
            state, _ = d.process([record()], state, family="ph_afp_articles", policy=policy(), analyzer_factory=lambda: a)
        self.assertEqual(a.analyze_record.call_count, 5)
        # Below the ceiling (e.g. a deterministic pause) resume keeps the count.
        state["ph_afp_articles:afp:1"].update(attempts=2)
        d.resume(state, "ph_afp_articles:afp:1", attempt_grants={})
        self.assertEqual(state["ph_afp_articles:afp:1"]["attempts"], 2)
        self.assertEqual(state["ph_afp_articles:afp:1"]["status"], "pending")

    def test_item_failure_does_not_block_next_record_and_cap_is_bounded(self):
        p = policy(); p["sources"]["ph_afp_articles"]["max_records_per_run"] = 2
        bad = reading(); bad["summary_english"] = ""
        a = fake_analyzer(); a.analyze_record.side_effect = [bad, reading()]
        r2 = record(); r2["source_identity"] = "afp:2"
        r3 = record(); r3["source_identity"] = "afp:3"
        state, _ = d.process([record(), r2, r3], {}, family="ph_afp_articles", policy=p, analyzer_factory=lambda: a)
        self.assertEqual(state["ph_afp_articles:afp:1"]["status"], "retriable")
        self.assertEqual(state["ph_afp_articles:afp:2"]["status"], "complete")
        self.assertEqual(state["ph_afp_articles:afp:3"]["status"], "pending")

    def test_policy_record_count_is_bounded_and_cost_ceiling_is_unchanged(self):
        base = json.loads(d.POLICY_PATH.read_text())
        for value, ok in ((1, True), (d.MAX_RECORDS_PER_RUN, True), (0, False),
                          (d.MAX_RECORDS_PER_RUN + 1, False), (True, False), (2.0, False)):
            p = copy.deepcopy(base); p["sources"]["ph_afp_articles"]["max_records_per_run"] = value
            with tempfile.TemporaryDirectory() as tmp, self.subTest(value=value):
                path = Path(tmp) / "policy.json"; path.write_text(json.dumps(p))
                if ok:
                    d.load_policy(path)
                else:
                    with self.assertRaisesRegex(d.IntakeHold, "daily_spend_bound_invalid"):
                        d.load_policy(path)
        p = copy.deepcopy(base); p["sources"]["ph_afp_articles"]["max_estimated_cost_usd_per_run"] = 0.36
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "policy.json"; path.write_text(json.dumps(p))
            with self.assertRaisesRegex(d.IntakeHold, "daily_spend_bound_invalid"):
                d.load_policy(path)

    def test_guard_allows_two_calls_per_record_under_one_run_ceiling(self):
        from config import RELEVANCE_MODEL
        p = dict(policy()["sources"]["ph_afp_articles"], max_records_per_run=2)
        a = Mock(); underlying = a._call
        budget = d.bound_private_calls(a, p)
        for _ in range(2):
            budget.begin_record()
            a._call([], task="relevance", model=RELEVANCE_MODEL, max_tokens=500)
            a._call([], task="summary", max_tokens=2200)
            with self.assertRaisesRegex(d.IntakeHold, "call_bound"):
                a._call([], task="summary", max_tokens=2200)
        with self.assertRaisesRegex(d.IntakeHold, "call_bound"):
            budget.begin_record()
        self.assertEqual(underlying.call_count, 4)
        self.assertLess(budget.remaining, p["max_estimated_cost_usd_per_run"])
        self.assertGreaterEqual(budget.remaining, 0)

    def budgeted_run(self, records, *, max_records, state=None):
        """Real spend guard around a synthetic analyzer; no client is reached."""
        from config import RELEVANCE_MODEL

        class Budgeted:
            def __init__(self):
                self._client, self.usage = Mock(), Mock()
                self.usage.rows.return_value = []
                self.sent = []

            def _call(self, messages, **kwargs):
                self.sent.append(kwargs["task"])

            def analyze_record(self, title, body, profile):
                self._call([{"content": title + body}], task="relevance",
                           model=RELEVANCE_MODEL, max_tokens=500)
                if title.startswith("Routine"):
                    return {"passed_relevance": False}
                self._call([{"content": title + body}], task="summary", max_tokens=2200)
                return reading()

        made = []
        def factory():
            made.append(Budgeted()); return made[-1]
        p = policy(); p["sources"]["ph_afp_articles"]["max_records_per_run"] = max_records
        with patch("analysis.analyzer.Analyzer", factory):
            state, _ = d.process(records, state or {}, family="ph_afp_articles", policy=p)
        return state, made[0].sent

    def numbered(self, n, *, title="Synthetic source fixture", pad=0):
        r = record(); r["source_identity"] = "afp:%d" % n; r["title"] = title
        r["body"] += " " + "x" * pad
        r["content_sha256"] = hashlib.sha256(r["body"].encode()).hexdigest()
        return r

    def test_multiple_records_share_one_reservation_and_overflow_waits(self):
        # Screened-out records reserve only their relevance call, so all four fit.
        records = [self.numbered(n, title="Routine notice") for n in range(1, 5)]
        state, sent = self.budgeted_run(records, max_records=4)
        self.assertEqual(sent, ["relevance"] * 4)
        self.assertEqual({v["status"] for v in state.values()}, {"not_selected"})
        # Near-ceiling originals: the reservation, not the count, stops the run.
        records = [self.numbered(n, pad=15000) for n in range(1, 5)]
        state, sent = self.budgeted_run(records, max_records=4)
        self.assertEqual(sent, ["relevance", "summary"] * 2)
        self.assertEqual([state["ph_afp_articles:afp:%d" % n]["status"] for n in range(1, 5)],
                         ["complete", "complete", "pending", "pending"])
        self.assertEqual([state["ph_afp_articles:afp:%d" % n]["attempts"] for n in (3, 4)], [0, 0])
        # The deferred records are taken by the next run, without a lost attempt.
        state, sent = self.budgeted_run(records, max_records=4, state=state)
        self.assertEqual(sent, ["relevance", "summary"] * 2)
        self.assertEqual({v["status"] for v in state.values()}, {"complete"})

    def test_deferral_keeps_a_prior_quality_disposition(self):
        records = [self.numbered(n, pad=15000) for n in range(1, 4)]
        prior = {"ph_afp_articles:afp:3": {"version": d.digest({k: records[2][k] for k in (
            "metadata_version_sha256", "content_sha256", "capture_sha256")}),
            "status": "retriable", "attempts": 2, "reason": "analysis_or_quality_failed",
            "quality_hold": "daily_topic_unsupported"}}
        state, _ = self.budgeted_run(records, max_records=3, state=prior)
        self.assertEqual(state["ph_afp_articles:afp:3"], prior["ph_afp_articles:afp:3"])

    def test_capacity_change_keeps_released_binding_but_other_drift_withdraws(self):
        base = d.load_policy()["sources"]["ph_afp_articles"]
        bound = d.policy_binding(base)
        self.assertEqual(bound, d.digest({**base, "max_records_per_run": 1}))
        self.assertEqual(d.policy_binding({**base, "max_records_per_run": 6}), bound)
        for drift in ({"max_estimated_cost_usd_per_run": 0.2}, {"max_input_characters": 8000},
                      {"owner_decision": base["owner_decision"] + " changed"},
                      {"excluded_source_identities": base["excluded_source_identities"] + ["afp:9"]},
                      {"unattended_release": not base["unattended_release"]}):
            self.assertNotEqual(d.policy_binding({**base, **drift}), bound, drift)

    def test_single_record_policy_still_dispatches_exactly_one(self):
        records = [self.numbered(n) for n in range(1, 4)]
        state, sent = self.budgeted_run(records, max_records=1)
        self.assertEqual(sent, ["relevance", "summary"])
        self.assertEqual([state["ph_afp_articles:afp:%d" % n]["status"] for n in range(1, 4)],
                         ["complete", "pending", "pending"])

    def test_quality_rejects_unsupported_facts_and_incomplete_analysis(self):
        changes = [dict(requires_translation=True), dict(facts=[]), dict(categories=["political_work"])]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(d.IntakeHold):
                d.quality_check(record(), {**reading(), **change})
        for old, new in (("23", "24"), ("planned", "delivered"), ("AFP", "NSC")):
            r = reading(); r["summary_english"] = r["summary_english"].replace(old,new)
            for fact in r["facts"]: fact["sentence"] = fact["sentence"].replace(old,new)
            with self.subTest(new=new), self.assertRaises(d.IntakeHold):
                d.quality_check(record(), r)

    def test_signed_intake_rights_version_and_no_originals(self):
        from migrations.versions.m0015_daily_machine_records import up
        from core.regional_official_link_release import SCHEMA_SQL
        p = policy(); key = "synthetic-test-key-" * 3
        state, _ = d.process([record()], {}, family="ph_afp_articles", policy=p, analyzer_factory=fake_analyzer)
        envelope = d.sign_outputs(state, family="ph_afp_articles", policy=p, key=key)
        conn = sqlite3.connect(":memory:"); conn.executescript(SCHEMA_SQL); up(conn)
        r = record()
        conn.execute("INSERT INTO regional_official_source_links VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            r["source_family"], r["source_identity"], "philippines", r["canonical_official_url"],
            r["publisher_posted_date"], "ph_afp", "ph_afp", None, "c"*40, "a"*64, "123-1",
            "official_link_only", "d"*64, "2026-10-19T00:00:00Z"))
        conn.commit()
        for badkey in ("x"*32, ""):
            with self.assertRaises(d.IntakeHold): d.admit(conn,envelope,family="ph_afp_articles",policy=p,key=badkey)
        denied = copy.deepcopy(p)
        denied["sources"]["ph_afp_articles"]["public_machine_explanation"] = False
        with self.assertRaises(d.IntakeHold):
            d.admit(conn,envelope,family="ph_afp_articles",policy=denied,key=key)
        with self.assertRaises(d.IntakeHold):
            d.admit(conn,envelope,family="ph_nsc_official_statements",policy=p,key=key)
        self.assertEqual(d.admit(conn,envelope,family="ph_afp_articles",policy=p,key=key)["admitted"],1)
        self.assertEqual(d.admit(conn,envelope,family="ph_afp_articles",policy=p,key=key)["admitted"],0)
        bad = copy.deepcopy(envelope); bad["packet"]["records"][0]["body"] = "restricted"
        with self.assertRaises(d.IntakeHold): d.admit(conn,bad,family="ph_afp_articles",policy=p,key=key)
        self.assertEqual(conn.execute("SELECT count(*) FROM daily_machine_records").fetchone()[0],1)
        withdrawn, _ = d.process([], state, family="ph_afp_articles", policy=p)
        hold = d.sign_outputs(withdrawn, family="ph_afp_articles", policy=p, key=key)
        d.admit(conn, hold, family="ph_afp_articles", policy=p, key=key)
        d.admit(conn, envelope, family="ph_afp_articles", policy=p, key=key)
        self.assertEqual(conn.execute("SELECT publication_state FROM daily_machine_records").fetchone()[0], "held")
        conn.close()

    # -- schema /2: signed collection attestation --------------------------

    KEY = "synthetic-test-key-" * 3

    def _admission_fixture(self):
        from migrations.versions.m0015_daily_machine_records import up
        from core.regional_official_link_release import SCHEMA_SQL
        p = policy()
        state, _ = d.process([record()], {}, family="ph_afp_articles", policy=p, analyzer_factory=fake_analyzer)
        envelope = d.sign_outputs(state, family="ph_afp_articles", policy=p, key=self.KEY)
        conn = sqlite3.connect(":memory:"); conn.executescript(SCHEMA_SQL); up(conn)
        r = record()
        conn.execute("INSERT INTO regional_official_source_links VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            r["source_family"], r["source_identity"], "philippines", r["canonical_official_url"],
            r["publisher_posted_date"], "ph_afp", "ph_afp", None, "c"*40, "a"*64, "123-1",
            "official_link_only", "d"*64, "2026-10-19T00:00:00Z"))
        conn.commit()
        return conn, p, envelope

    def _v2(self, envelope, collection, domain=None):
        import hmac
        packet = dict(copy.deepcopy(envelope["packet"]), collection=collection,
                      schema="ipr-shared-daily-machine-output/2")
        mac = hmac.new(self.KEY.encode(), (domain or d.DOMAIN_V2) + d.canonical(packet),
                       hashlib.sha256).hexdigest()
        return {"packet": packet, "mac": mac}

    def _facts(self, **over):
        from tests.test_collection_attempts import facts
        return facts(family="ph_afp_articles", **over)

    def test_domains_and_schemas_are_pinned(self):
        self.assertEqual(d.DOMAIN, b"ipr-shared-daily-machine-output/1\n")
        self.assertEqual(d.DOMAIN_V2, b"ipr-shared-daily-machine-output/2\n")

    def test_admit_accepts_schema_one_and_two_with_an_unchanged_return(self):
        for label, make in (("v1", lambda e: e),
                            ("v2", lambda e: self._v2(e, self._facts()))):
            with self.subTest(label):
                conn, p, envelope = self._admission_fixture()
                out = d.admit(conn, make(envelope), family="ph_afp_articles", policy=p, key=self.KEY)
                self.assertEqual(out, {"admitted": 1, "holds": []})
                self.assertEqual(sorted(out), ["admitted", "holds"])
                conn.close()

    def test_schema_two_under_the_schema_one_domain_is_a_mac_failure(self):
        conn, p, envelope = self._admission_fixture()
        wrong = self._v2(envelope, self._facts(), domain=d.DOMAIN)
        with self.assertRaisesRegex(d.IntakeHold, "daily_envelope_mac_invalid"):
            d.admit(conn, wrong, family="ph_afp_articles", policy=p, key=self.KEY)
        # And the reverse: a /1 body MACed under the /2 domain.
        import hmac
        swapped = {"packet": envelope["packet"], "mac": hmac.new(
            self.KEY.encode(), d.DOMAIN_V2 + d.canonical(envelope["packet"]),
            hashlib.sha256).hexdigest()}
        with self.assertRaisesRegex(d.IntakeHold, "daily_envelope_mac_invalid"):
            d.admit(conn, swapped, family="ph_afp_articles", policy=p, key=self.KEY)
        self.assertEqual(conn.execute("SELECT count(*) FROM daily_machine_records").fetchone()[0], 0)

    def test_extra_or_missing_keys_by_schema_are_a_source_mismatch(self):
        import hmac
        conn, p, envelope = self._admission_fixture()

        def signed(packet):
            domain = d.PACKET_DOMAINS.get(packet["schema"], d.DOMAIN)
            return {"packet": packet, "mac": hmac.new(
                self.KEY.encode(), domain + d.canonical(packet), hashlib.sha256).hexdigest()}
        cases = [dict(envelope["packet"], collection={}),                      # /1 plus extra
                 dict(envelope["packet"], schema="ipr-shared-daily-machine-output/2"),  # /2 lacks block
                 dict(envelope["packet"], schema=d.SCHEMA_V3),
                 dict(envelope["packet"], schema="ipr-shared-daily-machine-output/unknown"),
                 dict(envelope["packet"], collection={}, extra=1,
                      schema="ipr-shared-daily-machine-output/2")]
        for packet in cases:
            with self.subTest(schema=packet["schema"], keys=sorted(packet)):
                with self.assertRaisesRegex(d.IntakeHold, "daily_envelope_source_mismatch"):
                    d.admit(conn, signed(packet), family="ph_afp_articles", policy=p, key=self.KEY)

    def test_exact_original_component_admission_replay_and_withdrawal(self):
        import hmac
        from core import daily_record_originals as original
        from migrations.versions import m0025_daily_record_originals as migration

        conn, p, _ = self._admission_fixture()
        self.addCleanup(conn.close)
        migration.up(conn)
        item = record()
        prose = item["body"]
        item["body"] += "\n\nPhotos by Synthetic Credit"
        item["content_sha256"] = original.text_hash(item["body"])
        state, _ = d.process([item], {}, family=original.AFP, policy=p,
                             analyzer_factory=fake_analyzer)
        pins = {original.AFP: {item["source_identity"]: {
            **{k: item[k] for k in original.VERSION_FIELDS},
            "title_sha256": original.text_hash(item["title"]),
            "public_text_sha256": original.text_hash(prose),
        }}}

        def admit(envelope):
            return d.admit(conn, envelope, family=original.AFP, policy=p, key=self.KEY)

        def sign(record):
            return d.sign_outputs(state, family=original.AFP, policy=p, key=self.KEY,
                                  collection=self._facts(), verified_records=[record])

        with patch.object(original, "load_pins", return_value=pins):
            for edit in ({"official_republisher": "other"}, {"official_issuer": "ph_nsc"},
                         {"capture_sha256": "0" * 64}, {"body": "Third-party text"}):
                self.assertEqual(sign({**item, **edit})["packet"]["schema"], d.SCHEMA_V2)
            good = sign(item)
            self.assertEqual(good["packet"]["schema"], d.SCHEMA_V3)
            component, = good["packet"]["originals"]
            self.assertEqual(component["text_original"], prose)
            packet = copy.deepcopy(good["packet"])
            packet["originals"][0]["text_original"] = "Replacement text"
            wrong_mac = hmac.new(self.KEY.encode(), d.DOMAIN_V2 + d.canonical(packet),
                                 hashlib.sha256).hexdigest()
            with self.assertRaisesRegex(d.IntakeHold, "daily_envelope_mac_invalid"):
                admit({"packet": packet, "mac": wrong_mac})
            mac = hmac.new(self.KEY.encode(), d.DOMAIN_V3 + d.canonical(packet),
                           hashlib.sha256).hexdigest()
            bad_version = admit({"packet": packet, "mac": mac})
            self.assertEqual((bad_version["originals_admitted"], bad_version["originals_unchanged"]),
                             (0, 0))
            self.assertIn("daily_original_version_or_policy_held", bad_version["holds"])
            first = admit(good)
            self.assertEqual((first["originals_admitted"], first["originals_unchanged"]), (1, 0))
            # The signer re-sends the pinned component each run: unchanged, not held.
            replay = admit(good)
            self.assertEqual((replay["originals_admitted"], replay["originals_unchanged"]), (0, 1))
            self.assertNotIn("daily_original_version_or_policy_held", replay["holds"])
        with patch.object(original, "load_pins", return_value={}):
            unpinned = admit(good)
            self.assertEqual((unpinned["originals_admitted"], unpinned["originals_unchanged"]), (0, 0))
            self.assertIn("daily_original_version_or_policy_held", unpinned["holds"])
            self.assertIsNone(original.stored_component(conn, original.AFP, item["source_identity"]))
            self.assertIsNotNone(original.released_parent(conn, original.AFP, item["source_identity"]))

    def test_a_malformed_collection_block_still_admits_and_is_reported_not_attested(self):
        for block in ({"schema": "junk"}, None, "text", [], dict(self._facts(), error_detail="leak")):
            with self.subTest(block=block):
                conn, p, envelope = self._admission_fixture()
                v2 = self._v2(envelope, block)
                self.assertEqual(d.admit(conn, v2, family="ph_afp_articles", policy=p, key=self.KEY),
                                 {"admitted": 1, "holds": []})
                self.assertEqual(d.collection_facts(v2["packet"]),
                                 {"attested": False, "reason": "collection_attestation_invalid"})
                conn.close()

    def test_collection_facts_is_none_for_schema_one_and_the_block_for_valid_two(self):
        _, _, envelope = self._admission_fixture()
        self.assertIsNone(d.collection_facts(envelope["packet"]))
        good = self._facts()
        self.assertEqual(d.collection_facts(self._v2(envelope, good)["packet"]), good)
        other = dict(good, family="ph_nsc_official_statements")
        self.assertFalse(d.collection_facts(self._v2(envelope, other)["packet"])["attested"])

    def test_pipeline_reports_a_replayed_original_as_unchanged(self):
        import os
        import pipeline
        receipt = {"records": 11, "admitted": 1, "holds": [], "collection": None,
                   "originals_admitted": 0, "originals_unchanged": 1}
        with tempfile.TemporaryDirectory() as tmp, \
                patch.dict(os.environ, {"IPR_DAILY_INTAKE_DIR": tmp}), \
                self.assertLogs("pipeline", "INFO") as logs:
            pipeline._daily_admission("ph_afp_articles", intake=lambda *a: receipt).admit("1-1")
        self.assertIn("INFO:pipeline:ph_afp_articles: 0 original components admitted, 1 unchanged",
                      logs.output)

    def test_intake_family_adds_collection_to_its_receipt(self):
        from processing.daily_runner import intake_family
        conn, p, envelope = self._admission_fixture()
        conn.close()
        for label, env, expected in (("v1", envelope, None),
                                     ("v2", self._v2(envelope, self._facts()), self._facts())):
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "ph_afp_articles.json").write_text(json.dumps(env))
                with patch("processing.daily_runner.admit",
                           return_value={"admitted": 1, "holds": []}) as call, \
                        patch.dict("os.environ", {"DAILY_PH_AFP_ARTICLES_KEY": self.KEY}):
                    receipt = intake_family(Path(tmp) / "s.db", tmp, "ph_afp_articles", policy=p)
                self.assertEqual(receipt, {"records": 1, "admitted": 1, "holds": [],
                                           "collection": expected})
                self.assertTrue(call.called)

    def test_intake_family_raises_on_bad_envelope_and_is_silent_when_absent(self):
        # Family failures are isolated by the pipeline's governed dispatch, which
        # records the raised hold as that source's row; nothing here swallows it.
        from processing.daily_runner import intake_family
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "ph_nsc_official_statements.json").write_text('{"packet":null,"mac":"bad"}')
            with self.assertRaises(d.IntakeHold):
                intake_family(Path(tmp) / "scratch.db", tmp, "ph_nsc_official_statements")
            self.assertIsNone(intake_family(Path(tmp) / "scratch.db", tmp, "ph_afp_articles"))
            with self.assertRaisesRegex(d.IntakeHold, "daily_source_family_invalid"):
                intake_family(Path(tmp) / "scratch.db", tmp, "not_a_family")

    def test_disabled_fetch_never_calls_private_api(self):
        from scripts.fetch_daily_machine_outputs import main
        with patch.dict("os.environ", {"IPR_PRIVATE_DAILY_ENABLED": "false"}), patch("subprocess.run") as call:
            main()
        call.assert_not_called()

    def test_machine_record_uses_existing_template_without_publisher_originals(self):
        # Exercises the production machine partial without a DB or paid call.
        from jinja2 import Environment, FileSystemLoader, select_autoescape
        env = Environment(loader=FileSystemLoader(d.ROOT / "site/preview/templates"),
                          autoescape=select_autoescape(['html']))
        # The full shared template has registered filters; reuse the real env
        # created by build in the production compatibility suite. Here the
        # included machine projection alone proves the non-disclosure surface.
        html = env.get_template('_machine_explanation.html').render(record=dict(
            source_label='AFP', source_identity='afp:1', summary=reading()['summary_english'],
            model_flagged=False, publisher='ph_afp', published_date='2026-10-19',
            url=record()['canonical_official_url'], source_git_commit='c'*40,
            content_sha256=record()['content_sha256'], source_run='123-1',
            model_id='synthetic-model', prompt_version='ph-relevance-v1+ph-analysis-v10'))
        self.assertIn('Machine summary', html)
        self.assertNotIn(record()['body'], html)
        self.assertNotIn(record()['title'], html)
        self.assertIn('No translation was needed', html)

    def test_flagged_record_states_the_flag_without_the_models_own_words(self):
        # The flag's sentence is the model talking to the pipeline: it can cite
        # an internal passage number or doubt a date it could not check. The
        # reader is told that the flag exists, never shown that sentence.
        from jinja2 import Environment, FileSystemLoader, select_autoescape
        templates = d.ROOT / "site/preview/templates"
        env = Environment(loader=FileSystemLoader(templates),
                          autoescape=select_autoescape(['html']))
        env.filters["reader_date"] = str
        fix = dict(date="2026-12-14", notice="Synthetic notice.", superseded_summary_sha256="d" * 64)
        for reason in ("AFP reports a planned exercise (P7).",
                       "AFP gives 23 October 2026, a future date that needs verification."):
            for correction in (None, fix):
                with self.subTest(reason=reason, corrected=correction is not None):
                    html = env.get_template('_machine_explanation.html').render(record=dict(
                        source_label='AFP', source_identity='afp:1',
                        summary=reading()['summary_english'], model_flagged=True,
                        flag_reason=reason, publisher='ph_afp', correction=correction,
                        published_date='2026-10-19', url=record()['canonical_official_url']))
                    self.assertIn('odel-flagged for closer reading. A software triage cue',
                                  " ".join(html.split()))
                    self.assertNotIn("Not model-flagged", html)
                    self.assertNotIn(reason, html)
                    self.assertNotIn("P7", html)
        for path in sorted(templates.rglob("*.html")):
            self.assertNotIn("flag_reason", path.read_text(encoding="utf-8"), path.name)


from tests.test_reconcile import ReconcileCase, migrate


class MachineRecordReconciliation(ReconcileCase):
    """A concurrent main update must preserve the local Daily publication."""

    def setUp(self):
        super().setUp()
        self.p = policy()
        state, _ = d.process([record()], {}, family="ph_afp_articles", policy=self.p,
                             analyzer_factory=fake_analyzer)
        self.key = "synthetic-reconcile-key-" * 3
        self.envelope = d.sign_outputs(state, family="ph_afp_articles", policy=self.p, key=self.key)
        for path in (self.origin, self.local):
            migrate(path)
            with sqlite3.connect(str(path)) as conn:
                r = record()
                conn.execute("INSERT INTO regional_official_source_links VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                    r["source_family"], r["source_identity"], "philippines", r["canonical_official_url"],
                    r["publisher_posted_date"], "ph_afp", "ph_afp", None, "c"*40, "a"*64,
                    "123-1", "official_link_only", "d"*64, "2026-10-19T00:00:00Z"))
            conn.close()  # immutable reconciliation inputs must include committed WAL data
        with sqlite3.connect(str(self.local)) as conn:
            d.admit(conn, self.envelope, family="ph_afp_articles", policy=self.p, key=self.key)
        conn.close()

    def test_local_output_survives_main_reconciliation_and_replay(self):
        out, _, problems = self.run_reconcile()
        self.assertEqual(problems, [])
        with sqlite3.connect(str(out)) as conn:
            self.assertEqual(conn.execute("SELECT summary FROM daily_machine_records").fetchone()[0],
                             reading()["summary_english"])
            self.assertEqual(d.admit(conn, self.envelope, family="ph_afp_articles", policy=self.p,
                                     key=self.key)["admitted"], 0)

    def test_a_conflicting_released_version_is_named_and_mains_stays(self):
        with sqlite3.connect(str(self.origin)) as conn:
            d.admit(conn, self.envelope, family="ph_afp_articles", policy=self.p, key=self.key)
            conn.execute("UPDATE daily_machine_records SET summary='Conflicting synthetic machine record'")
        conn.close()  # checkpoint the immutable merge input, including its WAL
        out, report, problems = self.run_reconcile()
        self.assertEqual(problems, [])
        self.assertEqual(len(report["both_changed"]), 1)
        self.assertIn("summary", report["both_changed"][0])
        with sqlite3.connect(str(out)) as conn:
            self.assertEqual(conn.execute("SELECT summary FROM daily_machine_records").fetchone()[0],
                             "Conflicting synthetic machine record")


if __name__ == "__main__":
    unittest.main()
