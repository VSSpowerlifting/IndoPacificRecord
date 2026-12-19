"""JCG photo captions stay in the stored original and out of the model input.

Synthetic pages only. The four page shapes reproduce the HTML structure of
releases 9676, 9681, 9752 and 9760, where a caption is not inside the block
that holds its image and so is part of the stored text.
"""
import json
import tempfile
import unittest
from dataclasses import replace
from unittest import mock

from core import japan_jcg_links as links
from core.daily_sources import SOURCES, _jcg_approved_input
from processing import claim_grounding as cg
from processing import daily_intake as d
from scraper.sources import jp_jcg_en as collector
from tests import test_japan_jcg_daily as jcg
from tests.test_claim_grounding import claim, span
from tests.test_english_processing_order import model, run

FAMILY, IDENT, URL, DAY = jcg.FAMILY, jcg.IDENT, jcg.URL, jcg.DAY
KEY = FAMILY + ":" + IDENT
PROSE = ("The JCG announced a routine joint exercise between two coast guard agencies at "
         "Fixture Port for the autumn season.",
         "The release describes the schedule for a planned search and rescue drill in the bay.",
         "Both agencies will review the drill results together after the exercise concludes.")
ONE, TWO = "SCG instructors observed 3 boarding drills", "Group Photo"
CAPTIONS = (ONE, TWO)
PARAGRAPHS = "".join("<p>" + p + "</p>" for p in PROSE)
PDF = '<a href="/e/topics_archive/upload/s.pdf">Synthetic overview (PDF:1KB)</a>'


def gallery(one, two):
    """The four shapes around two captions."""
    return {
        "div > img + p": PARAGRAPHS + "<p>" + PDF + "</p><div><!-- row -->"
            '<div><img src="a.jpg"><p>%s</p></div><div><img src="b.jpg"><p>%s</p></div></div>'
            % (one, two),
        "div > img + p > strong": PARAGRAPHS + "<p>" + PDF + "</p><div>"
            '<div><img src="a.jpg"><p><strong>%s</strong></p></div>'
            '<div><img src="b.jpg"><p><strong>%s</strong></p></div></div>' % (one, two),
        "img in the body, then text": "<p>" + PROSE[0] + "</p><br>" + PROSE[1] + "<br>" + PROSE[2]
            + "<br><br>" + PDF + '<br><br><img src="a.jpg"><br>%s<br><br><img src="b.jpg">%s'
            % (one, two),
        "div > img + b": PARAGRAPHS + PDF + '<br><br><div><img src="a.jpg"><b>%s<br></b></div>'
            '<div><img src="b.jpg"><b>%s<br><br></b></div>' % (one, two),
    }


SHAPES = gallery(*CAPTIONS)


class Custody(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def records(self, inner, stored):
        """The real intake over one synthetic page whose stored text is ``stored``."""
        repo, head = jcg.build_custody(
            tempfile.mkdtemp(dir=self.tmp),
            [(IDENT, jcg.TITLE, "\n\n".join(stored), DAY, {**jcg.META, "_inner": inner})])
        return links.with_title_hash(d.verified_source(repo, head, FAMILY))

    def unfiltered(self, inner, stored):
        """The same intake with the input hook off, as before this filter."""
        with mock.patch.dict(SOURCES, {FAMILY: replace(
                SOURCES[FAMILY], approved_input=None)}):
            return self.records(inner, stored)


class CaptionsStayOutOfTheInput(Custody):
    def test_each_shape_keeps_its_stored_text_and_loses_only_captions_from_the_input(self):
        for name, inner in SHAPES.items():
            with self.subTest(name):
                stored = PROSE + CAPTIONS
                # The row qualifies only if the parser reproduces this exact
                # stored text, captions included, from the capture.
                (record,) = self.records(inner, stored)
                self.assertIsNone(record["jcg_scope_hold"])
                self.assertEqual(record["content_sha256"], jcg.sha("\n\n".join(stored)))
                self.assertEqual(record["body"], "\n\n".join(PROSE))
                self.assertNotIn("_article_prose", record)

    def test_identity_hashes_version_and_signed_link_do_not_change(self):
        for name, inner in SHAPES.items():
            with self.subTest(name):
                new, old = self.records(inner, PROSE + CAPTIONS), \
                    self.unfiltered(inner, PROSE + CAPTIONS)
                self.assertEqual(old[0]["body"], "\n\n".join(PROSE + CAPTIONS))
                drop = ("body", "source_git_commit")  # each custody is its own commit
                self.assertEqual({k: v for k, v in new[0].items() if k not in drop},
                                 {k: v for k, v in old[0].items() if k not in drop})
                for r in (new[0], old[0]):
                    r["source_git_commit"] = "d" * 40
                self.assertEqual(links.sign_links(new, key="k" * 40),
                                 links.sign_links(old, key="k" * 40))

    def test_neither_prompt_contains_a_caption(self):
        from processing.screening import profile_for_source
        profile = profile_for_source(FAMILY)
        for name, inner in SHAPES.items():
            with self.subTest(name):
                (record,) = self.records(inner, PROSE + CAPTIONS)
                for build in (profile.build_messages, profile.build_analysis_messages):
                    prompt = json.dumps(build(record["title"], record["body"]))
                    self.assertIn(PROSE[2], prompt)
                    for caption in CAPTIONS:
                        self.assertNotIn(caption, prompt)

    def test_a_rights_notation_inside_a_caption_still_holds_the_item(self):
        credit = "Photo courtesy of a partner agency"
        for name, inner in gallery(credit, TWO).items():
            with self.subTest(name):
                records = self.records(inner, PROSE + (credit, TWO))
                self.assertEqual(records[0]["jcg_scope_hold"], "jcg_rights_item_rights_notation")
                self.assertEqual(records[0]["body"], "")
                self.assertEqual(links.sign_links(records, key="k" * 40)["packet"]["links"], [])
                a = model()
                run({}, a, family=FAMILY, records=records)
                a.analyze_record.assert_not_called()

    def test_a_short_line_after_a_photo_leaves_the_input_only_and_long_prose_stays(self):
        # Twelve words is a caption, thirteen is prose: the rule's own cost.
        line, after = PROSE[2], PROSE[2][:-1] + " today."
        self.assertEqual((len(line.split()), len(after.split())), (12, 13))
        inner = ("<p>" + PROSE[0] + "</p><p>" + PROSE[1] + '</p><div><img src="a.jpg"></div>'
                 "<h3>Next steps</h3><p>" + line + "</p><p>" + after + "</p>")
        stored = (PROSE[0], PROSE[1], "Next steps", line, after)
        records = self.records(inner, stored)
        self.assertIsNone(records[0]["jcg_scope_hold"])
        self.assertEqual(records[0]["content_sha256"], jcg.sha("\n\n".join(stored)))
        self.assertEqual(records[0]["body"], "\n\n".join((PROSE[0], PROSE[1], after)))
        self.assertEqual(len(links.sign_links(records, key="k" * 40)["packet"]["links"]), 1)

    def test_a_gallery_heading_left_without_prose_leaves_the_input(self):
        inner = (PARAGRAPHS + '<h3>Photo Gallery</h3><div><img src="a.jpg"><p>' + ONE
                 + "</p></div>")
        (record,) = self.records(inner, PROSE + ("Photo Gallery", ONE))
        self.assertEqual(record["body"], "\n\n".join(PROSE))

    def test_a_photo_linked_to_its_image_file_also_starts_the_captions(self):
        inner = (PARAGRAPHS + '<div><a href="/e/topics_archive/upload/a.jpg"><img src="t.jpg"></a>'
                 "<p>" + ONE + "</p></div>")
        (record,) = self.records(inner, PROSE + (ONE,))
        self.assertIsNone(record["jcg_scope_hold"])
        self.assertEqual(record["body"], "\n\n".join(PROSE))

    def test_a_release_without_photos_is_unchanged(self):
        (record,) = self.records(PARAGRAPHS, PROSE)
        self.assertEqual(record["body"], "\n\n".join(PROSE))


class MissingProseHolds(Custody):
    def held(self, records):
        self.assertIsNone(records[0]["jcg_scope_hold"])  # the official link still publishes
        self.assertEqual(len(links.sign_links(records, key="k" * 40)["packet"]["links"]), 1)
        self.assertEqual(records[0]["body"], "")
        a = model()
        entry = run({}, a, family=FAMILY, records=records)[KEY]
        a.analyze_record.assert_not_called()
        self.assertEqual((entry["status"], entry["reason"], entry["attempts"]),
                         ("held", "original_text_absent", 0))

    def test_the_hook_never_falls_back_to_the_stored_text(self):
        row = {"text_original": "\n\n".join(PROSE)}
        for private in ({}, {"_article_prose": ""}, {"_article_prose": None}):
            self.assertEqual(_jcg_approved_input(private, row), "")

    def test_a_failed_derivation_holds_before_any_call(self):
        with mock.patch.object(collector, "article_prose", side_effect=ValueError("synthetic")):
            self.held(self.records(SHAPES["div > img + b"], PROSE + CAPTIONS))

    def test_a_photo_inside_running_text_holds(self):
        # Caption and sentence cannot be told apart here.
        inner = "<div>" + PROSE[0] + ' <img src="a.jpg"> ' + ONE + "</div><p>" + PROSE[1] + "</p>"
        self.held(self.records(inner, (PROSE[0] + " " + ONE, PROSE[1])))

    def test_a_page_with_only_short_lines_after_its_photo_yields_no_prose(self):
        lines = tuple("Synthetic short caption line number %d beside one boat" % n
                      for n in range(5))
        inner = '<div><img src="a.jpg"></div>' + "".join("<p>" + x + "</p>" for x in lines)
        self.assertEqual(collector.article_prose(
            jcg.article_html(jcg.TITLE, "", DAY, inner).decode(), URL), "")


class CaptionOnlyClaims(Custody):
    def test_a_caption_only_claim_verified_before_and_cannot_now(self):
        sentence = "The JCG said SCG instructors observed 3 boarding drills."

        def verdict(record, passage):
            c = claim(sentence, "completed", "SCG instructors", "SCG instructors observed",
                      passage, quantities=[span("3 boarding drills", passage)])
            try:
                cg.verify_claim(c, cg.build_pack(record["body"]), record, SOURCES[FAMILY])
            except d.IntakeHold as exc:
                return str(exc)
            return None

        inner = SHAPES["div > img + b"]
        (old,) = self.unfiltered(inner, PROSE + CAPTIONS)
        (caption,) = [p["id"] for p in cg.build_pack(old["body"])["passages"] if ONE in p["text"]]
        self.assertIsNone(verdict(old, caption))
        (new,) = self.records(inner, PROSE + CAPTIONS)
        ids = [p["id"] for p in cg.build_pack(new["body"])["passages"]]
        self.assertNotIn(caption, ids)
        for passage in ids + [caption]:
            self.assertEqual(verdict(new, passage), cg.SLOT_UNVERIFIED)


class QueueReplay(Custody):
    """The filter changes neither the queue version nor any finished entry."""

    def setUp(self):
        super().setUp()
        inner = SHAPES["div > img + p"]
        self.new = self.records(inner, PROSE + CAPTIONS)
        self.old = self.unfiltered(inner, PROSE + CAPTIONS)
        self.version = d.digest({k: self.new[0][k] for k in (
            "metadata_version_sha256", "content_sha256", "capture_sha256")})

    def test_finished_and_paused_entries_are_untouched_without_a_call(self):
        done = {"version": self.version, "attempts": 1, "status": "complete",
                "output": {"summary": "The JCG said a synthetic drill took place.",
                           "policy_sha256": "e" * 64}}
        source = SOURCES[FAMILY]
        paused = {"version": self.version, "attempts": 3, "status": "paused",
                  "reason": "deterministic_failure_repeated",
                  "pause": {"kind": "deterministic",
                            "prompt_version": d.emitted_prompt_version(FAMILY),
                            "quality_version": source.quality_version}}
        ceiling = {"version": self.version, "attempts": 3, "status": "paused",
                   "reason": "analysis_or_quality_failed"}
        missing = [{**self.new[0], "body": ""}]
        for prior in (done, paused, ceiling, {**done, "status": "not_selected"}):
            states = []
            for records in (self.old, self.new, missing):
                a = model()
                states.append(run({KEY: prior}, a, family=FAMILY, records=records))
                a.analyze_record.assert_not_called()
            with self.subTest(prior["status"], reason=prior.get("reason")):
                self.assertEqual(states[0], states[1])
                self.assertEqual(states[0], states[2])
                self.assertEqual(states[1][KEY]["attempts"], prior["attempts"])
                self.assertEqual(states[1][KEY]["status"], prior["status"])

    def test_a_retriable_entry_keeps_its_attempts_and_retries_on_the_prose(self):
        prior = {"version": self.version, "attempts": 1, "status": "retriable",
                 "reason": "analysis_or_quality_failed"}
        a = model({"passed_relevance": False})
        state = run({KEY: prior}, a, family=FAMILY, records=self.new)
        self.assertEqual(a.analyze_record.call_args.args[1], "\n\n".join(PROSE))
        self.assertEqual((state[KEY]["status"], state[KEY]["attempts"]), ("not_selected", 1))


if __name__ == "__main__":
    unittest.main()
