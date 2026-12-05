"""Korea owner-only unreviewed machine draft private email contracts."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import send_korea_english_owner_drafts as sut

SOURCE = {
    "source_identity":"korea-policy:156784297",
    "original_text_sha256":"a"*64,
    "official_url":"https://www.korea.kr/briefing/pressReleaseView.do?newsId=156784297",
    "publisher_posted_date":"2026-10-06",
    "text_original":"국방부 공식 발표 내용 " * 10,
}


class OwnerDraftTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"receipts.json"
        self.path.write_text(json.dumps({"schema":sut.SCHEMA,"delivered":[]}))
        self.sent=[]
        self.generated=0

    def fake_draft(self,row,*,client):
        self.generated+=1
        return ({
            "model_id":"claude-sonnet-4-6",
            "review":{"status":"machine_unreviewed"}
        },{"machine_only":True,"review_sha256":"b"*64})

    def run_delivery(self):
        with patch.object(sut,"read_release_index",return_value=[SOURCE]), \
             patch.object(sut,"public_registry",return_value=[]), \
             patch.object(sut,"draft",side_effect=self.fake_draft), \
             patch.object(sut,"send_owner",side_effect=lambda *a,**k:self.sent.append(a)):
            return sut.run(ledger=self.path,client=object(),
                           sender="ipr@gmail.com",recipient="owner@gmail.com",
                           password="notused")

    def test_successful_owner_send_commits_only_source_hash_receipt(self):
        result=self.run_delivery()
        self.assertEqual(result["count"],1)
        self.assertEqual(self.generated,1)
        self.assertEqual(len(self.sent),1)
        d=json.loads(self.path.read_text())
        self.assertEqual(len(d["delivered"]),1)
        entry=d["delivered"][0]
        self.assertEqual(entry["source_sha256"],"a"*64)
        self.assertEqual(entry["draft_sha256"],"b"*64)
        self.assertEqual(set(entry),{"source_identity","source_sha256",
                                    "draft_sha256","model_id","delivered_at_utc"})
        self.assertNotIn("analysis",str(d))
        self.assertNotIn("translations",str(d))

    def test_repeated_scheduled_run_does_not_repeat_email_or_model_call(self):
        self.run_delivery()
        again=self.run_delivery()
        self.assertEqual(again["status"],"NO_NEW_ENGLISH_DRAFTS")
        self.assertEqual(again["count"],0)
        self.assertEqual(self.generated,1)
        self.assertEqual(len(self.sent),1)

    def test_failed_delivery_never_marks_packet_as_sent(self):
        with patch.object(sut,"read_release_index",return_value=[SOURCE]), \
             patch.object(sut,"public_registry",return_value=[]), \
             patch.object(sut,"draft",side_effect=self.fake_draft), \
             patch.object(sut,"send_owner",side_effect=ValueError("SMTP unavailable")):
            with self.assertRaisesRegex(ValueError,"SMTP unavailable"):
                sut.run(ledger=self.path,client=object(),
                        sender="ipr@gmail.com",recipient="owner@gmail.com",
                        password="notused")
        self.assertEqual(json.loads(self.path.read_text())["delivered"],[])

    def test_partial_delivery_receipt_survives_second_draft_failure(self):
        second={**SOURCE,"source_identity":"korea-policy:156784298",
                "original_text_sha256":"c"*64}
        sent=[]
        def send_first_then_fail(row,*args,**kwargs):
            if row["source_identity"] == second["source_identity"]:
                raise ValueError("later delivery failed")
            sent.append(row["source_identity"])
        with patch.object(sut,"read_release_index",return_value=[SOURCE,second]), \
             patch.object(sut,"public_registry",return_value=[]), \
             patch.object(sut,"draft",side_effect=self.fake_draft), \
             patch.object(sut,"send_owner",side_effect=send_first_then_fail):
            with self.assertRaisesRegex(ValueError,"later delivery failed"):
                sut.run(ledger=self.path,client=object(),
                        sender="ipr@gmail.com",recipient="owner@gmail.com",
                        password="notused")
            remaining,_=sut.pending(self.path)
        self.assertEqual(sent,[SOURCE["source_identity"]])
        self.assertEqual([r["source_identity"] for r in remaining],
                         [second["source_identity"]])
        self.assertEqual(len(json.loads(self.path.read_text())["delivered"]),1)

    def test_already_editor_approved_source_not_re_drafted(self):
        with patch.object(sut,"read_release_index",return_value=[SOURCE]), \
             patch.object(sut,"public_registry",return_value=[
                 ({"source_identity":SOURCE["source_identity"]},{},SOURCE)]):
            pending,_=sut.pending(self.path)
        self.assertEqual(pending,[])

    def test_delivery_ledger_requires_exact_sha_and_no_duplicate(self):
        x={"source_identity":SOURCE["source_identity"],
           "source_sha256":"a"*64,"draft_sha256":"b"*64,
           "model_id":"claude-sonnet-4-6","delivered_at_utc":"2026-10-16T02:30:00Z"}
        self.path.write_text(json.dumps({"schema":sut.SCHEMA,"delivered":[x,x]}))
        with self.assertRaisesRegex(Exception,"duplicate_or_digest_invalid"):
            sut.read_receipts(self.path)
        x["source_sha256"]="unsafe"
        self.path.write_text(json.dumps({"schema":sut.SCHEMA,"delivered":[x]}))
        with self.assertRaisesRegex(Exception,"duplicate_or_digest_invalid"):
            sut.read_receipts(self.path)

    def test_missing_editor_recipient_and_secrets_prevents_send(self):
        self.assertRaises(Exception,sut.address,"bad\nmail@example.com")
        self.assertRaises(Exception,sut.address,"noemail")

    def test_public_hold_receipt_contains_only_fixed_safe_codes(self):
        from core.korea_english_publication import KoreaEnglishHold
        import smtplib
        self.assertEqual(
            sut.safe_hold_reason(KoreaEnglishHold("korea_model_response_not_exact_json")),
            "korea_model_response_not_exact_json")
        self.assertEqual(
            sut.safe_hold_reason(KoreaEnglishHold("SECRET raw Korean content")),
            "korea_owner_draft_processing_failed")
        self.assertEqual(
            sut.safe_hold_reason(smtplib.SMTPException("PRIVATE MAIL BODY")),
            "korea_owner_private_smtp_delivery_failed")
        self.assertEqual(
            sut.safe_hold_reason(ValueError("PRIVATE SOURCE")),
            "korea_owner_draft_processing_failed")

    def test_over_budget_source_is_visible_and_does_not_block_two_eligible_sources(self):
        over = {**SOURCE, "text_original": "\n".join(["국방부 발표"] * 51)}
        first = {**SOURCE, "source_identity": "korea-policy:156784298",
                 "original_text_sha256": "c" * 64,
                 "publisher_posted_date": "2026-10-07"}
        second = {**SOURCE, "source_identity": "korea-policy:156784299",
                  "original_text_sha256": "d" * 64,
                  "publisher_posted_date": "2026-10-08"}
        with patch.object(sut, "read_release_index", return_value=[over, first, second]), \
             patch.object(sut, "public_registry", return_value=[]), \
             patch.object(sut, "draft", side_effect=self.fake_draft), \
             patch.object(sut, "send_owner", side_effect=lambda *a, **k: self.sent.append(a)):
            selected, _, held = sut.pending_with_budget_holds(self.path)
            self.assertEqual([r["source_identity"] for r in selected],
                             [first["source_identity"], second["source_identity"]])
            self.assertEqual(held, [{"source_identity": over["source_identity"],
                                    "reason_code": "korea_model_input_over_bounded_budget"}])
            result = sut.run(ledger=self.path, client=object(),
                             sender="ipr@gmail.com", recipient="owner@gmail.com",
                             password="notused")
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["held_source_budget"], held)
        self.assertEqual(self.generated, 2)
        delivered = json.loads(self.path.read_text())["delivered"]
        self.assertEqual([x["source_identity"] for x in delivered],
                         [first["source_identity"], second["source_identity"]])
        self.assertNotIn(over["source_identity"],
                         [x["source_identity"] for x in delivered])

    def test_all_over_budget_sources_never_invoke_draft_or_send(self):
        over = {**SOURCE, "text_original": "\n".join(["국방부 발표"] * 51)}
        with patch.object(sut, "read_release_index", return_value=[over]), \
             patch.object(sut, "public_registry", return_value=[]), \
             patch.object(sut, "draft", side_effect=AssertionError("paid call prohibited")), \
             patch.object(sut, "send_owner", side_effect=AssertionError("send prohibited")):
            result = sut.run(ledger=self.path, client=object(),
                             sender="ipr@gmail.com", recipient="owner@gmail.com",
                             password="notused")
        self.assertEqual(result["status"], sut.HELD_ONLY_STATUS)
        self.assertNotEqual(result["status"], "NO_NEW_ENGLISH_DRAFTS")
        self.assertEqual(result["count"], 0)
        self.assertEqual(result["held_count"], 1)
        self.assertEqual(len(result["held_source_budget"]), 1)
        self.assertEqual(json.loads(self.path.read_text())["delivered"], [])

    def test_daily_budget_is_two_source_records(self):
        many=[{**SOURCE,"source_identity":"korea-policy:"+str(156990000+n),
               "original_text_sha256":str(n+1).zfill(64)} for n in range(6)]
        with patch.object(sut,"read_release_index",return_value=many), \
             patch.object(sut,"public_registry",return_value=[]):
            pending,_=sut.pending(self.path)
        self.assertEqual(len(pending),2)
        self.assertEqual([r["source_identity"] for r in pending],
                         ["korea-policy:156990000","korea-policy:156990001"])

    def over(self, n=156785987, sha="9"):
        return {**SOURCE, "source_identity": f"korea-policy:{n}",
                "original_text_sha256": sha * 64,
                "publisher_posted_date": "2026-09-01",
                "text_original": "\n".join(["국방부 발표"] * 151)}

    def eligible(self, n, sha, day):
        return {**SOURCE, "source_identity": f"korea-policy:{n}",
                "original_text_sha256": sha * 64,
                "publisher_posted_date": day}

    def run_rows(self, rows):
        with patch.object(sut, "read_release_index", return_value=rows), \
             patch.object(sut, "public_registry", return_value=[]), \
             patch.object(sut, "draft", side_effect=self.fake_draft), \
             patch.object(sut, "send_owner", side_effect=lambda *a, **k: self.sent.append(a)):
            return sut.run(ledger=self.path, client=object(),
                           sender="ipr@gmail.com", recipient="owner@gmail.com",
                           password="notused")

    def test_oversized_first_with_three_eligible_keeps_cap_and_reports_hold(self):
        rows = [self.over(), self.eligible(1, "1", "2026-10-01"),
                self.eligible(2, "2", "2026-10-02"),
                self.eligible(3, "3", "2026-10-03")]
        result = self.run_rows(rows)
        self.assertEqual(sut.MAX_DRAFTS, 2)
        self.assertEqual(result["status"], "OWNER_PRIVATE_DRAFTS_DELIVERED")
        self.assertEqual(result["ids"], ["korea-policy:1", "korea-policy:2"])
        self.assertEqual(result["held_count"], 1)
        self.assertEqual(result["held_source_budget"][0]["source_identity"],
                         "korea-policy:156785987")
        self.assertEqual(self.generated, 2)

    def test_held_only_run_exits_nonzero_and_is_not_empty_queue(self):
        env = {"IPR_SMTP_USER": "ipr@gmail.com", "IPR_PREVIEW_TO": "owner@gmail.com",
               "IPR_SMTP_APP_PASSWORD": "a" * 16, "ANTHROPIC_API_KEY": "x"}
        import io, sys, types
        fake = types.ModuleType("anthropic")
        fake.Anthropic = lambda: object()
        out = io.StringIO()
        with patch.dict("os.environ", env, clear=False), \
             patch.dict(sys.modules, {"anthropic": fake}), \
             patch.object(sut, "read_release_index", return_value=[self.over()]), \
             patch.object(sut, "public_registry", return_value=[]), \
             patch.object(sut, "RECEIPT_PATH", self.path), \
             patch.object(sut, "draft", side_effect=AssertionError("paid call prohibited")), \
             patch("sys.stdout", out):
            code = sut.main(["--send-owner-only-unreviewed"])
        self.assertEqual(code, sut.HELD_ONLY_EXIT)
        self.assertNotEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["status"], sut.HELD_ONLY_STATUS)

    def test_repeat_run_is_idempotent_and_holds_stay_held(self):
        rows = [self.over(), self.eligible(1, "1", "2026-10-01")]
        first = self.run_rows(rows)
        before = self.path.read_text()
        again = self.run_rows(rows)
        self.assertEqual(first["count"], 1)
        self.assertEqual(again["status"], sut.HELD_ONLY_STATUS)
        self.assertEqual(again["count"], 0)
        self.assertEqual(again["held_count"], 1)
        self.assertEqual(self.path.read_text(), before)
        self.assertEqual(len(json.loads(before)["delivered"]), 1)
        self.assertEqual(self.generated, 1)
        self.assertEqual(len(self.sent), 1)

    def test_non_budget_validation_hold_still_fails_closed(self):
        from core.korea_english_publication import KoreaEnglishHold
        rows = [self.eligible(1, "1", "2026-10-01")]
        with patch.object(sut, "source_paragraphs",
                          side_effect=KoreaEnglishHold("korea_source_text_invalid")), \
             patch.object(sut, "read_release_index", return_value=rows), \
             patch.object(sut, "public_registry", return_value=[]), \
             patch.object(sut, "draft", side_effect=AssertionError("no model")):
            with self.assertRaises(KoreaEnglishHold):
                sut.run(ledger=self.path, client=object(),
                        sender="ipr@gmail.com", recipient="owner@gmail.com",
                        password="notused")
        self.assertEqual(json.loads(self.path.read_text())["delivered"], [])

    def failing_draft(self, failing_ids, reason="korea_english_claim_indices_invalid"):
        from core.korea_english_publication import KoreaEnglishHold
        def fake(row, *, client):
            if row["source_identity"] in failing_ids:
                self.generated += 1
                raise KoreaEnglishHold(reason)
            return self.fake_draft(row, client=client)
        return fake

    def run_at(self, rows, now, draft_fn):
        with patch.object(sut, "read_release_index", return_value=rows), \
             patch.object(sut, "public_registry", return_value=[]), \
             patch.object(sut, "draft", side_effect=draft_fn), \
             patch.object(sut, "send_owner",
                          side_effect=lambda *a, **k: self.sent.append(a[0]["source_identity"])):
            return sut.run(ledger=self.path, client=object(),
                           sender="ipr@gmail.com", recipient="owner@gmail.com",
                           password="notused", now=now)

    def test_failing_head_item_is_recorded_and_does_not_block_next_source(self):
        from datetime import datetime, timezone
        rows = [self.eligible(1, "1", "2026-10-01"), self.eligible(2, "2", "2026-10-02")]
        now = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
        result = self.run_at(rows, now, self.failing_draft({"korea-policy:1"}))
        self.assertEqual(result["status"], sut.ITEM_HOLD_STATUS)
        self.assertEqual(result["ids"], ["korea-policy:2"])
        self.assertEqual(self.sent, ["korea-policy:2"])
        self.assertEqual(result["model_output_failed"], [
            {"source_identity": "korea-policy:1",
             "reason_code": "korea_english_claim_indices_invalid"}])
        d = json.loads(self.path.read_text())
        self.assertEqual([x["source_identity"] for x in d["delivered"]],
                         ["korea-policy:2"])
        self.assertEqual(len(d["failed_attempts"]), 1)
        row = d["failed_attempts"][0]
        self.assertEqual(set(row), {"source_identity", "source_sha256",
                                    "reason_code", "failed_at_utc"})
        self.assertEqual(row["source_sha256"], "1" * 64)
        self.assertNotIn("analysis", str(d))
        sut.read_receipts(self.path)

    def test_backoff_doubles_skips_without_spend_and_never_resets_records(self):
        from datetime import datetime, timedelta, timezone
        rows = [self.eligible(1, "1", "2026-10-01"), self.eligible(3, "3", "2026-10-03")]
        fail = self.failing_draft({"korea-policy:1"})
        t0 = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
        self.run_at(rows, t0, fail)
        self.assertEqual(self.generated, 2)
        failed_at = sut._utc(json.loads(self.path.read_text())
                             ["failed_attempts"][0]["failed_at_utc"])
        # Inside the first 24h window: no model call for the failed source,
        # it is reported, and an empty queue otherwise.
        quiet = self.run_at(rows, failed_at + timedelta(hours=23), fail)
        self.assertEqual(self.generated, 2)
        self.assertEqual(quiet["status"], "NO_NEW_ENGLISH_DRAFTS")
        self.assertEqual(quiet["model_output_backoff"][0]["source_identity"],
                         "korea-policy:1")
        self.assertEqual(quiet["model_output_backoff"][0]["failed_attempts"], 1)
        # After 24h it is tried exactly once more, fails, and now waits 48h.
        retry_at = failed_at + timedelta(hours=24, minutes=1)
        self.run_at(rows, retry_at, fail)
        self.assertEqual(self.generated, 3)
        d = json.loads(self.path.read_text())
        self.assertEqual(len(d["failed_attempts"]), 2)
        second = max(sut._utc(x["failed_at_utc"]) for x in d["failed_attempts"])
        self.assertEqual(sut.backoff_until([failed_at, second]),
                         second + timedelta(hours=48))
        self.run_at(rows, second + timedelta(hours=47), fail)
        self.assertEqual(self.generated, 3)
        # Records are append-only: a later success keeps the failure rows.
        self.run_at(rows, second + timedelta(hours=49), self.fake_draft)
        d = json.loads(self.path.read_text())
        self.assertEqual(len(d["failed_attempts"]), 2)
        self.assertIn("korea-policy:1", [x["source_identity"] for x in d["delivered"]])

    def test_backoff_is_capped_and_bound_to_exact_source_version(self):
        from datetime import datetime, timedelta, timezone
        t = datetime(2026, 12, 1, tzinfo=timezone.utc)
        self.assertEqual(sut.backoff_until([t] * 30) - t,
                         timedelta(hours=sut.BACKOFF_MAX_HOURS))
        self.path.write_text(json.dumps({"schema": sut.SCHEMA, "delivered": [],
            "failed_attempts": [{"source_identity": "korea-policy:1",
                                 "source_sha256": "f" * 64,
                                 "reason_code": "korea_machine_quote_selection_invalid",
                                 "failed_at_utc": "2026-12-05T00:00:00Z"}]}))
        rows = [self.eligible(1, "1", "2026-10-01")]  # a different source version
        with patch.object(sut, "read_release_index", return_value=rows), \
             patch.object(sut, "public_registry", return_value=[]):
            selected, _, _, _, backoff = sut.plan_run_with_backoff(
                self.path, now=t + timedelta(days=4, hours=1))
        self.assertEqual([r["source_identity"] for r in selected], ["korea-policy:1"])
        self.assertEqual(backoff, [])

    def test_provider_error_is_not_recorded_as_item_failure(self):
        from datetime import datetime, timezone
        class ProviderDown(Exception):
            pass
        rows = [self.eligible(1, "1", "2026-10-01")]
        with self.assertRaises(ProviderDown):
            self.run_at(rows, datetime(2026, 12, 5, tzinfo=timezone.utc),
                        lambda row, *, client: (_ for _ in ()).throw(ProviderDown()))
        self.assertNotIn("failed_attempts", json.loads(self.path.read_text()))

    def test_nearly_full_failure_ledger_holds_before_any_model_call(self):
        row = {"source_identity": "korea-policy:9", "source_sha256": "f" * 64,
               "reason_code": "korea_machine_quote_selection_invalid",
               "failed_at_utc": "2026-01-01T00:00:00Z"}
        full = sut.MAX_FAILED_ATTEMPT_ROWS - sut.MAX_DRAFTS + 1
        self.path.write_text(json.dumps({"schema": sut.SCHEMA, "delivered": [],
                                         "failed_attempts": [row] * full}))
        sut.read_receipts(self.path)  # still a valid ledger
        with patch.object(sut, "read_release_index",
                          return_value=[self.eligible(1, "1", "2026-10-01")]), \
             patch.object(sut, "public_registry", return_value=[]), \
             patch.object(sut, "draft", side_effect=self.fake_draft):
            with self.assertRaisesRegex(Exception, "failure_ledger_full"):
                sut.run(ledger=self.path, client=object(), sender="ipr@gmail.com",
                        recipient="owner@gmail.com", password="notused")
        self.assertEqual(self.generated, 0)

    def test_failure_rows_are_strictly_validated(self):
        bad = {"source_identity": "korea-policy:1", "source_sha256": "f" * 64,
               "reason_code": "SECRET Korean text", "failed_at_utc": "2026-12-05T00:00:00Z"}
        for row in (bad, {**bad, "reason_code": "ok_code", "failed_at_utc": "yesterday"},
                    {**bad, "reason_code": "ok_code", "extra": 1}):
            self.path.write_text(json.dumps({"schema": sut.SCHEMA, "delivered": [],
                                             "failed_attempts": [row]}))
            with self.assertRaisesRegex(Exception, "failure_row_invalid"):
                sut.read_receipts(self.path)

    def test_item_hold_run_exits_nonzero_with_codes_only(self):
        from core.korea_english_publication import KoreaEnglishHold
        env = {"IPR_SMTP_USER": "ipr@gmail.com", "IPR_PREVIEW_TO": "owner@gmail.com",
               "IPR_SMTP_APP_PASSWORD": "a" * 16, "ANTHROPIC_API_KEY": "x"}
        import io, sys, types
        fake = types.ModuleType("anthropic")
        fake.Anthropic = lambda: object()
        out = io.StringIO()
        with patch.dict("os.environ", env, clear=False), \
             patch.dict(sys.modules, {"anthropic": fake}), \
             patch.object(sut, "read_release_index",
                          return_value=[self.eligible(1, "1", "2026-10-01")]), \
             patch.object(sut, "public_registry", return_value=[]), \
             patch.object(sut, "RECEIPT_PATH", self.path), \
             patch.object(sut, "draft",
                          side_effect=KoreaEnglishHold("PRIVATE model text")), \
             patch("sys.stdout", out):
            code = sut.main(["--send-owner-only-unreviewed"])
        self.assertEqual(code, sut.ITEM_HOLD_EXIT)
        printed = json.loads(out.getvalue())
        self.assertEqual(printed["model_output_failed"][0]["reason_code"],
                         "korea_owner_draft_processing_failed")
        self.assertNotIn("PRIVATE", out.getvalue())

    def test_workflow_surfaces_held_only_instead_of_quiet_skip(self):
        wf = (Path(__file__).resolve().parents[1] /
              ".github/workflows/korea_english_owner_draft_handoff.yml").read_text()
        self.assertIn("held_count=", wf)
        self.assertIn("Fail visibly when only source-budget holds remain", wf)

    def test_workflow_pending_step_warns_when_sources_wait_in_backoff(self):
        # Execute the workflow's own pending-step Python: a queue that holds
        # only backed-off sources must not look like a healthy quiet run.
        import io, os, re as _re
        wf = (Path(__file__).resolve().parents[1] /
              ".github/workflows/korea_english_owner_draft_handoff.yml").read_text()
        block = _re.search(r"python - <<'PY'\n(.*?)\n\s*PY\n", wf, _re.S).group(1)
        code = "\n".join(line[10:] for line in block.splitlines())
        self.path.write_text(json.dumps({"schema": sut.SCHEMA, "delivered": [],
            "failed_attempts": [{"source_identity": "korea-policy:1",
                                 "source_sha256": "1" * 64,
                                 "reason_code": "korea_english_claim_indices_invalid",
                                 "failed_at_utc": "2999-01-01T00:00:00Z"}]}))
        outputs = Path(self.temp.name) / "gh_output"
        out = io.StringIO()
        with patch.object(sut.pending_with_budget_holds, "__defaults__", (self.path,)), \
             patch.object(sut.model_output_backoff, "__defaults__", (self.path,)), \
             patch.object(sut, "read_release_index",
                          return_value=[self.eligible(1, "1", "2026-10-01")]), \
             patch.object(sut, "public_registry", return_value=[]), \
             patch.dict(os.environ, {"GITHUB_OUTPUT": str(outputs)}), \
             patch("sys.stdout", out):
            exec(compile(code, "pending-step", "exec"), {})
        self.assertIn("has_pending=false", outputs.read_text())
        self.assertIn("::warning::Korea owner drafts: 1 source(s) wait in "
                      "model-output backoff; the next retry is due after "
                      "2999-01-02T00:00:00Z", out.getvalue())
        self.assertNotIn("korea-policy:", out.getvalue())


if __name__=="__main__":
    unittest.main()
