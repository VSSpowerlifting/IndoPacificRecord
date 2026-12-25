"""Governed Korean MND corpus bridge: admission, replay, exclusions, drift.

Fixtures are the four already-public released KOGL texts and a migrated
scratch database; headline tests also use made-up lines marked as such. Nothing
touches pla_watch.db.
"""
import contextlib
import hashlib
import io
import json
import re
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from core import korea_corpus_bridge as bridge
from core.korea_published_originals import (
    INDEX, ORIGINAL_DIR, PublishedKoreaHold,
)
from migrations.runner import apply_all, connect
from scripts import repair_korea_headings as repair
from tests.test_migrations import build_legacy_db

ROOT = Path(__file__).resolve().parent.parent
LIVE = {"korea": SimpleNamespace(status="live",
                                 manifest_path="desks/korea/manifest.json")}
SHADOW = {"korea": SimpleNamespace(status="shadow", manifest_path=None)}
EXPECTED_HEADING_LINE = {"156784297": 6, "156785286": 5,
                         "156785444": 5, "156785691": 5}


# Fixed four-release scenario fixture. The production release index grows daily;
# new official releases must not silently change the cases under test.
FIXTURE_IDENTITIES = frozenset({
    "korea-policy:156784297", "korea-policy:156785286",
    "korea-policy:156785444", "korea-policy:156785691",
})


def released():
    records = json.loads(INDEX.read_text(encoding="utf-8"))["records"]
    selected = [r for r in records if r["source_identity"] in FIXTURE_IDENTITIES]
    if {r["source_identity"] for r in selected} != FIXTURE_IDENTITIES:
        raise AssertionError("Korea four-release test fixture incomplete")
    return selected


def folded(text, at):
    """The same release with headline line `at` broken in two at a space."""
    lines = text.split("\n")
    head = lines[at].strip()
    cut = head.index(" ", len(head) // 2)
    lines[at:at + 1] = [head[:cut], head[cut + 1:]]
    return "\n".join(lines)


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def activate(conn, enabled=1, desk="korea", access="manual"):
    conn.execute(
        "INSERT INTO sources (slug, display_name, base_url, language, desk_id, "
        "enabled, access_method, language_tag) VALUES (?, ?, ?, 'ko', ?, ?, ?, 'ko') "
        # Upsert: once the desk is activated, sync_desk_config has already
        # inserted the manifest's row and the fixture only sets its state.
        "ON CONFLICT(slug) DO UPDATE SET desk_id=excluded.desk_id, "
        "enabled=excluded.enabled, access_method=excluded.access_method",
        (bridge.SOURCE_SLUG, "ROK MND via Policy Briefing",
         "https://www.korea.kr/", desk, enabled, access))
    conn.commit()


def admit_metadata(conn, rec, **overrides):
    row = {
        "source_identity": rec["source_identity"],
        "canonical_official_url": rec["official_url"],
        "publisher_posted_date": rec["publisher_posted_date"],
        "source_git_commit": rec["source_git_commit"],
        "source_db_sha256": "1" * 64, "candidate_version_sha256": "2" * 64,
        "original_title_sha256": "3" * 64,
        "original_text_sha256": rec["original_text_sha256"],
        "publisher_html_sha256": rec["source_html_sha256"],
        "original_hwpx_sha256": "4" * 64, "official_issuer": "kr_mnd",
        "official_republisher": "kr_policy_briefing", "source_language": "ko",
        "authority_tier": "B", "originality": "syndicated",
        "public_scope": "official_link_only",
        "admitted_at_utc": "2026-10-19T00:00:00Z",
        "released_at_utc": "2026-10-19T00:00:00Z",
    }
    row.update(overrides)
    cols = ", ".join(row)
    conn.execute("INSERT INTO korea_official_source_records (%s) VALUES (%s)"
                 % (cols, ", ".join("?" * len(row))), list(row.values()))
    conn.commit()


class BridgeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.db_path = root / "scratch.db"
        build_legacy_db(self.db_path)
        self.conn = connect(self.db_path)
        apply_all(self.conn)
        self.conn.isolation_level = None
        self.dir = root / "originals"
        self.dir.mkdir()
        self.records = released()
        for rec in self.records:
            nid = rec["source_identity"].split(":")[1]
            shutil.copyfile(ORIGINAL_DIR / (nid + ".txt"), self.dir / (nid + ".txt"))
        self.index = root / "index.json"
        self.write_index(self.records)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def fold_headline(self, nid):
        """Replace a release by one whose headline runs over two lines.

        Returns (record, whole headline, its first line).
        """
        at = EXPECTED_HEADING_LINE[nid]
        path = self.dir / (nid + ".txt")
        text = path.read_text(encoding="utf-8")
        whole = text.split("\n")[at].strip()
        text = folded(text, at)
        path.write_text(text, encoding="utf-8")
        rec = next(r for r in self.records
                   if r["source_identity"] == "korea-policy:" + nid)
        rec["original_text_sha256"] = digest(text)
        self.write_index(self.records)
        return rec, whole, text.split("\n")[at]

    def write_index(self, records):
        self.index.write_text(json.dumps(
            {"schema": "ipr-korea-public-original-text-index/1",
             "records": records}), encoding="utf-8")

    def run_bridge(self, excluded=None, **kw):
        return bridge.apply(self.conn, index=self.index, original_dir=self.dir,
                            excluded={} if excluded is None else excluded,
                            registry=kw.pop("registry", LIVE), **kw)

    def snapshot(self):
        return (
            [tuple(r) for r in self.conn.execute(
                "SELECT id, url, content_hash, title_original, text_original, "
                "published_date FROM articles ORDER BY id")],
            [tuple(r) for r in self.conn.execute(
                "SELECT * FROM korea_corpus_admissions ORDER BY source_identity")],
        )

    def korea_rows(self):
        return self.conn.execute(
            "SELECT a.id, a.url, a.title_original, a.text_original, "
            "a.published_date, a.passed_relevance, s.desk_id FROM articles a "
            "JOIN sources s ON s.id=a.source_id WHERE s.slug=?",
            (bridge.SOURCE_SLUG,)).fetchall()


class TestDocumentHeading(unittest.TestCase):
    def test_authentic_distribution_date_without_final_dot(self):
        # Released MND original, not a reconstructed header or portal title.
        text = (ORIGINAL_DIR / "156786943.txt").read_text(encoding="utf-8")
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(),
                         "f12cda5d239164bbb77b30dda8f90a27ce8b7200cf757a86190fac41a860e196")
        self.assertEqual(text.split("\n")[4], "2026.10.29(목) 22:00")
        self.assertEqual(bridge.document_heading(text),
                         (5, text.split("\n")[5]))

    def test_optional_dot_does_not_remove_timestamp_anchor(self):
        text = (ORIGINAL_DIR / "156786943.txt").read_text(encoding="utf-8")
        for replacement in ("20261029(목) 22:00", "2026.10.29 22:00",
                            "2026.10.29(목)", "2026.10.29(목) 22:00 extra"):
            with self.subTest(replacement=replacement):
                self.assertIsNone(bridge.document_heading(
                    text.replace("2026.10.29(목) 22:00", replacement)))
        self.assertIsNone(bridge.document_heading(
            text.replace("\n배포\n", "\n")))
        # The statement has no distribution header; never guess its first line.
        statement = (ORIGINAL_DIR / "156786306.txt").read_text(encoding="utf-8")
        self.assertIsNone(bridge.document_heading(statement))

    def test_heading_is_line_after_distribution_timestamp(self):
        for nid, line in EXPECTED_HEADING_LINE.items():
            text = (ORIGINAL_DIR / (nid + ".txt")).read_text(encoding="utf-8")
            found = bridge.document_heading(text)
            self.assertIsNotNone(found, nid)
            self.assertEqual(found[0], line, nid)
            self.assertEqual(found[1], text.splitlines()[line].strip())

    def test_missing_distribution_label_is_unidentifiable(self):
        text = (ORIGINAL_DIR / "156785444.txt").read_text(encoding="utf-8")
        lines = text.splitlines()
        self.assertIsNone(bridge.document_heading(
            "\n".join(l for l in lines if l.strip() != "배포")))
        # A subtitle bullet directly after the timestamp is never promoted.
        del lines[5]
        self.assertIsNone(bridge.document_heading("\n".join(lines)))

    def test_headline_over_two_lines_is_taken_whole(self):
        for nid, at in EXPECTED_HEADING_LINE.items():
            text = (ORIGINAL_DIR / (nid + ".txt")).read_text(encoding="utf-8")
            whole = text.split("\n")[at].strip()
            text = folded(text, at)
            first, second = text.split("\n")[at:at + 2]
            for listed in (whole, first + "  " + second):
                with self.subTest(nid=nid, listed=len(listed)):
                    self.assertEqual(
                        bridge.document_heading(text, digest(listed)), (at, whole))
            self.assertEqual(bridge.heading_lines(text, whole),
                             range(at, at + 2))
            # Without that proof the second line may be a subtitle.
            for unproven in (None, "3" * 64, digest(first)):
                self.assertEqual(bridge.document_heading(text, unproven),
                                 (at, first))

    @staticmethod
    def release(*lines):
        return "\n".join(("보도자료", "배포", "2026.11.3.(화) 10:00", *lines))

    def test_listing_decides_which_lines_are_the_headline(self):
        slogan, title, more = "가상 표어", "가상 회의 개최", "가상 후속 조치"
        text = self.release(slogan, title, more, "- 가상 부제 -", "□ 본문")
        for listed, heading in ((slogan, (3, slogan)), (title, (4, title)),
                                (title + " " + more, (4, title + " " + more)),
                                (more + " - 가상 부제 -", (3, slogan)),
                                (slogan + " " + more, (3, slogan))):
            with self.subTest(listed=listed):
                self.assertEqual(
                    bridge.document_heading(text, digest(listed)), heading)
        self.assertIsNone(bridge.heading_lines(text, "가상"))
        self.assertIsNone(bridge.heading_lines(text, None))
        # A listing title never supplies a headline the text does not open with.
        self.assertIsNone(bridge.document_heading(
            self.release("- 가상 부제 -", title), digest(title)))

    def test_listing_punctuation_never_replaces_the_documents_own(self):
        text = self.release("육·해군, ‘가상 점검’", "회의 열어!", "", "□ 본문")
        own = "육·해군, ‘가상 점검’ 회의 열어!"
        for listed in (own.replace("·", ""), own.replace("·", "-"),
                       own.replace(",", ""), own.replace("!", ""),
                       own.replace("‘", "'").replace("’", "'")):
            with self.subTest(listed=listed):
                self.assertEqual(
                    bridge.document_heading(text, digest(listed)), (3, own))
        # A different word is a different title.
        self.assertEqual(
            bridge.document_heading(text, digest(own.replace("회의", "토의"))),
            (3, "육·해군, ‘가상 점검’"))


class TestAdmission(BridgeCase):
    def test_authentic_timestamp_hold_recovers_without_reopening_qa(self):
        from processing.korea_shared_queue import candidates
        activate(self.conn)
        records = json.loads(INDEX.read_text(encoding="utf-8"))["records"]
        for nid in ("156786943", "156786306"):
            rec = next(r for r in records
                       if r["source_identity"] == "korea-policy:" + nid)
            self.records.append(rec)
            shutil.copyfile(ORIGINAL_DIR / (nid + ".txt"),
                            self.dir / (nid + ".txt"))
        self.write_index(self.records)
        for rec in self.records:
            admit_metadata(self.conn, rec)
        # Exercise the actual former refusal, then replay the same evidence.
        old_timestamp = re.compile(
            r"(?:19|20)[0-9]{2}\.\s*[0-9]{1,2}\.\s*[0-9]{1,2}\.\s*"
            r"\([월화수목금토일]\)\s*[0-9]{1,2}:[0-9]{2}\Z")
        with mock.patch.object(bridge, "_TIMESTAMP", old_timestamp):
            before = self.run_bridge()
        self.assertEqual({r["source_identity"] for r in before["held"]},
                         {"korea-policy:156786943", "korea-policy:156786306"})
        # Preserve a terminal QA hold with its version and spent attempts.
        held = "korea-policy:156785691"
        self.conn.execute(
            "UPDATE korea_corpus_admissions SET processing_state='qa_held', "
            "processing_attempts=4, qa_version='kr-qa-v3', "
            "glossary_version='kr-glossary-v2', "
            "processing_reason='qa_number_added' WHERE source_identity=?", (held,))
        existing = self.snapshot()
        receipt = self.run_bridge()
        self.assertEqual([r["source_identity"] for r in receipt["admitted"]],
                         ["korea-policy:156786943"])
        self.assertEqual(receipt["held"], [{
            "source_identity": "korea-policy:156786306",
            "reason": "korea_heading_unidentifiable"}])
        # Existing corpus rows and every other ledger row are byte-for-value stable.
        after = self.snapshot()
        self.assertEqual(after[0][:-1], existing[0])
        self.assertEqual([r for r in after[1] if r[0] != "korea-policy:156786943"],
                         [r for r in existing[1] if r[0] != "korea-policy:156786943"])
        row = self.conn.execute(
            "SELECT a.text_original, k.processing_state, k.processing_attempts "
            "FROM articles a JOIN korea_corpus_admissions k ON k.article_id=a.id "
            "WHERE k.source_identity='korea-policy:156786943'").fetchone()
        self.assertEqual(row[0], (self.dir / "156786943.txt").read_text(encoding="utf-8"))
        self.assertEqual(tuple(row[1:]), ("pending", 0))
        self.conn.row_factory = sqlite3.Row
        self.assertIn("korea-policy:156786943",
                      {r["source_identity"] for r in candidates(self.conn)})
        self.assertNotIn(held, {r["source_identity"] for r in candidates(self.conn)})
        self.conn.row_factory = None
        self.run_bridge()
        self.assertEqual(self.snapshot(), after)

    def test_new_admission_is_source_pinned(self):            # scenario 1, 16
        activate(self.conn)
        rec = next(r for r in self.records
                   if r["source_identity"] == "korea-policy:156785444")
        admit_metadata(self.conn, rec)
        receipt = self.run_bridge()
        self.assertEqual([a["source_identity"] for a in receipt["admitted"]],
                         ["korea-policy:156785444"])
        (aid, url, title, text, date, passed, desk), = self.korea_rows()
        raw = (ORIGINAL_DIR / "156785444.txt").read_bytes()
        self.assertEqual(url, rec["official_url"])
        self.assertEqual(text, raw.decode("utf-8"))
        self.assertEqual(hashlib.sha256(raw).hexdigest(), rec["original_text_sha256"])
        self.assertEqual(title, raw.decode("utf-8").splitlines()[5].strip())
        self.assertEqual(date, rec["publisher_posted_date"])
        self.assertIsNone(passed)
        self.assertEqual(desk, "korea")
        led = self.conn.execute(
            "SELECT article_id, state, original_text_sha256, policy_sha256, "
            "release_decision_sha256, document_heading_sha256 "
            "FROM korea_corpus_admissions WHERE source_identity=?",
            (rec["source_identity"],)).fetchone()
        self.assertEqual(led[:5], (aid, "admitted", rec["original_text_sha256"],
                                   rec["policy_sha256"],
                                   rec["release_decision_sha256"]))
        self.assertEqual(led[5], hashlib.sha256(title.encode()).hexdigest())
        self.assertEqual(bridge.renderable_article_ids(self.conn), {aid})
        self.assertNotIn("text_original", json.dumps(receipt))
        self.assertNotIn(title, json.dumps(receipt, ensure_ascii=False))

    def test_new_record_carries_the_full_official_headline(self):
        activate(self.conn)
        proven, whole, _ = self.fold_headline("156785444")
        other, _, first = self.fold_headline("156785286")
        admit_metadata(self.conn, proven, original_title_sha256=digest(whole))
        admit_metadata(self.conn, other)       # the listing words it differently
        self.assertEqual(len(self.run_bridge()["admitted"]), 2)
        rows = {r[0]: tuple(r[1:]) for r in self.conn.execute(
            "SELECT k.source_identity, a.title_original, k.document_heading_sha256 "
            "FROM korea_corpus_admissions k JOIN articles a ON a.id=k.article_id")}
        self.assertEqual(rows[proven["source_identity"]], (whole, digest(whole)))
        self.assertEqual(rows[other["source_identity"]], (first, digest(first)))
        before = self.snapshot()
        self.assertEqual(self.run_bridge()["admitted"], [])
        self.assertEqual(self.snapshot(), before)

    def test_replay_writes_nothing(self):                     # scenario 2, 15
        activate(self.conn)
        for rec in self.records:
            admit_metadata(self.conn, rec)
        first = self.run_bridge()
        self.assertEqual(len(first["admitted"]), 4)
        before = self.snapshot()
        for _ in range(3):
            again = self.run_bridge()
            self.assertEqual(again["admitted"], [])
            self.assertEqual(len(again["unchanged"]), 4)
        self.assertEqual(self.snapshot(), before)
        ids = [r[0] for r in self.korea_rows()]
        self.assertEqual(len(ids), len(set(ids)))

    def test_admission_is_bounded_and_resumes(self):           # scenario 10
        activate(self.conn)
        for rec in self.records:
            admit_metadata(self.conn, rec)
        first = self.run_bridge(max_admissions=1)
        self.assertEqual((len(first["admitted"]), len(first["deferred"])), (1, 3))
        second = self.run_bridge(max_admissions=10)
        self.assertEqual(len(second["admitted"]), 3)
        self.assertEqual(len(self.korea_rows()), 4)

    def test_late_metadata_imports_on_next_run(self):          # scenario 10
        activate(self.conn)
        rec = self.records[0]
        first = self.run_bridge()
        self.assertIn({"source_identity": rec["source_identity"],
                       "reason": "korea_metadata_admission_missing"}, first["held"])
        self.assertEqual(self.korea_rows(), [])
        admit_metadata(self.conn, rec)
        second = self.run_bridge()
        self.assertIn(rec["source_identity"],
                      [a["source_identity"] for a in second["admitted"]])


class TestFailClosed(BridgeCase):
    def test_altered_text_refuses_whole_run(self):            # scenario 5
        activate(self.conn)
        for rec in self.records:
            admit_metadata(self.conn, rec)
        path = self.dir / "156785444.txt"
        path.write_bytes(path.read_bytes() + b"\n")
        before = self.snapshot()
        with self.assertRaises(PublishedKoreaHold):
            self.run_bridge()
        self.assertEqual(self.snapshot(), before)

    def test_metadata_digest_disagreement_is_held(self):       # scenario 5
        activate(self.conn)
        rec = self.records[0]
        admit_metadata(self.conn, rec, original_text_sha256="5" * 64)
        receipt = self.run_bridge()
        self.assertIn({"source_identity": rec["source_identity"],
                       "reason": "korea_original_text_digest_mismatch"},
                      receipt["held"])
        self.assertEqual(self.korea_rows(), [])

    def test_a_link_without_captured_text_never_becomes_a_record(self):
        held = dict(original_title_sha256=None, original_text_sha256=None,
                    original_hwpx_sha256=None, original_document_format="not_captured")
        first = self.records[0]
        # One release that also has a released text, and one that has none.
        admit_metadata(self.conn, first, **held)
        admit_metadata(self.conn, first, source_identity="korea-policy:999999906",
                       canonical_official_url="https://www.korea.kr/briefing/"
                       "pressReleaseView.do?newsId=999999906", **held)
        decisions = {d["source_identity"]: d for d in bridge.plan(
            self.conn, index=self.index, original_dir=self.dir, excluded={})}
        self.assertNotIn("korea-policy:999999906", decisions)
        self.assertEqual((decisions[first["source_identity"]]["action"],
                          decisions[first["source_identity"]]["reason"]),
                         ("hold", "korea_original_text_digest_mismatch"))
        self.run_bridge(excluded={})
        self.assertEqual(self.korea_rows(), [])

    def test_unreleased_metadata_is_held(self):
        activate(self.conn)
        rec = self.records[0]
        admit_metadata(self.conn, rec, public_scope="held",
                       admitted_at_utc=None, released_at_utc=None)
        receipt = self.run_bridge()
        self.assertIn({"source_identity": rec["source_identity"],
                       "reason": "korea_metadata_scope_mismatch"}, receipt["held"])
        self.assertEqual(self.korea_rows(), [])

    def test_unidentifiable_heading_is_held_not_guessed(self):
        activate(self.conn)
        rec = dict(self.records[0])
        nid = rec["source_identity"].split(":")[1]
        path = self.dir / (nid + ".txt")
        text = path.read_text(encoding="utf-8")
        changed = "\n".join(l for l in text.splitlines() if l.strip() != "배포")
        path.write_text(changed, encoding="utf-8")
        rec["original_text_sha256"] = hashlib.sha256(
            changed.encode("utf-8")).hexdigest()
        self.write_index([rec])
        admit_metadata(self.conn, rec)
        receipt = self.run_bridge()
        self.assertEqual(receipt["held"], [{"source_identity": rec["source_identity"],
                                            "reason": "korea_heading_unidentifiable"}])
        self.assertEqual(self.korea_rows(), [])

    def test_gates_refuse_without_activation(self):           # scenario 13
        # Once the desk is activated apply_all syncs the manifest's source
        # row; remove it to model a database that never received it.
        self.conn.execute("DELETE FROM sources WHERE slug=?", (bridge.SOURCE_SLUG,))
        before = self.snapshot()
        with self.assertRaisesRegex(bridge.BridgeHold, "korea_source_not_registered"):
            self.run_bridge()
        activate(self.conn, enabled=0)
        with self.assertRaisesRegex(bridge.BridgeHold, "korea_source_not_activated"):
            self.run_bridge()
        self.conn.execute("UPDATE sources SET enabled=1, access_method='html' "
                          "WHERE slug=?", (bridge.SOURCE_SLUG,))
        with self.assertRaisesRegex(bridge.BridgeHold, "korea_source_not_activated"):
            self.run_bridge()
        self.conn.execute("UPDATE sources SET access_method='manual' WHERE slug=?",
                          (bridge.SOURCE_SLUG,))
        with self.assertRaisesRegex(bridge.BridgeHold, "korea_desk_not_live"):
            self.run_bridge(registry=SHADOW)
        self.assertEqual(self.snapshot(), before)

    def test_repository_registry_gate_matches_activation_state(self):
        """Until the owner activation change the real registry refuses; after
        it, the registry gate passes and only the database gates remain."""
        activate(self.conn)
        if (ROOT / "desks/korea/manifest.json").is_file():
            self.assertIsInstance(bridge.check_gates(self.conn), int)
            return
        with self.assertRaisesRegex(bridge.BridgeHold, "korea_desk_not_live"):
            bridge.apply(self.conn, index=self.index, original_dir=self.dir,
                         excluded={})


class TestExclusions(BridgeCase):
    def test_repository_exclusions_admit_only_the_unreviewed_release(self):  # scenario 6, 8
        activate(self.conn)
        for rec in self.records:
            admit_metadata(self.conn, rec)
        receipt = self.run_bridge(excluded=bridge.excluded_identities())
        reasons = {e["source_identity"]: e["reason"] for e in receipt["excluded"]}
        self.assertEqual(reasons["korea-policy:156784297"], "excluded_frozen_baseline")
        for nid in ("156785286", "156785444"):
            self.assertEqual(reasons["korea-policy:" + nid],
                             "excluded_reviewed_english")
        # An unreviewed English draft handoff alone does not strand a release.
        self.assertNotIn("korea-policy:156785691", reasons)
        self.assertEqual([a["source_identity"] for a in receipt["admitted"]],
                         ["korea-policy:156785691"])

    def test_research_hold_and_reviewed_releases_always_excluded(self):
        excluded = bridge.excluded_identities(frozen=set())
        self.assertEqual(excluded["korea-policy:156785161"], "excluded_research_hold")
        from core.korea_english_publication import public_registry
        for row, _, _ in public_registry():
            self.assertIn(row["source_identity"], excluded)

    def test_dapa_never_enters_corpus(self):                   # scenario 7
        activate(self.conn)
        self.conn.execute(
            "INSERT INTO korea_official_source_records (source_identity, "
            "canonical_official_url, publisher_posted_date, source_git_commit, "
            "source_db_sha256, candidate_version_sha256, original_title_sha256, "
            "original_text_sha256, publisher_html_sha256, original_hwpx_sha256, "
            "official_issuer, official_republisher, source_language, "
            "authority_tier, originality) VALUES ('korea-dapa-policy:156785254', "
            "'https://www.korea.kr/briefing/pressReleaseView.do?newsId=156785254', "
            "'2026-10-15', ?, ?, ?, ?, ?, ?, ?, 'kr_dapa', 'kr_policy_briefing', "
            "'ko', 'B', 'syndicated')",
            ("a" * 40,) + tuple(c * 64 for c in "bcdefg"))
        self.run_bridge()
        self.assertEqual(self.korea_rows(), [])
        self.assertIsNone(self.conn.execute(
            "SELECT 1 FROM korea_corpus_admissions WHERE source_identity "
            "LIKE 'korea-dapa%'").fetchone())


class TestWithdrawal(BridgeCase):
    def setUp(self):
        super().setUp()
        activate(self.conn)
        for rec in self.records:
            admit_metadata(self.conn, rec)
        self.run_bridge()
        self.ids = bridge.renderable_article_ids(self.conn)

    def test_removed_from_release_index_is_withdrawn(self):
        self.write_index(self.records[1:])
        gone = self.records[0]["source_identity"]
        receipt = self.run_bridge()
        self.assertEqual([w["source_identity"] for w in receipt["withdrawn"]], [gone])
        aid = receipt["withdrawn"][0]["article_id"]
        self.assertNotIn(aid, bridge.renderable_article_ids(self.conn))
        self.assertIn(aid, bridge.withdrawn_article_ids(self.conn))
        # Restoring the index never silently republishes a withdrawn record.
        self.write_index(self.records)
        self.run_bridge()
        self.assertNotIn(aid, bridge.renderable_article_ids(self.conn))

    def test_revoked_release_and_changed_version_are_withdrawn(self):
        a, b = self.records[0], self.records[1]
        self.conn.execute(
            "UPDATE korea_official_source_records SET public_scope='held' "
            "WHERE source_identity=?", (a["source_identity"],))
        self.conn.execute(
            "UPDATE korea_official_source_records SET original_text_sha256=? "
            "WHERE source_identity=?", ("6" * 64, b["source_identity"]))
        receipt = self.run_bridge()
        reasons = {w["source_identity"]: w["reason"] for w in receipt["withdrawn"]}
        self.assertEqual(reasons, {a["source_identity"]: "source_release_revoked",
                                   b["source_identity"]: "source_version_changed"})
        self.assertEqual(len(bridge.renderable_article_ids(self.conn)), 2)

    def test_later_reviewed_english_supersedes_the_machine_record(self):
        ident = self.records[0]["source_identity"]
        receipt = self.run_bridge(excluded={ident: "excluded_reviewed_english"})
        self.assertEqual([(w["source_identity"], w["reason"]) for w in receipt["withdrawn"]],
                         [(ident, "superseded_by_reviewed_english")])
        self.assertIn(receipt["withdrawn"][0]["article_id"],
                      bridge.withdrawn_article_ids(self.conn))


class TestHeadingRepair(BridgeCase):
    """scripts/repair_korea_headings.py on records admitted by the old rule."""

    def setUp(self):
        super().setUp()
        activate(self.conn)
        # Admitted without a usable listing digest: first line only, as stored
        # before the bridge read the digest. Then the real one is on record.
        self.cut, self.whole, self.first = self.fold_headline("156785444")
        self.other, _, _ = self.fold_headline("156785286")
        for rec in self.records:
            admit_metadata(self.conn, rec)
        self.run_bridge()
        self.conn.execute(
            "UPDATE korea_official_source_records SET original_title_sha256=? "
            "WHERE source_identity=?",
            (digest(self.whole), self.cut["source_identity"]))
        self.ids = dict(self.conn.execute(
            "SELECT source_identity, article_id FROM korea_corpus_admissions"))
        self.cut_id = self.ids[self.cut["source_identity"]]
        self.other_id = self.ids[self.other["source_identity"]]
        # The stored machine English is one line for each source line.
        reviewed = json.loads((ROOT / "research/korea_english_reviewed"
                               / "156785444.json").read_text(encoding="utf-8"))
        at = EXPECTED_HEADING_LINE["156785444"]
        english = [t["text_en"] for t in reviewed["translations"]]
        self.whole_english = english[at].strip()
        self.english = folded("\n".join(english), at)
        self.first_english = self.english.split("\n")[at]
        self.conn.execute(
            "UPDATE articles SET title_english=?, text_english=?, "
            "summary_english='Stored summary.', analyzed_at='2026-11-01' "
            "WHERE id=?", (self.first_english, self.english, self.cut_id))
        self.conn.execute(
            "UPDATE korea_corpus_admissions SET processing_state='qa_held', "
            "processing_attempts=3, processing_reason='qa_number_added', "
            "summary_attempts=2")

    def everything(self):
        self.conn.row_factory = sqlite3.Row
        try:
            return {(table, r[key]): dict(r) for table, key in (
                ("articles", "id"), ("korea_corpus_admissions", "source_identity"),
                ("korea_official_source_records", "source_identity"))
                for r in self.conn.execute("SELECT * FROM " + table)}
        finally:
            self.conn.row_factory = None

    def command(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(repair.main(["--db", str(self.db_path), *args]), 0)
        self.assertNotRegex(out.getvalue(), "[가-힣]")
        return json.loads(out.getvalue())

    def test_dry_run_counts_and_writes_nothing(self):
        before = self.everything()
        report = self.command()
        self.assertEqual(self.command("--dry-run"), report)
        self.assertEqual(self.everything(), before)
        self.assertEqual(report, {
            "written": False, "admitted": 4,
            "counts": {"listing_words_the_title_differently": 1,
                       "one_line_headline": 2, "repair": 1},
            "repair": [self.cut_id], "repair_english_heading": [self.cut_id],
            "left_as_is": {
                "listing_words_the_title_differently": [self.other_id]},
            "corpus_accept": ["original:%d" % self.cut_id]})

    def test_execute_changes_only_the_heading_and_only_once(self):
        before = self.everything()
        self.assertEqual(self.command("--execute")["repair"], [self.cut_id])
        after = self.everything()
        changed = {(key, column): after[key][column] for key in before
                   for column in before[key]
                   if after[key][column] != before[key][column]}
        ledger = ("korea_corpus_admissions", self.cut["source_identity"])
        # The time changes too, unless the fixture was made this same second.
        changed.pop((ledger, "updated_at_utc"), None)
        self.assertEqual(changed, {
            (("articles", self.cut_id), "title_original"): self.whole,
            (("articles", self.cut_id), "title_english"): self.whole_english,
            (ledger, "document_heading_sha256"): digest(self.whole)})
        self.assertEqual(before.keys(), after.keys())
        # The bridge sees nothing to do, and a second run changes nothing.
        self.assertEqual(self.run_bridge()["admitted"], [])
        again = self.command("--execute")
        self.assertEqual((again["repair"], again["counts"]["already_complete"]),
                         ([], 1))
        self.assertEqual(self.everything(), after)

    def test_record_without_english_stays_without_it(self):
        self.conn.execute("UPDATE articles SET title_english=NULL, "
                          "text_english=NULL WHERE id=?", (self.cut_id,))
        report = self.command("--execute")
        self.assertEqual((report["repair"], report["repair_english_heading"]),
                         ([self.cut_id], []))
        self.assertEqual(self.conn.execute(
            "SELECT title_original, title_english FROM articles WHERE id=?",
            (self.cut_id,)).fetchone(), (self.whole, None))

    def test_unexplained_stored_values_are_listed_and_left(self):
        for column, value, outcome in (
                ("title_original", "x", "stored_record_does_not_match_its_pin"),
                ("content_hash", "0" * 64,
                 "stored_record_does_not_match_its_pin"),
                ("title_english", "Edited by hand",
                 "english_heading_not_from_its_text"),
                ("text_english", self.first_english,
                 "english_heading_not_from_its_text")):
            with self.subTest(column=column):
                stored, = self.conn.execute(
                    "SELECT %s FROM articles WHERE id=?" % column,
                    (self.cut_id,)).fetchone()
                write = "UPDATE articles SET %s=? WHERE id=?" % column
                self.conn.execute(write, (value, self.cut_id))
                before = self.everything()
                report = self.command("--execute")
                self.assertEqual(report["repair"], [])
                self.assertEqual(report["left_as_is"][outcome], [self.cut_id])
                self.assertEqual(self.everything(), before)
                self.conn.execute(write, (stored, self.cut_id))

    def test_failure_part_way_leaves_every_record_as_it_was(self):
        before = self.everything()
        self.conn.execute(
            "CREATE TRIGGER refuse BEFORE UPDATE ON korea_corpus_admissions "
            "BEGIN SELECT RAISE(ABORT, 'refused'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            repair.main(["--db", str(self.db_path), "--execute"])
        self.assertEqual(self.everything(), before)


if __name__ == "__main__":
    unittest.main()
