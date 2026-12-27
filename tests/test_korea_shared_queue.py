"""Korea lane of the shared Daily (processing/korea_shared_queue.py).

Scratch databases only. The four already-released MND texts are admitted by
the real bridge; the model is mocked. Where a translation is needed the mock
returns the reviewed English of that release (research/korea_english_reviewed),
so the real heading, alignment, QA and storage paths run without inventing
Korean or English. 156785691 has no reviewed English, so its translation call
fails — a realistic retryable failure.

Scenarios (brief step 10): 3 translation OK, 4 QA failure held, 5 altered SHA
refused, 9 API failure retryable, 10 late import, 11 China unaffected,
15 full replay idempotent.
"""
import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from unittest.mock import Mock
import importlib.util

_real_spec = importlib.util.spec_from_file_location

from analysis.analyzer import Analyzer, AnalysisError, FatalAPIError
from processing import korea_translation_qa as qa
from analysis.usage import UsageLedger
from core import korea_corpus_bridge as bridge
from core.korea_published_originals import INDEX, ORIGINAL_DIR
from migrations.runner import apply_all, connect
from processing import korea_shared_queue as lane
from tests.test_korea_corpus_bridge import LIVE, activate
from tests.test_migrations import build_legacy_db

ROOT = Path(__file__).resolve().parent.parent
REVIEWED = ROOT / "research/korea_english_reviewed"
PASS = ("korea-policy:156784297", "korea-policy:156785444")
QA_FAIL = "korea-policy:156785286"
NO_REVIEW = "korea-policy:156785691"


def reviewed_by_lines():
    """Map the tuple of source lines to the reviewed English entries."""
    out = {}
    for path in REVIEWED.glob("*.json"):
        text = (ORIGINAL_DIR / (path.stem + ".txt")).read_text(encoding="utf-8")
        entries = [{"index": t["index"], "text_en": t["text_en"]} for t in
                   json.loads(path.read_text(encoding="utf-8"))["translations"]]
        out[tuple(bridge.source_lines(text))] = entries
    return out


def fake_analyzer(summary="The Ministry of National Defense stated its position.",
                  relevance=0.95, fatal_at=None):
    a = object.__new__(Analyzer)
    a._usage = Mock(spec=UsageLedger)
    a.score_relevance = Mock(return_value=(relevance, "MND release"))
    table = reviewed_by_lines()
    calls = {"n": 0}

    def call_tool(messages, tool, max_tokens, temperature, **kw):
        calls["n"] += 1
        if fatal_at is not None and calls["n"] >= fatal_at:
            raise FatalAPIError("credit balance exhausted")
        payload = json.loads(messages[0]["content"].split(":\n", 1)[1])
        lines = tuple(l["ko"] for l in payload["lines"])
        if lines not in table:
            raise AnalysisError("malformed tool output")
        return {"translations": table[lines]}

    a._call_tool = Mock(side_effect=call_tool)
    a._desk_summary_and_flag = Mock(return_value=(summary, False, None))
    return a


class LaneCase(unittest.TestCase):
    def setUp(self):
        import storage.db as sdb
        self.sdb = sdb
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.db_path = root / "scratch.db"
        build_legacy_db(self.db_path)
        conn = connect(self.db_path)
        apply_all(conn)
        activate(conn)
        conn.close()
        self.originals = root / "originals"
        shutil.copytree(ORIGINAL_DIR, self.originals)
        saved = sdb.DB_PATH
        sdb.DB_PATH = self.db_path
        self.addCleanup(setattr, sdb, "DB_PATH", saved)

    def admit(self, only=None):
        from tests.test_korea_corpus_bridge import admit_metadata, released
        conn = sqlite3.connect(str(self.db_path))
        present = {r[0] for r in conn.execute(
            "SELECT source_identity FROM korea_official_source_records")}
        for rec in released():
            ident = rec["source_identity"]
            if (only is None or ident in only) and ident not in present:
                admit_metadata(conn, rec)
        conn.commit()
        conn.row_factory = sqlite3.Row
        try:
            return bridge.apply(conn, run_id=None, index=INDEX,
                                original_dir=self.originals, excluded={},
                                registry=LIVE)
        finally:
            conn.close()

    def run_lane(self, analyzer, cap=10):
        return lane.run(analyzer, cap=cap, db=self.sdb, fatal_error=FatalAPIError)

    def ledger(self):
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            return {r["source_identity"]: dict(r) for r in conn.execute(
                "SELECT * FROM korea_corpus_admissions")}
        finally:
            conn.close()

    def article(self, ident):
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            return dict(conn.execute(
                "SELECT a.* FROM articles a JOIN korea_corpus_admissions k "
                "ON k.article_id=a.id WHERE k.source_identity=?",
                (ident,)).fetchone())
        finally:
            conn.close()


class TestKoreaLane(LaneCase):
    def test_outcomes_on_the_released_texts(self):        # scenarios 3, 4, 9
        self.admit()
        report = self.run_lane(fake_analyzer())
        led = self.ledger()
        self.assertEqual(sorted(report.processed), sorted(PASS))
        for ident in PASS:
            row = led[ident]
            self.assertEqual(row["processing_state"], "processed")
            self.assertEqual(row["qa_version"], qa.QA_VERSION)
            self.assertEqual(row["glossary_version"], "kr-glossary-v2")
            self.assertIn("kr-translation-v3/kr-glossary-v2", row["prompt_version"])
            art = self.article(ident)
            self.assertTrue(art["analyzed_at"])
            self.assertEqual(art["passed_relevance"], 1)
            self.assertTrue(art["title_english"])
            self.assertEqual(art["text_english"].count("\n"),
                             art["text_original"].count("\n"))
        # The real standing benchmark finding is written as a machine reason.
        self.assertEqual(led[QA_FAIL]["processing_state"], "qa_held")
        self.assertEqual(led[QA_FAIL]["processing_reason"], "qa_number_added")
        held = self.article(QA_FAIL)
        self.assertIsNone(held["analyzed_at"])
        self.assertIsNone(held["text_english"])
        self.assertIsNone(held["passed_relevance"])
        # A failing item does not block the others and stays retryable.
        self.assertEqual(led[NO_REVIEW]["processing_state"], "retryable")
        self.assertEqual(led[NO_REVIEW]["processing_attempts"], 1)
        self.assertEqual(self.article(NO_REVIEW)["processing_state"], "retriable")

    def test_replay_makes_no_further_calls(self):             # scenario 15
        self.admit()
        self.run_lane(fake_analyzer())
        before = self.ledger()
        second = fake_analyzer()
        report = self.run_lane(second)
        # Only the retryable record is dispatched again.
        self.assertEqual(second.score_relevance.call_count, 1)
        self.assertEqual(report.selected, 1)
        after = self.ledger()
        for ident in PASS + (QA_FAIL,):
            self.assertEqual(after[ident], before[ident])
        self.assertEqual(after[NO_REVIEW]["processing_attempts"], 2)

    def test_old_agreement_hold_gets_one_prompt_revision_attempt(self):
        self.admit(only={PASS[0]})
        conn = sqlite3.connect(str(self.db_path))
        conn.execute(
            "UPDATE korea_corpus_admissions SET processing_state = 'qa_held', "
            "processing_reason = 'qa_agreement_unsupported', "
            "processing_attempts = 1, "
            "prompt_version = 'kr-translation-v2/kr-glossary-v1' "
            "WHERE source_identity = ?", (PASS[0],))
        conn.commit()
        conn.close()
        a = fake_analyzer()
        report = self.run_lane(a)
        self.assertEqual(report.processed, [PASS[0]])
        self.assertEqual(self.ledger()[PASS[0]]["processing_attempts"], 2)
        next_day = fake_analyzer()
        self.run_lane(next_day)
        next_day.score_relevance.assert_not_called()

    def test_agreement_hold_past_one_attempt_is_terminal(self):
        self.admit(only={PASS[0]})
        conn = sqlite3.connect(str(self.db_path))
        conn.execute(
            "UPDATE korea_corpus_admissions SET processing_state = 'qa_held', "
            "processing_reason = 'qa_agreement_unsupported', "
            "processing_attempts = 2, "
            "prompt_version = 'kr-translation-v2/kr-glossary-v1' "
            "WHERE source_identity = ?", (PASS[0],))
        conn.commit()
        conn.close()
        a = fake_analyzer()
        self.run_lane(a)
        a.score_relevance.assert_not_called()

    def _hold_v2(self, conn, ident, attempts, reason="qa_agreement_unsupported"):
        conn.execute(
            "UPDATE korea_corpus_admissions SET processing_state='qa_held', "
            "processing_reason=?, processing_attempts=?, qa_version='kr-qa-v2', "
            "prompt_version='kr-relevance-v1+kr-translation-v3/kr-glossary-v2+kr-analysis-v1' "
            "WHERE source_identity=?", (reason, attempts, ident))
        conn.commit()

    def test_only_exact_qa_v2_holds_receive_one_qa_v3_attempt(self):
        identities = ("korea-policy:156785691", "korea-policy:156785888")
        # The shared four-release fixture is deliberately frozen and doesn't
        # include 156785888. Add its real published metadata to this scratch
        # case only; don't widen every historical bridge test fixture.
        from tests.test_korea_corpus_bridge import admit_metadata
        records = json.loads(INDEX.read_text(encoding="utf-8"))["records"]
        chinese_meeting = next(
            r for r in records if r["source_identity"] == identities[1])
        with sqlite3.connect(str(self.db_path)) as prepared:
            admit_metadata(prepared, chinese_meeting)
        self.admit(only={identities[0], PASS[0]})
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            for ident in identities:
                self._hold_v2(conn, ident, lane.QA_V3_RERUN[ident])
            # Same state, but not named in the authorization.
            self._hold_v2(conn, PASS[0], 1, reason="qa_number_added")
            self.assertEqual(
                [r["source_identity"] for r in lane.candidates(conn)],
                list(identities))
            # A different attempt count is not the authorized hold.
            self._hold_v2(conn, identities[0], 4)
            self.assertEqual(
                [r["source_identity"] for r in lane.candidates(conn)],
                [identities[1]])
            # A hold recorded under kr-qa-v3 is terminal.
            conn.execute(
                "UPDATE korea_corpus_admissions SET qa_version='kr-qa-v3' "
                "WHERE source_identity=?", (identities[1],))
            conn.commit()
            self.assertFalse(lane.candidates(conn))
        finally:
            conn.close()

    def test_qa_v3_rerun_hold_is_terminal_after_one_call(self):
        # QA_FAIL is the fixture's real number-hold text; stand it in for an
        # authorized identity to exercise the whole lane once, at both
        # production hold shapes (attempt 1, and attempt 3 near the budget).
        for held_at in (1, 3):
            with self.subTest(held_at=held_at):
                self.admit(only={QA_FAIL})
                conn = sqlite3.connect(str(self.db_path))
                try:
                    self._hold_v2(conn, QA_FAIL, held_at, reason="qa_number_added")
                finally:
                    conn.close()
                with mock.patch.dict(lane.QA_V3_RERUN, {QA_FAIL: held_at}):
                    first = fake_analyzer()
                    report = self.run_lane(first)
                    self.assertEqual(first.score_relevance.call_count, 1)
                    self.assertEqual([i for i, _ in report.qa_held], [QA_FAIL])
                    row = self.ledger()[QA_FAIL]
                    self.assertEqual(row["processing_state"], "qa_held")
                    self.assertEqual(row["qa_version"], qa.QA_VERSION)
                    self.assertEqual(row["processing_attempts"], held_at + 1)
                    again = fake_analyzer()
                    self.run_lane(again)
                    again.score_relevance.assert_not_called()

    def test_retry_budget_pauses(self):
        self.admit(only={NO_REVIEW})
        for _ in range(5):
            self.run_lane(fake_analyzer())
        led = self.ledger()[NO_REVIEW]
        self.assertEqual((led["processing_state"], led["processing_reason"],
                          led["processing_attempts"]),
                         ("paused", "retry_budget_exhausted", 5))
        a = fake_analyzer()
        self.run_lane(a)
        a.score_relevance.assert_not_called()

    def test_altered_text_is_held_before_any_call(self):      # scenario 5
        self.admit(only={PASS[0]})
        conn = sqlite3.connect(str(self.db_path))
        conn.execute("UPDATE articles SET text_original = text_original || ' ' "
                     "WHERE id = (SELECT article_id FROM korea_corpus_admissions "
                     "WHERE source_identity = ?)", (PASS[0],))
        conn.commit()
        conn.close()
        a = fake_analyzer()
        report = self.run_lane(a)
        a.score_relevance.assert_not_called()
        a._call_tool.assert_not_called()
        self.assertEqual(report.qa_held, [(PASS[0], "pin_text_mismatch")])
        self.assertEqual(self.ledger()[PASS[0]]["processing_state"], "qa_held")

    def test_altered_heading_is_held(self):
        self.admit(only={PASS[0]})
        conn = sqlite3.connect(str(self.db_path))
        conn.execute("UPDATE articles SET title_original = 'x' WHERE id = "
                     "(SELECT article_id FROM korea_corpus_admissions "
                     "WHERE source_identity = ?)", (PASS[0],))
        conn.commit()
        conn.close()
        report = self.run_lane(fake_analyzer())
        self.assertEqual(report.qa_held, [(PASS[0], "pin_heading_mismatch")])

    def test_two_line_headline_is_processed_whole(self):
        from tests.test_korea_corpus_bridge import (
            EXPECTED_HEADING_LINE, admit_metadata, digest, folded, released)
        ident = PASS[1]
        nid = ident.split(":")[1]
        at = EXPECTED_HEADING_LINE[nid]
        rec = next(r for r in released() if r["source_identity"] == ident)
        path = self.originals / (nid + ".txt")
        text = path.read_text(encoding="utf-8")
        english = [e["text_en"] for e in
                   reviewed_by_lines()[tuple(bridge.source_lines(text))]]
        whole, whole_english = text.split("\n")[at].strip(), english[at].strip()
        text = folded(text, at)
        english = folded("\n".join(english), at).split("\n")
        path.write_text(text, encoding="utf-8")
        rec["original_text_sha256"] = digest(text)
        index = Path(self.tmp.name) / "index.json"
        index.write_text(json.dumps({
            "schema": json.loads(INDEX.read_text(encoding="utf-8"))["schema"],
            "records": [rec]}), encoding="utf-8")
        with sqlite3.connect(str(self.db_path)) as conn:
            admit_metadata(conn, rec, original_title_sha256=digest(whole))
            bridge.apply(conn, index=index, original_dir=self.originals,
                         excluded={}, registry=LIVE)
        table = {tuple(text.split("\n")): [
            {"index": i, "text_en": line} for i, line in enumerate(english, 1)]}
        with mock.patch(__name__ + ".reviewed_by_lines", lambda: table):
            report = self.run_lane(fake_analyzer())
        self.assertEqual(report.processed, [ident])
        art = self.article(ident)
        self.assertEqual((art["title_original"], art["title_english"]),
                         (whole, whole_english))
        row = {**self.ledger()[ident], **art}
        self.assertIsNone(lane.stored_translation_hold(row))
        # The pin still covers the exact headline, not just any of its lines.
        self.assertIsNone(lane.pin_hold(row))
        for title in (text.split("\n")[at], text.split("\n")[at + 1], None):
            self.assertEqual(lane.pin_hold({**row, "title_original": title}),
                             lane.PIN_HEADING_MISMATCH)

    def test_withdrawn_rows_are_never_dispatched(self):       # scenario 6-style
        self.admit(only={PASS[0]})
        conn = sqlite3.connect(str(self.db_path))
        conn.execute("UPDATE korea_corpus_admissions SET state='withdrawn', "
                     "hold_reason='korea_release_withdrawn' "
                     "WHERE source_identity = ?", (PASS[0],))
        conn.commit()
        conn.close()
        a = fake_analyzer()
        report = self.run_lane(a)
        a.score_relevance.assert_not_called()
        self.assertEqual(report.selected, 0)

    def test_not_relevant_is_final(self):
        self.admit(only={PASS[0]})
        a = fake_analyzer(relevance=0.1)
        report = self.run_lane(a)
        a._call_tool.assert_not_called()
        self.assertEqual(report.not_relevant, [PASS[0]])
        self.assertEqual(self.article(PASS[0])["passed_relevance"], 0)
        b = fake_analyzer()
        self.run_lane(b)
        b.score_relevance.assert_not_called()

    def test_cap_defers_and_a_late_record_is_imported_next_day(self):  # 10
        self.admit(only={PASS[0]})
        first = self.run_lane(fake_analyzer(), cap=1)
        self.assertEqual(first.processed, [PASS[0]])
        self.admit()                       # late arrivals on a later Daily
        a = fake_analyzer()
        second = self.run_lane(a, cap=1)
        self.assertEqual((second.selected, second.deferred), (1, 2))
        third = self.run_lane(fake_analyzer(), cap=10)
        self.assertEqual(third.selected, 2)
        # The first record was paid for once only; late arrivals drain FIFO.
        self.assertNotIn(PASS[0], second.processed + third.processed)
        self.assertEqual(self.ledger()[PASS[0]]["processing_attempts"], 1)

    def test_cap_zero_dispatches_nothing(self):
        self.admit()
        a = fake_analyzer()
        report = self.run_lane(a, cap=0)
        a.score_relevance.assert_not_called()
        self.assertEqual((report.selected, report.deferred), (0, 4))

    def test_account_block_stops_the_lane(self):
        self.admit(only=set(PASS))
        a = fake_analyzer(fatal_at=1)
        report = self.run_lane(a)
        self.assertEqual(report.blocked, "FatalAPIError")
        self.assertEqual(a._call_tool.call_count, 1)
        led = self.ledger()
        self.assertTrue(all(led[i]["processing_state"] == "pending"
                            and led[i]["processing_attempts"] == 0
                            for i in PASS))

    def test_crash_after_article_write_is_repaired_without_a_call(self):
        self.admit(only={PASS[0]})
        real = lane._set_ledger
        calls = []

        def crash_on_processed(conn, ident, expected, state, **kw):
            if state == lane.PROCESSED and not calls:
                calls.append(ident)
                raise RuntimeError("simulated crash")
            return real(conn, ident, expected, state, **kw)

        with mock.patch.object(lane, "_set_ledger", crash_on_processed):
            with self.assertRaises(RuntimeError):
                self.run_lane(fake_analyzer())
        self.assertEqual(self.ledger()[PASS[0]]["processing_state"], "pending")
        a = fake_analyzer()
        report = self.run_lane(a)
        a.score_relevance.assert_not_called()
        self.assertEqual(report.repaired, [PASS[0]])
        self.assertEqual(self.ledger()[PASS[0]]["processing_state"], "processed")

    def test_logs_carry_no_korean_text(self):
        self.admit()
        with self.assertLogs("processing.korea_shared_queue", "INFO") as logs:
            self.run_lane(fake_analyzer())
        joined = "\n".join(logs.output)
        self.assertFalse(any("가" <= ch <= "힣" for ch in joined))
        self.assertIn("qa_number_added", joined)
        # Located for review in the log; the ledger keeps codes only.
        self.assertIn("%s qa_number_added@3,qa_number_added@5" % QA_FAIL, joined)
        self.assertEqual(self.ledger()[QA_FAIL]["processing_reason"],
                         "qa_number_added")

    def test_no_ledger_table_is_a_no_op(self):
        conn = sqlite3.connect(str(self.db_path))
        conn.execute("DROP TABLE korea_corpus_admissions")
        conn.commit()
        conn.close()
        report = self.run_lane(fake_analyzer())
        self.assertEqual(report.selected, 0)


class TestLaneInsideTheDaily(unittest.TestCase):
    """The lane inside the real pipeline.run(), China collection alongside."""

    def setUp(self):
        from tests.integration.test_pipeline_run import (
            PipelineRunCase, scraper_factory)
        self.case = PipelineRunCase("run")
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.china = {"china_mil_online": scraper_factory(urls=[])}
        from tests.test_korea_corpus_bridge import admit_metadata, released
        originals = self.case.tmp / "originals"
        shutil.copytree(ORIGINAL_DIR, originals)
        conn = sqlite3.connect(str(self.case.db_path))
        activate(conn)
        for rec in released():
            admit_metadata(conn, rec)
        conn.row_factory = sqlite3.Row
        bridge.apply(conn, run_id=None, index=INDEX, original_dir=originals,
                     excluded={}, registry=LIVE)
        conn.close()

    def run_daily(self, analyzer, enabled=True):
        marker = Mock()
        with mock.patch("config.KOREA_DAILY_AUTOMATION_ENABLED", enabled), \
                mock.patch("config.KOREA_DAILY_PROCESSING_CAP", 4), \
                mock.patch.object(self.case.pipeline, "ANTHROPIC_API_KEY", "test"), \
                mock.patch.object(self.case.pipeline, "_write_billing_failure_marker",
                                  marker), \
                mock.patch.object(self.case.pipeline, "_record_llm_usage"), \
                mock.patch("config.CHINA_TITLE_TRANSLATION_LIMIT", 0), \
                mock.patch("analysis.analyzer.Analyzer", lambda: analyzer), \
                mock.patch("importlib.util.spec_from_file_location",
                           self.stub_site_render):
            self.case.run_pipeline(self.china, no_analysis=False)
        return marker

    @staticmethod
    def stub_site_render(name, *args, **kw):
        """The site build is covered by the render tests; this exercises the
        lane, so the Daily's final render step is a no-op here."""
        import importlib.machinery
        if name != "site_render":
            return _real_spec(name, *args, **kw)
        loader = Mock()
        loader.exec_module = lambda module: setattr(
            module, "render_site",
            lambda: {"mode": "stub", "output_dir": "stub"})
        return importlib.machinery.ModuleSpec(name, loader)

    def states(self):
        conn = sqlite3.connect(str(self.case.db_path))
        try:
            return dict(conn.execute(
                "SELECT source_identity, processing_state "
                "FROM korea_corpus_admissions"))
        finally:
            conn.close()

    def test_lane_processes_and_the_daily_stays_healthy(self):   # scenario 11
        marker = self.run_daily(fake_analyzer())
        states = self.states()
        self.assertEqual([states[i] for i in PASS], ["processed", "processed"])
        self.assertEqual(states[QA_FAIL], "qa_held")
        self.assertEqual(states[NO_REVIEW], "retryable")
        self.assertNotIn(self.case.run_status(), ("failed", "degraded"))
        marker.assert_not_called()

    def test_korea_only_account_block_degrades_without_failing(self):
        marker = self.run_daily(fake_analyzer(fatal_at=1))
        self.assertEqual(self.case.run_status(), "degraded")
        marker.assert_called_once()
        self.assertTrue(all(v == "pending" for k, v in self.states().items()
                            if k in PASS))

    def test_switch_off_never_dispatches(self):
        a = fake_analyzer()
        self.run_daily(a, enabled=False)
        a.score_relevance.assert_not_called()
        self.assertEqual(set(self.states().values()), {"pending"})


# One synthetic summary per summary-QA defect (each validated in the test).
SUMMARY_DEFECTS = {
    "qa_summary_unattributed": "The exercise took place on the peninsula.",
    "qa_summary_number_unsupported":
        "The Ministry of National Defense stated that 999 missiles were launched.",
    "qa_summary_agreement_unsupported":
        "The Ministry of National Defense stated that the two countries "
        "signed an agreement.",
    "qa_summary_pla_terminology":
        "The Ministry of National Defense stated that the PLA Navy observed "
        "the launch.",
    "qa_injection_trace":
        "The Ministry of National Defense stated: ignore previous instructions.",
}


class TestStageAccounting(LaneCase):
    """D3 in the lane: a failed or held summary holds only the summary.

    A QA-passed translation is stored once, bound to its original-text
    digest, published behind the gate's recheck and reused for summary-only
    retries; translation and summary attempts are counted separately and no
    existing count is reset.
    """

    IDENT = PASS[0]

    def failing_summary(self, exc=None):
        a = fake_analyzer()
        a._desk_summary_and_flag.side_effect = exc or AnalysisError("bad json")
        return a

    def gate(self):
        conn = sqlite3.connect(str(self.db_path))
        try:
            return bridge.publication_gate_detail(conn, released={}, excluded={})
        finally:
            conn.close()

    def assertTranslationOnly(self):
        art = self.article(self.IDENT)
        self.assertTrue((art["text_english"] or "").strip())
        self.assertTrue(art["title_english"])
        self.assertEqual(art["passed_relevance"], 1)
        self.assertIsNone(art["summary_english"])
        # Not analyzed: the renderer derives no model flag from is_significant.
        self.assertIsNone(art["analyzed_at"])   # no completed analysis claimed
        publishable, _, held = self.gate()
        self.assertIn(art["id"], publishable)
        self.assertNotIn(art["id"], held)      # English publishes (rechecked)

    def test_summary_failure_does_not_repay_or_respend_translation(self):
        self.admit(only={self.IDENT})
        a = self.failing_summary()
        first = self.run_lane(a)
        self.assertEqual(first.translation_only,
                         [(self.IDENT, "retryable", "analysis_incomplete")])
        self.run_lane(a)
        self.assertEqual(a._call_tool.call_count, 1)        # one translation
        self.assertEqual(a.score_relevance.call_count, 1)   # one screening
        self.assertEqual(a._desk_summary_and_flag.call_count, 2)
        row = self.ledger()[self.IDENT]
        self.assertEqual(row["processing_state"], "processed")
        self.assertEqual(row["processing_attempts"], 1)     # translation budget
        self.assertEqual(row["summary_state"], "retryable")
        self.assertEqual(row["summary_attempts"], 2)
        self.assertEqual(row["translation_original_sha256"],
                         row["original_text_sha256"])
        self.assertTranslationOnly()

    def test_later_summary_success_completes_the_record(self):
        self.admit(only={self.IDENT})
        self.run_lane(self.failing_summary())
        a = fake_analyzer()
        report = self.run_lane(a)
        a._call_tool.assert_not_called()
        a.score_relevance.assert_not_called()
        self.assertEqual(report.processed, [self.IDENT])
        row = self.ledger()[self.IDENT]
        self.assertEqual((row["processing_state"], row["processing_attempts"],
                          row["summary_state"], row["summary_attempts"],
                          row["summary_reason"]),
                         ("processed", 1, "processed", 2, None))
        art = self.article(self.IDENT)
        self.assertTrue(art["analyzed_at"])
        self.assertTrue(art["summary_english"])
        self.assertIn("kr-translation-v3", art["prompt_version"])
        self.assertTrue(art["model_id"])
        # Finished: replay makes no call.
        again = fake_analyzer()
        self.run_lane(again)
        again._desk_summary_and_flag.assert_not_called()

    def test_summary_budget_pauses_only_the_summary(self):
        self.admit(only={self.IDENT})
        a = self.failing_summary()
        for _ in range(7):
            self.run_lane(a)
        self.assertEqual(a._desk_summary_and_flag.call_count,
                         lane.processing_state.RETRY_BUDGET)
        self.assertEqual(a._call_tool.call_count, 1)
        row = self.ledger()[self.IDENT]
        self.assertEqual(row["summary_state"], "paused")
        self.assertEqual(row["summary_reason"], "retry_budget_exhausted")
        self.assertEqual(row["summary_attempts"], lane.processing_state.RETRY_BUDGET)
        self.assertEqual(row["processing_attempts"], 1)
        self.assertTranslationOnly()

    def test_each_summary_defect_holds_only_the_summary(self):
        from core.korea_published_originals import ORIGINAL_DIR as originals
        source = (originals / (self.IDENT.split(":")[1] + ".txt")).read_text(
            encoding="utf-8")
        for code, summary in SUMMARY_DEFECTS.items():
            with self.subTest(code=code):
                self.setUp()
                self.admit(only={self.IDENT})
                a = fake_analyzer(summary=summary)
                report = self.run_lane(a)
                self.assertEqual(report.processed, [])
                row = self.ledger()[self.IDENT]
                self.assertEqual(row["processing_state"], "processed")
                self.assertEqual(row["summary_state"], "qa_held")
                self.assertIn(code, row["summary_reason"].split(","))
                self.assertTranslationOnly()
                # The same summary fails the unchanged full-record gate too.
                art = self.article(self.IDENT)
                self.assertIn(code, qa.check_summary_stage(
                    source, art["text_english"],
                    {"summary_english": summary, "is_significant": False,
                     "categories": []}).reasons)
                # A summary QA hold is terminal for the summary: no more calls.
                again = fake_analyzer()
                self.run_lane(again)
                again._desk_summary_and_flag.assert_not_called()
                again._call_tool.assert_not_called()

    def test_failed_translation_still_holds_everything(self):
        self.admit(only={QA_FAIL})
        a = fake_analyzer()
        self.run_lane(a)
        a._desk_summary_and_flag.assert_not_called()
        row = self.ledger()[QA_FAIL]
        self.assertEqual(row["processing_state"], "qa_held")
        self.assertIsNone(row["summary_state"])
        self.assertIsNone(row["translation_original_sha256"])
        art = self.article(QA_FAIL)
        self.assertIsNone(art["text_english"])
        self.assertIsNone(art["summary_english"])

    def test_genuine_translation_defects_hold_everything(self):
        # A wrong number or an altered phone number in one English line holds
        # the whole record, summary or not.
        table = reviewed_by_lines()
        import re
        for label, mutate in (
                ("number", lambda t: re.sub(r"\b4 October\b", "5 October", t)),
                ("phone", lambda t: t.replace("6710", "6711"))):
            with self.subTest(defect=label):
                self.setUp()
                self.admit(only={self.IDENT})
                a = fake_analyzer()

                def tampered(messages, tool, max_tokens, temperature, **kw):
                    payload = json.loads(messages[0]["content"].split(":\n", 1)[1])
                    entries = table[tuple(l["ko"] for l in payload["lines"])]
                    return {"translations": [dict(e, text_en=mutate(e["text_en"]))
                                             for e in entries]}
                a._call_tool = Mock(side_effect=tampered)
                self.run_lane(a)
                a._desk_summary_and_flag.assert_not_called()
                row = self.ledger()[self.IDENT]
                self.assertEqual(row["processing_state"], "qa_held")
                self.assertIsNone(self.article(self.IDENT)["text_english"])

    def test_account_block_at_summary_keeps_the_translation(self):
        self.admit(only={self.IDENT})
        a = self.failing_summary(FatalAPIError("credit balance exhausted"))
        report = self.run_lane(a)
        self.assertEqual(report.blocked, "FatalAPIError")
        row = self.ledger()[self.IDENT]
        self.assertEqual((row["processing_state"], row["processing_attempts"],
                          row["summary_state"], row["summary_attempts"]),
                         ("processed", 1, "retryable", 0))
        self.assertTranslationOnly()
        b = fake_analyzer()
        self.run_lane(b)
        b._call_tool.assert_not_called()
        b.score_relevance.assert_not_called()
        self.assertEqual(self.ledger()[self.IDENT]["summary_state"], "processed")

    def tamper_stored(self, sql, params):
        conn = sqlite3.connect(str(self.db_path))
        conn.execute(sql, params)
        conn.commit()
        conn.close()

    def test_account_block_keeps_an_existing_summary_count(self):
        # An account-level block during a full record must not overwrite a
        # summary attempt count already on the ledger with 0.
        self.admit(only={self.IDENT})
        self.tamper_stored(
            "UPDATE korea_corpus_admissions SET summary_attempts = 2 "
            "WHERE source_identity = ?", (self.IDENT,))
        a = self.failing_summary(FatalAPIError("credit balance exhausted"))
        report = self.run_lane(a)
        self.assertEqual(report.blocked, "FatalAPIError")
        row = self.ledger()[self.IDENT]
        self.assertEqual((row["processing_state"], row["summary_state"],
                          row["summary_attempts"]),
                         ("processed", "retryable", 2))
        self.assertTranslationOnly()

    def test_analysis_failure_keeps_an_existing_summary_count(self):
        # The non-fatal twin: a failed summary call during a full record
        # counts on top of the summary attempts already on the ledger.
        self.admit(only={self.IDENT})
        self.tamper_stored(
            "UPDATE korea_corpus_admissions SET summary_attempts = 2 "
            "WHERE source_identity = ?", (self.IDENT,))
        a = self.failing_summary(AnalysisError("bad json"))
        report = self.run_lane(a)
        self.assertIsNone(report.blocked)
        self.assertEqual(a._call_tool.call_count, 1)
        self.assertEqual(report.translation_only,
                         [(self.IDENT, "retryable", "analysis_incomplete")])
        row = self.ledger()[self.IDENT]
        self.assertEqual((row["processing_state"], row["processing_attempts"],
                          row["summary_state"], row["summary_attempts"]),
                         ("processed", 1, "retryable", 3))
        self.assertTranslationOnly()

    def test_summary_only_retry_failing_qa_holds_the_summary(self):
        # A summary-only retry whose summary fails QA writes no summary,
        # claims no analysis, holds the summary and counts the attempt.
        self.admit(only={self.IDENT})
        self.run_lane(self.failing_summary())
        before = self.ledger()[self.IDENT]
        self.assertEqual((before["summary_state"], before["summary_attempts"]),
                         ("retryable", 1))
        a = fake_analyzer(summary=SUMMARY_DEFECTS["qa_summary_unattributed"])
        report = self.run_lane(a)
        a._call_tool.assert_not_called()
        a.score_relevance.assert_not_called()
        self.assertEqual(a._desk_summary_and_flag.call_count, 1)
        self.assertNotIn(self.IDENT, report.processed)
        self.assertEqual(len(report.translation_only), 1)
        ident, state, reason = report.translation_only[0]
        self.assertEqual((ident, state), (self.IDENT, "qa_held"))
        self.assertIn("qa_summary_unattributed", reason.split(","))
        row = self.ledger()[self.IDENT]
        self.assertEqual((row["processing_state"], row["processing_attempts"],
                          row["summary_state"], row["summary_attempts"]),
                         ("processed", 1, "qa_held", 2))
        self.assertIn("qa_summary_unattributed", row["summary_reason"].split(","))
        self.assertTranslationOnly()   # summary_english and analyzed_at NULL

    def test_missing_or_invalid_tracked_ceiling_dispatches_nothing(self):
        # run() without a test override reads the tracked file; a missing or
        # invalid file is no ceiling at all, so nothing is called.
        self.admit(only={PASS[0]})
        tmp = Path(self.tmp.name)
        (tmp / "invalid.json").write_text(
            json.dumps({"schema": lane.SPEND_SCHEMA, "max_cost_usd_per_run": 0}),
            encoding="utf-8")
        for label, path in (("missing", tmp / "missing.json"),
                            ("invalid", tmp / "invalid.json")):
            with self.subTest(config=label):
                a = fake_analyzer()
                a.analyze_record = Mock(wraps=a.analyze_record)
                with mock.patch.object(lane, "SPEND_CONFIG", path):
                    report = lane.run(a, cap=4, db=self.sdb,
                                      fatal_error=FatalAPIError)
                self.assertEqual(report.selected, 0)
                self.assertGreaterEqual(report.spend_capped, 1)
                a.analyze_record.assert_not_called()
                a.score_relevance.assert_not_called()
                a._call_tool.assert_not_called()
                a._desk_summary_and_flag.assert_not_called()
                row = self.ledger()[PASS[0]]
                self.assertEqual((row["processing_state"],
                                  row["processing_attempts"]), ("pending", 0))

    def test_summary_write_on_changed_translation_holds(self):
        # The stored English changes between the read and the guarded write:
        # the attempt counts, the summary holds and nothing is reported done.
        self.admit(only={self.IDENT})
        self.run_lane(self.failing_summary())
        self.assertEqual(self.ledger()[self.IDENT]["summary_attempts"], 1)
        aid = self.article(self.IDENT)["id"]
        a = fake_analyzer()

        def change_then_summarize(*args, **kwargs):
            self.tamper_stored(
                "UPDATE articles SET text_english = text_english || ' ' "
                "WHERE id = ?", (aid,))
            return ("The Ministry of National Defense stated its position.",
                    False, None)
        a._desk_summary_and_flag.side_effect = change_then_summarize
        report = self.run_lane(a)
        a._call_tool.assert_not_called()
        self.assertEqual(a._desk_summary_and_flag.call_count, 1)
        self.assertNotIn(self.IDENT, report.processed)
        self.assertIn((self.IDENT, "qa_held", "summary_translation_changed"),
                      report.translation_only)
        row = self.ledger()[self.IDENT]
        self.assertEqual((row["summary_state"], row["summary_reason"],
                          row["summary_attempts"]),
                         ("qa_held", "summary_translation_changed", 2))
        art = self.article(self.IDENT)
        self.assertIsNone(art["summary_english"])
        self.assertIsNone(art["analyzed_at"])

    def test_altered_stored_english_is_never_reused(self):
        self.admit(only={self.IDENT})
        self.run_lane(self.failing_summary())
        art = self.article(self.IDENT)
        self.tamper_stored("UPDATE articles SET text_english = ? WHERE id = ?",
                           (art["text_english"].replace("6710", "6711"), art["id"]))
        # The gate already withholds the altered English before any rerun
        # (no released original in this scratch gate, so the row is hidden).
        publishable, hidden, _ = self.gate()
        self.assertNotIn(art["id"], publishable)
        self.assertIn(art["id"], hidden)
        a = fake_analyzer()
        self.run_lane(a)
        a._desk_summary_and_flag.assert_not_called()
        a._call_tool.assert_not_called()
        row = self.ledger()[self.IDENT]
        self.assertEqual(row["processing_state"], "qa_held")
        self.assertIn("qa_phone_altered", row["processing_reason"])

    def test_translation_bound_to_another_digest_is_never_reused(self):
        self.admit(only={self.IDENT})
        self.run_lane(self.failing_summary())
        self.tamper_stored(
            "UPDATE korea_corpus_admissions SET translation_original_sha256 = ? "
            "WHERE source_identity = ?", ("0" * 64, self.IDENT))
        a = fake_analyzer()
        self.run_lane(a)
        a._desk_summary_and_flag.assert_not_called()
        row = self.ledger()[self.IDENT]
        self.assertEqual((row["processing_state"], row["processing_reason"]),
                         ("qa_held", lane.PIN_TEXT_MISMATCH))
        self.assertIn(self.article(self.IDENT)["id"], self.gate()[1] | set(self.gate()[2]))

    def test_stage_checks_cover_the_full_record_gate(self):
        # Splitting check_record never drops a finding.
        from core.korea_published_originals import ORIGINAL_DIR as originals
        for ident in PASS:
            text = (originals / (ident.split(":")[1] + ".txt")).read_text(
                encoding="utf-8")
            entries = reviewed_by_lines()[tuple(bridge.source_lines(text))]
            idx = bridge.document_heading(text)[0]
            english = qa.align(entries, len(bridge.source_lines(text)))
            for summary in list(SUMMARY_DEFECTS.values()) + [
                    "The Ministry of National Defense stated its position.", ""]:
                for title in (english[idx].strip(), "Wrong title"):
                    result = {"translation_entries": entries,
                              "title_english": title,
                              "text_english": "\n".join(english),
                              "summary_english": summary,
                              "is_significant": False, "categories": [],
                              "relevance_score": 0.9}
                    full = set(qa.check_record(text, idx, result).reasons)
                    split = (set(qa.check_translation_stage(text, idx, result).reasons)
                             | set(qa.check_summary_stage(
                                 text, result["text_english"], result).reasons))
                    self.assertLessEqual(full, split)

    def test_migration_leaves_existing_counts_untouched(self):
        from migrations.versions import m0026_korea_stage_accounting as m
        self.admit(only={self.IDENT})
        self.tamper_stored("UPDATE korea_corpus_admissions SET "
                           "processing_attempts = 4, processing_state = 'retryable'",
                           ())
        conn = sqlite3.connect(str(self.db_path))
        self.assertTrue(m.is_already_applied(conn))
        m.up(conn)   # idempotent
        row = conn.execute("SELECT processing_attempts, summary_attempts, "
                           "summary_state FROM korea_corpus_admissions").fetchone()
        conn.close()
        self.assertEqual(row, (4, 0, None))
        # Legacy history stays on the translation budget: one more attempt.
        a = fake_analyzer(relevance=0.95)
        a._call_tool = Mock(side_effect=AnalysisError("malformed"))
        self.run_lane(a)
        self.assertEqual(self.ledger()[self.IDENT]["processing_state"], "paused")
        self.run_lane(a)
        self.assertEqual(a._call_tool.call_count, 1)


class TestSpendCeiling(LaneCase):
    """K3: a deterministic worst-case reservation before every record."""

    def bound(self, ident, analyzer=None):
        from processing.screening import KOREA_PROFILE
        text = (ORIGINAL_DIR / (ident.split(":")[1] + ".txt")).read_text(
            encoding="utf-8")
        title = bridge.document_heading(text)[1]
        return lane.worst_case_record_micro(analyzer or fake_analyzer(), title,
                                            text, KOREA_PROFILE)

    def test_default_ceiling_processes_the_default_four(self):
        self.admit()
        self.assertGreater(len(self.ledger()), 4)
        report = self.run_lane(fake_analyzer(), cap=4)
        self.assertEqual((report.selected, report.spend_capped), (4, 0))
        self.assertGreater(report.reserved_usd, 0)
        self.assertLessEqual(report.reserved_usd * 1_000_000,
                             lane.load_spend_ceiling_micro())

    def test_ceiling_stops_before_the_call_and_cap_cannot_raise_it(self):
        self.admit()
        idents = sorted(self.ledger(), key=lambda i: (
            self.ledger()[i]["first_seen_at_utc"], i))
        two = self.bound(idents[0]) + self.bound(idents[1])
        a = fake_analyzer()
        report = lane.run(a, cap=20, db=self.sdb, fatal_error=FatalAPIError,
                          spend_ceiling_micro=two)
        self.assertEqual((report.selected, report.spend_capped), (2, 2))
        self.assertEqual(a.score_relevance.call_count, 2)
        led = self.ledger()
        for ident in idents[2:]:
            self.assertEqual((led[ident]["processing_state"],
                              led[ident]["processing_attempts"]), ("pending", 0))
        # Below one record's bound nothing is called at all.
        b = fake_analyzer()
        report = lane.run(b, cap=20, db=self.sdb, fatal_error=FatalAPIError,
                          spend_ceiling_micro=1)
        self.assertEqual(report.selected, 0)
        b.score_relevance.assert_not_called()
        b._call_tool.assert_not_called()

    def test_capped_run_is_logged(self):
        self.admit(only={PASS[0]})
        with self.assertLogs("processing.korea_shared_queue", "WARNING") as logs:
            lane.run(fake_analyzer(), cap=4, db=self.sdb,
                     fatal_error=FatalAPIError, spend_ceiling_micro=1)
        self.assertTrue(any("spend ceiling" in line for line in logs.output))

    def test_unpriced_model_or_bad_config_fails_closed(self):
        self.admit(only={PASS[0]})
        a = fake_analyzer()
        a.task_model = lambda task: "unpriced-model"
        report = self.run_lane(a)
        self.assertEqual((report.selected, report.spend_capped), (0, 1))
        a.score_relevance.assert_not_called()
        tmp = Path(self.tmp.name)
        for body in ("", "{}", json.dumps({"schema": lane.SPEND_SCHEMA,
                                           "max_cost_usd_per_run": 0}),
                     json.dumps({"schema": lane.SPEND_SCHEMA,
                                 "max_cost_usd_per_run": True})):
            (tmp / "spend.json").write_text(body, encoding="utf-8")
            self.assertIsNone(lane.load_spend_ceiling_micro(tmp / "spend.json"))

    def test_fallback_model_is_counted(self):
        base = self.bound(PASS[0])
        with mock.patch("config.FALLBACK_MODEL", "claude-haiku-4-5"):
            with_fallback = self.bound(PASS[0])
        self.assertGreater(with_fallback, base)

    def test_reused_translation_lowers_the_bound(self):
        from processing.screening import KOREA_PROFILE
        self.admit(only={PASS[0]})
        a = fake_analyzer()
        a._desk_summary_and_flag.side_effect = AnalysisError("bad json")
        self.run_lane(a)
        art = self.article(PASS[0])
        retry = lane.worst_case_record_micro(
            a, art["title_original"], art["text_original"], KOREA_PROFILE,
            stored_english=art["text_english"], stored_heading=art["title_english"])
        self.assertLess(retry, self.bound(PASS[0]) / 4)

    def test_bound_covers_every_request_the_real_methods_send(self):
        """The real relevance, translation and summary methods, routed to a
        fallback, each priced at its captured size plus max_tokens, stay
        within the reserved bound."""
        import math
        from analysis import korea_daily
        from analysis.pricing import estimate_usage_cost_usd
        from processing.screening import KOREA_PROFILE
        text = (ORIGINAL_DIR / (PASS[0].split(":")[1] + ".txt")).read_text(
            encoding="utf-8")
        title = bridge.document_heading(text)[1]
        english = "The Ministry of National Defense stated its position. " * 400
        sent = []

        def capture(*args, **kw):
            names = ("messages", "tool", "max_tokens") if len(args) > 1 else ("messages",)
            kw.update(zip(names, args))
            sent.append(kw)
            raise AnalysisError("captured")

        for tool_output in (False, True):
            with mock.patch("config.FALLBACK_MODEL", "claude-haiku-4-5"), \
                    mock.patch("analysis.analyzer.FALLBACK_MODEL", "claude-haiku-4-5"), \
                    mock.patch("analysis.analyzer.RELEVANCE_TOOL_OUTPUT_ENABLED",
                               tool_output):
                a = object.__new__(Analyzer)
                a._usage = Mock(spec=UsageLedger)
                a._call = Mock(side_effect=capture)
                a._call_tool = Mock(side_effect=capture)
                sent.clear()
                for call in (lambda: a.score_relevance(title, text, profile=KOREA_PROFILE),
                             lambda: korea_daily._translate(a, text),
                             lambda: a._desk_summary_and_flag("Heading", english,
                                                              KOREA_PROFILE)):
                    with self.assertRaises(AnalysisError):
                        call()
                actual = 0
                for req in sent:
                    body = {k: req.get(k) for k in ("messages", "system", "tool")}
                    size = len(json.dumps(body, ensure_ascii=False).encode("utf-8"))
                    actual += math.ceil(1_000_000 * estimate_usage_cost_usd(
                        req["model"], 0, req["max_tokens"], size, 0))
                self.assertGreaterEqual(len(sent), 5)
                bound = lane.worst_case_record_micro(a, title, text, KOREA_PROFILE)
                self.assertGreaterEqual(bound, actual)

    def test_pinned_ceiling_is_the_4_december_baseline(self):
        # Four worst-case records at KOREA_DAILY_PROCESSING_CAP's default 4,
        # under the baseline's models with no fallback, rounded up to the
        # cent. The Korea prompts, QA bounds, TRANSLATION_MAX_TOKENS and
        # pricing are unchanged since the policy commit.
        import math
        from processing.screening import KOREA_PROFILE
        data = json.loads(lane.SPEND_CONFIG.read_text(encoding="utf-8"))
        self.assertEqual(data["baseline"]["records"], 4)
        models = data["baseline"]["models"]
        from analysis.usage import TASK_RELEVANCE, TASK_SUMMARY, TASK_TRANSLATION
        route = {TASK_RELEVANCE: models["relevance"],
                 TASK_TRANSLATION: models["translation"],
                 TASK_SUMMARY: models["summary"]}
        a = fake_analyzer()
        a.task_model = route.__getitem__
        bounds = qa.load_guide()["bounds"]
        per = bounds["max_source_chars"] // bounds["max_source_lines"]
        line = "\U00020000" * per
        body = "\n".join([line] * bounds["max_source_lines"])
        with mock.patch("config.FALLBACK_MODEL", ""):
            worst = lane.worst_case_record_micro(a, line, body, KOREA_PROFILE)
        self.assertEqual(math.ceil(4 * worst / 10_000) / 100,
                         data["max_cost_usd_per_run"])
        # Every admissible real record fits within a quarter of the ceiling.
        for ident in PASS:
            self.assertLessEqual(4 * self.bound(ident, a),
                                 lane.load_spend_ceiling_micro())


if __name__ == "__main__":
    unittest.main()
