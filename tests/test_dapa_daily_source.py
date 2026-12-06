"""DAPA in the shared daily lifecycle: synthetic offline contracts only.

No capture, HWPX or Korean source prose is used or committed. Bodies are
synthetic English placeholders; the model is a fake returning a fixed reading.
"""
import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from core.daily_sources import SOURCES, _dapa_approved_input, _dapa_known_hold, _dapa_output_check
from migrations.versions import m0021_dapa_daily_machine_parent as m21
from processing import daily_intake as d
from tests.test_migrations import build_legacy_db
from tests.test_reconcile import migrate

FAMILY = "kr_policy_dapa_releases"
IDENT = "korea-dapa-policy:100000001"
URL = "https://www.korea.kr/briefing/pressReleaseView.do?newsId=100000001"
TITLE = "Synthetic DAPA fixture title"
FIRST = "Synthetic placeholder paragraph describing an acquisition meeting in general terms."
SECOND = "Synthetic placeholder paragraph describing a second, unrelated program review step."
BODY = FIRST + "\n\n" + SECOND


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def policy(enabled=True):
    p = d.load_policy()
    # Synthetic: every flag on, or every flag off (the pre-stage-1 withholding
    # policy). The committed policy is tested on its own.
    p["sources"][FAMILY].update(private_model_processing=enabled, public_machine_explanation=enabled,
                                unattended_release=enabled, owner_decision="synthetic test policy only")
    return p


def record(**extra):
    r = dict(source_family=FAMILY, source_identity=IDENT, metadata_version_sha256="a" * 64,
             content_sha256="c" * 64, capture_sha256="d" * 64, source_git_commit="e" * 40,
             source_run="42-1", title=TITLE, body=BODY, canonical_official_url=URL,
             publisher_posted_date="2026-10-28", official_issuer="kr_dapa",
             official_publisher=None, official_republisher="kr_policy_briefing",
             first_seen_run="42-1", dapa_status="CANDIDATE", dapa_reasons=[])
    r.update(extra)
    return r


def reading(**extra):
    one = "DAPA says it held a meeting on acquisition matters."
    two = "DAPA describes a separate review step for another program."
    r = dict(passed_relevance=True, requires_translation=False, summary_english=one + " " + two,
             facts=[dict(sentence=one, evidence=FIRST,
                         evidence_translation="Private synthetic rendering of the first passage."),
                    dict(sentence=two, evidence=SECOND,
                         evidence_translation="Private synthetic rendering of the second passage.")],
             categories=["modernization"], is_significant=False, significance_reasoning=None,
             model_id="synthetic-offline-rehearsal",
             prompt_version="kr-dapa-relevance-v1+kr-dapa-analysis-v1")
    r.update(extra)
    return r


def analyzer(reply=None):
    a = Mock()
    a.analyze_record.return_value = reading() if reply is None else reply
    a.usage.rows.return_value = []
    return a


def insert_parent(conn, scope="official_link_only", text_sha="c" * 64, page_sha="d" * 64):
    released = "2026-11-07T00:00:00Z" if scope == "official_link_only" else None
    conn.execute(
        "INSERT INTO korea_official_source_records (source_identity,canonical_official_url,"
        "publisher_posted_date,source_git_commit,source_db_sha256,candidate_version_sha256,"
        "original_title_sha256,original_text_sha256,publisher_html_sha256,original_hwpx_sha256,"
        "official_issuer,official_republisher,source_language,authority_tier,originality,"
        "public_scope,admitted_at_utc,released_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (IDENT, URL, "2026-10-28", "e" * 40, "f" * 64, "a" * 64, sha(TITLE), text_sha, page_sha,
         "9" * 64, "kr_dapa", "kr_policy_briefing", "ko", "B", "syndicated", scope, released, released))


class DapaAdapters(unittest.TestCase):
    def test_model_input_is_only_lead_and_body_in_order(self):
        private = {"_paragraphs": [
            dict(index=3, role="quotation", text="Q"), dict(index=2, role="body", text="B"),
            dict(index=0, role="lead", text="L"), dict(index=4, role="annotation", text="N")]}
        self.assertEqual(_dapa_approved_input(private, {}), "L\n\nB")
        self.assertEqual(_dapa_approved_input({}, {}), "")

    def test_known_hold_covers_refused_and_non_candidate_versions(self):
        self.assertTrue(_dapa_known_hold(record(source_identity="korea-dapa-policy:156787071")))
        for status in ("HOLD", "REFUSED"):
            self.assertTrue(_dapa_known_hold(record(dapa_status=status)))
        self.assertFalse(_dapa_known_hold(record()))
        output = {k: v for k, v in record().items() if k != "dapa_status"}
        self.assertFalse(_dapa_known_hold(output))

    def test_output_requires_dapa_attribution_and_no_flag(self):
        self.assertIsNone(_dapa_output_check({"model_flagged": False, "summary": "DAPA says x."}))
        self.assertEqual(_dapa_output_check({"model_flagged": True, "summary": "DAPA says x."}),
                         "daily_dapa_flag_or_attribution_held")
        self.assertEqual(_dapa_output_check({"model_flagged": False, "summary": "It says x."}),
                         "daily_dapa_flag_or_attribution_held")

    def test_links_bind_the_private_to_production_version_hash(self):
        """Synthetic pinned repo: the record version must equal the parent's
        candidate_version_sha256, or admission can never bind (found offline)."""
        import subprocess
        from core.daily_sources import _dapa_links
        from core.korea_dapa_private_to_production import version_hash
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "state").mkdir()
            with sqlite3.connect(str(repo / "state/shadow.db")) as conn:
                conn.execute("CREATE TABLE shadow_records (source_slug, source_identity, url,"
                             " published_date, first_seen_run, capture_sha256, content_sha256,"
                             " metadata_json)")
                conn.executemany("INSERT INTO shadow_records VALUES (?,?,?,?,?,?,?,?)", [
                    (FAMILY, IDENT, URL, "2026-10-28", "42-1", "d" * 64, "c" * 64,
                     '{"document_capture_sha256": "%s"}' % ("9" * 64)),
                    (FAMILY, IDENT[:-1] + "2", URL[:-1] + "2", "2026-10-28", "42-1",
                     "d" * 64, "c" * 64, "{}")])
            conn.close()
            git = ["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
            subprocess.run(git[:3] + ["init", "-q"], check=True)
            subprocess.run(git + ["add", "state/shadow.db"], check=True)
            subprocess.run(git + ["commit", "-qm", "synthetic"], check=True)
            head = subprocess.run(git[:3] + ["rev-parse", "HEAD"], check=True,
                                  capture_output=True, text=True).stdout.strip()
            pinned, missing = _dapa_links(repo, head, SOURCES[FAMILY])
        self.assertEqual(pinned["metadata_version_sha256"], version_hash({
            "source_identity": IDENT, "canonical_official_url": URL,
            "publisher_posted_date": "2026-10-28", "original_text_sha256": "c" * 64,
            "publisher_html_sha256": "d" * 64, "original_hwpx_sha256": "9" * 64}))
        self.assertEqual((pinned["dapa_status"], pinned["dapa_reasons"]),
                         ("HOLD", ["capture_missing_at_pin"]))
        self.assertNotIn("_paragraphs", pinned)
        self.assertEqual((missing["dapa_status"], missing["dapa_reasons"]),
                         ("HOLD", ["document_capture_missing"]))

    def test_family_is_desk_registered_at_stage_two(self):
        self.assertTrue(SOURCES[FAMILY].desk_registered)
        self.assertTrue(all(s.desk_registered for f, s in SOURCES.items()
                            if f not in ("sg_mindef_releases", "jp_jcg_press_en",
                                         "us_uscc_press_en")))

    def test_korea_manifest_declares_dapa_as_a_manual_source(self):
        from core.desk_registry import load_registry
        entry = load_registry().get("korea")
        src = {s.slug: s for s in entry.sources}[FAMILY]
        self.assertEqual(src.access_method, "manual")
        self.assertTrue(src.enabled)

    def test_stage_two_policy_enables_public_explanations_but_not_unattended_release(self):
        import json
        from pathlib import Path
        policy = json.loads((Path(__file__).resolve().parents[1] / "config"
                             / "philippines_daily_policy.json").read_text(encoding="utf-8"))
        entry = policy["sources"][FAMILY]
        self.assertIs(entry["private_model_processing"], True)
        self.assertIs(entry["public_machine_explanation"], True)
        self.assertIs(entry["unattended_release"], False)
        self.assertIn("stage 2", entry["owner_decision"])


class DapaSwitchCadenceAndWorkflow(unittest.TestCase):
    """Inert preparation: the rollback switch, collector cadence and workflow env."""

    def test_definition_declares_switch_key_and_collector_cadence(self):
        s = SOURCES[FAMILY]
        self.assertEqual((s.public_switch, s.key_env),
                         ("KR_DAPA_EXPLANATIONS_ENABLED", "DAILY_KR_POLICY_DAPA_RELEASES_KEY"))
        # Private korea_dapa_private_first_collector.yml: cron '17 22 * * *'.
        self.assertEqual(s.collection_expectation(), ("22:17", 14))
        self.assertEqual(s.collection_receipt_dirs, ("state/private_attempts",))
        self.assertTrue(s.signs_collection())
        self.assertFalse(s.public_switch_on({}))
        self.assertFalse(s.public_switch_on({"KR_DAPA_EXPLANATIONS_ENABLED": "false"}))
        self.assertTrue(s.public_switch_on({"KR_DAPA_EXPLANATIONS_ENABLED": "true"}))

    def test_committed_policy_still_withholds_dapa_whatever_the_switch(self):
        import os
        import pipeline
        committed = d.load_policy()["sources"][FAMILY]
        # Stage 2 (2026-12-05 founder directive): private processing and
        # public machine explanation on; unattended release stays off until
        # stage 3, and the per-run bounds are the approved ones.
        self.assertIs(committed["private_model_processing"], True)
        self.assertIs(committed["public_machine_explanation"], True)
        self.assertIs(committed["unattended_release"], False)
        self.assertEqual((committed["max_records_per_run"], committed["max_input_characters"],
                          committed["max_estimated_cost_usd_per_run"]), (1, 16000, 0.35))
        self.assertEqual(committed["excluded_source_identities"],
                         ["korea-dapa-policy:156787071"])
        self.assertIn("2026-12-05 founder directive: DAPA stage 1", committed["owner_decision"])
        self.assertIn("2026-12-05 founder directive, stage 2", committed["owner_decision"])
        with patch.dict(os.environ, {"IPR_PRIVATE_DAILY_ENABLED": "true",
                                     "KR_DAPA_EXPLANATIONS_ENABLED": "true"}):
            self.assertEqual(pipeline._daily_admission(FAMILY).inactive_reason(),
                             "source-use policy withholds unattended release")

    def test_switch_off_withholds_admission_and_envelope_even_with_policy_on(self):
        import os
        import pipeline
        from scripts import fetch_daily_machine_outputs as fetch
        with patch.object(d, "load_policy", return_value=policy()), \
                patch.object(fetch, "load_policy", return_value=policy()), \
                patch.object(fetch, "_fetch", return_value="fetched") as call, \
                tempfile.TemporaryDirectory() as tmp:
            for switch in (None, "false", "true"):
                with self.subTest(switch=switch), patch.dict(
                        os.environ, {"IPR_PRIVATE_DAILY_ENABLED": "true",
                                     "IPR_DAILY_INTAKE_DIR": tmp}):
                    os.environ.pop("KR_DAPA_EXPLANATIONS_ENABLED", None)
                    if switch:
                        os.environ["KR_DAPA_EXPLANATIONS_ENABLED"] = switch
                    on = switch == "true"
                    call.reset_mock()
                    result = fetch.main()
                    self.assertEqual(result[FAMILY], "fetched" if on else "public_switch_off")
                    paths = [c.args[0] for c in call.call_args_list]
                    self.assertEqual("envelopes/" + FAMILY + ".json" in paths, on)
                    self.assertEqual(pipeline._daily_admission(FAMILY).inactive_reason(),
                                     None if on else "owner public switch is off")

    def test_daily_workflow_passes_the_switch_and_key_like_other_families(self):
        text = (Path(__file__).resolve().parents[1]
                / ".github/workflows/daily_update.yml").read_text()
        fetch = text.split("      - name: Fetch permitted shared Daily machine outputs", 1)[1]
        fetch = fetch.split("        run: python -m scripts.fetch_daily_machine_outputs", 1)[0]
        run = text.split("      - name: Run pipeline", 1)[1].split("        run: |", 1)[0]
        switch = "KR_DAPA_EXPLANATIONS_ENABLED: ${{ vars.KR_DAPA_EXPLANATIONS_ENABLED }}"
        key = "DAILY_KR_POLICY_DAPA_RELEASES_KEY: ${{ secrets.DAILY_KR_POLICY_DAPA_RELEASES_KEY }}"
        self.assertIn(switch, fetch)
        self.assertIn(switch, run)
        self.assertIn(key, run)
        # As for every other family, the fetch step carries no signing key.
        self.assertNotIn("DAILY_KR_POLICY_DAPA_RELEASES_KEY", fetch)
        self.assertEqual(text.count("secrets.DAILY_KR_POLICY_DAPA_RELEASES_KEY"), 1)


class DapaLifecycle(unittest.TestCase):
    def test_withheld_policy_holds_before_any_analyzer(self):
        factory = Mock()
        state, _ = d.process([record()], {}, family=FAMILY, policy=policy(False),
                             analyzer_factory=factory)
        self.assertEqual(state[FAMILY + ":" + IDENT]["reason"], "model_rights_held")
        factory.assert_not_called()
        with self.assertRaises(d.IntakeHold):
            d.sign_outputs(state, family=FAMILY, policy=policy(False), key="k" * 40)

    def test_committed_stage1_policy_never_signs_a_public_envelope(self):
        # Stage 1 permits private processing only: whatever the queue holds,
        # the signer refuses while public explanation and release are off.
        committed = d.load_policy()
        state = {FAMILY + ":" + IDENT: {"version": "v" * 64, "attempts": 1, "status": "held",
                                        "reason": "model_rights_held"}}
        with self.assertRaises(d.IntakeHold):
            d.sign_outputs(state, family=FAMILY, policy=committed, key="k" * 40)

    def test_held_candidate_and_excluded_identity_never_reach_model(self):
        factory = Mock()
        held = record(dapa_status="HOLD", dapa_reasons=["joint_release_masthead"])
        state, _ = d.process([held], {}, family=FAMILY, policy=policy(), analyzer_factory=factory)
        self.assertEqual(state[FAMILY + ":" + IDENT]["reason"], "source_semantic_anomaly")
        factory.assert_not_called()

    def test_quality_holds_flags_and_missing_attribution(self):
        unattributed = "It held a meeting on acquisition matters."
        cases = (
            (reading(is_significant=True, significance_reasoning="x"), None),
            (reading(facts=[dict(reading()["facts"][0], sentence=unattributed), reading()["facts"][1]],
                     summary_english=unattributed + " " + reading()["facts"][1]["sentence"]),
             "daily_attribution_missing"),
        )
        for bad, code in cases:
            state, _ = d.process([record()], {}, family=FAMILY, policy=policy(),
                                 analyzer_factory=lambda bad=bad: analyzer(bad))
            entry = state[FAMILY + ":" + IDENT]
            self.assertNotEqual(entry["status"], "complete")
            if code:
                self.assertEqual(entry["quality_hold"], code)


class DapaAdmission(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "scratch.db"
        build_legacy_db(self.db)
        migrate(self.db)
        self.p = policy()
        state, _ = d.process([record()], {}, family=FAMILY, policy=self.p, analyzer_factory=analyzer)
        self.assertEqual(state[FAMILY + ":" + IDENT]["status"], "complete")
        self.key = "synthetic-dapa-key-" * 3
        self.envelope = d.sign_outputs(state, family=FAMILY, policy=self.p, key=self.key)
        for k in ("title", "body"):
            self.assertNotIn(k, self.envelope["packet"]["records"][0])

    def connect(self):
        conn = sqlite3.connect(str(self.db))
        conn.execute("PRAGMA foreign_keys=ON")
        self.addCleanup(conn.close)
        return conn

    def raw_insert(self, conn, family=FAMILY, identity=IDENT):
        row = dict(zip(d.PUBLIC_FIELDS, [family, identity] + ["a" * 64] * 3
                       + ["e" * 40, "1-1", "DAPA s.", "[]", 0, None, "m", "v", "q" * 64, "p" * 64]))
        cols = ["categories_json" if k == "categories" else k for k in row]
        conn.execute("INSERT INTO daily_machine_records (" + ",".join(cols) + ") VALUES ("
                     + ",".join("?" * len(cols)) + ")", list(row.values()))

    def test_m0021_is_applied_and_triggers_require_the_family_parent(self):
        conn = self.connect()
        self.assertTrue(m21.is_already_applied(conn))
        self.assertNotIn("FOREIGN KEY", conn.execute(
            "SELECT sql FROM sqlite_master WHERE name='daily_machine_records'").fetchone()[0].upper())
        self.assertEqual(d.admit(conn, self.envelope, family=FAMILY, policy=self.p, key=self.key),
                         {"admitted": 0, "holds": ["daily_admitted_source_version_mismatch"]})
        with self.assertRaisesRegex(sqlite3.IntegrityError, "daily_machine_record_parent_missing"):
            self.raw_insert(conn)
        insert_parent(conn, scope="held")
        self.assertEqual(d.admit(conn, self.envelope, family=FAMILY, policy=self.p, key=self.key),
                         {"admitted": 0, "holds": ["daily_admitted_source_version_mismatch"]})
        with self.assertRaisesRegex(sqlite3.IntegrityError, "daily_machine_record_parent_missing"):
            self.raw_insert(conn)

    def test_admission_binds_link_only_parent_and_reader_rebinds_version(self):
        conn = self.connect()
        with conn:
            insert_parent(conn)
        self.assertEqual(d.admit(conn, self.envelope, family=FAMILY, policy=self.p,
                                 key=self.key)["admitted"], 1)
        conn.close()
        from core import daily_machine_records as reader
        with patch.object(reader, "load_policy", return_value=self.p):
            rows = reader.load(self.db)
            self.assertEqual([(r["url"], r["source_label"], r["machine_only"]) for r in rows],
                             [(URL, "DAPA", True)])
            with sqlite3.connect(str(self.db)) as c:
                c.execute("UPDATE korea_official_source_records SET original_text_sha256=?", ("0" * 64,))
            self.assertEqual(reader.load(self.db), [])
        with patch.object(reader, "load_policy", return_value=policy(False)):
            self.assertEqual(reader.load(self.db), [])

    def test_admission_refuses_unmigrated_schema(self):
        conn = self.connect()
        with conn:
            insert_parent(conn)
        with patch.object(m21, "is_already_applied", return_value=False):
            with self.assertRaisesRegex(d.IntakeHold, "daily_migration_required"):
                d.admit(conn, self.envelope, family=FAMILY, policy=self.p, key=self.key)

    def test_other_families_still_need_their_regional_link(self):
        conn = self.connect()
        with self.assertRaisesRegex(sqlite3.IntegrityError, "daily_machine_record_parent_missing"):
            self.raw_insert(conn, family="ph_afp_articles", identity="afp:1")


REGIONAL_FAMILY = "ph_afp_articles"
REGIONAL_IDENT = "afp:1"
DAPA_ORPHANS = "daily_machine_dapa_without_korea_parent"
REGIONAL_ORPHANS = "daily_machine_without_regional_parent"


def insert_regional_parent(conn):
    conn.execute(
        "INSERT INTO regional_official_source_links (source_family,source_identity,desk,"
        "canonical_official_url,publisher_posted_date,official_issuer,official_publisher,"
        "official_republisher,source_git_commit,metadata_version_sha256,first_seen_run,"
        "release_scope,release_proof_sha256,released_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (REGIONAL_FAMILY, REGIONAL_IDENT, "philippines", "https://www.afp.mil.ph/news/1",
         "2026-10-28", "ph_afp", "ph_afp", None, "e" * 40, "a" * 64, "1-1",
         "official_link_only", "d" * 64, "2026-11-07T00:00:00Z"))


class MachineRecordOrphanVerification(DapaAdmission):
    """m0021 dropped the FK, so `migrations.cli --verify` must count orphans."""

    test_m0021_is_applied_and_triggers_require_the_family_parent = None
    test_admission_binds_link_only_parent_and_reader_rebinds_version = None
    test_admission_refuses_unmigrated_schema = None
    test_other_families_still_need_their_regional_link = None

    def populated(self):
        conn = self.connect()
        with conn:
            insert_parent(conn)
            insert_regional_parent(conn)
            self.raw_insert(conn)
            self.raw_insert(conn, family=REGIONAL_FAMILY, identity=REGIONAL_IDENT)
        return conn

    def report(self):
        from migrations.runner import connect, verify
        conn = connect(self.db)
        try:
            return verify(conn)
        finally:
            conn.close()

    def test_valid_dapa_and_regional_records_pass(self):
        self.populated().close()
        report = self.report()
        self.assertEqual(report["orphans"][DAPA_ORPHANS], 0)
        self.assertEqual(report["orphans"][REGIONAL_ORPHANS], 0)
        self.assertEqual(report["foreign_key_violations"], 0)
        self.assertTrue(report["ok"])

    def test_deleting_the_dapa_parent_is_reported(self):
        conn = self.populated()
        with conn:
            conn.execute("DELETE FROM korea_official_source_records")
        conn.close()
        report = self.report()
        self.assertEqual(report["orphans"][DAPA_ORPHANS], 1)
        self.assertEqual(report["orphans"][REGIONAL_ORPHANS], 0)
        self.assertEqual(report["foreign_key_violations"], 0)
        self.assertFalse(report["ok"])

    def test_deleting_the_regional_parent_is_reported(self):
        conn = self.populated()
        with conn:
            conn.execute("DELETE FROM regional_official_source_links")
        conn.close()
        report = self.report()
        self.assertEqual(report["orphans"][DAPA_ORPHANS], 0)
        self.assertEqual(report["orphans"][REGIONAL_ORPHANS], 1)
        self.assertEqual(report["foreign_key_violations"], 0)
        self.assertFalse(report["ok"])

    def test_a_parent_that_stops_qualifying_is_reported(self):
        # The korea table's CHECK already pins official_issuer to kr_dapa for
        # DAPA identities, so scope and identity drift are the reachable cases.
        moved = ("source_identity='korea-dapa-policy:100000002', canonical_official_url="
                 "'https://www.korea.kr/briefing/pressReleaseView.do?newsId=100000002'")
        for column, assignment in (("public_scope", "public_scope='held'"),
                                   ("source_identity", moved)):
            with self.subTest(column=column):
                with sqlite3.connect(str(self.db)) as c:
                    c.execute("DELETE FROM daily_machine_records")
                    c.execute("DELETE FROM korea_official_source_records")
                    c.execute("DELETE FROM regional_official_source_links")
                conn = self.populated()
                with conn:
                    conn.execute("UPDATE korea_official_source_records SET " + assignment)
                conn.close()
                report = self.report()
                self.assertEqual(report["orphans"][DAPA_ORPHANS], 1)
                self.assertEqual(report["orphans"][REGIONAL_ORPHANS], 0)
                self.assertFalse(report["ok"])

    def test_triggers_still_refuse_a_missing_or_invalid_dapa_parent(self):
        conn = self.connect()
        with self.assertRaisesRegex(sqlite3.IntegrityError, "daily_machine_record_parent_missing"):
            self.raw_insert(conn)
        with conn:
            insert_parent(conn, scope="held")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "daily_machine_record_parent_missing"):
            self.raw_insert(conn)
        conn.close()
        self.assertTrue(self.report()["ok"])

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.db.parent.iterdir()
                if p.name.startswith(self.db.name)}

    def test_cli_verify_fails_and_leaves_db_and_sidecars_unchanged(self):
        import subprocess
        import sys
        conn = self.populated()
        with conn:
            conn.execute("DELETE FROM korea_official_source_records")
        # Production pla_watch.db uses the rollback journal; match it so the
        # file set is stable and any write by --verify would show in the bytes.
        conn.close()
        with sqlite3.connect(str(self.db)) as c:
            self.assertEqual(c.execute("PRAGMA journal_mode=DELETE").fetchone()[0], "delete")
        c.close()
        # The fixture's read-only reader cannot unlink WAL sidecars on close;
        # a rollback-journal database never reads a stale -shm, so drop it.
        for name in ("-wal", "-shm"):
            Path(str(self.db) + name).unlink(missing_ok=True)
        root = Path(__file__).resolve().parent.parent
        before = self.snapshot()
        self.assertEqual(set(before), {self.db.name})
        run = subprocess.run([sys.executable, "-m", "migrations.cli", "--verify", "--db", str(self.db)],
                             cwd=str(root), capture_output=True, text=True)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn(DAPA_ORPHANS, run.stdout)
        self.assertIn("PROBLEMS FOUND", run.stdout)
        self.assertEqual(self.snapshot(), before)

    def test_verify_issues_no_writes_on_a_query_only_connection(self):
        conn = self.populated()
        with conn:
            conn.execute("DELETE FROM regional_official_source_links")
        conn.close()
        from migrations.runner import connect, verify
        c = connect(self.db)
        try:
            c.execute("PRAGMA query_only=ON")
            changes = c.total_changes
            report = verify(c)
            self.assertEqual(c.total_changes, changes)
        finally:
            c.close()
        self.assertEqual(report["orphans"][REGIONAL_ORPHANS], 1)
        self.assertEqual(report["integrity_check"], "ok")
        self.assertTrue(all(v >= 0 for v in report["orphans"].values()), report["orphans"])
        self.assertFalse(report["ok"])

    def test_existing_integrity_checks_still_fail(self):
        self.populated().close()
        with sqlite3.connect(str(self.db)) as c:
            c.execute("PRAGMA foreign_keys=OFF")
            c.execute("INSERT INTO article_categories (article_id, category_id) "
                      "SELECT 999999999, id FROM categories LIMIT 1")
        report = self.report()
        self.assertGreater(report["orphans"]["article_categories_without_article"], 0)
        self.assertEqual(report["orphans"][DAPA_ORPHANS], 0)
        self.assertFalse(report["ok"])

    def test_absent_parent_table_counts_rows_without_false_failure_when_empty(self):
        with sqlite3.connect(str(self.db)) as c:
            c.execute("PRAGMA foreign_keys=OFF")
            c.execute("DROP TABLE korea_official_source_records")
        report = self.report()
        self.assertEqual(report["orphans"][DAPA_ORPHANS], 0)
        self.assertTrue(report["ok"])
        with sqlite3.connect(str(self.db)) as c:
            c.execute("DROP TRIGGER %s" % m21.INSERT_TRIGGER)
            self.raw_insert(c)
            c.execute(m21.TRIGGERS[0])
        report = self.report()
        self.assertEqual(report["orphans"][DAPA_ORPHANS], 1)
        self.assertFalse(report["ok"])


class MachineRecordOrphanCompatibility(unittest.TestCase):
    """Pre-m0021 databases keep the m0015 FK path and gain no new keys."""

    def build(self, below):
        from migrations import runner
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = Path(tmp.name) / "legacy.db"
        build_legacy_db(db)
        found = [m for m in runner.discover() if m.version < below]
        conn = runner.connect(db)
        self.addCleanup(conn.close)
        with patch.object(runner, "discover", return_value=found):
            runner.apply_all(conn)
        return conn

    def test_before_m0015_the_table_is_absent_and_verify_passes(self):
        from migrations.runner import verify
        conn = self.build("0015")
        report = verify(conn)
        self.assertNotIn(DAPA_ORPHANS, report["orphans"])
        self.assertNotIn(REGIONAL_ORPHANS, report["orphans"])
        self.assertTrue(report["ok"])

    def test_between_m0015_and_m0021_foreign_key_check_still_covers_orphans(self):
        from migrations.runner import verify
        conn = self.build("0021")
        self.assertFalse(m21.is_already_applied(conn))
        report = verify(conn)
        self.assertNotIn(DAPA_ORPHANS, report["orphans"])
        self.assertTrue(report["ok"])
        insert_regional_parent(conn)
        row = dict(zip(d.PUBLIC_FIELDS, [REGIONAL_FAMILY, REGIONAL_IDENT] + ["a" * 64] * 3
                       + ["e" * 40, "1-1", "s.", "[]", 0, None, "m", "v", "q" * 64, "p" * 64]))
        cols = ["categories_json" if k == "categories" else k for k in row]
        conn.execute("INSERT INTO daily_machine_records (" + ",".join(cols) + ") VALUES ("
                     + ",".join("?" * len(cols)) + ")", list(row.values()))
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("DELETE FROM regional_official_source_links")
        report = verify(conn)
        self.assertEqual(report["foreign_key_violations"], 1)
        self.assertFalse(report["ok"])


if __name__ == "__main__":
    unittest.main()
