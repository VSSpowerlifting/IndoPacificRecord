"""No-network regression checks for unified Japan/Vietnam model evidence.

Real weekly data is compared to its original source packets, while actual model
responses, SMTP, production database access and source fetches are mocked.
Nothing in this suite counts as human approval of a source.
"""
from __future__ import annotations

import copy
import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core.brief_editorial_evidence import (
    EditorialEvidenceError, load_editorial_evidence, evidence_prompt,
)
from scripts.sunday_briefs_auto_writer import (
    compose, validate_manuscript, writing_schema,
)
from scripts.sunday_editorial_handoff import main, render_packet
from core.brief_editorial_source_use import summarize_source_use, SourceUseError
from scripts.validate_editorial_return import (
    ReturnValidationError, validate_return,
)
from tests.test_weekly_briefs_auto_writer import evidence, valid_manuscript
from tests.test_weekly_editorial_handoff import draft as friday_fixture

SAT = "2026-10-10"
FRI = "2026-10-09"
ROOT = Path(__file__).resolve().parents[1]


def packet():
    return json.loads((ROOT / "research/briefs_editorial_evidence" /
                       (SAT + ".json")).read_text(encoding="utf-8"))


def manuscript():
    m = valid_manuscript()
    m["editorial_focus"] = (
        "Official accounts of regional security cooperation and capacity")
    m["supplemental_citations"] = {
        name: [] for name in m["citations"]
    }
    m["citations"]["cross_desk_comparison"] = [1]
    m["supplemental_citations"]["cross_desk_comparison"] = ["JP-W41-01"]
    m["supplemental_citations"]["why_it_matters"] = ["VN-MPS-1791199100"]
    m["citations"]["why_it_matters"] = []
    return m


def scaffold():
    x = friday_fixture()
    x["week_start"] = "2026-10-04"
    x["week_ending"] = SAT
    return x


class RealResearchEvidenceTests(unittest.TestCase):
    def test_exact_october_ten_packet_has_japan_and_vietnam(self):
        rows = load_editorial_evidence(SAT, SAT)
        self.assertEqual(len(rows), 6)
        self.assertEqual({x["desk"] for x in rows}, {"japan", "vietnam"})
        self.assertEqual(load_editorial_evidence(SAT, FRI), rows)
        self.assertEqual(load_editorial_evidence("2026-10-24", "2026-10-24"), [])
        self.assertEqual({x["status"] for x in rows},
                         {"unapproved-source-linked-editorial-candidate"})
        self.assertTrue(all("text_original" not in x for x in rows))
        self.assertTrue(all(x["copy_scope"].startswith("private-") for x in rows))

    def test_japan_records_carry_no_approval_or_eligibility_claim(self):
        """Ported from the retired Japan Sunday attestation tool: the real
        October ten packet holds three Japan candidates, all unapproved, and
        the record itself never asserts human review, editorial inclusion or
        production eligibility."""
        doc = packet()
        self.assertEqual(doc["status"], "unapproved-source-linked-editorial-candidate")
        japan = [x for x in doc["items"] if x["desk"] == "japan"]
        self.assertEqual({x["id"] for x in japan},
                         {"JP-W41-01", "JP-W41-02", "JP-W41-06"})
        def keys(obj):
            if isinstance(obj, dict):
                for k, v in obj.items():
                    yield k, v
                    yield from keys(v)
            elif isinstance(obj, list):
                for v in obj:
                    yield from keys(v)
        for k, v in keys(doc):
            if k in ("human_source_review_completed", "editorial_inclusion_approved",
                     "japan_production_eligible", "production_eligible",
                     "human_review_approved"):
                self.assertIs(v, False, k)
        for item in japan:
            self.assertEqual(item["status"], "unapproved-source-linked-editorial-candidate")
            self.assertTrue(item["copy_scope"].startswith("private-"))

    def test_source_pins_reconcile_with_existing_country_review_packets(self):
        data = packet()["items"]
        vn = json.loads((ROOT / "research/vietnam_briefs_candidates" /
                         (SAT + ".json")).read_text(encoding="utf-8"))
        jp = json.loads((ROOT / "research/japan/friday_2026-10-09" /
                         "official_source_candidates.json").read_text(encoding="utf-8"))
        for item in data:
            if item["desk"] == "vietnam":
                matching = [x for x in vn["candidates"]
                            if item["id"].endswith(x["source_identity"].split(":")[1])]
                if not matching:
                    # The first independent review packet is historically
                    # pinned before the real October 8 MPS collector ran.
                    # Do not rewrite that old receipt to claim new coverage.
                    self.assertEqual(item["id"], "VN-MPS-1791366010")
                    notes = json.loads((ROOT / "research/vietnam_briefs_candidates" /
                                        "editorial_notes_2026-10-10.json").read_text())
                    note = next(x for x in notes["entries"]
                                if x["source_identity"] == "mps-vi:1791366010")
                    self.assertEqual(item["state_commit"],
                                     "c7c13dc7c15d855412afff99db23695dd50e51a5")
                    self.assertEqual(item["source_url"], note["source_url"])
                    self.assertEqual(item["published_date"], note["published_date"])
                    self.assertEqual(item["source_content_sha256"],
                                     note["content_sha256"])
                    self.assertEqual(item["summary"], note["summary"])
                    self.assertEqual(item["caveats"], note["caveats"])
                    continue
                self.assertEqual(len(matching), 1)
                record = matching[0]
                self.assertEqual(item["source_url"], record["canonical_url"])
                self.assertEqual(item["published_date"], record["published_date"])
                self.assertEqual(item["title_original"], record["original_title"])
                self.assertEqual(item["source_content_sha256"], record["content_sha256"])
                self.assertEqual(item["state_commit"], vn["state_commit"])
            elif item["source_kind"] == "shadow-extracted-original":
                original = jp["shadow_current_week_original"]
                self.assertEqual(item["source_url"], original["source_url"])
                self.assertEqual(item["title_original"], original["title_original"])
                self.assertEqual(item["state_commit"],
                                 original["historical_state_commit"])
                self.assertEqual(item["source_content_sha256"],
                                 original["extracted_body_sha256"])
            else:
                matching = [x for x in jp["source_candidates"]
                            if x["candidate_id"] == item["id"]]
                self.assertEqual(len(matching), 1)
                self.assertEqual(item["source_url"],
                                 matching[0]["public_source_url"])
                self.assertEqual(item["published_date"],
                                 matching[0]["publisher_date"])

    def test_provenance_prompt_contains_no_copied_source_body(self):
        prompt = evidence_prompt(load_editorial_evidence(SAT, SAT))
        self.assertIn('id="JP-W41-01"', prompt)
        self.assertIn('id="VN-MPS-1791199100"', prompt)
        self.assertIn("Short, unapproved, source-attributed research synopsis", prompt)
        self.assertNotIn("<source_record id=", prompt)

    def test_wrong_cutoffs_fail_and_future_weeks_not_backfilled(self):
        for saturday, cutoff in [(SAT, "2026-10-08"),
                                 (SAT, "2026-10-11"),
                                 ("2026-10-09", FRI)]:
            with self.subTest(saturday=saturday, cutoff=cutoff):
                with self.assertRaises(EditorialEvidenceError):
                    load_editorial_evidence(saturday, cutoff)

    def test_source_packet_rejects_injected_body_fake_approval_and_bad_url(self):
        cases = [
            ("article_body", "copied original source text"),
            ("human_review", {"approved": True}),
        ]
        for field, value in cases:
            data = packet()
            data["items"][0][field] = value
            with self.subTest(field=field), self.assertRaises(EditorialEvidenceError):
                self.load_data(data)
        for url in ("https://www.mod.go.jp.evil.example/j/a.html",
                    "http://www.mod.go.jp/en/article/a.html",
                    "https://www.mod.go.jp:bad/en/article/a.html",
                    "https://www.mod.go.jp/en/article/a.html#fragment"):
            data = packet()
            data["items"][0]["source_url"] = url
            with self.subTest(url=url), self.assertRaises(EditorialEvidenceError):
                self.load_data(data)

    def test_invalid_hash_duplicate_identity_and_out_of_window(self):
        for field, value in (("source_content_sha256", "b" * 63),
                             ("state_commit", "f" * 39),
                             ("published_date", "2026-10-03"),
                             ("status", "approved")):
            data = packet()
            item = next(x for x in data["items"]
                        if x["id"] == "VN-MPS-1791199100")
            item[field] = value
            with self.subTest(field=field), self.assertRaises(EditorialEvidenceError):
                self.load_data(data)
        data = packet()
        data["items"].append(copy.deepcopy(data["items"][0]))
        with self.assertRaises(EditorialEvidenceError):
            self.load_data(data)

    def load_data(self, data):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / (SAT + ".json")).write_text(
                json.dumps(data, ensure_ascii=False), encoding="utf-8")
            return load_editorial_evidence(SAT, SAT, directory=d)


class UnifiedWriterTests(unittest.TestCase):
    def setUp(self):
        self.research = load_editorial_evidence(SAT, SAT)

    def test_supplemental_schema_never_uses_numeric_pseudo_records(self):
        schema = writing_schema([1, 2], supplemental_ids=[
            item["id"] for item in self.research])
        props = schema["properties"]
        self.assertEqual(props["citations"]["properties"]["opening_note"]["minItems"], 0)
        self.assertEqual(props["supplemental_citations"]["properties"]
                         ["opening_note"]["items"]["type"], "string")
        self.assertIn("editorial_focus", schema["required"])
        with self.assertRaises(ValueError):
            writing_schema([1, 2], supplemental_ids=["42"])

    def test_two_desks_can_be_one_production_one_research_in_private_draft(self):
        result = manuscript()
        self.assertIs(validate_manuscript(
            result, evidence(), supplemental=self.research), result)
        result = manuscript()
        result["cross_desk_comparison"] = (
            "The cited institution's account does not establish whether a "
            "similar development occurred in other jurisdictions."
        )
        result["supplemental_citations"]["cross_desk_comparison"] = []
        # Bounded comparison limitations need a real citation, not unrelated
        # external sources inserted just to satisfy a desk quota.
        self.assertIs(validate_manuscript(result, evidence(),
                                         supplemental=self.research), result)
        result["citations"]["cross_desk_comparison"] = []
        with self.assertRaisesRegex(ValueError, "neither production nor external"):
            validate_manuscript(result, evidence(), supplemental=self.research)

    def test_unverified_external_and_empty_section_citations_rejected(self):
        result = manuscript()
        result["supplemental_citations"]["why_it_matters"] = ["JP-FAKE-2026"]
        with self.assertRaisesRegex(ValueError, "external source ids"):
            validate_manuscript(result, evidence(), supplemental=self.research)
        result = manuscript()
        result["supplemental_citations"]["why_it_matters"] = []
        with self.assertRaisesRegex(ValueError, "neither production nor external"):
            validate_manuscript(result, evidence(), supplemental=self.research)

    def test_unified_model_prompt_and_schema_offer_evidence_once(self):
        response = SimpleNamespace(stop_reason="tool_use", content=[
            SimpleNamespace(type="tool_use", name="compose_editorial_draft",
                            input=manuscript())])
        params = []
        fake = SimpleNamespace(messages=SimpleNamespace(stream=lambda **kw: (
            params.append(kw), nullcontext(SimpleNamespace(
                get_final_message=lambda: response)))[1]))
        x = scaffold()
        # The human appendix intentionally contains a third record that is
        # NOT selected for the model's bounded source excerpt input.
        x["source_trail"].append({
            **x["source_trail"][0], "record_id": 99,
            "url": "https://example.com/99",
        })
        with patch("scripts.sunday_briefs_auto_writer.choose_evidence",
                   return_value=evidence()):
            result = compose(x, SAT, client=fake, supplemental=self.research,
                             article_first=False)
        self.assertEqual(result["editorial_focus"], manuscript()["editorial_focus"])
        self.assertEqual(result["_model_offered_production_ids"], [1, 2])
        owner_packet = render_packet(
            x, manuscript=result, as_of=SAT, research_evidence=self.research)
        self.assertIn("china: 2 in human appendix; 1 actually model-offered; 1 cited.",
                      owner_packet)
        self.assertIn("Record 99 | china", owner_packet)
        self.assertEqual(len(params), 1)
        sent = params[0]["messages"][0]["content"]
        self.assertIn("ONE cohesive article", sent)
        self.assertIn("SUPPLEMENTAL OFFICIAL-SOURCE RESEARCH", sent)
        self.assertIn("VN-MPS-1791199100", sent)
        self.assertIn("JP-W41-01", sent)
        self.assertIn("do NOT shoehorn", sent.replace("Do NOT shoehorn", "do NOT shoehorn"))

    def test_packet_is_one_editable_article_and_immutable_source_trail(self):
        r = manuscript()
        packet_text = render_packet(
            scaffold(), manuscript=r, as_of=SAT,
            research_evidence=self.research)
        self.assertEqual(packet_text.count("=== EDITABLE MANUSCRIPT ==="), 1)
        self.assertIn("## EDITORIAL FOCUS", packet_text)
        self.assertIn("EXTERNAL SOURCE IDS: JP-W41-01", packet_text)
        self.assertIn("EXTERNAL SOURCE IDS: VN-MPS-1791199100", packet_text)
        self.assertIn("External source JP-W41-01 | japan", packet_text)
        self.assertNotIn("=== VIETNAM SHADOW CANDIDATES", packet_text)
        edit = packet_text.replace(
            "Official statements around a concrete development",
            "Official accounts of regional cooperation reviewed for clarity", 1)
        valid = validate_return(packet_text, edit)
        self.assertEqual(valid["external_sources"], 6)
        self.assertEqual(valid["source_records"], 2)
        for altered in (
            edit.replace("EXTERNAL SOURCE IDS: JP-W41-01",
                         "EXTERNAL SOURCE IDS: JP-FAKE-01", 1),
            edit.replace("External source JP-W41-01 |",
                         "External source JP-W41-99 |", 1),
        ):
            with self.subTest(altered=altered[:80]):
                with self.assertRaises(ReturnValidationError):
                    validate_return(packet_text, altered)

    def test_ephemeral_week_packet_can_feed_the_same_private_sunday_writer(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            staging = d / SAT
            staging.mkdir()
            packet_path = staging / (SAT + ".json")
            packet_path.write_text(json.dumps(packet(), ensure_ascii=False),
                                   encoding="utf-8")
            original = d / "scaffold.json"
            result = d / "one-draft.txt"
            original.write_text(json.dumps(scaffold()), encoding="utf-8")
            with patch("scripts.sunday_briefs_auto_writer.compose",
                       return_value=manuscript()) as writer, \
                 patch("scripts.sunday_editorial_handoff.send_packet") as mail:
                main(["--sidecar", str(original), "--out", str(result),
                      "--write-automatic", "--full-week", "--include-research",
                      "--research-packet", str(packet_path), "--as-of", SAT])
            self.assertEqual(writer.call_args.kwargs["supplemental"],
                             self.research)
            self.assertIn("External source JP-W41-01", result.read_text())
            mail.assert_not_called()

    def test_explicit_missing_ephemeral_packet_never_falls_back_silently(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            sidecar = d / "sidecar.json"
            sidecar.write_text(json.dumps(scaffold()), encoding="utf-8")
            out = d / "article.txt"
            with patch("scripts.sunday_briefs_auto_writer.compose") as writer:
                with self.assertRaisesRegex(ValueError, "explicit private research packet missing"):
                    main(["--sidecar", str(sidecar), "--out", str(out),
                          "--full-week", "--include-research", "--write-automatic",
                          "--research-packet", str(d / (SAT + ".json")),
                          "--as-of", SAT])
            self.assertFalse(out.exists())
            writer.assert_not_called()

    def test_malformed_ephemeral_packet_blocks_model_before_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            pack = packet()
            pack["items"][0]["source_url"] = "https://evil.test/injected"
            packet_path = d / (SAT + ".json")
            packet_path.write_text(json.dumps(pack), encoding="utf-8")
            original = d / "sidecar.json"
            result = d / "unapproved.txt"
            original.write_text(json.dumps(scaffold()), encoding="utf-8")
            with patch("scripts.sunday_briefs_auto_writer.compose") as writer, \
                 patch("scripts.sunday_editorial_handoff.send_packet") as mail:
                with self.assertRaises(EditorialEvidenceError):
                    main(["--sidecar", str(original), "--out", str(result),
                          "--write-automatic", "--full-week", "--include-research",
                          "--research-packet", str(packet_path), "--as-of", SAT])
            self.assertFalse(result.exists())
            writer.assert_not_called()
            mail.assert_not_called()

    def test_main_sunday_dry_run_writes_one_packet_and_no_email(self):
        sidecar = scaffold()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sidecar.json"
            dest = Path(tmp) / "one-article.txt"
            p.write_text(json.dumps(sidecar), encoding="utf-8")
            with patch("scripts.sunday_briefs_auto_writer.compose",
                       return_value=manuscript()) as writer, \
                 patch("scripts.sunday_editorial_handoff.send_packet") as mail:
                main(["--sidecar", str(p), "--out", str(dest),
                      "--write-automatic", "--full-week",
                      "--include-research", "--as-of", SAT])
            self.assertTrue(dest.is_file())
            self.assertIn("## EDITORIAL FOCUS", dest.read_text(encoding="utf-8"))
            self.assertIn("EXTERNAL SOURCE IDS:", dest.read_text(encoding="utf-8"))
            self.assertEqual(writer.call_args.kwargs["supplemental"],
                             self.research)
            mail.assert_not_called()



class IndonesiaSundayWeek42Tests(unittest.TestCase):
    """Pinned Week 42 Indonesia original, independent of other desk additions."""

    WEEK = "2026-10-17"

    def candidate(self):
        rows = load_editorial_evidence(self.WEEK, self.WEEK)
        self.assertEqual({row["id"] for row in rows},
                         {"ID-W42-01", "JP-W42-07"})
        matches = [row for row in rows if row["id"] == "ID-W42-01"]
        self.assertEqual(len(matches), 1)
        return matches[0]

    def test_current_week_original_identity_and_nonproduction_status(self):
        row = self.candidate()
        self.assertEqual(row["id"], "ID-W42-01")
        self.assertEqual(row["desk"], "indonesia")
        self.assertEqual(row["published_date"], "2026-10-12")
        self.assertEqual(row["state_commit"],
                         "43d9bc7bc94dcb0e257866e0f24e1ce404e98149")
        self.assertEqual(row["source_content_sha256"],
                         "3475c65c11e5ea7fbee196a435865e9b9ecfb422d2ef88658a1af9efe303393e")
        self.assertEqual(row["hash_rule"], "sha256-text-original-utf8")
        self.assertEqual(row["status"], "unapproved-source-linked-editorial-candidate")
        self.assertEqual(row["copy_scope"], "private-model-drafting-only-no-source-body")
        self.assertNotIn("text_original", row)
        self.assertNotIn("production_record_id", row)
        self.assertIn(row, load_editorial_evidence(self.WEEK, "2026-10-16"))
        self.assertIn('id="ID-W42-01"', evidence_prompt([row]))

    def test_indonesia_only_one_exact_publisher_version_can_enter_sunday(self):
        original = json.loads((ROOT / "research/briefs_editorial_evidence" /
                               (self.WEEK + ".json")).read_text(encoding="utf-8"))
        cases = (
            ("id", "ID-W42-02"),
            ("source_url", "https://www.kemhan.go.id/2026/10/13/other.html"),
            ("source_name", "Indonesia Navy"),
            ("language", "en"),
            ("published_date", "2026-10-13"),
            ("state_commit", "a" * 40),
            ("source_content_sha256", "a" * 64),
            ("hash_rule", "mps-vi-content-v1"),
            ("source_kind", "official-publisher-page-reviewed-for-research"),
            ("status", "approved"),
            ("copy_scope", "permission_to_republish"),
            ("article_body", "unsourced full publisher text"),
        )
        for key, value in cases:
            bad = copy.deepcopy(original)
            bad["items"][0][key] = value
            with self.subTest(key=key), tempfile.TemporaryDirectory() as root:
                folder = Path(root)
                (folder / (self.WEEK + ".json")).write_text(
                    json.dumps(bad, ensure_ascii=False), encoding="utf-8")
                with self.assertRaises(EditorialEvidenceError):
                    load_editorial_evidence(self.WEEK, self.WEEK, directory=folder)

    def test_week42_research_appears_in_unified_model_schema_only_as_string(self):
        source = self.candidate()
        schema = writing_schema([1, 2], supplemental_ids=[source["id"]])
        self.assertEqual(schema["properties"]["citations"]["properties"][
            "opening_note"]["items"]["enum"], [1, 2])
        self.assertEqual(schema["properties"]["supplemental_citations"]["properties"][
            "opening_note"]["items"]["enum"], ["ID-W42-01"])
        self.assertEqual(source["topics"], ["security_industry", "regional_partnerships"])

    def test_week41_evidence_unchanged_and_out_of_scope_weeks_empty(self):
        self.assertEqual(len(load_editorial_evidence("2026-10-10", "2026-10-10")), 6)
        self.assertEqual(load_editorial_evidence("2026-10-24", "2026-10-24"), [])

    def test_exact_source_reaches_no_send_manuscript_and_dylan_return(self):
        """A valid packet alone is insufficient: the real renderer must accept it."""
        row = self.candidate()
        sidecar = scaffold()
        sidecar["week_start"], sidecar["week_ending"] = "2026-10-11", self.WEEK
        m = valid_manuscript()
        m["editorial_focus"] = (
            "A defined defense cooperation discussion needs careful separation "
            "from a subsequently signed and implemented policy announcement."
        )
        m["supplemental_citations"] = {key: [] for key in m["citations"]}
        m["supplemental_citations"]["cross_desk_comparison"] = [row["id"]]
        m["supplemental_citations"]["why_it_matters"] = [row["id"]]
        audit = summarize_source_use(m, sidecar["source_trail"], [row])
        self.assertEqual(audit["research_by_desk"]["indonesia"]["offered"], 1)
        self.assertEqual(audit["research_by_desk"]["indonesia"]["cited"], 1)
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            sidecar_path, out = d / "sidecar.json", d / "manuscript.txt"
            sidecar_path.write_text(json.dumps(sidecar), encoding="utf-8")
            # Test Indonesia's source-use and Dylan return in isolation.
            # The actual scheduled dual-source packet is exercised by the
            # Japan + Indonesia no-send integration regression.
            packet_path = d / (self.WEEK + ".json")
            packet_path.write_text(json.dumps({
                "schema": "ipr-private-drafting-evidence/1",
                "week_ending": self.WEEK,
                "status": "unapproved-source-linked-editorial-candidate",
                "items": [row],
            }), encoding="utf-8")
            with patch("scripts.sunday_briefs_auto_writer.compose", return_value=m) as model, \
                 patch("scripts.sunday_editorial_handoff.send_packet") as mail:
                main(["--sidecar", str(sidecar_path), "--out", str(out),
                      "--write-automatic", "--full-week", "--include-research",
                      "--research-packet", str(packet_path), "--as-of", self.WEEK])
            model.assert_called_once()
            self.assertEqual(model.call_args.kwargs["supplemental"], [row])
            mail.assert_not_called()
            original = out.read_text(encoding="utf-8")
            self.assertIn("External source ID-W42-01 | indonesia", original)
            self.assertIn("EXTERNAL SOURCE IDS: ID-W42-01", original)
            edited = original.replace(
                "A defined defense cooperation discussion",
                "An editor-clarified defense cooperation discussion", 1)
            self.assertNotEqual(edited, original)
            self.assertIn("An editor-clarified defense cooperation discussion", edited)
            self.assertEqual(validate_return(original, edited)["external_sources"], 1)
            with self.assertRaises(ReturnValidationError):
                validate_return(original, edited.replace(
                    "External source ID-W42-01 |",
                    "External source ID-W42-99 |", 1))

    def test_source_use_rejects_renamed_or_nonexistent_indonesia_ids(self):
        sidecar = scaffold()
        m = valid_manuscript()
        m["supplemental_citations"] = {key: [] for key in m["citations"]}
        for replacement in ("ID-W42-02", "ID-W41-01", "42"):
            bad = copy.deepcopy(self.candidate())
            bad["id"] = replacement
            with self.subTest(replacement=replacement), self.assertRaises(SourceUseError):
                summarize_source_use(m, sidecar["source_trail"], [bad])


class SundayStrictToolContractTests(unittest.TestCase):
    def test_strict_tool_whitelists_real_ids_without_unsupported_constraints(self):
        """Prevent invalid source IDs before output, without relaxing validation."""
        schema = writing_schema([2, 1], supplemental_ids=["JP-W42-07"])
        self.assertEqual(schema["properties"]["citations"]["properties"]
                         ["development"]["items"]["enum"], [1, 2])
        self.assertEqual(schema["properties"]["supplemental_citations"]
                         ["properties"]["development"]["items"]["enum"], ["JP-W42-07"])
        for unsupported in ("uniqueItems", "minLength", "maxLength"):
            self.assertNotIn('"' + unsupported + '"', repr(schema).replace("'", '"'))

        response = SimpleNamespace(stop_reason="tool_use", content=[
            SimpleNamespace(type="tool_use", name="compose_editorial_draft",
                            input=valid_manuscript())])
        calls = []
        def stream(**kwargs):
            calls.append(kwargs)
            return nullcontext(SimpleNamespace(get_final_message=lambda: response))
        fake = SimpleNamespace(messages=SimpleNamespace(stream=stream))
        with patch("scripts.sunday_briefs_auto_writer.choose_evidence",
                   return_value=evidence()), patch(
                       "core.daily_machine_records.editorial_candidates", return_value=[]):
            compose({"week_start": "2026-10-04", "week_ending": SAT,
                     "desks": ["china", "singapore"], "source_trail": []},
                    SAT, client=fake, article_first=False)
        self.assertEqual(len(calls), 1)
        self.assertIs(calls[0]["tools"][0]["strict"], True)
        self.assertEqual(calls[0]["tools"][0]["input_schema"]["properties"]
                         ["citations"]["properties"]["development"]["items"]["enum"],
                         [1, 2])


def load_tests(loader, suite, pattern):
    """Run new desk-intake cases in the existing Sunday focused CI module."""
    suite.addTests(loader.loadTestsFromName("tests.test_briefs_editorial_multidesk"))
    return suite


if __name__ == "__main__":
    unittest.main()
