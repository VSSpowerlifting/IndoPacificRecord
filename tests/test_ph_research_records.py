"""Real Philippines research records must not silently claim approval.

Ported from the retired source-lineage, Sanlakas-packet and PCG/PIA validators.
Every flag is required to be present (not merely falsy) and every iterated
collection must be non-empty, so an emptied or renamed record cannot pass.
No network, database or generated output.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PH = ROOT / "research" / "philippines"


def load(relative):
    return json.loads((PH / relative).read_text(encoding="utf-8"))


class LineageRecordsStayUnapproved(unittest.TestCase):
    PILOT_GATES = (
        "source_lineage_human_approved", "origin_issuer_authenticated",
        "repeat_host_dedup_adjudicated", "event_memberships_approved",
        "archival_rights_confirmed", "topic_classifications_approved",
        "timeline_approved", "production_data_write_authorized",
    )
    DOSSIER_PERMISSIONS = (
        "event_grouping_approved", "entity_resolution_approved",
        "topic_classification_approved", "timeline_publication_approved",
        "production_writes_authorized",
    )

    def test_pilot_review_gates_and_issuer_authentication_are_false(self):
        pilot = load("evidence_independence/pilot.json")
        self.assertEqual(pilot["status"], "unsigned_research_only")
        for key in self.PILOT_GATES:
            self.assertIn(key, pilot["review_gates"])
            self.assertIs(pilot["review_gates"][key], False, key)
        hosts = pilot["external_unadmitted_hosts"]
        self.assertTrue(hosts)
        for host in hosts:
            self.assertIn("issuer_authenticated", host)
            self.assertIs(host["issuer_authenticated"], False)

    def test_source_event_candidates_grant_no_permission(self):
        dossier = load("sanlakas_2026/source_event_candidates.json")
        self.assertEqual(dossier["status"],
                         "unsigned_research_candidate_requires_human_review")
        for key in self.DOSSIER_PERMISSIONS:
            self.assertIn(key, dossier["permissions"])
            self.assertIs(dossier["permissions"][key], False, key)
        self.assertTrue(dossier["permissions"])
        self.assertTrue(all(v is False for v in dossier["permissions"].values()))


class PcgPiaSourceRecordStaysUnapproved(unittest.TestCase):
    NO_APPROVAL = (
        "collection_enabled", "production_registered", "archive_capture_present",
        "archival_bytes_verified", "original_issuer_independently_authenticated",
        "html_extraction_reviewed", "full_body_capture_approved",
        "publisher_date_precision_verified", "republishing_rights_approved",
        "indexing_approved", "human_review_complete", "desk_qualification_granted",
    )
    OPEN_CHECKS = {
        "host_access", "author_authentication", "rights_per_piece",
        "date_precision", "canonical_dedup", "text_parsing",
        "event_corroboration",
    }
    EMPTY_PINS = ("archive_identity", "body_sha256", "payload_sha256",
                  "origin_commit", "owner_approval")

    def setUp(self):
        self.packet = load("pcg_pia/source_candidates.json")

    def test_collection_disabled_and_nothing_approved_or_archived(self):
        self.assertEqual(self.packet["state"],
                         "discovery_only_not_archived_or_approved")
        for key in self.NO_APPROVAL:
            self.assertIn(key, self.packet["assertions"])
            self.assertIs(self.packet["assertions"][key], False, key)
        self.assertEqual(set(self.packet["assertions"]), set(self.NO_APPROVAL))
        candidates = self.packet["candidates"]
        self.assertEqual(len(candidates), 5)
        for row in candidates:
            for pin in self.EMPTY_PINS:
                self.assertIn(pin, row)
                self.assertIsNone(row[pin], "%s: %s" % (row["id"], pin))
            self.assertEqual(row["review_status"],
                             "awaiting_human_source_admission")

    def test_all_seven_admission_gates_remain_pending(self):
        checks = self.packet["open_checks"]
        self.assertEqual({c["id"] for c in checks}, self.OPEN_CHECKS)
        self.assertEqual(len(checks), 7)
        self.assertTrue(all(c["status"] == "pending" for c in checks))

    def test_issuer_and_host_stay_separate_and_unverified(self):
        p = self.packet
        self.assertEqual(p["host_institution"],
                         "Philippine Information Agency (PIA)")
        self.assertEqual(p["claimed_original_issuer"],
                         "Philippine Coast Guard (PCG)")
        self.assertIn("independently authenticate", p["claimed_issuer_evidence"])
        self.assertIn("Human source-specific rights review required",
                      p["rights_note"])
        excluded = p["excluded_or_separately_classified_leads"]
        self.assertEqual(len(excluded), 3)
        self.assertTrue(all(x["do_not_admit_as_pcg_or_pnp_issued"] is True
                            for x in excluded))


if __name__ == "__main__":
    unittest.main()
