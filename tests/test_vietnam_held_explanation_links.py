"""The official MPS link publishes while its machine explanation is held.

SIMULATED and offline: the fixture private evidence history of
tests.test_vietnam_private_custody, fictional keys, synthetic summaries. A
held explanation crosses as verified link metadata only (identity, official
URL, publisher date, issuer, hashes); a later passing explanation takes the
same identity and URL. Identities the owner withheld never cross at all.
"""
import contextlib
import copy
import io
import json
import os
import unittest
from unittest.mock import patch

import pipeline as ipr_pipeline
from core import vietnam_corpus_bridge as bridge
from core import vietnam_daily_handoff as handoff
from core import vietnam_daily_qa as qa
from core import vietnam_official_link_admission as vn
from core.collection import status as st
from core.regional_official_link_render import read_live_links
from processing import mps_recovery
from tests import test_vietnam_daily_handoff as base
from tests import test_vietnam_daily_pipeline as daily
from tests.test_vietnam_daily_pipeline import KEY, MPS, NOW, FakeAnalyzer, grant

BRIDGE_KEY = base.BRIDGE_KEY
MISMATCH = "According to the report, the ministry recorded 98765 meetings."
OLDER = "2026-10-18T23:00:00Z"


class HeldExplanationLinks(unittest.TestCase):
    setUp = daily.PrivateCustodyDaily.setUp
    custody = daily.PrivateCustodyDaily.custody
    run_private = daily.PrivateCustodyDaily.run_private
    decisions = base.Handoff.decisions
    verify = base.Handoff.verify
    resign = base.Handoff.resign
    public = base.Handoff.public

    def held(self, **kw):
        """One private run whose explanations fail QA: (report, ledger)."""
        kw.setdefault("analyzer", FakeAnalyzer(summary=MISMATCH))
        report, _ = self.run_private(source_use=grant(), **kw)
        return report, json.loads(self.ledger.read_text())

    def sign(self, report, ledger, **kw):
        kw.setdefault("generated_utc", NOW)
        return handoff.sign([report], {MPS: ledger}, key=BRIDGE_KEY,
                            run_id="simulated-private-run", **kw)

    def admit(self, conn, envelope):
        records = self.verify(envelope)
        articles = handoff.admit(conn, records)
        return articles, handoff.admit_links(conn, envelope, as_of=NOW)

    @staticmethod
    def links(conn):
        return conn.execute("SELECT source_identity, canonical_official_url, release_scope "
                            "FROM regional_official_source_links ORDER BY 1").fetchall()

    # -- the defect --------------------------------------------------------

    def test_a_held_explanation_still_publishes_its_official_link(self):
        report, ledger = self.held()
        self.assertEqual({o["outcome"] for o in report["outcomes"]}, {qa.HELD_REVIEW})
        self.assertEqual({tuple(i["failures"]) for i in ledger["items"].values()},
                         {("E_NUMBER_MISMATCH",)})
        conn = self.public()
        articles, tally = self.admit(conn, self.sign(report, ledger))
        self.assertEqual(articles, {})
        self.assertEqual(tally, {MPS: {"new": 2}})
        self.assertEqual({r[0] for r in self.links(conn)}, set(ledger["items"]))
        self.assertEqual({r[2] for r in self.links(conn)}, {"official_link_only"})
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0], 0)
        # The existing desk reader accepts the rows as they are.
        self.assertEqual({r["source_identity"] for r in read_live_links(conn, "vietnam")},
                         set(ledger["items"]))

    def test_only_link_metadata_crosses(self):
        report, ledger = self.held()
        envelope = self.sign(report, ledger)
        text = json.dumps(envelope, ensure_ascii=False)
        self.assertNotIn("98765", text)
        for original in daily.PrivateCustodyDaily.originals(self):
            self.assertNotIn(original["title_original"], text)
        for row in envelope["families"][0]["links"]:
            self.assertEqual(set(row), set(vn.ROW_FIELDS))

    # -- convergence -------------------------------------------------------

    def test_a_missed_run_recovers_the_link_without_another_model_call(self):
        self.held()
        # Nothing was admitted publicly from that run. The next private run
        # settles the item from its ledger and offers the link again.
        report, analyzer = self.run_private(source_use=grant())
        self.assertEqual(analyzer.calls, [])
        self.assertEqual({o["outcome"] for o in report["outcomes"]}, {bridge.SETTLED})
        conn = self.public()
        _, tally = self.admit(conn, self.sign(report, json.loads(self.ledger.read_text())))
        self.assertEqual(tally, {MPS: {"new": 2}})

    def test_replay_and_an_older_envelope_change_nothing(self):
        report, ledger = self.held()
        old, new = self.sign(report, ledger, generated_utc=OLDER), self.sign(report, ledger)
        conn = self.public()
        self.admit(conn, new)
        before = conn.execute("SELECT * FROM regional_official_source_links").fetchall()
        for envelope in (new, old):
            self.assertEqual(self.admit(conn, envelope)[1], {MPS: {"unchanged": 2}})
        self.assertEqual(
            conn.execute("SELECT * FROM regional_official_source_links").fetchall(), before)

    def test_a_later_explanation_takes_the_same_identity_and_url(self):
        report, ledger = self.held()
        conn = self.public()
        self.admit(conn, self.sign(report, ledger))
        linked = {r[0]: r[1] for r in self.links(conn)}
        # A reviewed repair clears the hold; the next run explains the record.
        ledger["items"] = {}
        self.ledger.write_text(json.dumps(ledger))
        report, _ = self.run_private(source_use=grant())
        articles, tally = self.admit(
            conn, self.sign(report, json.loads(self.ledger.read_text())))
        self.assertEqual((articles, tally), ({qa.PUBLISHED: 2}, {MPS: {}}))
        explained = dict(conn.execute(
            "SELECT source_identity, canonical_official_url FROM vietnam_article_provenance"))
        self.assertEqual(explained, linked)
        # An envelope signed before the explanation arrives late: no duplicate.
        self.assertEqual(self.admit(conn, self.resign(self.sign(report, json.loads(
            self.ledger.read_text())), lambda b: None))[0], {bridge.DUPLICATE: 2})

    def test_a_late_link_for_an_explained_record_is_not_added(self):
        report, ledger = self.held()
        late = self.sign(report, ledger, generated_utc=OLDER)
        ledger["items"] = {}
        self.ledger.write_text(json.dumps(ledger))
        report, _ = self.run_private(source_use=grant())
        conn = self.public()
        self.admit(conn, self.sign(report, json.loads(self.ledger.read_text())))
        self.assertEqual(self.admit(conn, late)[1], {MPS: {"explained": 2}})
        self.assertEqual(self.links(conn), [])

    def test_one_conflicting_link_does_not_stop_the_others(self):
        report, ledger = self.held()
        conn = self.public()
        envelope = self.sign(report, ledger)
        self.admit(conn, envelope)
        first = self.links(conn)[0][0]
        conn.execute("DELETE FROM regional_official_source_links WHERE source_identity<>?", (first,))
        conn.execute("UPDATE regional_official_source_links SET publisher_posted_date='2020-01-01'")
        self.assertEqual(self.admit(conn, envelope)[1], {MPS: {
            "new": 1, "held:previously_released_source_version_changed": 1}})
        self.assertEqual(conn.execute(
            "SELECT publisher_posted_date FROM regional_official_source_links "
            "WHERE source_identity=?", (first,)).fetchone()[0], "2020-01-01")

    def test_a_retired_url_is_never_linked_again(self):
        report, ledger = self.held()
        conn = self.public()
        with patch.object(handoff, "is_retired", return_value=True):
            self.assertEqual(self.admit(conn, self.sign(report, ledger))[1],
                             {MPS: {"held:retired_url": 2}})
        self.assertEqual(self.links(conn), [])

    # -- holds that must still hold ----------------------------------------

    def test_screened_and_rights_held_records_get_no_link(self):
        report, _ = self.run_private(source_use=grant(), analyzer=FakeAnalyzer(passed=False))
        self.assertEqual({o["outcome"] for o in report["outcomes"]}, {qa.SCREENED_OUT})
        self.assertEqual(report["links"], [])
        self.ledger.unlink()
        report, _ = self.run_private()  # standing policy: no owner decision
        self.assertEqual({o["outcome"] for o in report["outcomes"]}, {qa.HELD_RIGHTS})
        self.assertEqual(report["links"], [])

    def test_a_held_explanation_without_the_owner_decision_gets_no_link(self):
        self.held()
        report, _ = self.run_private()  # the decision is gone; items settle
        self.assertEqual({o["outcome"] for o in report["outcomes"]}, {bridge.SETTLED})
        self.assertEqual(report["links"], [])

    def test_a_source_flag_or_an_unscreened_record_gets_no_link(self):
        _, ledger = self.held()
        for item, code in zip(ledger["items"].values(),
                              ("E_PROMPT_INJECTION", "E_ANALYSIS_INCOMPLETE")):
            item["failures"] = ["E_NUMBER_MISMATCH", code]
        self.ledger.write_text(json.dumps(ledger))
        report, _ = self.run_private(source_use=grant())
        self.assertEqual(report["links"], [])

    def test_only_output_checks_release_a_link(self):
        """A code outside the list, new or early, gets no link."""
        self.assertEqual(set(qa.CODES) - bridge._OUTPUT_CODES, {
            "E_SOURCE_SHA", "E_HASH_RULE", "E_SOURCE_BODY", "E_DATE", "E_REQUIRED_FIELD",
            "E_MATERIAL_CHANGE", "E_URL_CONFLICT", "E_RETIRED_URL", "E_RIGHTS_WITHHELD",
            "E_RIGHTS_PROJECTION", "E_ANALYSIS_INCOMPLETE", "E_PROMPT_INJECTION"})
        self.assertLessEqual(bridge._OUTPUT_CODES, set(qa.CODES))
        _, ledger = self.held()
        for codes in (["E_NOT_YET_INVENTED"], ["E_NUMBER_MISMATCH", "E_DATE"], []):
            with self.subTest(codes=codes):
                for item in ledger["items"].values():
                    item["failures"] = codes
                self.ledger.write_text(json.dumps(ledger))
                self.assertEqual(self.run_private(source_use=grant())[0]["links"], [])

    def test_owner_withheld_identities_cannot_be_signed_or_admitted(self):
        report, ledger = self.held()
        withheld, other = sorted(ledger["items"])
        envelope = self.sign(report, ledger)
        with patch.dict(mps_recovery.RECORDS, {withheld: ("0" * 64, "held-run")}):
            signed = self.sign(report, ledger)
            self.assertNotIn(withheld, json.dumps(signed))
            self.assertEqual([r["source_identity"] for r in signed["families"][0]["links"]],
                             [other])
            # An envelope that names one anyway (an older or defective signer,
            # with a valid MAC) is refused whole: nothing is written.
            conn = self.public()
            with self.assertRaisesRegex(handoff.HandoffError,
                                        "vietnam_handoff_link_owner_withheld"):
                self.admit(conn, envelope)
            self.assertEqual(self.links(conn), [])

    def test_a_recovery_marker_alone_withholds_the_link(self):
        _, ledger = self.held()
        marked, other = sorted(ledger["items"])
        ledger["items"][marked]["recovery_exception"] = {"decision": mps_recovery.DECISION}
        self.ledger.write_text(json.dumps(ledger))
        report, _ = self.run_private(source_use=grant())
        signed = self.sign(report, json.loads(self.ledger.read_text()))
        self.assertEqual([r["source_identity"] for r in signed["families"][0]["links"]], [other])

    def test_every_real_withheld_identity_is_link_withheld(self):
        """The real pins: 3 November, 5 December and both unreleased batches."""
        for identity in ("mps-vi:1792026540", "mps-vi:1791803388", "mps-vi:1791881212",
                         "mps-vi:1791882878", "mps-vi:1792227611",
                         "mps-vi:1792371761", "mps-vi:1792511119", "mps-vi:1792566483",
                         "mps-vi:1793249662"):
            with self.subTest(identity=identity):
                self.assertTrue(mps_recovery.link_withheld(identity))
        self.assertEqual({i for i in mps_recovery.RECORDS if not mps_recovery.link_withheld(i)},
                         set(mps_recovery.RELEASED))
        self.assertFalse(mps_recovery.link_withheld("mps-vi:1796698893"))

    def test_a_failed_collection_carries_no_link(self):
        from tests.test_collection_attempts import facts, latest
        report, ledger = self.held()
        failed = facts(family=MPS, custody_commit=report["source_git_commit"],
                       latest=latest(result="fetch_failure", health="fail", healthy=False))
        signed = self.sign(report, ledger, collection={MPS: failed})
        self.assertEqual(signed["families"][0].get("links", []), [])
        forged = self.resign(self.sign(report, ledger), lambda body: body["families"][0].update(
            collection=signed["families"][0]["collection"]))
        with self.assertRaisesRegex(handoff.HandoffError,
                                    "vietnam_handoff_collection_failure_has_records"):
            self.verify(forged)

    def test_the_public_side_refuses_a_malformed_or_unauthorized_link(self):
        report, ledger = self.held()
        envelope = self.sign(report, ledger)

        def link(**change):
            return lambda body: body["families"][0]["links"][0].update(change)
        for label, edit in (
                ("title", link(title_original="Synthetic withheld title")),
                ("url", link(canonical_official_url="https://example.org/a-1.html")),
                ("date", link(publisher_posted_date="2020-01-01")),
                ("issuer", link(official_issuer="vn_moit")),
                ("shape", lambda body: body["families"][0].update(links={}))):
            with self.subTest(label), self.assertRaises((handoff.HandoffError, ValueError)):
                self.verify(self.resign(envelope, edit))
        with patch.dict(vn.HOLDS, {MPS: "synthetic explicit MPS hold"}), \
                self.assertRaisesRegex(handoff.HandoffError, "vietnam_handoff_source_hold"):
            self.verify(envelope)
        with self.assertRaisesRegex(handoff.HandoffError, "vietnam_handoff_decision_mismatch"):
            self.verify(envelope, attribution_text="Another fictional decision")

    # -- transport ---------------------------------------------------------

    def test_articles_are_carried_before_links_and_newest_links_first(self):
        report, ledger = self.held()
        full = self.sign(report, ledger)["families"][0]["links"]
        self.assertEqual([r["publisher_posted_date"] for r in full],
                         sorted((r["publisher_posted_date"] for r in full), reverse=True))
        room = 2048 + len(handoff._canonical({"dispositions": {qa.HELD_REVIEW: 2}})) + len(
            handoff._canonical(full[0]))
        with patch.object(handoff, "MAX_BYTES", room):
            cut = self.sign(report, ledger)
        self.assertEqual((cut["families"][0]["links"], cut["deferred"]), (full[:1], 1))

    def test_a_small_envelope_delivers_every_link_in_turn(self):
        """Room for one link a day: the older one crosses on the second day,
        once the private runner's copy of the public database has the newer."""
        report, ledger = self.held()
        full = self.sign(report, ledger)["families"][0]["links"]
        room = 2048 + len(handoff._canonical({"dispositions": {bridge.SETTLED: 2}})) + max(
            len(handoff._canonical(row)) for row in full)
        delivered = []
        for _day in range(3):
            report, _ = self.run_private(source_use=grant())
            with patch.object(handoff, "MAX_BYTES", room):
                envelope = self.sign(report, json.loads(self.ledger.read_text()))
            # self.conn is the one database both sides see, as public main is.
            delivered.append(self.admit(self.conn, envelope)[1])
        self.assertEqual(delivered, [{MPS: {"new": 1}}, {MPS: {"new": 1}}, {MPS: {}}])
        self.assertEqual({r[0] for r in self.links(self.conn)}, set(ledger["items"]))

    def test_a_stored_link_with_another_date_is_still_offered_and_held(self):
        report, ledger = self.held()
        self.admit(self.conn, self.sign(report, ledger))
        self.conn.execute("UPDATE regional_official_source_links SET "
                          "publisher_posted_date='2020-01-01' WHERE source_identity=?",
                          (min(ledger["items"]),))
        report, _ = self.run_private(source_use=grant())
        self.assertEqual([r["source_identity"] for r in report["links"]], [min(ledger["items"])])
        self.assertEqual(self.admit(self.conn, self.sign(report, ledger))[1], {MPS: {
            "held:previously_released_source_version_changed": 1}})

    def test_a_rolled_back_signer_keeps_the_previous_wire_format(self):
        report, ledger = self.held()
        with patch.object(handoff, "SIGN_LINKS", False):
            old = self.sign(report, ledger)
        self.assertNotIn("links", old["families"][0])
        self.assertEqual(self.admit(self.public(), old), ({}, {MPS: {}}))

    def test_the_command_admits_links_and_the_daily_row_reports_them(self):
        report, ledger = self.held()
        path, receipt = self.tmp / "handoff.json", self.tmp / "receipt.json"
        path.write_text(json.dumps(self.sign(report, ledger)))
        self.public().close()
        db = self.tmp / "public.db"

        def run():
            out = io.StringIO()
            with patch.dict(os.environ, {"VIETNAM_PRIVATE_BRIDGE_KEY": BRIDGE_KEY.decode(),
                                         "VIETNAM_SOURCE_USE_REVIEW_KEY": KEY.decode()}), \
                    patch.object(handoff, "DECISIONS", self.decisions()), \
                    patch.object(bridge, "desk_promoted", return_value=True), \
                    contextlib.redirect_stdout(out):
                self.assertEqual(handoff.main(["--database", str(db), "--handoff", str(path)]), 0)
            receipt.write_text(out.getvalue())
            with patch.dict(os.environ, {"IPR_VIETNAM_HANDOFF_RECEIPT": str(receipt)}):
                return json.loads(out.getvalue()), ipr_pipeline._vn_handoff_outcome(
                    MPS, base.RECEIVED)
        printed, row = run()
        self.assertEqual(printed["links_by_family"], {MPS: {"new": 2}})
        self.assertEqual((row.status, row.new_documents, row.error_detail), (
            st.OK, 2, "private bridge: 2 held_review; official_links: 2 new"))
        # The next day's envelope repeats the same links: a quiet day again.
        printed, row = run()
        self.assertEqual(printed["links_by_family"], {MPS: {"unchanged": 2}})
        self.assertEqual((row.status, row.new_documents, row.error_detail), (
            st.OK_NO_PUBLICATIONS, 0, "private bridge: 2 held_review"))


if __name__ == "__main__":
    unittest.main()
