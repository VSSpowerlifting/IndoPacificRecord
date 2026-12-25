"""A cut passage keeps the listed qualifiers of its whole sentence.

A sentence longer than one passage, wrapped onto the next line, or broken at a
false full stop is cited in pieces. The last check reads the whole sentence.
It is a word list, not a reading of meaning. Synthetic text only.
"""
import unittest

from analysis.philippines_prompts import cut_sentence, evidence_passages
from processing import claim_grounding as cg
from processing import daily_intake as d

HOLD = "daily_modality_or_contradiction_hold"
PH = "ph_afp_articles"
CLAIM_FAMILIES = ("sg_mindef_releases", "us_uscc_press_en", "jp_jcg_press_en")
OTHER = "The Fixture Center hosted observers from partner units."
FILL = ("together with the observers from the partner units and the staff of the "
        "Fixture Center, the members of the Fixture Command in the northern sector "
        "of the Fixture Province, and the support elements attached to the Fixture "
        "Brigade and the Fixture Wing and the Fixture Fleet, ")
TAIL = "personnel deployed to the Fixture Area."
# The start of a sentence, which the piece holding TAIL does not reach.
HEADS = {
    "will": "The Fixture Staff said the Fixture Command will see,",
    "plans": "Under plans for the coming exercise, there are",
    "may": "The Fixture Staff said the Fixture Command may see,",
    "did not": "The Fixture Staff did not confirm that there were",
    "didn’t": "The Fixture Staff didn’t confirm that there were",
    "if": "If the Fixture President orders it, there would be",
    "according to": "According to unnamed residents, there were",
    "alleged": "A group alleged that there were",
}


def long_body(head):
    return head + " " + FILL * 2 + TAIL + "\n\n" + OTHER


def verdict(call):
    try:
        call()
    except d.IntakeHold as exc:
        return str(exc)
    return None


def philippines(body, said="AFP reports that personnel were deployed to the Fixture Area.",
                pick=-1):
    """The real quality check, citing the last (or ``pick``) "deployed" passage."""
    evidence = [text for _, text in evidence_passages(body) if "deployed" in text][pick]
    second = "AFP reports that the Fixture Center hosted observers."
    reading = {
        "passed_relevance": True, "requires_translation": False,
        "summary_english": said + " " + second,
        "facts": [{"sentence": said, "evidence": evidence},
                  {"sentence": second, "evidence": OTHER}],
        "categories": ["exercises"], "is_significant": False,
        "significance_reasoning": None, "model_id": "m",
        "prompt_version": d.source_for(PH).prompt_versions[0]}
    record = {"source_family": PH, "title": "Fixture", "body": body,
              "content_sha256": "c" * 64}
    return verdict(lambda: d.quality_check(record, reading))


def claimed(body, family, said="personnel were deployed to the Fixture Area.",
            pick=-1):
    """The real claim verifier, citing the last (or ``pick``) "deployed" passage."""
    pack = cg.build_pack(body)
    passage = [p for p in pack["passages"] if "deployed" in p["text"]][pick]

    def span(text):
        return {"span": text, "passage_id": passage["id"]}

    claim = {"status": "completed", "primary_passage_id": passage["id"],
             "actor": span("personnel"), "action": span("deployed"), "object": None,
             "date": None, "place": [span("Fixture Area")], "participants": [],
             "quantities": [], "short_names": [],
             "sentence": d.source_for(family).label + " said " + said}
    record = {"source_family": family, "title": "Fixture", "body": body,
              "content_sha256": "c" * 64, "publisher_posted_date": "2026-11-06"}
    return verdict(lambda: cg.verify_claim(claim, pack, record, d.source_for(family)))


class CutSentences(unittest.TestCase):
    def test_a_word_left_out_of_the_cited_piece_holds(self):
        for word, head in HEADS.items():
            body = long_body(head)
            piece = [t for _, t in evidence_passages(body) if "deployed" in t][-1]
            self.assertNotIn(head, piece)
            with self.subTest(word=word, path=PH):
                self.assertEqual(philippines(body), HOLD)
            for family in CLAIM_FAMILIES:
                with self.subTest(word=word, path=family):
                    self.assertEqual(claimed(body, family), HOLD)

    def test_a_wrapped_line_is_part_of_the_sentence_above(self):
        body = ("The Fixture Staff said the Fixture Command will see its\n"
                "personnel deployed to the Fixture Area.")
        for family in CLAIM_FAMILIES:
            with self.subTest(path=family):
                self.assertEqual(claimed(body, family), HOLD)

    def test_a_complete_sentence_still_passes(self):
        plain = "The Fixture Staff said personnel deployed to the Fixture Area."
        for body in (plain + "\n\n" + OTHER,
                     long_body("The Fixture Staff said there were"),
                     # The word belongs to another paragraph.
                     "The Fixture Navy will hold talks.\n\n" + plain + "\n\n" + OTHER):
            with self.subTest(path=PH, body=body[:40]):
                self.assertIsNone(philippines(body))
            for family in CLAIM_FAMILIES:
                with self.subTest(path=family, body=body[:40]):
                    self.assertIsNone(claimed(body, family))

    def test_a_line_that_ends_its_sentence_is_not_carried_on(self):
        body = ("The Fixture Navy will hold talks.\n"
                "and personnel deployed to the Fixture Area.")
        for family in CLAIM_FAMILIES:
            with self.subTest(path=family):
                self.assertIsNone(claimed(body, family))

    def test_a_sentence_that_keeps_the_left_out_word_passes(self):
        body = long_body(HEADS["may"])
        kept = "personnel may be deployed to the Fixture Area."
        self.assertIsNone(philippines(body, "AFP reports that " + kept))
        for family in CLAIM_FAMILIES:
            with self.subTest(path=family):
                self.assertNotEqual(claimed(body, family, kept), HOLD)

    def test_a_word_split_by_the_window_edge_still_counts(self):
        # The second window starts 80 characters before the first one ends,
        # which here is inside "will".
        sentence = ("a " * 190 + "will " + "b" * 77 + " " + "c" * 30 + " see "
                    + "d " * 40 + TAIL)
        piece = [t for _, t in evidence_passages(sentence) if "deployed" in t][-1]
        self.assertTrue(piece.startswith("ll "), piece[:10])
        self.assertIn("will", cut_sentence(sentence, piece).split())
        self.assertEqual(philippines(sentence + "\n\n" + OTHER), HOLD)

    def test_may_the_month_is_not_may(self):
        self.assertIsNone(philippines(long_body("The Fixture Staff said that in May")))

    def test_only_the_verifier_sees_the_left_out_text(self):
        body = long_body(HEADS["will"])
        self.assertTrue(any("cut_sentence" in p for p in cg.build_pack(body)["passages"]))
        for passage in cg.prompt_payload("Fixture", body)["passages"]:
            self.assertEqual(set(passage), {"id", "kind", "text"})

    def test_whole_sentences_leave_nothing_out(self):
        body = ("Lt. Gen. Fixture said the units trained. " * 30).strip()
        passages = evidence_passages(body)
        self.assertGreater(len(passages), 1)
        for _, text in passages:
            self.assertEqual(cut_sentence(body, text), "")

    def both(self, body, expected, said="personnel were deployed to the Fixture Area.",
             pick=-1):
        with self.subTest(path=PH, body=body[:70], said=said):
            self.assertEqual(philippines(body, "AFP reports that " + said, pick), expected)
        for family in CLAIM_FAMILIES:
            with self.subTest(path=family, body=body[:70], said=said):
                self.assertEqual(claimed(body, family, said, pick), expected)

    def test_a_false_full_stop_does_not_hide_the_word(self):
        for stop in ("BGen.", "Brgy.", "LtGen.", "Lt. Gen.", "a.m.", "p.m.", "Sta.",
                     "Mt.", "approx.", "etc."):
            head = "The Fixture Staff said the Fixture Command will see, near " + stop
            self.both(long_body(head + " Fixture,"), HOLD)
            self.both(long_body("The Fixture Staff said there were, near " + stop
                                + " Fixture,"), None)

    def test_common_plan_negation_ability_and_cancellation_wording(self):
        for words in ("is set to have", "aims to have", "is slated to have",
                      "seeks to have", "proposes to have", "expects to have",
                      "has yet to have", "failed to have", "is eyeing to have",
                      "refused to have", "can have", "should have",
                      "was cancelled before it had"):
            self.both(long_body("The Fixture Command " + words + ","), HOLD)

    def test_a_word_inside_the_first_cut_piece_counts(self):
        for head in ("If the Fixture President orders it, there would be",
                     "A group alleged that there were",
                     "The Fixture Staff may see",
                     "According to unnamed residents, there were"):
            body = (head + " personnel deployed to the Fixture Area, " + FILL * 3
                    + "in the north.\n\n" + OTHER)
            self.both(body, HOLD, pick=0)

    def test_a_word_after_the_cited_piece_counts(self):
        start = "The Fixture Staff said personnel deployed to the Fixture Area, "
        self.both(start + FILL * 2 + "but only if ordered.\n\n" + OTHER, HOLD, pick=0)
        self.both(start + FILL * 2 + "in the north.\n\n" + OTHER, None, pick=0)

    def test_every_occurrence_of_the_evidence_is_read(self):
        body = (long_body("The Fixture Staff said there were") + "\n\n"
                + long_body(HEADS["will"]))
        self.assertEqual(philippines(body), HOLD)
        for family in CLAIM_FAMILIES:
            with self.subTest(path=family):
                self.assertEqual(claimed(body, family), HOLD)

        # Twice in one paragraph.
        twice = "Staff said they left early. The Fixture Command will say they left early."
        self.assertIn("will", cut_sentence(twice, "they left early.").split())

    def test_a_wrapped_line_may_carry_on_with_a_capital(self):
        tail = "\nArmy personnel deployed to the Fixture Area."
        for head in ("The Fixture Staff said the Fixture Command will see its",
                     "Plans for the exercise will include:"):
            for family in CLAIM_FAMILIES:
                with self.subTest(path=family, head=head):
                    self.assertEqual(claimed(head + tail, family), HOLD)
        for body in (
                # A blank line inside a sentence that stops on an open word.
                "The Fixture Staff plans to send teams to the\n\n"
                "Fixture Area where personnel deployed.",
                # A lower-case line carries on across a blank line, as before.
                "The Fixture Command will see its\n\nforce personnel deployed to the Fixture Area."):
            for family in CLAIM_FAMILIES:
                with self.subTest(path=family, body=body[:40]):
                    self.assertEqual(claimed(body, family,
                                             "personnel deployed to the Fixture Area."), HOLD)
        # A blank line or closing punctuation ends the sentence above.
        for above in ("Plans for Friday\n", "The Fixture Navy will hold talks.",
                      'He said the Navy "will talk."'):
            for family in CLAIM_FAMILIES:
                with self.subTest(path=family, above=above):
                    self.assertIsNone(claimed(above + tail, family))

    def test_the_word_can_be_kept_in_the_output(self):
        for head, said in (
                ("The Fixture Command didn’t say there were", "personnel not deployed"),
                ("The Fixture Command did not say there were", "personnel didn't get deployed"),
                ("According to the Fixture Army, there were",
                 "Fixture Army said personnel were deployed"),
                ("According to an Fixture statement, there were",
                 "personnel were deployed, according to a Fixture statement"),
                ("According to a statement, there were",
                 "personnel were deployed, according to an Army statement")):
            sentence = "AFP reports that " + said + " to the Fixture Area."
            with self.subTest(head=head):
                cut = head + " personnel deployed to the Fixture Area."
                self.assertIsNone(verdict(lambda: d.check_cut_sentence(sentence, cut)))

    def test_a_dropped_attribution_still_holds(self):
        for cut, sentence in (
                ("According to the Fixture Army, they left.", "AFP reports that they left."),
                ("According to the Fixture Army, they left.", "AFP reports that Army said so."),
                ("According to China's ministry, they left.", "China said they left."),
                ("According to unnamed residents, they left.", "AFP reports that they left."),
                ("According to a rebel statement, they left.",
                 "They left, according to an Army statement.")):
            with self.subTest(cut=cut, sentence=sentence):
                self.assertEqual(verdict(lambda: d.check_cut_sentence(sentence, cut)), HOLD)
        cut = "According to the AFP statement, they left."
        self.assertIsNone(verdict(lambda: d.check_cut_sentence("AFP reports that they left.", cut)))

    def test_an_output_already_held_keeps_its_code(self):
        said = "personnel were deployed to the Fixture Area on 9 May."
        self.assertEqual(philippines(long_body(HEADS["will"]), "AFP reports that " + said),
                         "daily_quantity_or_date_unsupported")
        for family in CLAIM_FAMILIES:
            with self.subTest(path=family):
                self.assertEqual(claimed(long_body(HEADS["will"]), family, said),
                                 "daily_quantity_or_date_unsupported")
        # Later checks keep their code too.
        for family in CLAIM_FAMILIES:
            with self.subTest(path=family, later=True):
                self.assertEqual(claimed(long_body(HEADS["will"]), family,
                                         "personnel deployed to the Fixture Area heroically."),
                                 "daily_claim_wording_unsupported")
        body = long_body(HEADS["will"])
        self.assertEqual(
            philippines(body, "AFP reports that personnel were deployed, see P2."),
            "daily_passage_label_in_summary")


if __name__ == "__main__":
    unittest.main()
