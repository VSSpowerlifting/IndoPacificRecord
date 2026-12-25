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


# Every form the word list matches, one sentence each.
FORMS = """will|would|shall|should|might|may|could|can|cannot|unable|plan|plans|planned|
planning|intend|intends|intended|propose|proposes|proposed|proposing|scheduled|slated|
set to|expect|expects|expected|aim to|aims at|aimed to|aiming to|seek to|seeks to|
seeking to|sought to|eye to|eyes to|eyed to|eyeing to|eyeing|yet to|fail|fails|failed|
failing|refuse|refuses|refused|refusing|refusal|cancel|cancels|canceled|cancelled|
canceling|cancelling|cancellation|called off|postpone|postponed|not|never|
none|neither|nor|deny|denies|denied|denying|if|unless|allege|alleges|alleged|allegedly|
reportedly|claim|claims|claimed|no|is to|are to|is due to|are due to|is yet to|
are yet to|likely to|possibly|preparing to|considering|going to|hopes to|looking to|
pending|has a proposal to|suspended|halted|scrapped|ruled out|whether|accused of|
suspected of|nothing"""


def cut_verdict(said, cut):
    return verdict(lambda: d.check_cut_sentence(said, cut))


def joined(above, below, gap="\n"):
    """Whether the passages read ``below`` as carrying on from ``above``."""
    passage = cg.build_pack(above + gap + below)["passages"][-1]
    return above in passage.get("cut_sentence", "")


class WordList(unittest.TestCase):
    def test_every_listed_form_holds_until_kept(self):
        plain = "AFP reports that the Fixture Command saw the Fixture Area."
        for word in (w.strip() for w in FORMS.split("|")):
            kept = "AFP reports that the Fixture Command " + word + " the Fixture Area."
            for wrapped in (word, word.replace(" ", "\n")):
                cut = "The Fixture Command " + wrapped + " the Fixture Area."
                with self.subTest(word=wrapped):
                    self.assertEqual(cut_verdict(plain, cut), HOLD)
                    self.assertIsNone(cut_verdict(kept, cut))

    def test_contractions_are_written_out(self):
        for short, full in (("won't", "will not"), ("can't", "cannot"),
                            ("shan't", "shall not"), ("isn't", "is not")):
            for form in (short, short.replace("'", "\u2019"), short.capitalize()):
                cut = "They " + form + " go."
                with self.subTest(form=form):
                    self.assertEqual(cut_verdict("They did not go.", cut)
                                     if short != "isn't" else
                                     cut_verdict("They went.", cut), HOLD)
                    self.assertIsNone(cut_verdict("They " + full + " go.", cut))
                    self.assertIsNone(cut_verdict("They " + form + " go.",
                                                  "They " + full + " go."))

    def test_no_holds_and_a_unit_number_does_not(self):
        self.assertEqual(cut_verdict("Troops left.", "No troops stayed."), HOLD)
        for cut in ("No. 5 Squadron left.", "No.5 Squadron left.", "No.\n5 Squadron left."):
            with self.subTest(cut=cut):
                self.assertIsNone(cut_verdict("The squadron left.", cut))


class LineJoins(unittest.TestCase):
    OPEN = "The Fixture Command will see its teams"
    DONE = "The Fixture Command will see its teams."

    def test_a_next_line_opening_with_a_mark(self):
        for mark in ",;:)":
            with self.subTest(mark=mark):
                self.assertTrue(joined(self.DONE, mark + " then leave."))
                self.assertFalse(joined(self.DONE, mark + " then leave.", "\n\n"))

    def test_a_next_line_opening_with_a_digit_bracket_or_quote(self):
        for start in ("12 ", "(all) ", '"Fixture" ', "'Fixture' ",
                      "\u201cFixture\u201d ", "\u2018Fixture\u2019 "):
            with self.subTest(start=start):
                self.assertTrue(joined(self.OPEN, start + "units left."))
                self.assertFalse(joined(self.DONE, start + "units left."))
                self.assertFalse(joined(self.OPEN, start + "units left.", "\n\n"))

    def test_an_open_comma_carries_across_a_blank_line(self):
        self.assertTrue(joined(self.OPEN + ",", "Fixture units left.", "\n\n"))
        self.assertFalse(joined(self.OPEN, "Fixture units left.", "\n\n"))
        self.assertFalse(joined(self.DONE, "then they left."))

    def test_a_false_full_stop_does_not_join_across_a_blank_line(self):
        above = "The Fixture Command will see teams near Brgy."
        self.assertTrue(joined(above, "Fixture today."))
        self.assertFalse(joined(above, "Fixture today.", "\n\n"))

    def test_nothing_carries_on_into_boilerplate_or_a_repeated_lede(self):
        self.assertFalse(joined(self.OPEN, "More Resources"))
        self.assertFalse(joined(self.OPEN, "Back to top"))
        for start in ("", "12 ", '"Fixture" '):
            lede = start + "Fixture units left the northern Fixture Area today."
            with self.subTest(start=start):
                body = lede + "\nPhoto of the teams\n" + lede
                self.assertNotIn("cut_sentence", cg.build_pack(body)["passages"][-1])

    def test_both_cut_sentences_of_a_passage_are_kept(self):
        body = ("The Fixture Command will see its\n"
                "teams deployed. The others may\nleave.")
        passage = cg.build_pack(body)["passages"][1]
        self.assertEqual(passage["text"], "teams deployed. The others may")
        for part in ("will see", "may\nleave."):
            self.assertIn(part, passage["cut_sentence"])
        whole = "The Alpha unit will move. The Bravo unit may leave."
        self.assertEqual(cut_sentence(whole, "will move. The Bravo"), whole)

    def test_a_leading_space_does_not_make_a_sentence_look_cut(self):
        sentence = "Fixture personnel will not deploy."
        for body in ("  " + sentence, OTHER + "\n\n \u00a0" + sentence + "  "):
            for evidence in (sentence, " " + sentence + " "):
                with self.subTest(body=body, evidence=evidence):
                    self.assertEqual(cut_sentence(body, evidence), "")
        # A padded span that is a cut piece is still read as one.
        self.assertEqual(cut_sentence("They will not go today.", " not go today. "),
                         "They will not go today.")


class PhilippinesOrder(unittest.TestCase):
    def reading(self, **changes):
        body = long_body(HEADS["will"])
        evidence = [t for _, t in evidence_passages(body) if "deployed" in t][-1]
        first = "AFP reports that personnel will deploy to the Fixture Area."
        second = "AFP reports that the Fixture Center hosted observers."
        reading = {
            "passed_relevance": True, "requires_translation": False,
            "summary_english": first + " " + second,
            "facts": [{"sentence": first, "evidence": evidence},
                      {"sentence": second, "evidence": OTHER}],
            "categories": ["exercises"], "is_significant": False,
            "significance_reasoning": None, "model_id": "m",
            "prompt_version": d.source_for(PH).prompt_versions[0]}
        reading.update(changes)
        record = {"source_family": PH, "title": "Fixture", "body": body,
                  "content_sha256": "c" * 64}
        return verdict(lambda: d.quality_check(record, reading)), evidence

    def test_the_flag_sentence_is_read_too(self):
        held, evidence = self.reading()
        self.assertIsNone(held)
        held, _ = self.reading(
            is_significant=True, flag_evidence=evidence,
            significance_reasoning="AFP reports that personnel reached the Fixture Area.")
        self.assertEqual(held, HOLD)

    def test_the_last_earlier_check_keeps_its_code(self):
        plain = "AFP reports that personnel reached the Fixture Area."
        second = "AFP reports that the Fixture Center hosted observers."
        _, evidence = self.reading()
        held, _ = self.reading(
            categories=["nonsense"], summary_english=plain + " " + second,
            facts=[{"sentence": plain, "evidence": evidence},
                   {"sentence": second, "evidence": OTHER}])
        self.assertNotIn(held, (None, HOLD))


if __name__ == "__main__":
    unittest.main()
