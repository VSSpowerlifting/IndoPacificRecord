"""Offline private UNSIGNED human source-review worksheet tests."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.regional_typed_human_review_prep import (
    HumanReviewWorksheetError, REVIEW_FIELDS, create_unsigned_worksheet,
)
from core.regional_typed_research_holds import canonical
from tests.test_regional_typed_research_holds import fixture
from tests.rendered_text import assert_not_rendered


class TypedHumanReviewPreparationTests(unittest.TestCase):
    def test_real_six_research_sources_all_unsigned_and_held(self):
        inventory, rows = fixture()
        worksheet = create_unsigned_worksheet(inventory, rows)
        self.assertEqual(worksheet["schema"],
                         "ipr-regional-typed-source-human-review-worksheet/1")
        self.assertEqual(worksheet["source_count"], 6)
        self.assertEqual(len(worksheet["records"]), 6)
        self.assertEqual({r["desk"] for r in worksheet["records"]},
                         {"japan", "vietnam"})
        self.assertTrue(worksheet["all_records_remain_held"])
        for key in ("model_input_authorized", "editor_email_authorized",
                    "publication_authorized", "japan_vietnam_production_activated",
                    "is_signed_or_reusable_authorization"):
            self.assertFalse(worksheet[key])
        self.assertIsNone(worksheet["owner_release_signature"])
        for item in worksheet["records"]:
            self.assertEqual(set(item["review_checks"]), set(REVIEW_FIELDS))
            self.assertTrue(all(value is None for value in
                                item["review_checks"].values()))
            self.assertEqual(item["status"], "UNREVIEWED_UNSIGNED_TEMPLATE_ONLY")
            for key in ("model_input_authorized", "publisher_body_copy_authorized",
                        "editor_email_authorized", "publication_authorized"):
                self.assertFalse(item[key])
            self.assertIsNone(item["rights_basis_url_or_document"])
            self.assertIsNone(item["reuse_permission_scope"])
            self.assertIsNone(item["reviewer_identity"])
        without = {k: v for k, v in worksheet.items()
                   if k != "unsigned_template_sha256"}
        self.assertEqual(worksheet["unsigned_template_sha256"],
                         hashlib.sha256(canonical(without)).hexdigest())

    def test_captured_source_body_and_analyst_synopses_never_copied(self):
        inventory, rows = fixture()
        out = json.dumps(create_unsigned_worksheet(inventory, rows),
                         ensure_ascii=False)
        for row in rows:
            self.assertIn(row["source_url"], out)
            self.assertIn(row["title_original"], out)
            assert_not_rendered(self, row["summary"], out)
            self.assertNotIn(json.dumps(row["summary"], ensure_ascii=False)[1:-1], out)
            for caveat in row["caveats"]:
                self.assertNotIn(caveat, out)
        self.assertNotIn("text_original", out)
        self.assertNotIn("article_body", out)

    def test_source_specific_missing_original_explained(self):
        inventory, rows = fixture()
        out = create_unsigned_worksheet(inventory, rows)
        by_id = {r["id"]: r for r in out["records"]}
        self.assertIn("HTML_original_not_preserved",
                      by_id["JP-W41-01"]["machine_source_gap"])
        self.assertIn("PDF_bytes", by_id["JP-W41-06"]["machine_source_gap"])
        self.assertIn("current_Vietnamese_original",
                      by_id["VN-MPS-1791199100"]["machine_source_gap"])

    def test_changed_original_url_or_date_and_untrusted_desk_refused(self):
        inv, rows = fixture()
        edits = [
            lambda rr: rr[0].update(source_url="https://www.mod.go.jp/forged"),
            lambda rr: rr[0].update(published_date="2026-10-01"),
            lambda rr: rr[0].update(desk="china"),
            lambda rr: rr[0].update(copy_scope="public"),
        ]
        for change in edits:
            altered = copy.deepcopy(rows)
            change(altered)
            with self.subTest(change=change), self.assertRaises(
                    HumanReviewWorksheetError):
                create_unsigned_worksheet(inv, altered)

    def test_original_language_metadata_must_be_printable_and_bounded(self):
        inv, rows = fixture()
        for key, replacement in (
            ("title_original", "False\nforged review approval"),
            ("title_original", "x" * 600),
            ("language", "owner-reviewed"),
            ("language", "EN"),
        ):
            changed = copy.deepcopy(rows)
            changed[0][key] = replacement
            with self.subTest(key=key), self.assertRaises(
                    HumanReviewWorksheetError):
                create_unsigned_worksheet(inv, changed)


if __name__ == "__main__":
    unittest.main()
