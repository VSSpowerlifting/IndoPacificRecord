"""China-desk summaries attribute territorial terms for disputed features.

Synthetic sentences only. See analysis/attribution.py and
analysis.prompts.build_summary_messages.
"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import analysis.analyzer as engine  # noqa: E402
from analysis import prompts  # noqa: E402
from analysis.attribution import sentences, unattributed_sentences  # noqa: E402
from tests.test_llm_usage_telemetry import (  # noqa: E402
    FakeClient, analyzer_for, text_response, usage)


class SummaryPrompt(unittest.TestCase):
    def setUp(self):
        self.text = prompts.build_summary_messages("T", "B")[0]["content"]

    def test_territorial_terms_must_be_attributed_in_the_same_clause(self):
        self.assertIn("territorial, sovereignty or legality term for a disputed feature", self.text)
        self.assertIn("in the same clause, including in the first sentence", self.text)

    def test_no_unprinted_chinese_characters(self):
        self.assertIn("no Chinese characters that the article below does not print", self.text)

    def test_prompt_version_marks_the_change(self):
        self.assertEqual(prompts.PROMPT_VERSION, "v2")


class UnattributedSentences(unittest.TestCase):
    HELD = (
        "A port call preceded drills in the territorial waters of Huangyan Dao.",
        "Naval units patrolled the territorial waters of Huangyan Dao on Monday.",
        "The PLA expelled a vessel from the territorial waters of Huangyan Dao.",
        "A coast guard group sailed through the territorial sea around Diaoyu Dao.",
        "Aircraft approached China's Nansha Islands, and crews drove them away.",
        "A frigate drilled near China’s Ren'ai Jiao on Tuesday.",
        "Units flew over the territorial airspace of Scarborough Shoal.",
        # Wrong-attribution neighbours: a reporting word is present but does
        # not govern the territorial wording.
        "Units patrolled the territorial waters of Huangyan Dao, and the "
        "statement notes continuous patrols.",
        "Units patrolled the territorial waters of Huangyan Dao, which the "
        "command said had continued all month.",
        "The drill was announced on Monday; ships then held the territorial "
        "sea around Huangyan Dao.",
        "The command said the drill had ended, and cutters stayed in the "
        "territorial waters of Huangyan Dao.",
        "Patrols over the territorial waters of Huangyan Dao respond to what "
        "Beijing terms provocations.",
        "The patrol reinforces its claims in the territorial sea of the Xisha Islands.",
        "Following the Philippines' declared baselines, PLA Southern Theater Command "
        "forces patrolled the territorial waters of Huangyan Dao on August 1.",
        "After Manila announced new baselines, naval and air units patrolled the "
        "territorial sea of Huangyan Dao.",
        "After Manila announced new baselines, naval, air, and coast guard units "
        "patrolled the territorial sea of Huangyan Dao.",
        "Hours after the Philippines protested, cutters sailed into the territorial "
        "waters of Diaoyu Dao.",
        "On Monday, after Manila announced new baselines, cutters patrolled the "
        "territorial waters of Huangyan Dao.",
        "Rejecting what it called provocations, the PLA patrolled the territorial "
        "waters of Huangyan Dao.",
        "The PLA, which protested the transit, patrolled the territorial waters of "
        "Huangyan Dao.",
        "In what the PLA said was a routine drill, cutters patrolled the territorial "
        "waters of Huangyan Dao.",
        "The command said the drill had ended — cutters stayed in the territorial "
        "waters of Huangyan Dao.",
        "The drill, officials said, and cutters held the territorial waters of Huangyan "
        "Dao.",
        # No listed feature, other formulas, and verbs that report an act.
        "A US destroyer illegally intruded into China's territorial waters in the "
        "South China Sea.",
        "Cutters patrolled the territorial waters of Zhongjian Dao.",
        "Boats entered the territorial waters of Niu'e Jiao.",
        "A patrol sailed the territorial sea of Huangwei Yu.",
        "China has indisputable sovereignty over the Nansha Islands.",
        "A patrol safeguarded China's territorial sovereignty over Huangyan Dao.",
        "Cutters patrolled China's waters off Diaoyu Dao.",
        "The group entered Chinese airspace over the East China Sea.",
        "An aircraft approached China's territorial sea baseline near the Xisha "
        "Islands.",
        "Three cutters asserted control over the territorial waters of Huangyan "
        "Dao.",
        "The navy declared a successful patrol of the territorial waters of "
        "Huangyan Dao.",
        "The patrol showed that Huangyan Dao is China's inherent territory.",
        "The mission ensured that China's territorial sovereignty over Diaoyu Dao "
        "was protected.",
        # "so-called" covers only the words right after it.
        "The PLA drove away a US destroyer conducting so-called freedom of navigation "
        "in China's territorial waters off the Xisha Islands.",
        "A cutter operated in the territorial waters of the Zhongsha Islands.",
        "The destroyer intruded illegally into waters near the Dongsha Islands.",
        "Huangyan Dao belongs to China.",
        "Huangyan Dao is an inherent part of China.",
        "The patrol entered China's sovereign waters near Huangyan Dao.",
    )
    PASSED = (
        "The patrol took place in China's so-called territorial waters near the "
        "Xisha Islands.",
        "The vessel entered the territorial waters of Huangyan Dao, the coast guard "
        "said in a statement.",
        "The patrol underscores Beijing's claim that Huangyan Dao is China's "
        "territory.",
        "Both services patrolled what they call the territorial waters of Huangyan Dao.",
        "Officials say cutters patrolled the territorial waters of Huangyan Dao.",
        "The spokesperson said the vessel entered the territorial waters of Huangyan Dao.",
        "The PLA said it expelled a vessel from the territorial waters of Huangyan Dao.",
        "A spokesperson, stating that the aircraft had entered Chinese "
        "territorial airspace over Huangyan Dao, gave no time.",
        "According to Senior Col. Li, cutters patrolled the territorial sea of Diaoyu Dao.",
        "Cutters patrolled what China calls the territorial waters of Huangyan Dao.",
        "Cutters patrolled China's claimed territorial waters off Huangyan Dao.",
        "Cutters patrolled 'territorial waters' around Huangyan Dao.",
        "Cutters patrolled the “territorial sea” of the Diaoyu Islands.",
        "Cutters patrolled the so-called territorial waters of Huangyan Dao.",
        "Cutters patrolled the territorial waters of Huangyan Dao, the coast guard said.",
        "Cutters patrolled the territorial waters of Huangyan Dao, according to the command.",
        "Cutters entered the territorial sea around the Diaoyu Islands that Beijing claims.",
        "A boat entered waters around the Diaoyu Islands that Beijing claims as territorial.",
        "A brigade rehearsed interception in the territorial waters off Hainan.",
        "Coast guard crews inspected fishing boats in Fujian's territorial sea.",
        "Cutters patrolled the waters around Huangyan Dao.",
        # A bare "territorial waters" is not tied to the place named before it.
        "Cutters patrolled Huangyan Dao. Crews also trained in territorial waters.",
        "The PLA Southern Theater Command said its naval, air, and coast guard forces "
        "patrolled the territorial waters of Huangyan Dao.",
        "The command said its forces — including two frigates — patrolled the "
        "territorial waters of Huangyan Dao.",
        "The China Coast Guard said it tracked, warned, and expelled a vessel from the "
        "territorial waters of Huangyan Dao.",
        "The China Coast Guard reported patrolling the territorial waters of Huangyan "
        "Dao.",
        "The PLA reports that cutters patrolled the territorial waters of Huangyan Dao.",
        "After Manila announced new baselines, the command said its cutters patrolled "
        "the territorial waters of Huangyan Dao.",
        "As the command said, cutters patrolled the territorial waters of Huangyan Dao.",
        "Cutters, as the command stated, patrolled the territorial waters of Huangyan "
        "Dao.",
        "The command said, after Manila protested, that cutters patrolled the "
        "territorial waters of Huangyan Dao.",
        "In a statement, the command said cutters patrolled the territorial waters of "
        "Huangyan Dao.",
        "The ministry asserted China's indisputable sovereignty over the Nansha "
        "Islands.",
        "The spokesperson declared Huangyan Dao to be China's inherent territory.",
        "The spokesperson vowed to defend China's territorial sovereignty over "
        "Huangyan Dao.",
        "The spokesperson urged Manila to respect China's territorial sovereignty "
        "over Ren'ai Jiao.",
        "The tribunal ruled that Mischief Reef has no territorial sea.",
        "Mischief Reef has no territorial sea.",
        "China's Mischief Reef runway handled a transport flight.",
        "China published territorial sea baselines around Huangyan Dao.",
        "The two sides discussed cooperation in the South China Sea.",
        "Japan's coast guard said the vessels left Japan's territorial waters near "
        "the Senkaku Islands.",
    )

    def test_unattributed_claims_are_found(self):
        for text in self.HELD:
            with self.subTest(text=text):
                self.assertEqual(unattributed_sentences(text), [text])

    def test_attributed_and_unrelated_sentences_pass(self):
        for text in self.PASSED:
            with self.subTest(text=text):
                self.assertEqual(unattributed_sentences(text), [])

    def test_reported_speech_verbs_attribute(self):
        for verb in ("reiterated", "argued", "argues", "maintained", "emphasized",
                     "emphasised", "reaffirmed", "added", "pointed out", "told reporters",
                     "contended", "asserted", "declared", "explained", "repeated"):
            text = f"The spokesperson {verb} that Huangyan Dao is China's inherent territory."
            with self.subTest(verb=verb):
                self.assertEqual(unattributed_sentences(text), [])

    def test_later_sentences_are_checked_too(self):
        second = "The patrol normalises control of the territorial sea of the Xisha Islands."
        self.assertEqual(unattributed_sentences(
            "The command said it held a drill. " + second), [second])

    def test_the_sentence_after_a_named_place_is_read_for_chinese_waters(self):
        first = "A US destroyer sailed near the Xisha Islands. "
        claim = "The PLA drove it out of China's territorial waters."
        self.assertEqual(unattributed_sentences(first + claim), [claim])
        for text in (first + "The PLA said it drove the ship out of China's territorial "
                     "waters.",
                     first + "It then left the area. " + claim,
                     first + "The account builds a record of Chinese jurisdiction."):
            with self.subTest(text=text):
                self.assertEqual(unattributed_sentences(text), [])

    def test_ranks_and_initials_do_not_split_a_sentence(self):
        text = "Sr. Col. Li of the U.S. desk spoke. It ended."
        self.assertEqual(sentences(text), ["Sr. Col. Li of the U.S. desk spoke.", "It ended."])


BAD = "Naval units patrolled the territorial waters of Huangyan Dao on Monday."
GOOD = "The command said units patrolled the territorial waters of Huangyan Dao."


def reply(summary):
    return text_response(json.dumps({"summary": summary}), usage(i=100, o=10))


class SummaryRetry(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.multiple(engine, SUMMARY_MODEL="", FALLBACK_MODEL="",
                                    MODEL_FIDELITY_CANDIDATE_ENABLED=False)
        patch.start()
        self.addCleanup(patch.stop)

    def row(self, analyzer):
        (row,) = analyzer.usage.rows()
        return row

    def test_attributed_summary_takes_one_call(self):
        client = FakeClient(creates=[reply(GOOD)])
        a = analyzer_for(client)
        self.assertEqual(a.summarize("Title", "Body."), GOOD)
        self.assertEqual(len(client.create_kwargs), 1)

    def test_one_retry_names_the_failed_sentence_and_is_counted(self):
        client = FakeClient(creates=[reply(BAD), reply(GOOD)])
        a = analyzer_for(client)
        self.assertEqual(a.summarize("Title", "Body."), GOOD)
        first, second = client.create_kwargs
        self.assertEqual(second["messages"][0], first["messages"][0])
        self.assertEqual(second["messages"][1]["role"], "assistant")
        self.assertIn(BAD, second["messages"][2]["content"])
        for key in ("model", "max_tokens", "system", "temperature"):
            self.assertEqual(second.get(key), first.get(key))
        row = self.row(a)
        self.assertEqual((row["task"], row["calls"], row["failed_calls"],
                          row["succeeded_calls"]), ("summary", 2, 1, 1))
        self.assertEqual((row["input_tokens"], row["output_tokens"]), (200, 20))

    def test_second_failure_holds_after_exactly_two_calls(self):
        client = FakeClient(creates=[reply(BAD), reply(BAD), reply(GOOD)])
        a = analyzer_for(client)
        with self.assertRaisesRegex(engine.AnalysisError, "without attribution") as caught:
            a.summarize("Title", "Body.")
        self.assertNotIn("Huangyan", str(caught.exception))
        self.assertEqual(len(client.create_kwargs), 2)
        row = self.row(a)
        self.assertEqual((row["calls"], row["failed_calls"], row["succeeded_calls"]), (2, 2, 0))

    def test_a_hold_does_not_spend_the_fallback_model(self):
        client = FakeClient(creates=[reply(BAD), reply(BAD), reply(GOOD)])
        with mock.patch.object(engine, "FALLBACK_MODEL", "claude-fallback"):
            with self.assertRaises(engine.AttributionHold):
                analyzer_for(client).summarize("Title", "Body.")
        self.assertEqual(len(client.create_kwargs), 2)

    def test_an_unusable_retry_holds(self):
        client = FakeClient(creates=[reply(BAD), reply("  ")])
        with self.assertRaisesRegex(engine.AttributionHold, "retry was unusable"):
            analyzer_for(client).summarize("Title", "Body.")
        self.assertEqual(len(client.create_kwargs), 2)

    def test_a_retry_that_is_not_an_object_holds(self):
        for value in ("[1, 2]", '"text"', "null"):
            with self.subTest(value=value):
                client = FakeClient(creates=[reply(BAD), text_response(value, usage(100, 20))])
                with self.assertRaisesRegex(engine.AttributionHold, "retry was unusable"):
                    analyzer_for(client).summarize("Title", "Body.")

    def test_an_unusable_retry_does_not_spend_the_fallback_model(self):
        client = FakeClient(creates=[reply(BAD), reply("  "), reply(GOOD)])
        with mock.patch.object(engine, "FALLBACK_MODEL", "claude-fallback"):
            with self.assertRaises(engine.AttributionHold):
                analyzer_for(client).summarize("Title", "Body.")
        self.assertEqual(len(client.create_kwargs), 2)


if __name__ == "__main__":
    unittest.main()
