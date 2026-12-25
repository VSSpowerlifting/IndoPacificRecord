"""A cut passage cannot drop the word that says an action has not happened.

A sentence longer than one passage, or wrapped onto a lower-case line, is cited
in pieces. The checks read what the cited piece leaves out. Synthetic text only.
"""
import unittest

from analysis.philippines_prompts import evidence_passages, rest_of_sentence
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


def philippines(body, said="AFP reports that personnel were deployed to the Fixture Area."):
    """The real quality check, citing the last passage that holds "deployed"."""
    evidence = [text for _, text in evidence_passages(body) if "deployed" in text][-1]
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


def claimed(body, family, said="personnel were deployed to the Fixture Area."):
    """The real claim verifier, citing the last passage that holds "deployed"."""
    pack = cg.build_pack(body)
    passage = [p for p in pack["passages"] if "deployed" in p["text"]][-1]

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
        self.assertIn("will", rest_of_sentence(sentence, piece).split())
        self.assertEqual(philippines(sentence + "\n\n" + OTHER), HOLD)

    def test_may_the_month_is_not_may(self):
        self.assertIsNone(philippines(long_body("The Fixture Staff said that in May")))

    def test_only_the_verifier_sees_the_left_out_text(self):
        body = long_body(HEADS["will"])
        self.assertTrue(any("left_out" in p for p in cg.build_pack(body)["passages"]))
        for passage in cg.prompt_payload("Fixture", body)["passages"]:
            self.assertEqual(set(passage), {"id", "kind", "text"})

    def test_whole_sentences_leave_nothing_out(self):
        body = ("Lt. Gen. Fixture said the units trained. " * 30).strip()
        passages = evidence_passages(body)
        self.assertGreater(len(passages), 1)
        for _, text in passages:
            self.assertEqual(rest_of_sentence(body, text), "")


if __name__ == "__main__":
    unittest.main()
