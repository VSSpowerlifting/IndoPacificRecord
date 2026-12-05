"""sg-analysis-v9: the MINDEF candidate-claim prompt with a rule checklist.

Every fixture is invented text; no custody or publisher text is used. The
verifier (processing.claim_grounding, ipr-claims-v2) is unchanged: the
failure shapes private v8 readings produced still hold with the same codes,
and claims that follow the v9 checklist pass selection and the quality digest.
The JCG and USCC prompts that share claims_instructions stay byte-identical.
"""
import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from analysis import japan_jcg_prompts, singapore_daily_prompts as prompts, uscc_daily_prompts
from core.daily_sources import SOURCES
from processing import claim_grounding as cg
from processing import daily_intake as d
from processing.screening import profile_for_source
from tests.test_claim_grounding import claim, reading, span

FAMILY = "sg_mindef_releases"
V8 = "sg-relevance-v2+sg-analysis-v8"
V9 = "sg-relevance-v2+sg-analysis-v9"

# A MINDEF-shaped release: the lede gives the full offices and names, a later
# passage only the short forms, and the last passage an ongoing activity.
TITLE = "Synthetic introductory call fixture"
LEDE = ("Chief of Defence Force Vice-Admiral Fixture Leader of the Fixture Armed Forces "
        "received the Chief of Staff of the Examplestan Army, Lieutenant-General Sample "
        "Visitorname, at Fixture Camp on 25 Nov 2026.")
SHORT = "During the call, VADM Leader and LG Visitorname reaffirmed the longstanding ties."
TALKS = "The two chiefs held talks on training cooperation and regional developments."
WAVE = ("The Fixture Navy is conducting Exercise Sample Wave with the Examplestan Navy "
        "until 30 Nov 2026.")
BODY = "\n".join((LEDE, SHORT, TALKS, WAVE))


def record():
    return {"source_family": FAMILY, "source_identity": "synthetic-v9", "title": TITLE,
            "body": BODY, "content_sha256": "9" * 64, "publisher_posted_date": "2026-11-25"}


def pid(text):
    for p in cg.build_pack(BODY)["passages"]:
        if text in p["text"]:
            assert p["kind"] == "body", p["kind"]
            return p["id"]
    raise AssertionError("no passage holds the fixture text")


def received(**changes):
    """The v9-compliant lede claim: short exact spans, all from the lede."""
    p = pid("received the Chief of Staff")
    c = claim("MINDEF said Vice-Admiral Fixture Leader received Lieutenant-General Sample "
              "Visitorname at Fixture Camp on 25 November 2026.", "completed",
              "Vice-Admiral Fixture Leader", "received the Chief of Staff", p,
              date=span("25 Nov 2026", p), place=[span("Fixture Camp", p)],
              participants=[span("Lieutenant-General Sample Visitorname", p)])
    c.update(changes)
    return c


def conducting():
    """The v9-compliant ongoing claim: under_way from an is + -ing action span."""
    p = pid("is conducting")
    return claim("MINDEF said the Fixture Navy is conducting Exercise Sample Wave until "
                 "30 November 2026.", "under_way", "The Fixture Navy",
                 "is conducting Exercise Sample Wave", p, date=span("30 Nov 2026", p))


def talks(sentence="MINDEF said the two chiefs held talks on training cooperation.",
          status="completed"):
    p = pid("held talks")
    return claim(sentence, status, "The two chiefs", "held talks", p)


def hold_code(c):
    try:
        cg.verify_claim(c, cg.build_pack(BODY), record(), d.source_for(FAMILY))
    except d.IntakeHold as exc:
        return str(exc)
    return None


class V9IsEmitted(unittest.TestCase):
    def test_v9_is_emitted_and_every_earlier_version_stays_admissible(self):
        self.assertEqual(prompts.CLAIMS_VERSION, V9)
        self.assertEqual(prompts.CLAIMS_ANALYSIS_VERSION, "sg-analysis-v9")
        profile = profile_for_source(FAMILY)
        self.assertIs(profile.build_analysis_messages, prompts.claims_analysis_messages)
        self.assertTrue(profile.claims_contract)
        self.assertEqual(d.emitted_prompt_version(FAMILY), V9)
        admissible = tuple("sg-relevance-v2+sg-analysis-v%d" % n for n in range(2, 10))
        self.assertEqual(SOURCES[FAMILY].prompt_versions, admissible)
        self.assertEqual(d.allowed_prompt_versions(FAMILY), admissible)
        # The verifier, record count and spending ceiling are not changed here.
        self.assertEqual(d.source_for(FAMILY).quality_version, "ipr-claims-v2")
        policy = d.load_policy()["sources"][FAMILY]
        self.assertEqual(policy["max_records_per_run"], 1)

    def test_v9_prompt_asks_for_three_or_four_candidates_and_states_the_checks(self):
        text = prompts.claims_analysis_messages(TITLE, BODY)[0]["content"]
        self.assertIn("Propose 3 or 4 candidate claims, best first.", text)
        self.assertNotIn("between 2 and", text)
        self.assertIn("There is no flag in this contract", text)
        self.assertIn("cite the claim's primary_passage_id", text)
        self.assertIn("Never cite another passage, even for the full form of a name", text)
        self.assertIn("each span has at most %d words" % cg.MAX_SPAN_WORDS, text)
        self.assertIn("put one in actor and the other in participants", text)
        self.assertIn("appears with the same spelling in the primary passage", text)
        self.assertIn("under_way only when the action span has is, are, was or were "
                      "followed by an -ing verb", text)
        self.assertIn("never a pronoun or a clause", text)
        # Still the claims payload: title, dateline record and passages.
        self.assertTrue(text.endswith("}"))
        self.assertIn('"passages": [', text)

    def test_requested_count_stays_within_what_parse_claims_accepts(self):
        low, high = (int(n) for n in prompts.CLAIMS_COUNT.split(" or "))
        self.assertTrue(2 <= low < high <= cg.MAX_CANDIDATES)


class SharedContractUnchanged(unittest.TestCase):
    # sha256 of the JCG v4 and USCC v3 prompts for this body, computed from
    # main before the optional ``count`` parameter was added.
    BODY = ("The Coast Guard said Commander Example met officials in Tokyo on "
            "1 December 2026.\n\nIt held a drill.")
    PINNED = {"jcg": "7ed8ea21f86feeb17f1e2a571491b92271aeabbf0615e3b45b9a17925e07a4ad",
              "uscc": "b96af59d05f4fa9c5fa5c1de3c60b974ff43535f6b52747196ca168e40e71403"}

    def test_jcg_and_uscc_prompts_are_byte_identical(self):
        for key, module in (("jcg", japan_jcg_prompts), ("uscc", uscc_daily_prompts)):
            text = module.claims_analysis_messages("Synthetic", self.BODY)[0]["content"]
            self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), self.PINNED[key], key)

    def test_default_count_is_the_original_range(self):
        text = cg.claims_instructions("X", "'X said'", ("military_diplomacy",))
        self.assertIn("Propose between 2 and %d candidate claims, best first." %
                      cg.MAX_CANDIDATES, text)


class VerifierUnchanged(unittest.TestCase):
    def test_v9_shaped_claims_pass(self):
        for c in (received(), conducting(), talks()):
            self.assertIsNone(hold_code(c), c["sentence"])

    def test_v8_failure_shapes_still_hold_with_the_same_codes(self):
        lede, short = pid("received the Chief of Staff"), pid("VADM Leader")
        # A span over the word limit (14 exact words of the lede).
        long_object = received(object=span(
            "the Chief of Staff of the Examplestan Army, Lieutenant-General Sample "
            "Visitorname, at Fixture Camp", lede))
        self.assertEqual(hold_code(long_object), cg.SLOT_UNVERIFIED)
        # A short name cited from another passage.
        cross = received(short_names=[span("VADM Leader", short)])
        self.assertEqual(hold_code(cross), cg.CROSS_PASSAGE)
        # A name absent from the primary passage.
        foreign = talks("MINDEF said VADM Leader held talks on training cooperation.")
        self.assertEqual(hold_code(foreign), "daily_name_or_office_unsupported")
        # under_way for a past-tense verb.
        self.assertEqual(hold_code(talks(status="under_way")), cg.STATUS_UNSUPPORTED)

    def test_selection_publishes_the_two_compliant_claims_and_digests(self):
        bad = received(short_names=[span("VADM Leader", pid("VADM Leader"))])
        rd = cg.select(record(), reading([bad, received(), talks(status="under_way"),
                                          conducting()], family=FAMILY, version=V9))
        self.assertEqual([f["sentence"] for f in rd["facts"]],
                         [received()["sentence"], conducting()["sentence"]])
        self.assertRegex(cg.claims_quality(record(), rd), r"^[0-9a-f]{64}$")

    def test_a_v8_reading_is_still_selected_the_same_way(self):
        rd = cg.select(record(), reading([received(), conducting()], family=FAMILY, version=V8))
        self.assertEqual(rd["prompt_version"], V8)
        self.assertRegex(cg.claims_quality(record(), rd), r"^[0-9a-f]{64}$")


class SignAdmitRoundTrip(unittest.TestCase):
    """A v9 claims reading through process -> pre-signing check -> sign -> admit -> reader.

    No ipr-claims-v2 record has been released yet, so this exercises the
    stages after selection on a scratch database with a synthetic key.
    """

    IDENT = "synthetic-release-v9"

    def test_v9_claims_reading_is_signed_admitted_and_read(self):
        from core import daily_machine_records as reader
        from core import singapore_mindef_links as links
        from tests.test_migrations import build_legacy_db
        from tests.test_reconcile import migrate
        from tests.test_singapore_daily_completion import build_custody, policy
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = Path(tmp.name) / "scratch.db"
        build_legacy_db(db)
        migrate(db)
        repo, head = build_custody(tmp.name, rows=[(self.IDENT, TITLE, BODY, "2026-11-25")])
        p, key = policy(), "synthetic-singapore-key-" * 2
        conn = sqlite3.connect(str(db))
        self.addCleanup(conn.close)
        conn.execute("PRAGMA foreign_keys=ON")
        records = links.with_title_hash(d.verified_source(repo, head, FAMILY))
        with conn:
            self.assertEqual(links.admit_links(conn, records, now="2026-11-26T00:00:00Z")
                             ["admitted"], [self.IDENT])
        bound = d.bind_admitted_metadata(records, conn, source_repo=repo)
        analyzer = Mock()
        analyzer.analyze_record.return_value = reading(
            [received(), conducting()], family=FAMILY, version=V9)
        analyzer.usage.rows.return_value = []
        state, _ = d.process(bound, {}, family=FAMILY, policy=p,
                             analyzer_factory=lambda: analyzer)
        entry = state[FAMILY + ":" + self.IDENT]
        self.assertEqual(entry["status"], "complete", entry.get("quality_hold"))
        self.assertEqual(entry["output"]["prompt_version"], V9)
        envelope = d.sign_outputs(state, family=FAMILY, policy=p, key=key)
        self.assertEqual(envelope["packet"]["held"], [])
        self.assertEqual(d.admit(conn, envelope, family=FAMILY, policy=p, key=key)["admitted"], 1)
        with patch.object(reader, "load_policy", return_value=p):
            (row,) = reader.load(db)
        self.assertEqual(row["summary"],
                         received()["sentence"] + " " + conducting()["sentence"])
        self.assertEqual((row["source_label"], row["desk_id"]), ("MINDEF", "singapore"))


if __name__ == "__main__":
    unittest.main()
