"""Sunday reconciliation of the week's manuscript (no network, no model).

The editorial packet is rendered by the real handoff code and Dylan's revision
by the real DOCX writer; only the read-only database lookups and the local
policy/inventory fingerprints are patched.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, nullcontext, redirect_stdout
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from core.brief_analyst_feedback import reconcile_feedback
from core.brief_analyst_packet import build_packet
from core.brief_editorial_cycle import (
    KEY, PROVENANCE_KEY, SCHEMA, cycle_provenance, digest, receipt_problems,
)
from core.brief_editorial_evidence import load_editorial_evidence
from scripts import import_brief_manuscript as importer
from scripts.import_brief_manuscript import VISIBLE_SIGNALS, cycle_signals, extract
from scripts.import_brief_manuscript import main as import_main
from scripts.sunday_editor_docx import render_editor_docx
from scripts.sunday_editorial_handoff import render_packet
from scripts.weekly_briefs_saturday_audit import (
    main, packet_kind, parse_saturday_packet, sunday_recheck, write_private_receipt,
)
from tests.test_briefs_editorial_evidence import SAT, manuscript, scaffold as base_scaffold
from tests.test_sunday_automatic_story_selection import selected

NY = ZoneInfo("America/New_York")
SUNDAY = datetime(2026, 10, 11, 15, 0, tzinfo=NY)
AUDIT = "scripts.weekly_briefs_saturday_audit."
BODY = {1: "a" * 300, 2: "b" * 300}
POLICY = {"DECISION_LOG.md": "1" * 64}
REVIEW = {"reviewed_by": "Owner", "review_reference": "source review note 1"}


def scaffold():
    """The shared fixture, with its records dated inside the Oct 4-10 week."""
    draft = base_scaffold()
    for entry, day in zip(draft["source_trail"], ("2026-10-05", "2026-10-06")):
        entry["date"] = day
    return draft


def saturday_receipt(trail):
    first, second = trail[0], trail[1]
    inventory = [{"id": e["record_id"], "desk": e["desk"], "date": e["date"],
                  "reason": "eligible"} for e in trail]
    inventory.append({"id": "JP-W41-01", "desk": "japan", "date": SAT,
                      "reason": "official_link_lane_not_full_text_evidence"})
    pins = [{"id": e["record_id"], "desk": e["desk"], "lane": "production_record",
             "body_sha256": hashlib.sha256(BODY[n].encode()).hexdigest(), "cluster": "c1"}
            for n, e in ((1, first), (2, second))]
    pins.append({"id": "VN-MPS-1791199100", "desk": "vietnam", "lane": "private_research",
                 "body_sha256": "f" * 64, "cluster": "c2"})
    return {"schema": "ipr-sunday-discovery/1", "inventory": inventory,
            "source_pins": pins, "source_accuracy_verified": False,
            "publication_authorized": False, "policy_sha256": digest(POLICY)}


def saturday_packet(receipt, *, provisional=True):
    m = selected()
    m["_story_discovery"] = receipt
    return render_packet(scaffold(), manuscript=m, as_of=SAT,
                         research_evidence=load_editorial_evidence(SAT, SAT),
                         saturday_provisional=provisional)


class SundayRecheck(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.trail = scaffold()["source_trail"]
        self.receipt = saturday_receipt(self.trail)
        self.text = saturday_packet(self.receipt)
        self.packet = self.tmp / "sat.txt"
        self.packet.write_text(self.text, encoding="utf-8")
        self.docx = self.tmp / "dylan.docx"
        self.docx.write_bytes(render_editor_docx(self.text))
        self.marker = self.tmp / "marker.txt"
        self.marker.write_text("2026-10-11\n", encoding="utf-8")
        # Refreshed Sunday state; defaults reproduce Saturday exactly.
        self.inventory = [dict(r) for r in self.receipt["inventory"]]
        self.bodies = {self.trail[0]["record_id"]: BODY[1], self.trail[1]["record_id"]: BODY[2]}
        self.current_trail = [dict(e) for e in self.trail]
        self.policy = dict(POLICY)
        self.week_inventory = {"sources": {"record:1": "2" * 64}, "policy": POLICY}
        self.candidate = dict(scaffold(), manuscript_sha256=self.docx_sha())

    def docx_sha(self):
        return hashlib.sha256(self.docx.read_bytes()).hexdigest()

    def fake_choose(self, sidecar, *, as_of, db, discovery_inventory):
        self.assertEqual(as_of, SAT)
        discovery_inventory.extend(dict(r) for r in self.inventory)
        desks = {r["id"]: r["desk"] for r in self.inventory}
        return [({"id": i, "desk_id": desks[i]}, body) for i, body in self.bodies.items()]

    def run_recheck(self, *, review=True, now=SUNDAY, **kwargs):
        sidecar = dict(scaffold(), source_trail=self.current_trail)
        kwargs.setdefault("candidate", self.candidate)
        kwargs.setdefault("revised_docx", self.docx)
        if review:
            kwargs = dict(REVIEW, **kwargs)
        with ExitStack() as stack:
            stack.enter_context(patch(AUDIT + "live_editorial_desks",
                                      return_value=["china", "japan", "vietnam"]))
            stack.enter_context(patch(AUDIT + "read_only", return_value=nullcontext(None)))
            stack.enter_context(patch(AUDIT + "get_articles_for_desks", return_value=[]))
            stack.enter_context(patch(AUDIT + "build_draft", return_value=sidecar))
            stack.enter_context(patch(AUDIT + "policy_snapshot", side_effect=lambda: self.policy))
            stack.enter_context(patch(AUDIT + "inventory",
                                      side_effect=lambda *a, **k: self.week_inventory))
            stack.enter_context(patch("scripts.sunday_briefs_auto_writer.choose_evidence",
                                      side_effect=self.fake_choose))
            return sunday_recheck(SAT, packet_path=self.packet, marker_path=self.marker,
                                  now=now, **kwargs)

    def test_unchanged_week_passes_and_binds_exact_manuscript_and_docx(self):
        public, private, reconciled = self.run_recheck()
        self.assertEqual(public["status"], "SUNDAY_RECHECKED")
        self.assertEqual(public["schema"], SCHEMA)
        self.assertEqual(public["packet_kind"], "saturday_provisional")
        self.assertEqual(public["collection_day"], "2026-10-11")
        self.assertEqual(public["revised_manuscript_sha256"], self.docx_sha())
        self.assertEqual(public["packet_sha256"],
                         hashlib.sha256(self.packet.read_bytes()).hexdigest())
        self.assertEqual(public["inventory_sha256"], digest(self.week_inventory))
        self.assertEqual(public["research_pins_need_human_verification"], 1)
        self.assertEqual(public["source_claim_review"],
                         {"reviewed_by": "Owner", "reference": "source review note 1"})
        self.assertIsNone(public["change_review"])
        self.assertFalse(public["publication_authorized"])
        self.assertFalse(public["complete_week_claimed"])
        self.assertTrue(all(v == [] for v in private["diff"].values()))
        # The reconciled candidate is what the shared publication contract checks.
        self.assertEqual(reconciled[KEY], public)
        self.assertEqual(receipt_problems(reconciled), [])
        edited = dict(reconciled, title="Changed after the recheck")
        self.assertTrue(receipt_problems(edited))

    def test_complete_week_packet_is_reconciled_the_same_way(self):
        self.text = saturday_packet(self.receipt, provisional=False)
        self.packet.write_text(self.text, encoding="utf-8")
        self.docx.write_bytes(render_editor_docx(self.text))
        self.candidate = dict(scaffold(), manuscript_sha256=self.docx_sha())
        public, _, reconciled = self.run_recheck()
        self.assertEqual(public["packet_kind"], "complete_week")
        self.assertEqual(receipt_problems(reconciled), [])

    def test_recheck_stamps_the_packet_provenance_into_the_bound_manuscript(self):
        provenance = cycle_provenance("IPR-" + SAT)
        for marked in (False, True):
            candidate = dict(self.candidate)
            if marked:
                candidate[PROVENANCE_KEY] = provenance
            with self.subTest(candidate_marked=marked):
                _, _, reconciled = self.run_recheck(candidate=candidate)
                self.assertEqual(reconciled[PROVENANCE_KEY], provenance)
                self.assertEqual(receipt_problems(reconciled), [])
                stripped = {k: v for k, v in reconciled.items() if k != PROVENANCE_KEY}
                self.assertTrue(receipt_problems(stripped))

    def test_recheck_refuses_another_briefs_provenance(self):
        other = cycle_provenance("IPR-" + SAT + "-coast-guard")
        with self.assertRaisesRegex(ValueError, "provenance is for another Brief"):
            self.run_recheck(candidate=dict(self.candidate, **{PROVENANCE_KEY: other}))
        # A revised DOCX drafted from the companion's packet cannot be
        # reconciled under the primary packet.
        companion = self.text.replace("Packet: IPR-" + SAT + "\n",
                                      "Packet: IPR-" + SAT + "-coast-guard\n")
        self.docx.write_bytes(render_editor_docx(companion))
        with self.assertRaisesRegex(ValueError, "another Brief's editorial cycle provenance"):
            self.run_recheck(candidate=dict(scaffold(), manuscript_sha256=self.docx_sha()))

    def test_additional_brief_keeps_its_own_identity_and_analyst_return(self):
        # #946: an additional Brief of the week is IPR-<Saturday>-<slug>.
        primary = "Packet: IPR-" + SAT + "\n"
        self.assertEqual(self.text.count(primary), 1)
        self.text = self.text.replace(primary, "Packet: IPR-" + SAT + "-coast-guard\n")
        self.packet.write_text(self.text, encoding="utf-8")
        self.docx.write_bytes(render_editor_docx(self.text))
        self.candidate = dict(scaffold(), manuscript_sha256=self.docx_sha())
        public, _, reconciled = self.run_recheck()
        self.assertEqual(public["identity"], "IPR-" + SAT + "-coast-guard")
        self.assertEqual(receipt_problems(reconciled), [])
        analyst = {"assignment_sha256": "4" * 64, "feedback_sha256": "5" * 64,
                   "state": "ANALYSIS_RECONCILED"}
        with self.assertRaisesRegex(ValueError, "not for this Brief"):
            self.run_recheck(analyst=dict(analyst, packet="IPR-" + SAT))
        bound = self.run_recheck(analyst=dict(analyst, packet="IPR-" + SAT + "-coast-guard"))[0]
        self.assertNotIn("packet", bound["analyst"])
        for bad in ("IPR-" + SAT + "-Coast", "IPR-" + SAT + "-", "IPR-" + SAT + "x"):
            with self.subTest(identity=bad):
                self.packet.write_text(self.text.replace("IPR-" + SAT + "-coast-guard", bad),
                                       encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "requested Saturday edition"):
                    self.run_recheck()
                self.assertTrue(receipt_problems(dict(reconciled, **{
                    KEY: dict(reconciled[KEY], identity=bad)})))

    def test_packet_kind_comes_from_the_packet_head(self):
        self.assertEqual(packet_kind(self.text.split("\n\n", 1)[0]), "saturday_provisional")
        with self.assertRaises(ValueError):
            packet_kind("INDO-PACIFIC RECORD | BRIEFS EDITORIAL WORKSHEET")

    def test_packet_parser_reads_only_appendix_and_receipt(self):
        parsed = parse_saturday_packet(self.packet, saturday=date(2026, 10, 10))
        self.assertEqual(len(parsed["records"]), len(self.trail))
        self.assertEqual(len(parsed["production_pins"]), 2)
        self.assertIn(("str", "JP-W41-01"), parsed["inventory"])

    def test_each_drift_category_holds(self):
        first = self.trail[0]["record_id"]
        cases = {
            "late_saturday_arrivals": lambda: self.inventory.append(
                {"id": 9001, "desk": "china", "date": SAT, "reason": "eligible"}),
            "backdated_arrivals": lambda: self.inventory.append(
                {"id": 9002, "desk": "china", "date": "2026-10-05", "reason": "eligible"}),
            "removed_from_week": lambda: self.inventory.pop(),
            "eligibility_or_metadata_changed": lambda: self.inventory[0].update(
                reason="rights_withdrawn"),
            "pinned_original_changed": lambda: self.bodies.update({first: "changed " * 50}),
            "pinned_original_no_longer_eligible": lambda: self.bodies.pop(first),
            "newly_eligible_originals": lambda: self.bodies.update({9003: "c" * 300}),
            "appendix_records_changed": lambda: self.current_trail.pop(),
            "policy_or_source_versions_changed": lambda: self.policy.update(
                {"config/sources.json": "3" * 64}),
        }
        for key, mutate in cases.items():
            with self.subTest(key=key):
                self.setUp()
                if key == "newly_eligible_originals":
                    self.inventory.append({"id": 9003, "desk": "china", "date": "2026-10-06",
                                           "reason": "eligible"})
                mutate()
                public, private, reconciled = self.run_recheck()
                self.assertEqual(public["status"], "HELD")
                self.assertIsNone(reconciled)
                self.assertIn(key, public["hold_reasons"])
                self.assertGreater(public["counts"][key], 0)
                self.assertTrue(private["diff"][key])
                self.assertNotIn("diff", public)

    def test_packet_without_policy_fingerprint_needs_adjudication(self):
        del self.receipt["policy_sha256"]
        self.packet.write_text(saturday_packet(self.receipt), encoding="utf-8")
        held = self.run_recheck()[0]
        self.assertEqual(held["status"], "HELD")
        self.assertEqual(held["counts"]["policy_or_source_versions_changed"], 1)

    def test_owner_acknowledges_exact_diff_only(self):
        self.inventory.append({"id": 9001, "desk": "china", "date": SAT, "reason": "eligible"})
        held = self.run_recheck()[0]
        self.assertEqual(held["status"], "HELD")
        wrong = self.run_recheck(acknowledge="0" * 64)[0]
        self.assertEqual(wrong["status"], "HELD")
        # An acknowledgement without a named human review does not clear drift.
        unnamed = self.run_recheck(acknowledge=held["diff_sha256"], review=False)[0]
        self.assertEqual(unnamed["status"], "HELD")
        passed, _, reconciled = self.run_recheck(acknowledge=held["diff_sha256"])
        self.assertEqual(passed["status"], "SUNDAY_RECHECKED")
        self.assertEqual(passed["change_review"]["diff_sha256"], held["diff_sha256"])
        self.assertEqual(receipt_problems(reconciled), [])
        # A further change alters the digest, so the old acknowledgement lapses.
        self.inventory.append({"id": 9002, "desk": "china", "date": SAT, "reason": "eligible"})
        again = self.run_recheck(acknowledge=held["diff_sha256"])[0]
        self.assertEqual(again["status"], "HELD")

    def test_named_source_review_is_required(self):
        held = self.run_recheck(review=False)[0]
        self.assertEqual(held["status"], "HELD")
        self.assertIn("source_to_claim_human_review_missing", held["hold_reasons"])

    def test_candidate_must_be_this_week_and_this_docx(self):
        for candidate in (dict(self.candidate, week_ending="2026-10-03"),
                          dict(self.candidate, manuscript_sha256="0" * 64)):
            with self.subTest(candidate=candidate["week_ending"]), \
                    self.assertRaises(ValueError):
                self.run_recheck(candidate=candidate)
        # A frozen manuscript cannot be reconciled without its revised DOCX.
        with self.assertRaisesRegex(ValueError, "revised manuscript DOCX missing"):
            self.run_recheck(revised_docx=None)

    def test_held_analyst_return_holds(self):
        analyst = {"assignment_sha256": "4" * 64, "feedback_sha256": "5" * 64, "state": "HELD",
                   "packet": "IPR-" + SAT}
        held = self.run_recheck(analyst=analyst)[0]
        self.assertIn("analyst_return_held", held["hold_reasons"])
        passed, _, reconciled = self.run_recheck(analyst=dict(analyst, state="REVIEWED"))
        self.assertEqual(passed["status"], "SUNDAY_RECHECKED")
        self.assertEqual(receipt_problems(reconciled), [])

    def rewrite_docx(self, *, document=None, extra=None):
        source = self.tmp / "src.docx"
        shutil.copy(self.docx, source)
        with ZipFile(source) as old, ZipFile(self.docx, "w") as new:
            for item in old.infolist():
                data = old.read(item.filename)
                if item.filename == "word/document.xml" and document:
                    data = document(data)
                new.writestr(item, data)
            for name, data in (extra or {}).items():
                new.writestr(name, data)

    def test_comments_and_tracked_changes_are_hard_holds(self):
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        comment = ('<w:comments {}><w:comment w:id="0"><w:p><w:r><w:t>Source?</w:t>'
                   '</w:r></w:p></w:comment></w:comments>').format(w).encode()
        tracked = lambda xml: xml.replace(
            b"<w:body>", b'<w:body><w:p><w:ins w:id="1"><w:r><w:t>new</w:t></w:r></w:ins></w:p>', 1)
        for name, kwargs in (("comment", {"extra": {"word/comments.xml": comment}}),
                             ("tracked", {"document": tracked})):
            with self.subTest(name=name):
                self.setUp()
                self.rewrite_docx(**kwargs)
                self.candidate = dict(scaffold(), manuscript_sha256=self.docx_sha())
                held = self.run_recheck()[0]
                self.assertEqual(held["status"], "HELD")
                self.assertIn("revised_manuscript_has_unresolved_comments_or_tracked_changes",
                              held["hold_reasons"])
                # No acknowledgement can clear an unresolved editorial question.
                self.assertEqual(self.run_recheck(acknowledge=held["diff_sha256"])[0]["status"],
                                 "HELD")

    def test_needs_a_collection_after_the_week_ended(self):
        for value in ("2026-10-10", "2026-10-12", "", "not-a-date"):
            with self.subTest(marker=value):
                self.marker.write_text(value, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "since the week ended"):
                    self.run_recheck()
        # Dylan's revision may come back on Monday; Monday's collection covers the week.
        self.marker.write_text("2026-10-12", encoding="utf-8")
        monday = datetime(2026, 10, 12, 15, tzinfo=NY)
        self.assertEqual(self.run_recheck(now=monday)[0]["collection_day"], "2026-10-12")
        self.marker.write_text("2026-10-11", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.run_recheck(now=datetime(2026, 10, 10, 20, tzinfo=NY))

    def test_refuses_receiptless_packets(self):
        ordinary = render_packet(scaffold(), manuscript=manuscript(), as_of=SAT,
                                 research_evidence=load_editorial_evidence(SAT, SAT))
        no_receipt = self.text.replace(
            "DISCOVERY RECEIPT (private, no source body): ", "DISCOVERY NOTE: ")
        for label, text in (("ordinary", ordinary), ("no receipt", no_receipt)):
            with self.subTest(label=label):
                self.packet.write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError):
                    self.run_recheck()

    def test_receipt_is_private_and_never_overwritten(self):
        private = self.run_recheck()[1]
        path = self.tmp / "receipt.json"
        write_private_receipt(path, private)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with self.assertRaises(FileExistsError):
            write_private_receipt(path, private)

    def cli(self, *extra):
        out = io.StringIO()
        private = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, private)
        candidate = self.tmp / "candidate.json"
        candidate.write_text(json.dumps(self.candidate), encoding="utf-8")
        receipt, sidecar = private / "r.json", private / "s.json"
        with patch(AUDIT + "sunday_recheck",
                   side_effect=lambda *a, packet_path, candidate, revised_docx, marker_path,
                   **k: self.run_recheck(**k)), redirect_stdout(out):
            code = main(["--saturday", SAT, "--saturday-packet", str(self.packet),
                         "--candidate", str(candidate), "--revised-docx", str(self.docx),
                         "--receipt-out", str(receipt), "--sidecar-out", str(sidecar),
                         *extra])
        return code, out.getvalue(), receipt, sidecar

    def test_cli_prints_counts_only_and_exits_three_on_hold(self):
        self.inventory.append({"id": 9001, "desk": "china", "date": SAT, "reason": "eligible"})
        code, printed, receipt, sidecar = self.cli("--reviewed-by", "Owner",
                                                   "--review-reference", "note")
        self.assertEqual(code, 3)
        self.assertIn('"HELD"', printed)
        self.assertNotIn("9001", printed)  # exact IDs stay in the private receipt
        self.assertNotIn("Owner", printed)
        late = json.loads(receipt.read_text())["diff"]["late_saturday_arrivals"]
        self.assertEqual(late, [["int", "9001"]])
        self.assertFalse(sidecar.exists())

    def test_cli_writes_reconciled_sidecar_on_pass(self):
        code, _, receipt, sidecar = self.cli("--reviewed-by", "Owner",
                                             "--review-reference", "note")
        self.assertEqual(code, 0)
        self.assertEqual(stat.S_IMODE(os.stat(sidecar).st_mode), 0o600)
        self.assertEqual(receipt_problems(json.loads(sidecar.read_text())), [])

    def analyst_files(self, kind="accepted", week=SAT):
        """A real #956 assignment and owner-reconciled report, nothing mocked."""
        from tests import test_brief_analyst_review as analyst
        text = analyst.worksheet().replace("IPR-2026-11-07", "IPR-" + week)
        manifest = build_packet(text, **analyst.config(text))[0]
        returned = analyst.memo(manifest)
        revised = text.replace(analyst.BEFORE, analyst.AFTER) if kind == "accepted" else text
        report = reconcile_feedback(manifest, returned, revised,
                                    decisions=[analyst.decision(kind)],
                                    owner_review=analyst.owner(returned, revised))
        paths = (self.tmp / "manifest-{}-{}.json".format(kind, week),
                 self.tmp / "feedback-{}-{}.json".format(kind, week))
        for path, data in zip(paths, (manifest, report)):
            path.write_text(json.dumps(data), encoding="utf-8")
        return manifest, report, paths

    def test_cli_binds_a_reconciled_analyst_report(self):
        manifest, report, (m, f) = self.analyst_files()
        code, printed, _, sidecar = self.cli("--reviewed-by", "Owner", "--review-reference",
                                             "note", "--analyst-manifest", str(m),
                                             "--analyst-feedback", str(f))
        self.assertEqual(code, 0)
        bound = json.loads(sidecar.read_text())
        self.assertEqual(bound[KEY]["analyst"], {
            "assignment_sha256": manifest["manifest_sha256"],
            "feedback_sha256": report["feedback_sha256"], "state": "ANALYSIS_RECONCILED"})
        self.assertEqual(receipt_problems(bound), [])
        self.assertNotIn("Fixture owner", printed)

    def test_cli_holds_on_an_unresolved_analyst_finding(self):
        _, report, (m, f) = self.analyst_files("unresolved")
        self.assertEqual(report["state"], "HELD")
        code, printed, receipt, sidecar = self.cli("--reviewed-by", "Owner", "--review-reference",
                                                   "note", "--analyst-manifest", str(m),
                                                   "--analyst-feedback", str(f))
        self.assertEqual(code, 3)
        self.assertIn("analyst_return_held", printed)
        self.assertFalse(sidecar.exists())

    def test_cli_refuses_altered_foreign_or_unpaired_analyst_files(self):
        manifest, report, (m, f) = self.analyst_files("unresolved")
        forged = self.tmp / "forged.json"
        forged.write_text(json.dumps(dict(report, state="ANALYSIS_RECONCILED")), encoding="utf-8")
        _, _, (other_m, other_f) = self.analyst_files(week="2026-10-03")
        for label, extra in (("forged state", ("--analyst-manifest", str(m), "--analyst-feedback", str(forged))),
                             ("other week", ("--analyst-manifest", str(other_m), "--analyst-feedback", str(other_f))),
                             ("mismatched pair", ("--analyst-manifest", str(m), "--analyst-feedback", str(other_f))),
                             ("manifest only", ("--analyst-manifest", str(m)))):
            with self.subTest(label=label):
                with self.assertRaises(SystemExit) as stop:
                    self.cli("--reviewed-by", "Owner", "--review-reference", "note", *extra)
                self.assertEqual(stop.exception.code, 2)

    def test_both_paths_pass_shared_publication_validation_only_as_reconciled(self):
        from core import brief_contract as contract
        from core.desk_registry import load_registry
        self.candidate.update(collection="Indo-Pacific Record Briefs", brief_schema=1)
        _, _, (m, f) = self.analyst_files()
        gate = ("reconcil", "receipt", "Saturday")
        for label, extra in (("no analyst", ()),
                             ("analyst", ("--analyst-manifest", str(m),
                                          "--analyst-feedback", str(f)))):
            with self.subTest(path=label):
                code, _, _, sidecar = self.cli("--reviewed-by", "Owner",
                                               "--review-reference", "note", *extra)
                self.assertEqual(code, 0)
                approved = dict(json.loads(sidecar.read_text()), editorial_status="approved",
                                issue_number=21)
                problems = contract.validate_brief(approved, load_registry())
                self.assertFalse([p for p in problems if any(g in p for g in gate)], problems)
                edited = contract.validate_brief(dict(approved, title="Edited after Sunday"),
                                                 load_registry())
                self.assertIn("Sunday reconciliation does not bind this exact final "
                              "manuscript/week", edited)

    def test_cli_refuses_receipts_inside_the_repository(self):
        candidate = self.tmp / "candidate.json"
        candidate.write_text(json.dumps(self.candidate), encoding="utf-8")
        inside = Path(__file__).resolve().parent / "never-written.json"
        with self.assertRaises(SystemExit) as stop:
            main(["--saturday", SAT, "--saturday-packet", str(self.packet),
                  "--candidate", str(candidate), "--receipt-out", str(inside),
                  "--sidecar-out", str(self.tmp / "s.json")])
        self.assertEqual(stop.exception.code, 2)
        self.assertFalse(inside.exists())


PRIMARY = "IPR-" + SAT
COMPANION = PRIMARY + "-coast-guard"


def edit_in_word(data, *, author="A different writer"):
    """Load-modify-save as an editor would: drop every visible cycle label,
    change the stated author and clear the keywords."""
    from docx import Document
    document = Document(io.BytesIO(data))
    containers = [document] + [part for section in document.sections
                               for part in (section.header, section.footer)]
    for container in containers:
        for paragraph in list(container.paragraphs):
            if any(signal in paragraph.text for signal in VISIBLE_SIGNALS):
                paragraph._element.getparent().remove(paragraph._element)
    document.core_properties.author = author
    document.core_properties.keywords = ""
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def without_custom_property(data):
    """Rewrite the package without the custom-properties part and its references."""
    source, out = ZipFile(io.BytesIO(data)), io.BytesIO()
    with ZipFile(out, "w") as target:
        for info in source.infolist():
            if info.filename == "docProps/custom.xml":
                continue
            body = source.read(info.filename)
            if info.filename in ("_rels/.rels", "[Content_Types].xml"):
                body = re.sub(rb'<(Relationship|Override)[^>]*docProps/custom\.xml"/>', b"", body)
            target.writestr(info, body)
    return out.getvalue()


def drop_hidden_carriers(data, *, docvar=None):
    """Rewrite the package without the custom property; drop or change the docVar."""
    source, out = ZipFile(io.BytesIO(without_custom_property(data))), io.BytesIO()
    with ZipFile(out, "w") as target:
        for info in source.infolist():
            body = source.read(info.filename)
            if info.filename == "word/settings.xml":
                text = body.decode()
                start, end = text.find("<w:docVars>"), text.find("</w:docVars>")
                if docvar is None:
                    text = text[:start] + text[end + len("</w:docVars>"):]
                else:
                    text = text.replace(PRIMARY + '"', docvar + '"')
                body = text.encode()
            target.writestr(info, body)
    return out.getvalue()


class ImportCarriesCycleProvenance(unittest.TestCase):
    """Labels in the DOCX are presentation; hidden provenance is carried forward
    and the sidecar receipt is the gate. Import fails closed."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.provisional = saturday_packet(saturday_receipt(scaffold()["source_trail"]))
        self.ordinary = render_packet(scaffold(), manuscript=manuscript(), as_of=SAT,
                                      research_evidence=load_editorial_evidence(SAT, SAT))

    def write(self, data):
        path = self.tmp / "m.docx"
        path.write_bytes(data)
        return path

    def extract(self, data, **declared):
        path = self.write(data)
        return extract(path, expected_sha256=hashlib.sha256(data).hexdigest(),
                       title_index=0, subtitle_index=1, body_start=2, body_stop=3, **declared)

    def test_writer_hides_the_identity_only_in_saturday_provisional_drafts(self):
        with ZipFile(io.BytesIO(render_editor_docx(self.provisional))) as archive:
            self.assertEqual(cycle_signals(archive), ([PRIMARY, PRIMARY], True))
            self.assertIn("docProps/custom.xml", archive.namelist())
        with ZipFile(io.BytesIO(render_editor_docx(self.ordinary))) as archive:
            self.assertEqual(cycle_signals(archive), ([], False))
            self.assertNotIn("docProps/custom.xml", archive.namelist())

    def test_provisional_draft_imports_with_its_provenance(self):
        result = self.extract(render_editor_docx(self.provisional))
        self.assertEqual(result[PROVENANCE_KEY], cycle_provenance(PRIMARY))
        self.assertIn("manuscript_sha256", result)

    def test_word_edits_that_remove_labels_or_change_the_author_keep_provenance(self):
        edited = edit_in_word(render_editor_docx(self.provisional))
        from docx import Document
        properties = Document(io.BytesIO(edited)).core_properties
        self.assertEqual(properties.author, "A different writer")
        with ZipFile(io.BytesIO(edited)) as archive:
            # Every visible signal is gone; only the hidden carriers remain.
            self.assertEqual(cycle_signals(archive), ([PRIMARY, PRIMARY], False))
        self.assertEqual(self.extract(edited)[PROVENANCE_KEY], cycle_provenance(PRIMARY))
        with self.assertRaisesRegex(ValueError, "cannot be imported as an independent Brief"):
            self.extract(edited, independent=True)

    def test_one_surviving_carrier_is_enough(self):
        edited = edit_in_word(without_custom_property(render_editor_docx(self.provisional)))
        self.assertEqual(self.extract(edited)[PROVENANCE_KEY], cycle_provenance(PRIMARY))

    def test_without_hidden_provenance_import_needs_an_honest_declaration(self):
        labelled = drop_hidden_carriers(render_editor_docx(self.provisional))
        with self.assertRaisesRegex(ValueError, "declare --saturday-packet or --independent"):
            self.extract(labelled)
        # A visible label still marks the draft as cycle-derived.
        with self.assertRaisesRegex(ValueError, "cannot be imported as an independent Brief"):
            self.extract(labelled, independent=True)
        self.assertEqual(self.extract(labelled, saturday_packet=self.provisional)[PROVENANCE_KEY],
                         cycle_provenance(PRIMARY))
        bare = edit_in_word(labelled)
        with self.assertRaisesRegex(ValueError, "declare --saturday-packet or --independent"):
            self.extract(bare)

    def test_legacy_complete_week_and_independent_manuscripts(self):
        # Activation stays off: an ordinary packet's DOCX carries no provenance,
        # and imports only once its origin is declared.
        data = render_editor_docx(self.ordinary)
        with self.assertRaisesRegex(ValueError, "declare --saturday-packet or --independent"):
            self.extract(data)
        independent = self.extract(data, independent=True)
        self.assertNotIn(PROVENANCE_KEY, independent)
        self.assertEqual(receipt_problems(dict(scaffold(), **independent)), [])
        declared = self.extract(data, saturday_packet=self.ordinary)
        self.assertEqual(declared[PROVENANCE_KEY], cycle_provenance(PRIMARY))
        self.assertTrue(receipt_problems(dict(scaffold(), **declared)))

    def test_conflicting_provenance_is_refused(self):
        data = render_editor_docx(self.provisional)
        companion = self.provisional.replace("Packet: " + PRIMARY + "\n",
                                              "Packet: " + COMPANION + "\n")
        with self.assertRaisesRegex(ValueError, "different Brief than the packet"):
            self.extract(data, saturday_packet=companion)
        with self.assertRaisesRegex(ValueError, "carriers disagree"):
            # The docVar now says companion; the custom property still says primary.
            source, out = ZipFile(io.BytesIO(data)), io.BytesIO()
            with ZipFile(out, "w") as target:
                for info in source.infolist():
                    body = source.read(info.filename)
                    if info.filename == "word/settings.xml":
                        body = body.replace(PRIMARY.encode() + b'"', COMPANION.encode() + b'"')
                    target.writestr(info, body)
            self.extract(out.getvalue())
        with self.assertRaisesRegex(ValueError, "not a weekend editorial cycle"):
            self.extract(drop_hidden_carriers(data, docvar="IPR-not-a-week"))
        with self.assertRaisesRegex(ValueError, "not both"):
            self.extract(data, saturday_packet=self.provisional, independent=True)
        with self.assertRaisesRegex(ValueError, "no single Packet"):
            self.extract(data, saturday_packet="no header here")

    def test_cli_requires_one_declaration_and_writes_nothing_on_refusal(self):
        path = self.write(render_editor_docx(self.ordinary))
        packet = self.tmp / "packet.txt"
        packet.write_text(self.ordinary, encoding="utf-8")
        out = self.tmp / "out.json"
        args = [str(path), "--expected-sha256", hashlib.sha256(path.read_bytes()).hexdigest(),
                "--title-index", "0", "--subtitle-index", "1", "--body-start", "2",
                "--body-stop", "3", "--out", str(out)]
        for extra in ([], ["--independent", "--saturday-packet", str(packet)]):
            with self.subTest(extra=extra), redirect_stdout(io.StringIO()), \
                    patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit) as stop:
                import_main(args + extra)
            self.assertEqual(stop.exception.code, 2)
            self.assertFalse(out.exists())
        import_main(args + ["--saturday-packet", str(packet)])
        self.assertEqual(json.loads(out.read_text())[PROVENANCE_KEY], cycle_provenance(PRIMARY))


class ImportNeverLosesContent(unittest.TestCase):
    """Whatever a snapshot cannot hold stops the import and is named with its place."""

    LINK = "https://ministry.example/statement"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def build(self, second="", *, blocks="", parts=(), rels=""):
        """A synthetic manuscript; ``second`` is the inside of body paragraph 3."""
        def p(inner):
            return "<w:p>%s</w:p>" % inner
        body = (p(self.run_xml("A title")) + p(self.run_xml("A standfirst"))
                + p(self.run_xml("First passage.")) + p(second or self.run_xml("Second passage."))
                + blocks + p(self.run_xml("Third passage.")))
        out = io.BytesIO()
        with ZipFile(out, "w") as archive:
            archive.writestr("word/document.xml", (
                '<w:document xmlns:w="%s" xmlns:r="%s" xmlns:mc="urn:mc" xmlns:a="urn:a">'
                "<w:body>%s<w:sectPr/></w:body></w:document>") % (
                    importer.W[1:-1], importer.R[1:-1], body))
            archive.writestr("word/_rels/document.xml.rels", (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId9" Type="http://x/hyperlink" Target="%s" TargetMode="External"/>'
                "%s</Relationships>") % (self.LINK, rels))
            for name, text in parts:
                archive.writestr(name, text)
        path = self.tmp / "manuscript.docx"
        path.write_bytes(out.getvalue())
        return path

    @staticmethod
    def run_xml(text, properties=""):
        return '<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>' % (properties, text)

    def extract(self, path, body_stop=5, **options):
        return extract(path, expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                       title_index=0, subtitle_index=1, body_start=2, body_stop=body_stop,
                       independent=True, **options)

    def field(self, code, shown="the ministry said"):
        mark = '<w:r><w:fldChar w:fldCharType="%s"/></w:r>'
        half = code.index(" ", 1)  # Word splits long instructions across runs
        return (mark % "begin"
                + "".join("<w:r><w:instrText>%s</w:instrText></w:r>" % part
                          for part in (code[:half], code[half:]))
                + mark % "separate" + self.run_xml(shown) + mark % "end")

    def test_every_form_of_web_link_is_carried(self):
        quoted = "HYPERLINK &quot;%s&quot;" % self.LINK
        cases = {
            "link": ('<w:hyperlink r:id="rId9">%s</w:hyperlink>', self.LINK),
            "page locator": ('<w:hyperlink r:id="rId9" w:anchor="page=4">%s</w:hyperlink>',
                             self.LINK + "#page=4"),
            "simple field": ('<w:fldSimple w:instr=" ' + quoted + ' ">%s</w:fldSimple>', self.LINK),
            "field code": (self.field(" " + quoted + " \\o &quot;A tip&quot; \\t &quot;_blank&quot; "),
                           self.LINK),
            "field code locator": (self.field(quoted + " \\l &quot;page=4&quot;"),
                                   self.LINK + "#page=4"),
            "content control": ("<w:sdt><w:sdtPr/><w:sdtContent>"
                                '<w:hyperlink r:id="rId9">%s</w:hyperlink>'
                                "</w:sdtContent></w:sdt>", self.LINK),
        }
        for label, (xml, url) in cases.items():
            with self.subTest(label):
                xml = xml.replace("%s", self.run_xml("the ministry said"))
                result = self.extract(self.build(self.run_xml("On Monday ") + xml + self.run_xml(".")))
                self.assertEqual(result["body_paragraphs"][1], [
                    {"text": "On Monday "}, {"text": "the ministry said", "source": "s1"},
                    {"text": "."}])
                self.assertEqual(result["publisher_references"], [{"id": "s1", "url": url}])

    def test_a_link_inside_the_manuscript_keeps_its_words(self):
        for xml in ('<w:hyperlink w:anchor="_Ref1">%s</w:hyperlink>',
                    self.field("HYPERLINK \\l &quot;_Ref1&quot;", "see above")):
            report = []
            result = self.extract(self.build(xml.replace("%s", self.run_xml("see above"))),
                                  report=report)
            self.assertEqual(result["body_paragraphs"][1], [{"text": "see above"}])
            self.assertEqual(result["publisher_references"], [])
            self.assertIn("1 link(s) to another place in the manuscript", "\n".join(report))

    def test_breaks_tabs_and_special_hyphens_never_join_or_drop_words(self):
        result = self.extract(self.build(
            "<w:r><w:t>one</w:t><w:br/><w:t>two</w:t><w:tab/><w:t>F</w:t>"
            '<w:noBreakHyphen/><w:t>16</w:t><w:br w:type="page"/></w:r>'))
        self.assertEqual(result["body_paragraphs"][1], [{"text": "one\ntwo\tF\u201116"}])

    def test_what_a_snapshot_cannot_hold_is_refused_by_name_and_place(self):
        notes = ('<w:%ss xmlns:w="' + importer.W[1:-1] + '"><w:%s w:id="2"><w:p><w:r>'
                 "<w:t>Synthetic note text.</w:t></w:r></w:p></w:%s></w:%ss>")
        said = self.run_xml("The minister spoke.")
        drawing = "<w:r><mc:AlternateContent><mc:Choice><w:drawing>%s</w:drawing></mc:Choice>" \
                  "</mc:AlternateContent></w:r>"
        cases = {
            "a footnote ('Synthetic note text.')": said + '<w:r><w:footnoteReference w:id="2"/></w:r>',
            "an endnote ('Synthetic note text.')": said + '<w:r><w:endnoteReference w:id="2"/></w:r>',
            "a Word field (ADDIN ZOTERO_ITEM)": said + self.field("ADDIN ZOTERO_ITEM CSL_CITATION {}"),
            "a text box ('Boxed words')": said + drawing % (
                "<w:txbxContent><w:p>%s</w:p></w:txbxContent>" % self.run_xml("Boxed words")),
            "a picture or drawing": said + drawing % "",
            "an equation": said + "<m:oMath xmlns:m='urn:m'/>",
            "struck-through text ('gone')": said + self.run_xml("gone", "<w:rPr><w:strike/></w:rPr>"),
            "hidden text ('secret')": said + self.run_xml("secret", "<w:rPr><w:vanish/></w:rPr>"),
            "a link whose address is missing": said + (
                '<w:hyperlink r:id="rId404">%s</w:hyperlink>' % self.run_xml("lost")),
            "a Word element this import does not know (ruby)": said + "<w:r><w:ruby/></w:r>",
        }
        parts = [("word/%ss.xml" % kind, notes % ((kind,) * 4)) for kind in ("footnote", "endnote")]
        for expected, xml in cases.items():
            with self.subTest(expected), self.assertRaises(ValueError) as refused:
                self.extract(self.build(xml, parts=parts))
            self.assertIn("body, paragraph 3 ('The minister spoke.", str(refused.exception))
            self.assertIn(expected, str(refused.exception))

    STYLES = ('<w:styles xmlns:w="' + importer.W[1:-1] + '">'
              '<w:style w:styleId="Gone"><w:rPr><w:strike/></w:rPr></w:style>'
              '<w:style w:styleId="Power"><w:rPr><w:vertAlign w:val="superscript"/></w:rPr></w:style>'
              '<w:style w:styleId="Heir"><w:basedOn w:val="Power"/></w:style>'
              '<w:style w:styleId="Dots"><w:pPr><w:numPr/></w:pPr></w:style></w:styles>')

    def test_type_that_changes_what_plain_text_says_is_refused(self):
        parts = [("word/styles.xml", self.STYLES)]
        raised = '<w:rPr><w:vertAlign w:val="%s"/></w:rPr>'
        styled = '<w:rPr><w:rStyle w:val="%s"/></w:rPr>'
        for expected, properties, words in (
                ("raised text ('6')", raised % "superscript", "6"),
                ("lowered text ('2')", raised % "subscript", "2"),
                ("raised text ('6')", styled % "Heir", "6"),
                ("struck-through text ('gone')", styled % "Gone", "gone")):
            with self.subTest(expected, properties=properties), \
                    self.assertRaises(ValueError) as refused:
                self.extract(self.build(self.run_xml("about 10") + self.run_xml(words, properties),
                                        parts=parts))
            self.assertIn("body, paragraph 3 ('about 10", str(refused.exception))
            self.assertIn(expected, str(refused.exception))
        for properties, words in ((raised % "superscript", "th"), (raised % "baseline", "6"),
                                  ('<w:rPr><w:rStyle w:val="Gone"/><w:strike w:val="0"/></w:rPr>',
                                   "kept")):
            with self.subTest(words, properties=properties):
                result = self.extract(self.build(
                    self.run_xml("the 5") + self.run_xml(words, properties), parts=parts))
                self.assertEqual(result["body_paragraphs"][1], [{"text": "the 5" + words}])

    def test_list_styles_and_page_headers_are_reported(self):
        report = []
        header = '<w:hdr xmlns:w="%s"><w:p>%s</w:p></w:hdr>' % (
            importer.W[1:-1], self.run_xml("Draft for review"))
        self.extract(self.build('<w:pPr><w:pStyle w:val="Dots"/></w:pPr>' + self.run_xml("A point"),
                                parts=[("word/styles.xml", self.STYLES),
                                       ("word/header1.xml", header)]), report=report)
        shown = "\n".join(report)
        self.assertIn("bullets or numbers are not carried; type any the text relies on: paragraph(s) 3", shown)
        self.assertIn("NOT imported, page header: 'Draft for review'", shown)

    def test_a_section_heading_in_the_body_is_refused_and_named(self):
        styles = ('<w:styles xmlns:w="' + importer.W[1:-1] + '">'
                  '<w:style w:styleId="H2"><w:name w:val="heading 2"/></w:style>'
                  '<w:style w:styleId="Mine"><w:basedOn w:val="H2"/></w:style>'
                  '<w:style w:styleId="Level"><w:pPr><w:outlineLvl w:val="1"/></w:pPr></w:style>'
                  '<w:style w:styleId="Top"><w:name w:val="Title"/></w:style>'
                  '<w:style w:styleId="Under"><w:name w:val="Subtitle"/></w:style>'
                  '<w:style w:styleId="Free"><w:name w:val="Heading-free body"/></w:style>'
                  '<w:style w:styleId="Case"><w:name w:val="Title case body"/></w:style>'
                  '<w:style w:styleId="Plain"><w:name w:val="Body Text"/><w:basedOn w:val="H2"/>'
                  '<w:pPr><w:outlineLvl w:val="9"/></w:pPr></w:style></w:styles>')
        named = '<w:pPr><w:pStyle w:val="%s"/></w:pPr>' + self.run_xml("What comes next")
        direct = '<w:pPr><w:outlineLvl w:val="0"/></w:pPr>' + self.run_xml("What comes next")
        for xml in (named % "H2", named % "Mine", named % "Level", named % "Top",
                    named % "Under", direct):
            with self.subTest(xml), self.assertRaisesRegex(
                    ValueError, r"body, paragraph 3 \('What comes next'\): a section heading"):
                self.extract(self.build(xml, parts=[("word/styles.xml", styles)]))
        for style in ("Plain", "Free", "Case"):
            with self.subTest(style=style):
                result = self.extract(self.build(named % style, parts=[("word/styles.xml", styles)]))
                self.assertEqual(result["body_paragraphs"][1], [{"text": "What comes next"}])

    def test_the_script_runs_by_the_path_the_guide_gives(self):
        done = subprocess.run([sys.executable, "scripts/import_brief_manuscript.py", "--help"],
                              cwd=Path(importer.__file__).resolve().parents[1],
                              env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"},
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_heading_refusal_does_not_invite_restyling_it_as_body_text(self):
        styles = [("word/styles.xml", '<w:styles xmlns:w="%s"><w:style w:styleId="H2">'
                   '<w:name w:val="heading 2"/></w:style></w:styles>' % importer.W[1:-1])]
        heading = '<w:pPr><w:pStyle w:val="H2"/></w:pPr>' + self.run_xml("What comes next")
        with self.assertRaises(ValueError) as refused:
            self.extract(self.build(heading, parts=styles))
        message = str(refused.exception)
        self.assertIn("Delete each section heading from the Word file; do not only change its "
                      "style", message)
        self.assertIn("count --body-start and --body-stop again", message)
        self.assertNotIn("Correct each in Word", message)
        with self.assertRaises(ValueError) as refused:
            self.extract(self.build('<w:r><w:rPr><w:vanish/></w:rPr><w:t>hidden</w:t></w:r>'))
        self.assertIn("Correct each in Word", str(refused.exception))
        self.assertNotIn("section heading", str(refused.exception))

    def test_the_headings_of_our_own_editor_document_are_refused(self):
        from docx import Document
        data = render_editor_docx(render_packet(
            scaffold(), manuscript=manuscript(), as_of=SAT,
            research_evidence=load_editorial_evidence(SAT, SAT)))
        paragraphs = Document(io.BytesIO(data)).paragraphs
        headings = [i for i, p in enumerate(paragraphs)
                    if i > 1 and p.text.strip() and p.style.name.startswith("Heading")]
        self.assertTrue(headings)
        path = self.tmp / "editor.docx"
        path.write_bytes(data)
        with self.assertRaises(ValueError) as refused:
            extract(path, expected_sha256=hashlib.sha256(data).hexdigest(), title_index=0,
                    subtitle_index=1, body_start=2, body_stop=len(paragraphs), independent=True)
        for index in headings:
            self.assertRegex(str(refused.exception),
                             r"body, paragraph %d \(.*\): a section heading" % index)

    def test_a_line_break_inside_a_paragraph_is_reported(self):
        report = []
        self.extract(self.build("<w:r><w:t>one</w:t><w:br/><w:t>two</w:t></w:r>"), report=report)
        self.assertIn("(Shift+Enter) shows as a space on the page; use Enter to start a new "
                      "paragraph: paragraph(s) 3", "\n".join(report))

    def test_blocks_between_body_paragraphs_are_refused_and_named(self):
        cell = "<w:p>%s</w:p>" % self.run_xml("Cell words")
        for expected, xml in (
                ("a table", "<w:tbl><w:tr><w:tc>%s</w:tc></w:tr></w:tbl>" % cell),
                ("a content control", "<w:sdt><w:sdtContent>%s</w:sdtContent></w:sdt>" % cell)):
            with self.subTest(expected), self.assertRaisesRegex(
                    ValueError, r"body, before paragraph 4: %s \('Cell words'\)" % expected):
                self.extract(self.build(blocks=xml))

    def test_unresolved_changes_and_comments_are_refused(self):
        for name, wanted in (("ins", "tracked changes"), ("moveFrom", "tracked changes"),
                             ("moveTo", "tracked changes")):
            with self.subTest(name), self.assertRaisesRegex(
                    ValueError, wanted + r".*\(paragraph 3\)"):
                self.extract(self.build("<w:%s>%s</w:%s>" % (name, self.run_xml("moved"), name)))
        with self.assertRaisesRegex(ValueError, "comments"):
            self.extract(self.build(self.run_xml("x") + '<w:r><w:commentReference w:id="0"/></w:r>'))
        # Every problem is listed at once, so one pass in Word can settle them.
        with self.assertRaisesRegex(ValueError, r"(?s)tracked changes.*comments.*a footnote"):
            self.extract(self.build(
                "<w:ins>%s</w:ins>" % self.run_xml("new") + '<w:r><w:commentReference w:id="0"/>'
                '<w:footnoteReference w:id="7"/></w:r>'))
        # A drawing's own outline uses the word moveTo; it is not a revision.
        with self.assertRaisesRegex(ValueError, "a picture or drawing"):
            self.extract(self.build("<w:r><w:drawing><a:moveTo/></w:drawing></w:r>"))

    def test_text_outside_the_chosen_positions_is_reported(self):
        report = []
        result = self.extract(self.build(), body_stop=4, report=report)
        self.assertEqual(len(result["body_paragraphs"]), 2)
        self.assertIn("NOT imported", "\n".join(report))
        self.assertIn("paragraph 4: 'Third passage.'", report[-1])
        for stop in (6, 2):
            with self.subTest(stop=stop), self.assertRaisesRegex(ValueError, "5 paragraphs"):
                self.extract(self.build(), body_stop=stop)

    def test_type_moved_up_or_down_by_position_is_refused_like_superscript(self):
        parts = [("word/styles.xml", '<w:styles xmlns:w="%s"><w:style w:styleId="Up"><w:rPr>'
                  '<w:position w:val="8"/></w:rPr></w:style></w:styles>' % importer.W[1:-1])]
        moved = '<w:rPr><w:position w:val="%s"/></w:rPr>'
        for expected, properties in (
                ("raised text ('6')", moved % "12"),
                ("lowered text ('6')", moved % "-6"),
                ("raised text ('6')", '<w:rPr><w:rStyle w:val="Up"/></w:rPr>'),
                ("raised text ('6')",
                 '<w:rPr><w:position w:val="4"/><w:vertAlign w:val="baseline"/></w:rPr>')):
            with self.subTest(expected, properties=properties), \
                    self.assertRaises(ValueError) as refused:
                self.extract(self.build(self.run_xml("10") + self.run_xml("6", properties),
                                        parts=parts))
            self.assertIn(expected, str(refused.exception))
        # Unmoved type, an ordinal and a moved run without words lose nothing.
        for words, properties in (("6", moved % "0"), ("th", moved % "6"), (" ", moved % "6"),
                                  ("6", '<w:rPr><w:rStyle w:val="Up"/><w:position w:val="0"/></w:rPr>')):
            with self.subTest(words, properties=properties):
                result = self.extract(self.build(
                    self.run_xml("the 5") + self.run_xml(words, properties), parts=parts))
                self.assertEqual(result["body_paragraphs"][1], [{"text": "the 5" + words}])

    def test_a_page_or_column_break_inside_a_paragraph_keeps_words_apart(self):
        for kind in ("page", "column"):
            mark = '<w:r><w:br w:type="%s"/></w:r>' % kind
            with self.subTest(kind):
                result = self.extract(self.build(
                    self.run_xml("end of page") + mark + mark + self.run_xml("next page") + mark))
                self.assertEqual(result["body_paragraphs"][1], [{"text": "end of page\nnext page"}])
                for before, after in (("one ", "two"), ("one", " two")):
                    result = self.extract(self.build(
                        self.run_xml(before) + mark + self.run_xml(after)))
                    self.assertEqual(result["body_paragraphs"][1], [{"text": "one two"}])
                # A break before the first word adds nothing; beside a link it stays outside.
                result = self.extract(self.build(
                    mark + '<w:hyperlink r:id="rId9">%s</w:hyperlink>' % self.run_xml("linked")
                    + mark + self.run_xml("after")))
                self.assertEqual(result["body_paragraphs"][1], [
                    {"text": "linked", "source": "s1"}, {"text": "\nafter"}])

    def test_formatting_that_plain_text_drops_is_reported_not_refused(self):
        parts = [("word/styles.xml", '<w:styles xmlns:w="%s">'
                  '<w:style w:styleId="Lean"><w:rPr><w:i/></w:rPr></w:style>'
                  '<w:style w:styleId="Loud"><w:rPr><w:caps/></w:rPr></w:style></w:styles>'
                  % importer.W[1:-1])]
        styled = '<w:rPr><w:rStyle w:val="%s"/></w:rPr>'
        caps = "shown in capitals"
        changed = "tracked formatting changes"
        lit = "highlighted text"
        italic = "bold, italic or underlined type is not carried: paragraph(s) 3"
        for expected, xml in (
                (italic, self.run_xml("word", styled % "Lean")),
                (italic, '<w:pPr><w:pStyle w:val="Lean"/></w:pPr>' + self.run_xml("word")),
                (caps, self.run_xml("word", styled % "Loud")),
                (caps, self.run_xml("word", "<w:rPr><w:smallCaps/></w:rPr>")),
                (changed, self.run_xml("word", '<w:rPr><w:rPrChange w:id="1"><w:rPr><w:strike/>'
                                               "</w:rPr></w:rPrChange></w:rPr>")),
                (changed, '<w:pPr><w:pPrChange w:id="1"><w:pPr/></w:pPrChange></w:pPr>'
                          + self.run_xml("word")),
                (lit, self.run_xml("word", '<w:rPr><w:highlight w:val="yellow"/></w:rPr>'))):
            with self.subTest(expected, xml=xml):
                report = []
                result = self.extract(self.build(xml, parts=parts), report=report)
                self.assertEqual(result["body_paragraphs"][1], [{"text": "word"}])
                line = next(line for line in report if expected in line)
                self.assertTrue(line.endswith("paragraph(s) 3"), line)
        report = []
        self.extract(self.build(self.run_xml("word", '<w:rPr><w:highlight w:val="none"/></w:rPr>')),
                     report=report)
        for absent in (caps, changed, lit, "underlined type"):
            self.assertNotIn(absent, "\n".join(report))

    def test_emphasis_from_a_character_style_or_underline_is_reported(self):
        parts = [("word/styles.xml", '<w:styles xmlns:w="%s">'
                  '<w:style w:type="character" w:styleId="Strong"><w:rPr><w:b/></w:rPr></w:style>'
                  '<w:style w:type="character" w:styleId="Scored"><w:rPr><w:u w:val="double"/>'
                  '</w:rPr></w:style>'
                  '<w:style w:type="character" w:styleId="Hyperlink"><w:rPr><w:u w:val="single"/>'
                  '</w:rPr></w:style>'
                  '<w:style w:type="paragraph" w:styleId="Head"><w:rPr><w:b/></w:rPr></w:style>'
                  '</w:styles>' % importer.W[1:-1])]
        styled = '<w:rPr><w:rStyle w:val="%s"/></w:rPr>'
        lined = '<w:rPr><w:u w:val="%s"/></w:rPr>'
        linked = '<w:hyperlink r:id="rId9">%s</w:hyperlink>'

        def dropped(xml):
            report = []
            self.extract(self.build(xml, parts=parts), report=report)
            return [line for line in report if "underlined type is not carried" in line]

        for xml in (self.run_xml("never", styled % "Strong"), self.run_xml("never", styled % "Scored"),
                    self.run_xml("never", lined % "single")):
            with self.subTest(xml=xml):
                line, = dropped(xml)
                self.assertTrue(line.endswith("paragraph(s) 3"), line)
        for xml in (self.run_xml("word", lined % "none"), self.run_xml(" ", lined % "single"),
                    linked % self.run_xml("a link", styled % "Hyperlink"),
                    linked % self.run_xml("a link", lined % "single"),
                    '<w:pPr><w:pStyle w:val="Head"/></w:pPr>' + self.run_xml("A heading")):
            with self.subTest(xml=xml):
                self.assertEqual(dropped(xml), [])

    def test_a_paragraph_with_no_style_has_the_default_styles_formatting(self):
        def styles(properties):
            return [("word/styles.xml", '<w:styles xmlns:w="%s">'
                     '<w:style w:type="paragraph" w:default="1" w:styleId="Base">'
                     '<w:rPr>%s</w:rPr></w:style>'
                     '<w:style w:type="paragraph" w:styleId="Clean"/></w:styles>'
                     % (importer.W[1:-1], properties))]
        for properties, expected in (("<w:strike/>", "struck-through text"),
                                     ("<w:vanish/>", "hidden text")):
            with self.subTest(expected), self.assertRaisesRegex(ValueError, expected):
                self.extract(self.build(parts=styles(properties)))
        # A paragraph that names another style does not take the default's.
        clean = '<w:pPr><w:pStyle w:val="Clean"/></w:pPr>'
        with self.assertRaises(ValueError) as refused:
            self.extract(self.build(clean + self.run_xml("kept"), parts=styles("<w:strike/>")))
        self.assertNotIn("paragraph 3", str(refused.exception))

    def test_a_struck_run_with_nothing_to_read_is_not_refused(self):
        struck = "<w:rPr><w:strike/></w:rPr>"
        for xml, expected in (("<w:r>%s</w:r>" % struck, "ab"),
                              (self.run_xml("", struck), "ab"),
                              (self.run_xml(" ", struck), "a b")):
            with self.subTest(xml=xml):
                result = self.extract(self.build(self.run_xml("a") + xml + self.run_xml("b")))
                self.assertEqual(result["body_paragraphs"][1], [{"text": expected}])
        with self.assertRaisesRegex(ValueError, "struck-through text"):
            self.extract(self.build(self.run_xml("a") + "<w:r>%s<w:noBreakHyphen/></w:r>" % struck))

    def moved_main_part(self, name):
        """The synthetic manuscript with its text stored under ``name``."""
        source, out = ZipFile(self.build()), io.BytesIO()
        folder, _, base = name.rpartition("/")
        with ZipFile(out, "w") as target:
            for info in source.infolist():
                renamed = {"word/document.xml": name,
                           "word/_rels/document.xml.rels": folder + "/_rels/" + base + ".rels"}
                target.writestr(renamed.get(info.filename, info.filename),
                                source.read(info.filename))
            target.writestr("_rels/.rels", (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                'relationships/officeDocument" Target="/%s"/></Relationships>') % name)
        path = self.tmp / "moved.docx"
        path.write_bytes(out.getvalue())
        return path

    def test_the_main_part_is_found_through_the_package_relationship(self):
        result = self.extract(self.moved_main_part("word/document2.xml"))
        self.assertEqual(result["body_paragraphs"][0], [{"text": "First passage."}])
        with self.assertRaisesRegex(ValueError, "unusual place.*Save"):
            self.extract(self.moved_main_part("content/main.xml"))

    def test_the_command_says_what_it_carried_and_refuses_in_plain_words(self):
        def run(path, out):
            streams = io.StringIO(), io.StringIO()
            args = [str(path), "--expected-sha256", hashlib.sha256(path.read_bytes()).hexdigest(),
                    "--title-index", "0", "--subtitle-index", "1", "--body-start", "2",
                    "--body-stop", "5", "--independent", "--out", str(out)]
            with redirect_stdout(streams[0]), patch("sys.stderr", streams[1]):
                try:
                    import_main(args)
                    code = 0
                except SystemExit as stop:
                    code = stop.code
            return code, streams[0].getvalue(), streams[1].getvalue()

        out = self.tmp / "out.json"
        path = self.build('<w:hyperlink r:id="rId9">%s</w:hyperlink>' % self.run_xml("A linked line"))
        code, shown, _ = run(path, out)
        self.assertEqual(code, 0)
        for line in ("body: 3 paragraph(s)", "links: 1, to 1 web address(es)", "s1 " + self.LINK,
                     "notes: 0"):
            self.assertIn(line, shown)
        before = out.read_bytes()
        code, _, error = run(path, out)
        self.assertEqual((code, out.read_bytes()), (2, before))
        self.assertIn("already exists", error)
        other = self.tmp / "other.json"
        path = self.build(self.run_xml("x") + '<w:r><w:footnoteReference w:id="7"/></w:r>')
        code, _, error = run(path, other)
        self.assertEqual(code, 2)
        self.assertTrue(error.startswith("REFUSED: nothing was imported."))
        path.write_bytes(b"an old .doc file")
        code, _, error = run(path, other)
        self.assertEqual(code, 2)
        self.assertIn("not a readable Word .docx", error)
        self.assertFalse(other.exists())


if __name__ == "__main__":
    unittest.main()
