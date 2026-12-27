"""Delegated review of private Korea English drafts: fail-closed contracts.

Covers the founder-named reviewer allowlist (empty by default), ledger-bound
verification and private deposit of delivered drafts, the optional private
reviewer copy written by the owner-draft run, the assignment sheet, and the
workflow wiring. No model, mail or network is used.
"""
import copy
import hashlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from core import korea_english_publication as pub
from core.korea_english_publication import KoreaEnglishHold, verify_review
from scripts import korea_english_review_delegation as dlg
from scripts import send_korea_english_owner_drafts as send
from tests.test_korea_english_publication import make_review, make_source

ROOT = Path(__file__).resolve().parents[1]
HANDOFF = ROOT / ".github/workflows/korea_english_owner_draft_handoff.yml"
PRIVATE_REMOTE = "https://github.com/VSSpowerlifting/ipr-korea-english-review-private.git"


def machine_draft():
    packet = make_review()
    packet["review"] = {
        "status": "machine_unreviewed", "reviewer": "unreviewed_machine_draft",
        "reviewed_at_utc": "2026-10-16T01:00:00Z",
        "translation_semantics_checked": False, "analysis_fact_checked": False,
        "attribution_checked": False, "source_limitations_checked": False,
    }
    return packet


def delegate_stamp(reviewer="research-member"):
    packet = make_review()
    packet["review"]["reviewer"] = reviewer
    return packet


def source_row():
    return {**make_source(), "publisher_posted_date": "2026-10-16"}


class ReviewerDelegationConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "delegation.json"

    def write(self, payload):
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        return self.path

    def base(self, **changes):
        payload = {"schema": pub.DELEGATION_SCHEMA, "delegated_reviewers": [],
                   "delegated_review_sufficient_for_publication": False}
        payload.update(changes)
        return payload

    def test_committed_default_is_founder_only(self):
        # Naming reviewers and deciding whether a delegated review suffices
        # are reserved founder decisions. Change this assertion only in the
        # founder-approved PR that records that decision.
        self.assertEqual(pub.load_review_delegation(), (frozenset(), False))
        raw = json.loads(pub.REVIEW_DELEGATION.read_text(encoding="utf-8"))
        self.assertEqual(raw["delegated_reviewers"], [])
        self.assertIs(raw["delegated_review_sufficient_for_publication"], False)

    def test_published_packets_reverify_byte_identically(self):
        registry = json.loads(pub.INDEX.read_text(encoding="utf-8"))["releases"]
        published = pub.public_registry()
        self.assertEqual(len(published), len(registry))
        for row, review, source in published:
            self.assertEqual(review["review"]["reviewer"], "VSSpowerlifting")
            self.assertEqual(verify_review(review, source)["review_sha256"],
                             row["review_sha256"])

    def test_malformed_or_missing_configuration_holds(self):
        bad = [
            self.base(extra=True),
            self.base(schema="other/1"),
            self.base(delegated_reviewers="research-member"),
            self.base(delegated_reviewers=["bad login"]),
            self.base(delegated_reviewers=["-leadinghyphen"]),
            self.base(delegated_reviewers=["Reviewer", "reviewer"]),
            self.base(delegated_reviewers=["vsspowerlifting"]),
            self.base(delegated_review_sufficient_for_publication="false"),
            self.base(delegated_review_sufficient_for_publication=1),
            self.base(delegated_reviewers=["r%d" % i for i in range(21)]),
        ]
        for payload in bad:
            with self.subTest(payload=payload):
                with self.assertRaisesRegex(KoreaEnglishHold, "delegation_config_invalid"):
                    pub.load_review_delegation(self.write(payload))
        with self.assertRaisesRegex(KoreaEnglishHold, "delegation_config_invalid"):
            pub.load_review_delegation(Path(self.temp.name) / "missing.json")
        self.path.write_text("{not json", encoding="utf-8")
        with self.assertRaisesRegex(KoreaEnglishHold, "delegation_config_invalid"):
            pub.load_review_delegation(self.path)
        link = Path(self.temp.name) / "link.json"
        link.symlink_to(self.write(self.base()))
        with self.assertRaisesRegex(KoreaEnglishHold, "delegation_config_invalid"):
            pub.load_review_delegation(link)

    def test_valid_configuration_round_trips(self):
        got = pub.load_review_delegation(self.write(self.base(
            delegated_reviewers=["research-member", "Analyst2"],
            delegated_review_sufficient_for_publication=True)))
        self.assertEqual(got, (frozenset({"research-member", "Analyst2"}), True))


class DelegatedStampTests(unittest.TestCase):
    def test_default_rejects_any_non_founder_reviewer(self):
        with self.assertRaisesRegex(KoreaEnglishHold, "editorial_attestation_missing"):
            verify_review(delegate_stamp(), make_source())

    def test_unlisted_reviewer_rejected_even_when_delegation_exists(self):
        with self.assertRaisesRegex(KoreaEnglishHold, "editorial_attestation_missing"):
            verify_review(delegate_stamp("someone-else"), make_source(),
                          delegation=(frozenset({"research-member"}), True))

    def test_named_reviewer_still_needs_founder_unless_founder_decides_otherwise(self):
        with self.assertRaisesRegex(KoreaEnglishHold,
                                    "delegated_review_requires_founder_review"):
            verify_review(delegate_stamp(), make_source(),
                          delegation=(frozenset({"research-member"}), False))
        result = verify_review(delegate_stamp(), make_source(),
                               delegation=(frozenset({"research-member"}), True))
        self.assertFalse(result["machine_only"])

    def test_delegate_still_needs_every_attestation_flag(self):
        packet = delegate_stamp()
        packet["review"]["analysis_fact_checked"] = False
        with self.assertRaisesRegex(KoreaEnglishHold, "editorial_attestation_missing"):
            verify_review(packet, make_source(),
                          delegation=(frozenset({"research-member"}), True))

    def test_founder_stamp_never_depends_on_delegation_file(self):
        with patch.object(pub, "REVIEW_DELEGATION", Path("/nonexistent/x.json")):
            self.assertFalse(verify_review(make_review(), make_source())["machine_only"])
            with self.assertRaisesRegex(KoreaEnglishHold, "delegation_config_invalid"):
                verify_review(delegate_stamp(), make_source())

    def test_stamp_shape_is_unchanged(self):
        packet = delegate_stamp()
        packet["review"]["founder_signoff"] = True
        with self.assertRaisesRegex(KoreaEnglishHold, "review_attestation_invalid"):
            verify_review(packet, make_source(),
                          delegation=(frozenset({"research-member"}), True))


class LedgerBoundDraftTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.packet = machine_draft()
        self.raw = send.attachment_bytes(self.packet)
        self.sha = dlg.canonical_sha256(self.packet)
        self.ledger = self.dir / "receipts.json"
        self.ledger.write_text(json.dumps({"schema": send.SCHEMA, "delivered": [{
            "source_identity": make_source()["source_identity"],
            "source_sha256": make_source()["original_text_sha256"],
            "draft_sha256": self.sha, "model_id": "claude-sonnet-4-6",
            "delivered_at_utc": "2026-10-16T01:05:00Z"}]}))
        self.checkout = self.dir / "review"
        (self.checkout / ".git").mkdir(parents=True)

    def inspect(self, raw, published=()):
        return dlg.inspect_draft(raw, ledger=self.ledger, originals=[source_row()],
                                 published=list(published))

    def draft_file(self, raw=None, name="korea-156784297-UNREVIEWED.json"):
        path = self.dir / name
        path.write_bytes(self.raw if raw is None else raw)
        return path

    def deposit(self, files, **kw):
        kw.setdefault("remote_url", PRIVATE_REMOTE)
        kw.setdefault("published", [])
        kw.setdefault("repo_is_private", lambda repo: True)
        return dlg.deposit(files, self.checkout, ledger=self.ledger,
                           originals=[source_row()], **kw)

    def test_exact_delivered_draft_verifies_without_exposing_text(self):
        meta = self.inspect(self.raw)
        self.assertEqual(meta["draft_sha256"], self.sha)
        self.assertEqual(meta["paragraphs"], 2)
        self.assertFalse(meta["already_published"])
        self.assertFalse(meta["editorial_meaning_verified_by_code"])
        dumped = json.dumps(meta, ensure_ascii=False)
        for pair in self.packet["translations"]:
            self.assertNotIn(pair["text_en"], dumped)
        self.assertNotIn(self.packet["analysis"]["thesis_en"], dumped)

    def test_altered_or_reviewed_or_unknown_draft_holds(self):
        altered = copy.deepcopy(self.packet)
        altered["translations"][0]["text_en"] += " (edited)"
        with self.assertRaisesRegex(KoreaEnglishHold, "not_in_delivery_ledger"):
            self.inspect(send.attachment_bytes(altered))
        stamped = make_review()
        with self.assertRaisesRegex(KoreaEnglishHold, "not_machine_unreviewed"):
            self.inspect(send.attachment_bytes(stamped))
        other = copy.deepcopy(self.packet)
        other["source_identity"] = "korea-policy:999999999"
        with self.assertRaisesRegex(KoreaEnglishHold, "source_not_public"):
            self.inspect(send.attachment_bytes(other))
        for raw in (b"", b"\xff\xfe", b"[]", b"{" * 10):
            with self.assertRaises(KoreaEnglishHold):
                self.inspect(raw)

    def test_changed_source_version_holds(self):
        changed = {**source_row(), "original_text_sha256": "f" * 64}
        with self.assertRaisesRegex(KoreaEnglishHold, "source_version_mismatch"):
            dlg.inspect_draft(self.raw, ledger=self.ledger, originals=[changed],
                              published=[])

    def test_indented_and_canonical_bytes_bind_to_same_ledger_hash(self):
        canonical = json.dumps(self.packet, ensure_ascii=False, sort_keys=True,
                               separators=(",", ":")).encode("utf-8")
        self.assertNotEqual(canonical, self.raw)
        self.assertEqual(self.inspect(canonical)["draft_sha256"], self.sha)

    def test_deposit_copies_exact_bytes_and_is_idempotent(self):
        f = self.draft_file()
        first = self.deposit([f])
        dest = self.checkout / "korea-english-drafts/156784297.json"
        self.assertEqual(dest.read_bytes(), self.raw)
        self.assertEqual(first[0]["status"], "DEPOSITED")
        self.assertEqual(first[0]["draft_sha256"], self.sha)
        self.assertEqual(self.deposit([f])[0]["status"], "ALREADY_PRESENT")

    def test_deposit_never_overwrites_a_different_copy(self):
        dest = self.checkout / "korea-english-drafts"
        dest.mkdir()
        (dest / "156784297.json").write_bytes(b"{}\n")
        with self.assertRaisesRegex(KoreaEnglishHold, "review_copy_conflict"):
            self.deposit([self.draft_file()])
        self.assertEqual((dest / "156784297.json").read_bytes(), b"{}\n")

    def test_deposit_is_all_or_nothing(self):
        good = self.draft_file()
        bad = self.draft_file(b"{}", name="bad.json")
        with self.assertRaises(KoreaEnglishHold):
            self.deposit([good, bad])
        self.assertFalse((self.checkout / "korea-english-drafts").exists())

    def test_deposit_refuses_public_or_unknown_destinations(self):
        f = self.draft_file()
        for remote in ("https://github.com/VSSpowerlifting/IndoPacificRecord.git",
                       "git@github.com:VSSpowerlifting/indopacificrecord",
                       "https://github.com/VSSpowerlifting/China-Mil-Watch",
                       "https://github.com/VSSpowerlifting/ipr-source-evidence-private.git",
                       "git@github.com:VSSpowerlifting/IPR-Source-Evidence-Private",
                       "https://github.com/someone-else/private.git",
                       "https://x-access-token:abc@github.com/VSSpowerlifting/r.git",
                       ""):
            with self.subTest(remote=remote):
                with self.assertRaisesRegex(KoreaEnglishHold,
                                            "remote_not_private_owner_repo"):
                    self.deposit([f], remote_url=remote)
        with self.assertRaisesRegex(KoreaEnglishHold, "review_checkout_invalid"):
            dlg.deposit([f], ROOT, ledger=self.ledger, originals=[source_row()],
                        published=[], remote_url=PRIVATE_REMOTE)
        with self.assertRaisesRegex(KoreaEnglishHold, "review_checkout_invalid"):
            dlg.deposit([f], self.dir, ledger=self.ledger, originals=[source_row()],
                        published=[], remote_url=PRIVATE_REMOTE)

    def test_deposit_requires_the_api_to_confirm_the_repo_is_private(self):
        f = self.draft_file()
        seen = []
        for answer in (False, None, 1, "true"):
            with self.subTest(answer=answer):
                with self.assertRaisesRegex(KoreaEnglishHold,
                                            "repo_not_confirmed_private"):
                    self.deposit([f], repo_is_private=lambda r, a=answer: seen.append(r) or a)
        self.assertEqual(set(seen), {"ipr-korea-english-review-private"})
        self.assertFalse((self.checkout / "korea-english-drafts").exists())
        self.assertEqual(self.deposit([f], repo_is_private=lambda r: True)[0]["status"],
                         "DEPOSITED")

    def test_github_privacy_check_fails_closed(self):
        import urllib.error

        repo = "ipr-korea-english-review-private"
        full = "VSSpowerlifting/" + repo

        class Resp(io.BytesIO):
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def answer(body, status=200):
            def opener(request, timeout=None):
                self.assertEqual(request.full_url,
                                 "https://api.github.com/repos/" + full)
                self.assertEqual(request.get_header("Authorization"), "Bearer t")
                resp = Resp(json.dumps(body).encode())
                resp.status = status
                return resp
            return opener

        def boom(exc):
            def opener(request, timeout=None):
                raise exc
            return opener

        self.assertTrue(dlg.github_repo_is_private(
            repo, token="t", opener=answer({"private": True, "full_name": full})))
        for opener in (
                answer({"private": False, "full_name": full}),
                answer({"private": "true", "full_name": full}),
                answer({"full_name": full}),
                answer({"private": True, "full_name": "VSSpowerlifting/IndoPacificRecord"}),
                answer(["private"]),
                answer({"private": True, "full_name": full}, status=202),
                boom(urllib.error.HTTPError("u", 404, "nf", {}, None)),
                boom(urllib.error.URLError("down")),
                boom(TimeoutError()),
                lambda request, timeout=None: Resp(b"not json")):
            with self.subTest(opener=opener):
                self.assertFalse(dlg.github_repo_is_private(repo, token="t", opener=opener))
        no_call = boom(AssertionError("must not call the API without a token"))
        self.assertFalse(dlg.github_repo_is_private(repo, token="", opener=no_call))
        with patch.dict(os.environ, {"GH_TOKEN": ""}):
            self.assertFalse(dlg.github_repo_is_private(repo, opener=no_call))

    def test_deposit_refuses_already_published_drafts(self):
        published = [({"source_identity": make_source()["source_identity"]}, {}, {})]
        with self.assertRaisesRegex(KoreaEnglishHold, "already_published"):
            self.deposit([self.draft_file()], published=published)

    def test_python_filled_line_check_reports_indices_only(self):
        footer = {"rule_id": "r", "first_index": 2, "last_index": 2,
                  "line_count": 1, "removed_sha256": "0" * 64}
        with patch.object(dlg, "footer_disclosure", return_value=footer):
            check = dlg.disclosure_check(self.packet, source_row())
        self.assertEqual(check["footer_placeholder_indices"], [2])
        self.assertFalse(check["footer_placeholder_consistent"])
        packet = copy.deepcopy(self.packet)
        packet["translations"][1]["text_en"] = dlg.FOOTER_TEXT_EN
        with patch.object(dlg, "footer_disclosure", return_value=footer):
            self.assertTrue(dlg.disclosure_check(packet, source_row())
                            ["footer_placeholder_consistent"])

    def test_cli_verify_prints_codes_and_hashes_only(self):
        f = self.draft_file()
        out = io.StringIO()
        real = dlg.inspect_draft

        def fixture_inspect(raw, **_):
            return real(raw, ledger=self.ledger, originals=[source_row()],
                        published=[])

        with patch.object(dlg, "inspect_draft", side_effect=fixture_inspect), \
             redirect_stdout(out):
            code = dlg.main(["verify", str(f)])
        self.assertEqual(code, 0)
        self.assertIn(self.sha, out.getvalue())
        self.assertNotIn(self.packet["translations"][0]["text_en"], out.getvalue())
        out = io.StringIO()
        with redirect_stdout(out):
            code = dlg.main(["verify", str(self.draft_file(b"{}", name="x.json"))])
        self.assertEqual(code, 2)
        self.assertIn('"status": "HOLD"', out.getvalue())


class AssignmentSheetTests(unittest.TestCase):
    def row(self, n, date, paragraphs, footer=0):
        return {"source_identity": "korea-policy:%09d" % n, "news_id": "%09d" % n,
                "publisher_posted_date": date,
                "official_url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=%09d" % n,
                "paragraphs": paragraphs, "footer_lines": footer,
                "review_paragraphs": paragraphs - footer + (1 if footer else 0),
                "python_filled_lines": 0, "draft_sha256": "%064x" % n,
                "delivered_at_utc": "2026-12-01T00:00:00Z"}

    def test_batches_follow_date_order_and_workload_budget(self):
        rows = [self.row(1, "2026-10-01", 40), self.row(2, "2026-10-02", 40),
                self.row(3, "2026-10-03", 30), self.row(4, "2026-10-04", 151, 134),
                self.row(5, "2026-10-05", 120)]
        groups = dlg.batches(rows, paragraphs=100, drafts=4)
        self.assertEqual([[r["news_id"][-1] for r in g] for g in groups],
                         [["1", "2"], ["3", "4"], ["5"]])
        self.assertEqual(dlg.batches(rows, paragraphs=1000, drafts=2)[0][-1]["news_id"],
                         "000000002")
        with self.assertRaises(KoreaEnglishHold):
            dlg.batches(rows, paragraphs=0)

    def test_sheet_leaves_assignee_and_priority_for_the_founder(self):
        sheet = dlg.assignment_sheet(dlg.batches([self.row(1, "2026-10-01", 20)]),
                                     as_of="2026-12-05")
        self.assertIn("| B01 | 1 | [`000000001`]", sheet)
        self.assertIn("|  |  | open |", sheet)
        self.assertIn("1 delivered drafts awaiting review in 1 batches", sheet)

    def test_pending_excludes_published_and_superseded_sources(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        ledger = Path(temp.name) / "r.json"
        src = source_row()
        rows = [{"source_identity": src["source_identity"],
                 "source_sha256": src["original_text_sha256"],
                 "draft_sha256": "1" * 64, "model_id": "m",
                 "delivered_at_utc": "2026-12-01T00:00:00Z"},
                {"source_identity": "korea-policy:156784298",
                 "source_sha256": "2" * 64, "draft_sha256": "3" * 64,
                 "model_id": "m", "delivered_at_utc": "2026-12-01T00:00:00Z"}]
        ledger.write_text(json.dumps({"schema": send.SCHEMA, "delivered": rows}))
        newer = {**src, "source_identity": "korea-policy:156784298",
                 "official_url": src["official_url"].replace("297", "298"),
                 "original_text_sha256": "4" * 64}
        got = dlg.pending_drafts(ledger=ledger, originals=[src, newer], published=[])
        self.assertEqual([r["source_identity"] for r in got], [src["source_identity"]])
        published = [({"source_identity": src["source_identity"]}, {}, {})]
        self.assertEqual(dlg.pending_drafts(ledger=ledger, originals=[src, newer],
                                            published=published), [])

    def test_real_backlog_is_ledger_minus_published(self):
        receipts, _ = send.read_receipts()
        done = {r["source_identity"] for r, _, _ in pub.public_registry()}
        pending = dlg.pending_drafts()
        self.assertLessEqual(len(pending), len(receipts["delivered"]) - len(done))
        self.assertFalse({r["source_identity"] for r in pending} & done)


class OwnerRunReviewCopyTests(unittest.TestCase):
    SOURCE = {"source_identity": "korea-policy:156784297",
              "original_text_sha256": "a" * 64,
              "official_url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156784297",
              "publisher_posted_date": "2026-10-06",
              "text_original": "국방부 공식 발표 내용 " * 10}

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.ledger = Path(self.temp.name) / "receipts.json"
        self.ledger.write_text(json.dumps({"schema": send.SCHEMA, "delivered": []}))
        self.outbox = Path(self.temp.name) / "outbox"
        self.outbox.mkdir(mode=0o700)
        os.chmod(self.outbox, 0o700)
        self.packet = {"model_id": "claude-sonnet-4-6",
                       "review": {"status": "machine_unreviewed"},
                       "translations": [{"text_en": "PRIVATE DRAFT TEXT"}]}
        self.attachments = []

    def capture(self, row, review, receipt, **kw):
        self.attachments.append(send.attachment_bytes(review))

    def run_once(self, outbox):
        with patch.object(send, "read_release_index", return_value=[self.SOURCE]), \
             patch.object(send, "public_registry", return_value=[]), \
             patch.object(send, "draft", return_value=(
                 self.packet, {"machine_only": True, "review_sha256": "b" * 64})), \
             patch.object(send, "send_owner", side_effect=self.capture):
            return send.run(ledger=self.ledger, client=object(), sender="a@b.c",
                            recipient="d@e.f", password="x", outbox=outbox)

    def test_disabled_by_default_writes_nothing(self):
        result = self.run_once(None)
        self.assertEqual(result["private_review_copies"], [])
        self.assertEqual(list(self.outbox.iterdir()), [])

    def test_copy_is_the_exact_emailed_attachment(self):
        result = self.run_once(str(self.outbox))
        copy_path = self.outbox / "156784297.json"
        self.assertEqual(copy_path.read_bytes(), self.attachments[0])
        self.assertEqual(os.stat(copy_path).st_mode & 0o077, 0)
        self.assertEqual(result["private_review_copies"], ["korea-policy:156784297"])
        self.assertEqual(result["status"], "OWNER_PRIVATE_DRAFTS_DELIVERED")

    def test_copy_failure_keeps_receipt_and_is_reported(self):
        (self.outbox / "156784297.json").write_bytes(b"occupied")
        os.chmod(self.outbox / "156784297.json", 0o600)
        result = self.run_once(str(self.outbox))
        self.assertEqual(result["private_review_copy_failed"], ["korea-policy:156784297"])
        self.assertEqual(len(json.loads(self.ledger.read_text())["delivered"]), 1)
        self.assertEqual((self.outbox / "156784297.json").read_bytes(), b"occupied")

    def test_unsafe_outbox_holds_before_any_model_call(self):
        loose = Path(self.temp.name) / "loose"
        loose.mkdir()
        os.chmod(loose, 0o755)
        for bad in (str(loose), "relative/path", str(ROOT), str(ROOT / "output"),
                    str(Path(self.temp.name) / "missing")):
            with self.subTest(bad=bad):
                with patch.object(send, "draft", side_effect=AssertionError("spend")):
                    with self.assertRaisesRegex(KoreaEnglishHold, "review_outbox_invalid"):
                        send.run(ledger=self.ledger, client=object(), sender="a@b.c",
                                 recipient="d@e.f", password="x", outbox=bad)

    def test_ledger_rows_keep_their_exact_shape(self):
        self.run_once(str(self.outbox))
        row = json.loads(self.ledger.read_text())["delivered"][0]
        self.assertEqual(set(row), {"source_identity", "source_sha256",
                                    "draft_sha256", "model_id", "delivered_at_utc"})


class WorkflowWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wf = HANDOFF.read_text(encoding="utf-8")

    def section(self, first, last):
        a = self.wf.index(first)
        return self.wf[a:self.wf.index(last, a + len(first))]

    def test_reviewer_copy_requires_founder_variable_and_secret(self):
        prep = self.section("      - name: Prepare optional private reviewer copy",
                            "      - name: Generate bounded English and analytical drafts")
        self.assertIn("vars.IPR_KOREA_DRAFT_REVIEW_REPO", prep)
        self.assertIn("secrets.IPR_KOREA_DRAFT_REVIEW_WRITE_TOKEN", prep)
        self.assertIn('echo "enabled=false"', prep)
        self.assertIn("indopacificrecord|china-mil-watch", prep)
        self.assertIn("--jq '.private'", prep)
        self.assertIn("ipr-source-evidence-private", prep)
        self.assertIn('mkdir -m 700 "$outbox"', prep)
        self.assertNotIn("ANTHROPIC_API_KEY", prep)

    def test_draft_step_only_receives_the_outbox_path(self):
        draft = self.section("      - name: Generate bounded English and analytical drafts",
                             "      - name: Commit only source SHA-delivery receipts")
        self.assertIn("IPR_KOREA_DRAFT_REVIEW_OUTBOX: ${{ steps.review_outbox.outputs.path }}",
                      draft)
        self.assertNotIn("IPR_KOREA_DRAFT_REVIEW_WRITE_TOKEN", draft)

    def test_delivery_runs_after_receipt_and_stages_only_draft_copies(self):
        receipt = self.wf.index("      - name: Commit only source SHA-delivery receipts")
        deliver = self.wf.index("      - name: Deliver ledger-verified draft copies")
        self.assertLess(receipt, deliver)
        step = self.wf[deliver:]
        self.assertIn("steps.review_outbox.outputs.enabled == 'true'", step)
        # Never deliver unless the receipt commit step itself succeeded.
        self.assertIn("id: receipts", self.wf[receipt:deliver])
        self.assertIn("steps.receipts.outcome == 'success'", step)
        # The token for the API privacy check is scoped to this step only.
        self.assertIn("GH_TOKEN: ${{ secrets.IPR_KOREA_DRAFT_REVIEW_WRITE_TOKEN }}", step)
        self.assertEqual(self.wf.count("GH_TOKEN: ${{ secrets.IPR_KOREA_DRAFT_REVIEW_WRITE_TOKEN }}"), 1)
        self.assertIn("python -m scripts.korea_english_review_delegation deposit", step)
        self.assertIn('git -C "$review" add -- korea-english-drafts', step)
        self.assertIn("^korea-english-drafts/[0-9]{9}\\.json$", step)
        self.assertIn('echo "::add-mask::$basic"', step)
        self.assertNotIn("--force", step)
        self.assertNotIn("git add -A", step)
        self.assertNotIn("rebase", step)

    def test_pr_contracts_run_this_module(self):
        self.assertIn("tests.test_korea_english_review_delegation", self.wf)
        release = (ROOT / ".github/workflows/korea_reviewed_english_release.yml"
                   ).read_text(encoding="utf-8")
        self.assertIn("tests.test_korea_english_review_delegation", release)
        self.assertIn("config/korea_english_review_delegation.json", release)
        # Publication stays an owner-dispatched action whatever the delegation.
        self.assertIn("github.actor == 'VSSpowerlifting'", release)


if __name__ == "__main__":
    unittest.main()
