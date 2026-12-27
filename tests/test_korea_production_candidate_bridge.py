"""Offline, synthetic Korea original -> held production candidate bridge tests."""
import hashlib
import io
import zipfile
import json
import os
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr
from datetime import date
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup

from core import korea_official_metadata_admission as admission
from core.korea_archived_kogl_replay import AuthenticatedKoreaArchive, MarkHold
from core.korea_official_live_links import load_live_korea_official_links
from core.manifests import load_manifest
from scraper.sources.kr_policy_briefing import KoreaPolicyAdapter
from scripts import stage_korea_production_candidates as stage
from tests.test_indonesia_korea_shadow import (
    KR_LISTING, TARGET, Response, adapter, download_links, korea_pair, oversized,
    pdf_zip_only, runner, two_release_listing,
)
from tests.test_korea_mnd_edited_release import MANIFEST, Portal, release_url
from tests.test_korea_mnd_pdf_originals import mnd_pdf_page, release_pdf, release_title
from tests.test_korea_official_metadata_auto_admission import migrate
from tests.test_korea_private_custody_equivalence import fixture, git


class BridgeFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source, _, self.frozen, self.html, self.hwpx = fixture(self.root)
        self.parent = self.root / "private-output"
        self.parent.mkdir(mode=0o700)
        self.out = self.parent / "held-candidates.json"
        db = self.source / "state/shadow.db"
        con = sqlite3.connect(db)
        for name in ("title_original", "published_date", "language_tag",
                     "first_seen_run"):
            con.execute("ALTER TABLE shadow_records ADD COLUMN " + name + " TEXT")
        rows = con.execute(
            "SELECT source_identity,metadata_json FROM shadow_records ORDER BY source_identity"
        ).fetchall()
        self.hwpx_by_id = {}
        for i, (ident, metadata) in enumerate(rows):
            m = json.loads(metadata)
            korean_text = "Synthetic original " + ident.partition(":")[2]
            # Build five genuine but invented HWPX ZIP/XML byte streams,
            # allowing the same re-extraction gate used on actual MND originals.
            payload = io.BytesIO()
            with zipfile.ZipFile(payload, "w") as archive:
                xml = "<root><p><run><t>" + korean_text + "</t></run></p></root>"
                archive.writestr("Contents/section0.xml", xml.encode("utf-8"))
            binary = payload.getvalue()
            sha = hashlib.sha256(binary).hexdigest()
            (self.source / "state/captures" / (sha + ".bin")).write_bytes(binary)
            self.hwpx_by_id[ident] = sha
            m.update({
                "document_capture_sha256": sha,
                "document_url": "https://www.korea.kr/common/download.do"
                                "?fileId=198565537&tblKey=GMN",
            })
            m.update({
                "issuer": "국방부", "publisher": "대한민국 정책브리핑",
                "publication_kind": "syndicated_press_release",
                "body_scope": "published_hwpx_text",
                "attachments_collected": True,
            })
            con.execute(
                "UPDATE shadow_records SET title_original=?,"
                " published_date=?,language_tag=?,first_seen_run=?,"
                " metadata_json=? WHERE source_identity=?",
                ("합성 원문 제목 " + str(i), "2026-10-13",
                 "ko", "local-native-20261006-korea",
                 json.dumps(m, ensure_ascii=False), ident))
        con.commit()
        con.close()
        git(self.source, "add", "state")
        git(self.source, "commit", "-q", "-m", "fictional typed Korea rows")
        self.current_tip = git(self.source, "rev-parse", "HEAD")


class KoreaProductionCandidateBridgeTests(BridgeFixture):
    def test_five_realistically_shaped_synthetic_rows_stay_unpublished(self):
        receipt = stage.create(str(self.source), str(self.out),
                               frozen=self.frozen)
        self.assertEqual(receipt["source_git_commit"], self.current_tip)
        self.assertEqual(receipt["held_production_candidate_count"], 5)
        self.assertEqual(receipt["production_rows_written"], 0)
        self.assertFalse(receipt["source_bodies_exported"])
        data = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual(data["source_original_count"], 5)
        self.assertEqual(data["source_git_commit"], self.current_tip)
        self.assertEqual(data["frozen_fourteen_ancestor"], self.frozen)
        self.assertFalse(data["production_import_enabled"])
        self.assertFalse(data["reviewer_identity_authenticated"])
        self.assertFalse(data["per_source_rights_granted"])
        self.assertFalse(data["model_email_or_publication_authorized"])
        ids = []
        for row in data["records"]:
            ids.append(row["source_identity"])
            self.assertEqual(row["authority_tier"], "B")
            self.assertEqual(row["originality"], "syndicated")
            self.assertEqual(row["disposition"],
                             "held_pending_exact_version_human_and_rights_review")
            self.assertEqual(row["canonical_source_url"],
                             stage.URL + row["source_identity"].split(":")[1])
            self.assertEqual(row["original_hwpx_sha256"],
                             self.hwpx_by_id[row["source_identity"]])
            self.assertEqual(row["publisher_html_sha256"], self.html)
            for flag in ("original_text_included", "original_title_included",
                         "original_media_included", "approved_for_production",
                         "approved_for_publication", "approved_for_model_or_email"):
                self.assertIs(row[flag], False)
            for prohibited in ("title_original", "text_original", "metadata_json",
                               "document_url", "summary_english", "body", "title"):
                self.assertNotIn(prohibited, row)
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(ids), len(set(ids)))
        blob = self.out.read_bytes()
        self.assertNotIn("Synthetic original".encode(), blob)
        self.assertNotIn("합성 원문 제목".encode(), blob)
        self.assertNotIn(b"synthetic-hwpx-no-real-korean-original", blob)
        self.assertEqual(self.out.stat().st_mode & 0o777, 0o600)
        self.assertEqual(stage.digest(blob), receipt["packet_sha256"])

    def update(self, sql, args=()):
        con = sqlite3.connect(self.source / "state/shadow.db")
        try:
            con.execute(sql, args)
            con.commit()
        finally:
            con.close()
        git(self.source, "add", "state")
        git(self.source, "commit", "-q", "-m", "synthetic change")

    def test_future_new_korea_release_is_normalized_but_never_auto_admitted(self):
        new_ident = "korea-policy:156799901"
        body = "Entirely invented future Korean source for rehearsal"
        zipped = io.BytesIO()
        with zipfile.ZipFile(zipped, "w") as archive:
            archive.writestr(
                "Contents/section0.xml",
                ("<root><p><run><t>" + body + "</t></run></p></root>").encode())
        raw = zipped.getvalue()
        docsha = hashlib.sha256(raw).hexdigest()
        (self.source / "state/captures" / (docsha + ".bin")).write_bytes(raw)
        m = {
            "issuer": "국방부", "publisher": "대한민국 정책브리핑",
            "publication_kind": "syndicated_press_release",
            "body_scope": "published_hwpx_text",
            "attachments_collected": True,
            "document_capture_sha256": docsha,
            "document_url": "https://www.korea.kr/common/download.do"
                            "?fileId=198565539&tblKey=GMN",
        }
        con = sqlite3.connect(self.source / "state/shadow.db")
        con.execute(
            "INSERT INTO shadow_records "
            "(source_identity,url,source_slug,title_original,text_original,"
            "published_date,language_tag,metadata_json,content_sha256,"
            "capture_sha256,first_seen_run) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (new_ident, stage.URL + "156799901", stage.SOURCE,
             "가상 국방부 새 보도자료", body, "2026-10-15", "ko",
             json.dumps(m, ensure_ascii=False),
             hashlib.sha256(body.encode()).hexdigest(), self.html,
             "38636466191-1"))
        con.commit()
        con.close()
        git(self.source, "add", "state")
        git(self.source, "commit", "-q", "-m", "fictional later original")
        result = stage.create(str(self.source), str(self.out), frozen=self.frozen)
        self.assertEqual(result["source_original_count"], 6)
        data = json.loads(self.out.read_text())
        latest = next(x for x in data["records"]
                      if x["source_identity"] == new_ident)
        self.assertEqual(latest["original_hwpx_sha256"], docsha)
        self.assertEqual(latest["publisher_posted_date"], "2026-10-15")
        self.assertFalse(latest["approved_for_production"])
        self.assertFalse(latest["approved_for_publication"])
        self.assertFalse(data["production_import_enabled"])

    def test_wrong_issuer_or_document_scope_is_refused(self):
        for field, wrong in [
            ("issuer", "방위사업청"),
            ("publisher", "wrong publisher"),
            ("body_scope", "html-description-only"),
            ("attachments_collected", False),
            ("publication_kind", "original_ministry_release"),
        ]:
            with self.subTest(field=field):
                db = self.source / "state/shadow.db"
                con = sqlite3.connect(db)
                ident, old = con.execute(
                    "SELECT source_identity,metadata_json FROM shadow_records LIMIT 1"
                ).fetchone()
                m = json.loads(old)
                m[field] = wrong
                con.execute("UPDATE shadow_records SET metadata_json=? "
                            "WHERE source_identity=?",
                            (json.dumps(m, ensure_ascii=False), ident))
                con.commit()
                con.close()
                with self.assertRaisesRegex(stage.IntakeHold,
                                            "wrong_korea_publisher_or_content_scope"):
                    stage._normalized(stage._all_rows(self.source)[0])
                con = sqlite3.connect(db)
                con.execute("UPDATE shadow_records SET metadata_json=? "
                            "WHERE source_identity=?", (old, ident))
                con.commit()
                con.close()

    def test_duplicate_or_changed_identity_and_dates_fail_closed(self):
        for sql in (
            "UPDATE shadow_records SET url='https://example.invalid/'",
            "UPDATE shadow_records SET published_date='2026-15-44'",
            "UPDATE shadow_records SET language_tag='en'",
            "UPDATE shadow_records SET source_slug='dapa'",
            "UPDATE shadow_records SET first_seen_run='../../evil'",
            "UPDATE shadow_records SET content_sha256='f' || substr(content_sha256,2)",
        ):
            with self.subTest(sql=sql[:60]):
                git(self.source, "reset", "--hard", self.current_tip)
                self.update(sql)
                with self.assertRaises(stage.IntakeHold):
                    stage.build(str(self.source), frozen=self.frozen)
        git(self.source, "reset", "--hard", self.current_tip)

    def test_forged_korean_text_even_with_matching_new_digest_fails_original_replay(self):
        # A reviewer cannot trust a shadow DB text+hash pair in isolation.
        # The HWPX bytes must independently re-extract into those same lines.
        text = "A fabricated original claim not present in the HWPX"
        self.update(
            "UPDATE shadow_records SET text_original=?,content_sha256=? "
            "WHERE source_identity=?",
            (text, hashlib.sha256(text.encode()).hexdigest(),
             sorted(self.hwpx_by_id)[0]))
        packet = stage.build(str(self.source), frozen=self.frozen)
        self.assertNotIn(sorted(self.hwpx_by_id)[0],
                         [r["source_identity"] for r in packet["records"]])
        self.assertEqual(packet["held_originals"], [{
            "source_identity": sorted(self.hwpx_by_id)[0],
            "reason": "korea_original_hwpx_replay_failed"}])

    def test_one_releases_failed_check_holds_only_that_release(self):
        bad = sorted(self.hwpx_by_id)[3]
        metadata = json.loads(next(
            r["metadata_json"] for r in stage._all_rows(self.source)
            if r["source_identity"] == bad))
        metadata["issuer"] = "wrong issuer"
        self.update("UPDATE shadow_records SET metadata_json=? "
                    "WHERE source_identity=?",
                    (json.dumps(metadata, ensure_ascii=False), bad))
        errors = io.StringIO()
        with patch.object(stage, "_announced", set()), redirect_stderr(errors):
            packet = stage.build(str(self.source), frozen=self.frozen)
            stage.build(str(self.source), frozen=self.frozen)
        others = sorted(set(self.hwpx_by_id) - {bad})
        self.assertEqual([r["source_identity"] for r in packet["records"]], others)
        self.assertEqual(packet["source_original_count"], 4)
        self.assertEqual(packet["candidate_count"], 4)
        # The archive adapter's loader agrees, so no caller can read the text.
        self.assertEqual([r["source_identity"] for r in stage._rows(self.source)],
                         others)
        self.assertEqual(packet["page_only_links"], [])
        self.assertEqual(errors.getvalue().count("::warning::"), 1)
        self.assertIn(bad + " (korea_original_hwpx_replay_failed)", errors.getvalue())
        self.assertNotIn("Synthetic original", errors.getvalue())
        with patch.object(stage, "build", lambda checkout, real=stage.build:
                          real(checkout, frozen=self.frozen)), \
                stage.collect_held() as held:
            archive = AuthenticatedKoreaArchive(self.source)
            archive.reverify()
            with self.assertRaisesRegex(MarkHold, "verified_korea_source_not_found"):
                archive.adapter(self.source, bad)
        self.assertEqual(held, {bad: "korea_original_hwpx_replay_failed"})

    def test_an_archive_custody_fault_still_holds_every_release(self):
        # The stored text no longer matches its recorded custody hash.
        self.update("UPDATE shadow_records SET text_original=text_original||'.' "
                    "WHERE source_identity=?", (sorted(self.hwpx_by_id)[2],))
        with self.assertRaisesRegex(stage.IntakeHold,
                                    "korea_source_archive_not_verified"):
            stage.build(str(self.source), frozen=self.frozen)

    def unreadable(self, bad, earlier=0, pdf=(), newest=0):
        """Releases 0..bad-1 of a later run fail replay; `earlier` of an old one.

        Positions in `pdf` claim a PDF original, so they fail under the PDF code.
        The last `newest` failing releases belong to a run after that later one.
        """
        ids = sorted(self.hwpx_by_id)
        ledger = self.source / "state/ledger"
        ledger.mkdir(exist_ok=True)
        for stamp, run in (("20261001T000000.000000+0000", "old-run"),
                           ("20261002T000000.000000+0000", "new-run"),
                           ("20261003T000000.000000+0000", "newest-run")):
            (ledger / (stamp + "-" + run + ".json")).write_text(
                json.dumps({"desk": "korea", "run_id": run,
                            "target_date": stamp[:4] + "-10-" + stamp[6:8]}),
                encoding="utf-8")
        for position, ident in enumerate(ids):
            run = ("old-run" if position >= bad else
                   "newest-run" if position >= bad - newest else "new-run")
            self.update("UPDATE shadow_records SET first_seen_run=? "
                        "WHERE source_identity=?", (run, ident))
        failing = ids[:bad] + ids[len(ids) - earlier:] if earlier else ids[:bad]
        for ident in failing:
            metadata = json.loads(next(
                r["metadata_json"] for r in stage._all_rows(self.source)
                if r["source_identity"] == ident))
            metadata["issuer"] = "wrong issuer"
            if ids.index(ident) in pdf:
                metadata["body_scope"] = stage.PDF_SCOPE
            self.update("UPDATE shadow_records SET metadata_json=? "
                        "WHERE source_identity=?",
                        (json.dumps(metadata, ensure_ascii=False), ident))
        with redirect_stderr(io.StringIO()):
            return stage.build(str(self.source), frozen=self.frozen)

    def test_every_release_of_the_newest_run_failing_is_reported(self):
        self.assertEqual(self.unreadable(3)["unreadable_since"], {
            "reasons": ["korea_original_hwpx_replay_failed"], "releases": 3})

    MIXED = ["korea_original_hwpx_replay_failed", "korea_original_pdf_replay_failed"]

    def test_hwpx_and_pdf_originals_failing_together_are_reported(self):
        self.assertEqual(self.unreadable(3, pdf=(2,))["unreadable_since"],
                         {"reasons": self.MIXED, "releases": 3})

    def test_a_later_pdf_failure_does_not_clear_the_report(self):
        self.assertEqual(
            self.unreadable(3, pdf=(2,), newest=1)["unreadable_since"],
            {"reasons": self.MIXED, "releases": 3})

    def test_one_failing_release_is_held_and_not_reported(self):
        packet = self.unreadable(1)
        self.assertIsNone(packet["unreadable_since"])
        self.assertEqual(len(packet["held_originals"]), 1)

    def test_failures_from_a_run_with_a_readable_release_are_not_reported(self):
        packet = self.unreadable(0, earlier=3)
        self.assertIsNone(packet["unreadable_since"])
        self.assertEqual(len(packet["held_originals"]), 3)

    def test_a_readable_release_from_a_later_run_clears_the_report(self):
        self.assertIsNotNone(self.unreadable(3)["unreadable_since"])
        self.update("UPDATE shadow_records SET first_seen_run='newest-run' "
                    "WHERE source_identity=?", (sorted(self.hwpx_by_id)[3],))
        with redirect_stderr(io.StringIO()):
            packet = stage.build(str(self.source), frozen=self.frozen)
        self.assertIsNone(packet["unreadable_since"])
        self.assertEqual(len(packet["held_originals"]), 3)

    def test_failures_beside_a_readable_release_of_that_run_are_not_reported(self):
        # Every row shares one run, so the passing one shows the format reads.
        ids = sorted(self.hwpx_by_id)
        self.update("UPDATE shadow_records SET first_seen_run='one-run'")
        for ident in ids[:4]:
            self.update("UPDATE shadow_records SET metadata_json="
                        "replace(metadata_json,'syndicated_press_release','other') "
                        "WHERE source_identity=?", (ident,))
        with redirect_stderr(io.StringIO()):
            packet = stage.build(str(self.source), frozen=self.frozen)
        self.assertEqual(len(packet["held_originals"]), 4)
        self.assertIsNone(packet["unreadable_since"])

    def test_a_fault_in_every_release_holds_the_archive(self):
        with patch.object(stage, "source_compare",
                          return_value={"machine_fidelity": "FAIL"}), \
                self.assertRaisesRegex(stage.IntakeHold,
                                       "^korea_original_hwpx_replay_failed$"):
            stage.build(str(self.source), frozen=self.frozen)

    def test_corrupted_historical_capture_or_forged_clock_refused(self):
        original = self.source / "state/captures" / (
            next(iter(self.hwpx_by_id.values())) + ".bin")
        original.write_bytes(b"corrupt fictional hwpx")
        with self.assertRaises(stage.IntakeHold):
            stage.build(str(self.source), frozen=self.frozen)
        git(self.source, "reset", "--hard", "HEAD")
        clock = self.source / "state/clock.json"
        x = json.loads(clock.read_text())
        x["day_zero_utc"] = "2026-10-12T00:00:00+00:00"
        clock.write_text(json.dumps(x))
        with self.assertRaises(stage.IntakeHold):
            stage.build(str(self.source), frozen=self.frozen)

    def test_approved_flags_cannot_be_created_by_exporter(self):
        report = stage.build(str(self.source), frozen=self.frozen)
        for item in report["records"]:
            self.assertFalse(item["approved_for_publication"])
            self.assertFalse(item["approved_for_production"])
            self.assertFalse(item["approved_for_model_or_email"])
        self.assertEqual(report["approved_count"], 0)

    def test_output_never_in_repository_or_overwrites_existing(self):
        stage.create(str(self.source), str(self.out), frozen=self.frozen)
        with self.assertRaises(stage.IntakeHold):
            stage.create(str(self.source), str(self.out), frozen=self.frozen)
        with self.assertRaises(stage.IntakeHold):
            stage.create(str(self.source),
                         str(stage.ROOT / "output" / "korea-bridge.json"),
                         frozen=self.frozen)
        with self.assertRaises(stage.IntakeHold):
            stage.create(str(self.source), "relative.json", frozen=self.frozen)
        second = self.root / "world-readable"
        second.mkdir(mode=0o755)
        with self.assertRaises(stage.IntakeHold):
            stage.create(str(self.source), str(second / "bad.json"),
                         frozen=self.frozen)

    def test_cli_explicit_no_send_acknowledgement(self):
        from contextlib import redirect_stdout
        from io import StringIO
        with redirect_stdout(StringIO()) as output:
            result = stage.main(["--source-checkout", str(self.source),
                                 "--private-output", str(self.out)])
        self.assertEqual(result, 2)
        self.assertEqual(json.loads(output.getvalue())["status"], "HOLD")
        self.assertFalse(self.out.exists())

    def test_never_wires_korea_into_live_production_or_sunday(self):
        source = (stage.ROOT / "scripts/stage_korea_production_candidates.py").read_text()
        for prohibited in (
            "requests.get", "urllib.request", "anthropic", "smtplib",
            "git push", "INSERT INTO articles", "UPDATE articles",
            "pipeline.run", "send_email", "publish_brief",
        ):
            self.assertNotIn(prohibited, source)
        reg = json.loads((stage.ROOT / "desks/registry.json").read_text())
        korea = next(d for d in reg["desks"] if d["slug"] == "korea")
        self.assertEqual(korea["status"], "live")
        self.assertEqual(korea["manifest"], "desks/korea/manifest.json")
        self.assertIs(korea["has_production_records"], True)


class HeldReleaseLinkTests(BridgeFixture):
    """A held release keeps its official link: collector -> build() -> admit().

    The ledgers and captures are written by the real collector from public
    fixture markup. Only the release pages and refusals are synthetic.
    """

    def setUp(self):
        super().setUp()
        (self.first, self.first_hwpx, self.first_page), (
            self.second, self.second_hwpx, self.second_page) = korea_pair()
        self.private = self.root / "collector" / "state"
        self.public = self.root / "public.sqlite"
        self.db = sqlite3.connect(self.public)
        self.addCleanup(self.db.close)
        migrate(self.db)

    def collect(self, run_id, mutations):
        """One real collector run whose evidence reaches the archive checkout."""
        source, _ = adapter("korea", dict({KR_LISTING: two_release_listing()}, **mutations))
        entry = runner.run("korea", self.private, TARGET, 4, run_id=run_id,
                           commit="collector-sha", adapter=source)
        self.archive(run_id)
        return entry

    def archive(self, run_id):
        for folder in ("captures", "ledger"):
            for item in (self.private / folder).iterdir():
                (self.source / "state" / folder / item.name).write_bytes(item.read_bytes())
        self.commit(run_id)

    def commit(self, message):
        git(self.source, "add", "-A", "state")
        git(self.source, "commit", "-q", "-m", message)

    def rewrite_hold(self, change):
        """Alter the only ledger that has hold items, in the archive checkout."""
        path, = [p for p in (self.source / "state/ledger").iterdir()
                 if json.loads(p.read_text(encoding="utf-8")).get("attachment_hold_items")]
        entry = json.loads(path.read_text(encoding="utf-8"))
        change(entry)
        path.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
        self.commit("altered ledger")

    def build(self):
        return stage.build(str(self.source), frozen=self.frozen)

    def admit(self, packet, stamp="2026-12-19T20:00:00Z"):
        receipt = admission.admit(self.db, packet, admission.read_policy(), as_of_utc=stamp)
        self.db.commit()
        return receipt

    def row(self, url):
        self.db.row_factory = sqlite3.Row
        return dict(self.db.execute("SELECT * FROM korea_official_source_records "
                                    "WHERE canonical_official_url=?", (url,)).fetchone())

    def no_hwpx(self, run_id="no-hwpx"):
        """Both releases held, so nothing new is stored and the run fails."""
        return self.collect(run_id, {
            self.first_hwpx: oversized(self.first_hwpx),
            self.second: Response(self.second, pdf_zip_only(self.second_page))})

    def reasons(self, packet):
        return {r["canonical_source_url"]: r["hold_reason"] for r in packet["page_only_links"]}

    def test_a_failed_run_of_held_releases_still_delivers_their_links(self):
        entry = self.no_hwpx()
        self.assertEqual((entry["health"], entry["listing_status"]), ("fail", "ok"))
        packet = self.build()
        self.assertEqual(self.reasons(packet), {self.first: "oversized_response",
                                                self.second: "no_hwpx_attachment"})
        self.assertEqual(packet["page_only_refused"], {})
        # They are no originals: every original count is unchanged.
        self.assertEqual((packet["source_original_count"], packet["candidate_count"],
                          len(packet["records"])), (5, 5, 5))
        receipt = self.admit(packet)
        self.assertEqual((receipt["new_official_links_admitted"],
                          receipt["new_links_without_captured_text"],
                          receipt["explicit_exception_held"]), (7, 2, 0))
        listed = {i["url"]: i for i in entry["attachment_hold_items"]}
        for url in (self.first, self.second):
            row = self.row(url)
            self.assertEqual(
                (row["source_identity"], row["publisher_posted_date"], row["official_issuer"],
                 row["official_republisher"], row["public_scope"], row["publisher_html_sha256"]),
                ("korea-policy:" + url[-9:], listed[url]["published_date"], "kr_mnd",
                 "kr_policy_briefing", "official_link_only",
                 listed[url]["article_capture_sha256"]))
            self.assertEqual(row["original_document_format"], "not_captured")
            for claim in ("original_title_sha256", "original_text_sha256",
                          "original_hwpx_sha256", "original_pdf_sha256"):
                self.assertIsNone(row[claim], claim)

    def test_a_pdf_whose_text_is_unreliable_gets_a_link_and_no_document_hash(self):
        page = mnd_pdf_page(self.second_page)
        pdf_url, _ = download_links(page)
        title = release_title(page, self.second)
        pdf = release_pdf(title, unicode={"국": "\ue000"})
        entry = self.collect("pdf-text", {
            self.second: Response(self.second, page),
            pdf_url: Response(pdf_url, pdf, ctype="application/pdf")})
        self.assertEqual(entry["health"], "ok")
        packet = self.build()
        self.assertEqual(self.reasons(packet), {self.second: "pdf_original_text_held"})
        self.assertEqual(set(packet["page_only_links"][0]) & {
            "original_title_sha256", "original_text_sha256", "original_hwpx_sha256",
            "original_pdf_sha256", "title", "detail", "document_url"}, set())
        blob = stage.canonical(packet).decode("utf-8")
        self.assertNotIn(title, blob)
        self.assertNotIn(hashlib.sha256(pdf).hexdigest(), blob)
        self.admit(packet)
        self.assertIsNone(self.row(self.second)["original_pdf_sha256"])

    def test_an_oversized_pdf_gets_a_link(self):
        page = mnd_pdf_page(self.second_page)
        pdf_url, _ = download_links(page)
        self.collect("pdf-size", {self.second: Response(self.second, page),
                                  pdf_url: oversized(pdf_url, "application/pdf")})
        self.assertEqual(self.reasons(self.build()), {self.second: "oversized_response"})

    def test_a_release_first_read_after_its_window_gets_a_link(self):
        """Its hold facts are under nonblocking_failures, beside plain failures."""
        no_file, too_large, silent = 999999901, 999999902, 999999903
        portal = Portal({n: "2026-12-01" for n in (no_file, too_large, silent)})
        for day, faults in (("2026-12-01", ("timeout",) * 3),
                            ("2026-12-09", ("no_hwpx", "oversized", "timeout"))):
            portal.faults = dict(zip((no_file, too_large, silent), faults))
            source = KoreaPolicyAdapter(load_manifest(MANIFEST).sources[0],
                                        session=portal, sleeper=lambda _: None)
            entry = runner.run("korea", self.private, date.fromisoformat(day), 6,
                               run_id=day, commit="collector-sha", adapter=source)
            self.archive(day)
        self.assertEqual((entry["attachment_hold_items"], len(entry["nonblocking_failures"])),
                         ([], 3))
        packet = self.build()
        self.assertEqual(self.reasons(packet), {release_url(no_file): "no_hwpx_attachment",
                                                release_url(too_large): "oversized_response"})
        # A timeout is not a hold: no link, and not counted as a refused one.
        self.assertEqual(packet["page_only_refused"], {})
        self.assertEqual(self.admit(packet)["new_links_without_captured_text"], 2)
        self.assertEqual(self.row(release_url(no_file))["publisher_posted_date"], "2026-12-01")

    def test_several_hwpx_variants_stay_an_owner_decision(self):
        soup = BeautifulSoup(self.second_page, "html.parser")
        block = soup.select('a[href*="/common/download.do"]')[0].find_parent("p")
        second = BeautifulSoup(str(block).replace("fileId=", "fileId=9"), "html.parser")
        block.insert_after(second)
        entry = self.collect("variants", {
            self.second: Response(self.second, str(soup).encode())})
        self.assertEqual([i["hold_reason"] for i in entry["attachment_hold_items"]],
                         ["multiple_hwpx_attachments"])
        packet = self.build()
        self.assertEqual((packet["page_only_links"], packet["page_only_refused"]),
                         ([], {"hold_reason_not_admissible": 1}))

    def test_only_an_explicit_attachment_reason_on_proven_evidence_is_linked(self):
        self.no_hwpx()
        tip = git(self.source, "rev-parse", "HEAD")

        def held(entry):
            return next(i for i in entry["attachment_hold_items"] if i["url"] == self.second)

        def item(**change):
            return lambda entry: held(entry).update(change)

        def request(**change):
            return lambda entry: next(
                r for r in entry["requests"]
                if r["capture_sha256"] == held(entry)["article_capture_sha256"]).update(change)

        identity = "release_page_request_not_recorded"
        for name, change, code in (
            ("unknown reason", item(hold_reason="something_new"), "hold_reason_not_admissible"),
            ("no reason", item(hold_reason=None), "hold_reason_not_admissible"),
            ("refused release", item(status="auth_failure"), "hold_reason_not_admissible"),
            ("reason of another component", item(component="pdf_attachment"),
             "hold_reason_not_admissible"),
            ("reason the page contradicts", item(
                hold_reason="pdf_original_text_held", component="pdf_attachment"),
             "release_page_contradicts_hold_reason"),
            ("another date", item(published_date="2026-10-01"), "release_page_date_disagrees"),
            ("no date", item(published_date=None), "invalid_portal_date"),
            ("another identity", item(source_identity="korea-policy:156799999"),
             "held_release_identity_invalid"),
            ("another address", item(url="https://example.invalid/?newsId=156799999"),
             "held_release_identity_invalid"),
            ("no address", item(url=["x"]), "held_release_identity_invalid"),
            ("unlisted capture", item(article_capture_sha256="0" * 64), identity),
            ("page answered with an error", request(http_status=404), identity),
            ("page of another release", request(requested_url=self.first), identity),
            ("redirected page", request(final_url=self.first), identity),
        ):
            with self.subTest(name):
                git(self.source, "reset", "-q", "--hard", tip)
                self.rewrite_hold(change)
                packet = self.build()
                # The other held release is linked all the same.
                self.assertEqual(list(self.reasons(packet)), [self.first])
                self.assertEqual(packet["page_only_refused"], {code: 1})
        for name, change in (("listing not proven", {"listing_status": "timeout"}),
                             ("publisher refused the run", {"access_failures": 1})):
            with self.subTest(name):
                git(self.source, "reset", "-q", "--hard", tip)
                self.rewrite_hold(lambda entry: entry.update(change))
                packet = self.build()
                self.assertEqual((packet["page_only_links"], packet["page_only_refused"]),
                                 ([], {"listing_not_proven_or_publisher_refused": 2}))

    def test_the_preserved_page_itself_must_prove_issuer_identity_and_date(self):
        self.no_hwpx()
        tip = git(self.source, "rev-parse", "HEAD")
        page = pdf_zip_only(self.second_page).decode("utf-8")
        for name, old, new, code in (
            ("issuer", "국방부", "방위사업청", "release_page_identity_or_issuer_unproven"),
            ("issuer link", "repCode=A00005", "repCode=A00009",
             "release_page_identity_or_issuer_unproven"),
            ("canonical release", self.second[-9:], "156799999",
             "release_page_identity_or_issuer_unproven"),
            ("a usable HWPX", "synthetic release photos.zip", "synthetic release.hwpx",
             "release_page_contradicts_hold_reason"),
        ):
            with self.subTest(name):
                git(self.source, "reset", "-q", "--hard", tip)
                self.assertIn(old, page)
                raw = page.replace(old, new).encode("utf-8")
                sha = hashlib.sha256(raw).hexdigest()
                (self.source / "state/captures" / (sha + ".bin")).write_bytes(raw)

                def point_to_it(entry):
                    item = next(i for i in entry["attachment_hold_items"]
                                if i["url"] == self.second)
                    for request in entry["requests"]:
                        if request["capture_sha256"] == item["article_capture_sha256"]:
                            request["capture_sha256"] = sha
                    item["article_capture_sha256"] = sha
                self.rewrite_hold(point_to_it)
                packet = self.build()
                self.assertEqual(list(self.reasons(packet)), [self.first])
                self.assertEqual(packet["page_only_refused"], {code: 1})

    def test_a_missing_page_costs_its_link_and_an_altered_one_the_packet(self):
        entry = self.no_hwpx()
        sha = next(i["article_capture_sha256"] for i in entry["attachment_hold_items"]
                   if i["url"] == self.second)
        capture = self.source / "state/captures" / (sha + ".bin")
        raw = capture.read_bytes()
        capture.unlink()
        self.commit("lost capture")
        packet = self.build()
        self.assertEqual(list(self.reasons(packet)), [self.first])
        self.assertEqual(packet["page_only_refused"], {"release_page_capture_missing": 1})
        capture.write_bytes(raw + b" ")
        self.commit("altered capture")
        with self.assertRaisesRegex(stage.IntakeHold, "korea_source_archive_not_verified"):
            self.build()

    def test_a_release_held_in_many_ledgers_is_linked_once_and_stays_unchanged(self):
        self.no_hwpx("run-1")
        first = self.build()
        self.admit(first)
        before = [self.row(url) for url in (self.first, self.second)]
        # The portal's page differs in every run; the first proven one is kept.
        page = pdf_zip_only(self.second_page).replace(b"</body>", b"<!-- later --></body>")
        self.assertNotEqual(page, pdf_zip_only(self.second_page))
        for n in (2, 3):
            self.collect("run-%d" % n, {
                self.first_hwpx: oversized(self.first_hwpx),
                self.second: Response(self.second, page)})
        again = self.build()
        self.assertEqual(again["page_only_links"], first["page_only_links"])
        receipt = self.admit(again, "2026-12-20T20:00:00Z")
        self.assertEqual((receipt["new_official_links_admitted"],
                          receipt["unchanged_official_links"]), (0, 7))
        self.assertEqual([self.row(url) for url in (self.first, self.second)], before)

    def test_a_held_original_is_never_linked_as_not_captured(self):
        self.no_hwpx("held")
        self.collect("stored", {
            self.second: Response(self.second, pdf_zip_only(self.second_page))})
        with sqlite3.connect(self.private / "shadow.db") as private:
            private.row_factory = sqlite3.Row
            stored = dict(private.execute("SELECT * FROM shadow_records WHERE url=?",
                                          (self.first,)).fetchone())
        # In custody, but it no longer passes its own check.
        stored["metadata_json"] = json.dumps(dict(
            json.loads(stored["metadata_json"]), issuer="wrong issuer"), ensure_ascii=False)
        with sqlite3.connect(self.source / "state/shadow.db") as archive:
            names = [r[1] for r in archive.execute("PRAGMA table_info(shadow_records)")]
            archive.execute("INSERT INTO shadow_records (%s) VALUES (%s)" % (
                ",".join(names), ",".join("?" * len(names))), [stored[n] for n in names])
        self.commit("the release is now in custody")
        ident = stored["source_identity"]
        with redirect_stderr(io.StringIO()):
            packet = self.build()
        self.assertEqual([h["source_identity"] for h in packet["held_originals"]],
                         [ident])
        # The old hold item is still in its ledger; it must not become a link.
        self.assertNotIn(self.first, self.reasons(packet))

    def test_text_that_arrives_later_upgrades_the_same_row(self):
        self.no_hwpx("held")
        held = self.build()
        self.admit(held)
        before = self.row(self.first)
        entry = self.collect("stored", {
            self.second: Response(self.second, pdf_zip_only(self.second_page))})
        self.assertEqual(entry["inserted"], 1)
        with sqlite3.connect(self.private / "shadow.db") as private:
            private.row_factory = sqlite3.Row
            stored = dict(private.execute("SELECT * FROM shadow_records WHERE url=?",
                                          (self.first,)).fetchone())
        with sqlite3.connect(self.source / "state/shadow.db") as archive:
            names = [r[1] for r in archive.execute("PRAGMA table_info(shadow_records)")]
            archive.execute("INSERT INTO shadow_records (%s) VALUES (%s)" % (
                ",".join(names), ",".join("?" * len(names))), [stored[n] for n in names])
        self.commit("the release is now in custody")
        packet = self.build()
        # Its old hold item no longer counts; the other release is still held.
        self.assertEqual(list(self.reasons(packet)), [self.second])
        receipt = self.admit(packet, "2026-12-20T20:00:00Z")
        self.assertEqual((receipt["new_official_links_admitted"],
                          receipt["links_upgraded_with_captured_text"],
                          receipt["unchanged_official_links"]), (0, 1, 6))
        after = self.row(self.first)
        self.assertEqual((after["original_document_format"], after["original_text_sha256"],
                          after["publisher_html_sha256"]),
                         ("hwpx", stored["content_sha256"], stored["capture_sha256"]))
        for same in ("source_identity", "canonical_official_url", "publisher_posted_date",
                     "public_scope", "admitted_at_utc", "released_at_utc"):
            self.assertEqual(after[same], before[same], same)
        # Replays change nothing, and an older packet cannot take the text away.
        for replay in (packet, held):
            self.assertEqual(self.admit(replay)["links_upgraded_with_captured_text"], 0)
            self.assertEqual(self.row(self.first), after)
        links = [r["source_identity"] for r in load_live_korea_official_links(self.public)]
        self.assertEqual(len(links), len(set(links)))
        self.assertEqual(len(links), 7)


if __name__ == "__main__":
    unittest.main()
