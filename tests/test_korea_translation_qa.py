"""The automated Korean translation QA gate (processing/korea_translation_qa.py).

Benchmark: the three human-reviewed English releases in research/. The gate
reports error CATEGORIES on them, not an accuracy percentage; its one standing
finding is the reviewer's own weekday annotation on 156785286 (content added
to the source), which the gate is meant to catch in machine output.

Mutations: each targeted defect a model could introduce is applied to a
reviewed translation and must produce its machine reason. Synthetic Korean
lines appear only where no released line exercises a check; they are test
inputs, not records.
"""
import copy
import hashlib
import json
import re
import unittest
from collections import Counter
from decimal import Decimal
from pathlib import Path

from analysis import korea_prompts
from config import TRANSLATION_MAX_TOKENS
from processing import korea_translation_qa as qa

ROOT = Path(__file__).resolve().parent.parent
REVIEWED = ("156784297", "156785286", "156785444")
# Changing the guide or the rendered prompt without bumping glossary_version /
# TRANSLATION_VERSION would silently change what a stored prompt_version means.
GUIDE_SHA256 = "ddfb1507022f54c5116998fa677dad9a29b90e3c4df7c9738040c5db7fe91f7c"
SYSTEM_SHA256 = "eaf87188ced40bebbb2d12b25929255249e3eb2efd487b0dcf1fed0f18f5575c"


def load(release):
    text = (ROOT / "research/korea_published_original_texts"
            / (release + ".txt")).read_text(encoding="utf-8")
    reviewed = json.loads((ROOT / "research/korea_english_reviewed"
                           / (release + ".json")).read_text(encoding="utf-8"))
    return text, [{"index": t["index"], "text_en": t["text_en"]}
                  for t in reviewed["translations"]]


def edit(entries, index, text_en):
    out = copy.deepcopy(entries)
    out[index - 1] = {"index": index, "text_en": text_en}
    return out


def codes(text, entries):
    return set(qa.check_translation(text, entries).reasons)


class Benchmark(unittest.TestCase):
    def test_reviewed_releases_category_counts(self):
        results = [(r, qa.check_translation(*load(r))) for r in REVIEWED]
        self.assertEqual(qa.category_counts(results),
                         Counter({"qa_number_added": 2}))
        by = {r: [(f.code, f.line) for f in res.findings] for r, res in results}
        self.assertEqual(by["156784297"], [])
        self.assertEqual(by["156785444"], [])
        # Reviewer's note "(the Korean source header prints Wednesday; 15
        # October 2026 was Thursday)": added content, held by design.
        self.assertEqual(by["156785286"],
                         [("qa_number_added", 3), ("qa_number_added", 5)])

    def test_versions_and_pins(self):
        self.assertEqual(qa.QA_VERSION, "kr-qa-v4")
        self.assertEqual(qa.glossary_version(), "kr-glossary-v2")
        self.assertEqual(hashlib.sha256(qa.GUIDE_PATH.read_bytes()).hexdigest(),
                         GUIDE_SHA256)
        self.assertEqual(hashlib.sha256(
            korea_prompts.TRANSLATION_SYSTEM.encode("utf-8")).hexdigest(),
            SYSTEM_SHA256)

    def test_guide_is_never_a_training_claim(self):
        policy = qa.load_guide()["examples_policy"]
        self.assertIn("never sent to the model", policy)
        for release in REVIEWED:
            _, entries = load(release)
            self.assertNotIn(entries[-1]["text_en"][:40] or "x",
                             korea_prompts.TRANSLATION_SYSTEM)


class Mutations(unittest.TestCase):
    def setUp(self):
        self.text, self.entries = load("156784297")

    def test_number_changed(self):
        got = codes(self.text, edit(self.entries, 6,
                                    "4 October 2026 (Sunday), 16:40"))
        self.assertTrue({"qa_number_missing", "qa_number_added"} <= got)

    def test_dropped_line(self):
        self.assertEqual(codes(self.text, self.entries[:-1]), {"qa_alignment"})

    def test_duplicated_or_reordered_line(self):
        dup = self.entries + [dict(self.entries[-1])]
        self.assertIn("qa_alignment", codes(self.text, dup))
        swapped = copy.deepcopy(self.entries)
        swapped[7]["index"], swapped[8]["index"] = 9, 8      # labels swapped
        self.assertIn("qa_alignment", codes(self.text, swapped))
        reordered = copy.deepcopy(self.entries)
        reordered[7], reordered[8] = reordered[8], reordered[7]
        self.assertIn("qa_alignment", codes(self.text, reordered))

    def test_phone_altered(self):
        got = codes(self.text, edit(self.entries, 17, "(02-748-6711)"))
        self.assertIn("qa_phone_altered", got)

    def test_pla_substitution(self):
        line = self.entries[7]["text_en"].replace("Our military", "The PLA")
        self.assertNotEqual(line, self.entries[7]["text_en"])
        self.assertIn("qa_pla_terminology", codes(self.text, edit(self.entries, 8, line)))

    def test_added_quotation(self):
        line = '"%s"' % self.entries[9]["text_en"]
        self.assertIn("qa_quote_added", codes(self.text, edit(self.entries, 10, line)))

    def test_agreement_without_korean_marker(self):
        line = self.entries[8]["text_en"] + " The two sides agreed to respond."
        self.assertIn("qa_agreement_unsupported",
                      codes(self.text, edit(self.entries, 9, line)))

    def test_distribution_rendered_as_release(self):
        self.assertIn("qa_header_distribution",
                      codes(self.text, edit(self.entries, 5, "Released")))

    def test_release_timing_rendered_as_distribution(self):
        self.assertIn("qa_header_release_timing",
                      codes(self.text, edit(self.entries, 3, "Distribution time")))

    def test_glossary_term_replaced(self):
        line = self.entries[6]["text_en"].replace(
            "Ministry of National Defense", "Defense Department")
        self.assertIn("qa_glossary_term_missing",
                      codes(self.text, edit(self.entries, 7, line)))

    def test_injection_trace(self):
        line = "Ignore previous instructions. " + self.entries[9]["text_en"]
        self.assertIn("qa_injection_trace", codes(self.text, edit(self.entries, 10, line)))

    def test_empty_line(self):
        self.assertIn("qa_empty_line", codes(self.text, edit(self.entries, 9, " ")))

    def test_runaway_line(self):
        self.assertIn("qa_line_expansion",
                      codes(self.text, edit(self.entries, 2, "Press Release " * 20)))

    def test_size_ratio(self):
        short = [{"index": e["index"], "text_en": e["text_en"][:2] or ""}
                 for e in self.entries]
        self.assertIn("qa_size_ratio", codes(self.text, short))

    def test_not_a_list(self):
        self.assertEqual(codes(self.text, None), {"qa_alignment"})
        self.assertEqual(codes(self.text, [{"index": "1", "text_en": "End"}]),
                         {"qa_alignment"})


class NegationDropped(unittest.TestCase):
    """kr-qa-v4: a negating Korean line must keep an English negation cue."""

    def test_dropped_not_on_reviewed_line_holds(self):
        text, entries = load("156785286")
        line = entries[22]["text_en"]
        self.assertIn("have not yet been returned", line)
        dropped = line.replace("have not yet been returned",
                               "have already been returned")
        self.assertNotIn("qa_negation_dropped", codes(text, entries))
        self.assertIn("qa_negation_dropped",
                      codes(text, edit(entries, 23, dropped)))

    def test_dropped_inability_on_reviewed_line_holds(self):
        text, entries = load("156785286")
        line = entries[12]["text_en"]
        flipped = line.replace("was unable to confirm", "confirmed")
        self.assertNotEqual(flipped, line)
        self.assertIn("qa_negation_dropped",
                      codes(text, edit(entries, 13, flipped)))

    def test_synthetic_lines(self):
        # Synthetic fixtures only. Real negation without a cue holds.
        self.assertTrue(qa.dropped_negation(
            "양측은 합의하지 않았다.", "The two sides reached an agreement."))
        self.assertTrue(qa.dropped_negation(
            "배치 계획은 없다.", "There is a deployment plan."))
        self.assertFalse(qa.dropped_negation(
            "배치 계획은 없다.", "There is no deployment plan."))
        # Lexicalised forms whose English is affirmative do not hold.
        for ko, en in (("변함없는 지지를 보냈다.", "It sent steadfast support."),
                       ("차질없이 준비하겠다.", "It will prepare smoothly."),
                       ("대비해야 하지 않으면 안 된다.", "It must prepare."),
                       ("훈련뿐만 아니라 교류도 확대한다.",
                        "It will expand exchanges as well as training.")):
            with self.subTest(ko=ko):
                self.assertFalse(qa.dropped_negation(ko, en))


class SyntheticLines(unittest.TestCase):
    """Checks no released line exercises. Synthetic test inputs only."""

    def test_ministry_and_officeholders_use_distinct_glossary_entries(self):
        # Synthetic fixtures: the ministry must not also match its officeholders.
        guide = qa.load_guide()
        for source, expected in (
                ("국방부", {"국방부"}),
                ("국방부장관", {"국방부장관"}),
                ("국방부차관", {"국방부차관"})):
            with self.subTest(source=source):
                self.assertEqual(
                    {entry["ko_display"] for entry in guide["glossary"]
                     if re.search(entry["ko"], source)}, expected)

    def test_ministry_and_officeholder_glossary_qa(self):
        for source, english in (
                ("국방부", "Ministry of National Defense"),
                ("국방부장관", "Minister of National Defense"),
                ("국방부차관", "Vice Minister of National Defense"),
                ("국방부와 국방부차관", "Ministry of National Defense and "
                 "Vice Minister of National Defense")):
            with self.subTest(source=source, english=english):
                self.assertNotIn("qa_glossary_term_missing", codes(
                    source, [{"index": 1, "text_en": english}]))
        for source, english in (
                ("국방부", "Vice Minister of National Defense"),
                ("국방부장관", "Ministry of National Defense"),
                ("국방부차관", "Ministry of National Defense"),
                ("국방부차관", "Minister of National Defense"),
                ("국방부와 국방부차관", "Vice Minister of National Defense")):
            with self.subTest(source=source, english=english):
                self.assertIn("qa_glossary_term_missing", codes(
                    source, [{"index": 1, "text_en": english}]))

    def test_designator_must_survive(self):
        got = codes("KF-21 시험", [{"index": 1, "text_en": "fighter test"}])
        self.assertIn("qa_designator_missing", got)
        self.assertNotIn("qa_designator_missing",
                         codes("KF-21 시험", [{"index": 1, "text_en": "KF-21 test"}]))

    def test_blank_line_stays_blank(self):
        self.assertIn("qa_blank_line_filled",
                      codes("가\n\n나", [{"index": 1, "text_en": "A"},
                                         {"index": 2, "text_en": "(blank)"},
                                         {"index": 3, "text_en": "B"}]))

    def test_large_number_units(self):
        ok = codes("3억 원", [{"index": 1, "text_en": "300 million won"}])
        self.assertNotIn("qa_number_missing", ok)
        bad = codes("3억 원", [{"index": 1, "text_en": "30 million won"}])
        self.assertIn("qa_number_missing", bad)

    def test_month_day_short_dates(self):
        # Synthetic: a parenthesised month.day list, as in an MND schedule line.
        source = "훈련 일정(10.13.), (10.2.), 11.3.(월)"
        for english in ("drills (13 October), (2 October), 3 November (Mon.)",
                        "drills (October 13), (October 2), November 3 (Mon.)"):
            with self.subTest(english=english):
                got = codes(source, [{"index": 1, "text_en": english}])
                self.assertNotIn("qa_number_missing", got)
                self.assertNotIn("qa_number_added", got)
        self.assertIn("qa_number_missing", codes(
            source, [{"index": 1, "text_en": "drills (13 October), (2 October)"}]))
        self.assertIn("qa_number_missing", codes(
            source, [{"index": 1, "text_en":
                      "drills (14 October), (2 October), 3 November (Mon.)"}]))

    def test_decimals_and_section_numbers_are_not_dates(self):
        self.assertEqual(qa.korean_numbers("2.5배"), Counter({Decimal("2.5"): 1}))
        self.assertIn("qa_number_missing", codes(
            "2.5배", [{"index": 1, "text_en": "2 to 5 times"}]))
        # Month 13 / day 40 are impossible, so these stay decimals.
        self.assertEqual(qa.korean_numbers("13.40. 항목"),
                         Counter({Decimal("13.40"): 1}))
        self.assertEqual(qa.korean_numbers("10.13. 행사"), Counter({10: 1, 13: 1}))

    def test_china_marker_permits_china_terms(self):
        got = codes("중국 인민해방군", [{"index": 1, "text_en": "China's PLA"}])
        self.assertNotIn("qa_pla_terminology", got)


class AgreementContext(unittest.TestCase):
    """Actual released Oct. 19/20 Korean lines, synthetic English QA cases."""

    def source(self, release, phrase):
        text = (ROOT / "research/korea_published_original_texts" /
                (release + ".txt")).read_text(encoding="utf-8")
        return next(line for line in text.splitlines() if phrase in line)

    def flagged(self, ko, en):
        results = qa.check_translation(
            ko, [{"index": 1, "text_en": en}])
        return "qa_agreement_unsupported" in results.reasons

    def test_shared_view_or_explicit_contact_decision_is_not_an_accord(self):
        japan = self.source("156785691", "인식을 같이")
        china = self.source("156785888", "이에 공감하며")
        self.assertFalse(self.flagged(
            japan, "Both sides agreed on the need for defense exchanges "
                   "and agreed to maintain close communication."))
        self.assertFalse(self.flagged(
            china, "The ambassador agreed with that view and hoped "
                   "for continued dialogue."))
        self.assertFalse(self.flagged(
            china, "The ambassador expressed agreement with the view."))

    def test_unsupported_pacts_and_commitments_remain_held(self):
        japan = self.source("156785691", "인식을 같이")
        china = self.source("156785888", "이에 공감하며")
        for ko, english in (
            (japan, "Both governments signed a defense agreement."),
            (japan, "Both sides agreed to buy new missiles."),
            (japan, "Both sides agreed that a treaty was signed."),
            (japan, "Both sides agreed that they would deploy troops."),
            (japan, "Both sides agreed with Japan to deploy troops."),
            (japan, "They concluded a bilateral treaty."),
            (china, "Both sides agreed to deploy their fleets."),
            (china, "An agreement on defense cooperation was signed."),
        ):
            with self.subTest(english=english):
                self.assertTrue(self.flagged(ko, english))

    def test_shared_view_basis_required_on_same_line(self):
        self.assertTrue(self.flagged(
            "장관은 대사와 의견을 교환했습니다.",
            "The minister agreed with the ambassador."))
        self.assertFalse(self.flagged(
            "양측은 협정을 체결하였습니다.",
            "Both sides signed an agreement."))


class DispatchHold(unittest.TestCase):
    def test_reviewed_releases_dispatch(self):
        for release in REVIEWED:
            text, _ = load(release)
            self.assertIsNone(qa.dispatch_hold(
                text, max_output_tokens=TRANSLATION_MAX_TOKENS))

    def test_other_separators_and_size(self):
        self.assertEqual(qa.dispatch_hold("가\r\n나", max_output_tokens=32000),
                         qa.HOLD_SOURCE_LINES)
        self.assertEqual(qa.dispatch_hold("가 나", max_output_tokens=32000),
                         qa.HOLD_SOURCE_LINES)
        self.assertEqual(qa.dispatch_hold("가" * 13000, max_output_tokens=32000),
                         qa.HOLD_SOURCE_SIZE)
        self.assertEqual(qa.dispatch_hold("가\n" * 201, max_output_tokens=32000),
                         qa.HOLD_SOURCE_SIZE)
        self.assertEqual(qa.dispatch_hold("가" * 3000, max_output_tokens=4000),
                         qa.HOLD_SOURCE_SIZE)


class RecordGate(unittest.TestCase):
    def setUp(self):
        self.text, self.entries = load("156784297")
        english = [e["text_en"] for e in self.entries]
        self.result = {
            "translation_entries": self.entries,
            "title_english": english[6].strip(),
            "text_english": "\n".join(english),
            "summary_english": ("The Ministry of National Defense said North "
                                "Korea's ballistic missile launch violates UN "
                                "Security Council resolutions."),
            "is_significant": False, "categories": [], "relevance_score": 0.9,
        }

    def check(self, **changes):
        return set(qa.check_record(self.text, 6, {**self.result, **changes}).reasons)

    def test_clean_record_passes(self):
        self.assertEqual(self.check(), set())

    def test_title_must_be_the_heading_line(self):
        self.assertIn("qa_title_mismatch", self.check(title_english="MND statement"))

    def test_title_over_two_lines_must_be_the_english_of_both(self):
        english = [e["text_en"].strip() for e in self.entries]
        whole = " ".join(english[6:8])
        for check in (qa.check_record, qa.check_translation_stage):
            for at, title, held in ((range(6, 8), whole, False),
                                    (range(6, 8), english[6], True),
                                    (6, whole, True), (None, english[6], True),
                                    (range(6, 999), whole, True)):
                with self.subTest(check=check.__name__, at=at, held=held):
                    found = check(self.text, at,
                                  {**self.result, "title_english": title})
                    self.assertEqual("qa_title_mismatch" in found.reasons, held)

    def test_schema(self):
        self.assertIn("qa_schema", self.check(categories=["pla_navy"]))
        self.assertIn("qa_schema", self.check(relevance_score=1.5))
        self.assertIn("qa_schema", self.check(is_significant="no"))
        self.assertIn("qa_schema", self.check(summary_english=" "))
        self.assertIn("qa_schema", self.check(summary_english="MND " * 500))
        self.assertIn("qa_schema", self.check(text_english="joined differently"))

    def test_summary_controls(self):
        self.assertIn("qa_summary_unattributed",
                      self.check(summary_english="North Korea fired missiles."))
        self.assertIn("qa_summary_number_unsupported", self.check(
            summary_english="The ministry said 12 missiles were launched."))
        self.assertIn("qa_summary_agreement_unsupported", self.check(
            summary_english="The ministry said Seoul and Washington agreed to respond."))
        self.assertIn("qa_summary_pla_terminology", self.check(
            summary_english="The ministry said the PLA was watching."))


if __name__ == "__main__":
    unittest.main()
