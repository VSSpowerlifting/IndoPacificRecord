"""Fail-closed contracts for recovery after a partially failed Korea source release.

GitHub can mark a standing-original run failed after source and Pages commits
if only its last public HTTPS readback is temporarily stale. That upstream
failure must not permanently strand an editor handoff, but a failure also
cannot itself authorize drafting: verify real source-to-main-to-Pages-to-HTTPS
parity independently before any model request or email.
"""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/korea_english_owner_draft_handoff.yml"


class KoreaPrivateDraftRecoveryContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = WORKFLOW.read_text(encoding="utf-8")

    def section(self, first, last):
        self.assertEqual(self.workflow.count(first), 1)
        a = self.workflow.index(first)
        b = self.workflow.index(last, a + len(first))
        self.assertLess(a, b)
        return self.workflow[a:b]

    def test_failed_source_workflow_can_reach_guard_but_not_untrusted_branches(self):
        expression = self.section(
            "  send-unreviewed-korea-drafts-to-owner:\n",
            "    runs-on: ubuntu-24.04\n",
        )
        self.assertIn("github.event_name != 'pull_request'", expression)
        self.assertIn("github.event.workflow_run.head_branch == 'main'", expression)
        self.assertIn("github.event.workflow_run.conclusion == 'success'", expression)
        self.assertIn("github.event.workflow_run.conclusion == 'failure'", expression)
        self.assertNotIn("conclusion == 'cancelled'", expression)
        # D4: the automatic triggers are retired; only manual dispatch and
        # the PR contracts can start this workflow.
        triggers = self.workflow[self.workflow.index("on:\n"):
                                 self.workflow.index("permissions:")]
        self.assertIn("  workflow_dispatch:", triggers)
        for retired in ("  schedule:", "  workflow_run:", "  push:"):
            self.assertNotIn(retired, triggers)

    def test_independent_public_readback_is_before_every_draft_and_email(self):
        pending = self.workflow.index("- name: Select published originals")
        pages = self.workflow.index("- name: Read existing Pages branch")
        verify = self.workflow.index("- name: Independently prove source and desk")
        draft = self.workflow.index("- name: Generate bounded English and analytical drafts")
        self.assertLess(pending, pages)
        self.assertLess(pages, verify)
        self.assertLess(verify, draft)

        gate = self.section(
            "      - name: Independently prove source and desk are live over exact HTTPS\n",
            "      - name: Generate bounded English and analytical drafts and send to owner only\n",
        )
        self.assertIn("id: public_readback", gate)
        self.assertIn("if: steps.pending.outputs.has_pending == 'true'", gate)
        self.assertIn("python -m scripts.verify_korea_original_deployed_readback", gate)
        self.assertIn("--main-checkout .", gate)
        self.assertIn("--pages-checkout", gate)
        self.assertIn("--require-https-readback --attempts 8", gate)
        self.assertIn("git diff --exit-code -- pla_watch.db output/", gate)
        self.assertNotIn("send_korea_english_owner_drafts", gate)
        self.assertNotIn("ANTHROPIC_API_KEY", gate)
        self.assertNotIn("SMTP", gate)

    def test_no_pending_or_failed_https_can_invoke_model(self):
        generate = self.section(
            "      - name: Generate bounded English and analytical drafts and send to owner only\n",
            "      - name: Commit only source SHA-delivery receipts, never model content\n",
        )
        self.assertIn("steps.pending.outputs.has_pending == 'true'", generate)
        self.assertIn("steps.public_readback.outcome == 'success'", generate)
        self.assertIn("steps.credentials.outputs.ready == 'true'", generate)
        self.assertIn("id: draft", generate)
        self.assertIn("--send-owner-only-unreviewed", generate)

    def test_queue_selection_checks_publication_and_dedupes_first(self):
        section = self.section(
            "      - name: Select published originals without delivered/reviewed English\n",
            "      - name: Read existing Pages branch without publish credentials\n",
        )
        self.assertIn("from scripts.send_korea_english_owner_drafts import pending_with_budget_holds", section)
        self.assertIn("selected, _, held = pending_with_budget_holds()", section)
        self.assertIn("Korea source-budget holds (no model calls):", section)
        self.assertIn('out.write("has_pending="', section)
        self.assertNotIn("source_identity", section)
        self.assertNotIn("text_original", section)

    def test_failed_draft_receipts_still_persist_but_html_never_staged(self):
        receipt = self.section(
            "      - name: Commit only source SHA-delivery receipts, never model content\n",
            "      - name: Preserve failed private-draft status after receipt persistence\n",
        )
        self.assertIn("steps.draft.outcome != 'skipped'", receipt)
        self.assertIn("git add -- research/korea_english_draft_handoff_receipts.json", receipt)
        self.assertNotIn("git add -A", receipt)
        self.assertNotIn("git add -- output/", receipt)
        self.assertIn("git diff --exit-code -- pla_watch.db output/", receipt)

    def test_focused_ci_runs_source_https_and_recovery_contracts(self):
        run = self.section(
            "      - name: Prove no-repeat private owner-email delivery and unreviewed-only drafts\n",
            "  send-unreviewed-korea-drafts-to-owner:\n",
        )
        self.assertIn("tests.test_korea_original_deployed_readback", run)
        self.assertIn("tests.test_korea_owner_handoff_recovery_contract", run)

    def test_receipt_survives_unrelated_main_advance_but_never_overwrites_ledger(self):
        # A delivered owner email must not lose its receipt because an
        # unrelated commit landed on main mid-run (the next run would resend
        # and re-spend). Replay is allowed only for a single receipt-only
        # commit, only when the ledger is unchanged since the run's start
        # HEAD, with bounded retries and never a force push.
        receipt = self.section(
            "      - name: Commit only source SHA-delivery receipts, never model content\n",
            "      - name: Preserve failed private-draft status after receipt persistence\n",
        )
        start = receipt.index('before="$(git rev-parse HEAD)"')
        commit = receipt.index('git commit -m "Korea: record private English draft owner-delivery SHA only"')
        loop = receipt.index("for attempt in 1 2 3; do")
        fetch = receipt.index("git fetch origin main", loop)
        ancestor = receipt.index('git merge-base --is-ancestor "$before" origin/main')
        ledger = receipt.index(
            'git diff --quiet "$before" origin/main -- '
            "research/korea_english_draft_handoff_receipts.json"
        )
        clean = receipt.index("git diff --quiet || {")
        rebase = receipt.index("git rebase origin/main ||")
        one_commit = receipt.index('test "$(git rev-list --count origin/main..HEAD)" = "1"')
        only_file = receipt.index('test "$(git diff --name-only origin/main HEAD)" = "$receipts"')
        push = receipt.index("if git push origin HEAD:main; then")
        self.assertLess(start, commit)
        self.assertLess(commit, loop)
        for earlier, later in (
            (loop, fetch), (fetch, ancestor), (ancestor, ledger), (ledger, clean),
            (clean, rebase), (rebase, one_commit), (one_commit, only_file),
            (only_file, push),
        ):
            self.assertLess(earlier, later)
        self.assertIn("receipts=research/korea_english_draft_handoff_receipts.json", receipt)
        self.assertIn("::error::Main changed; refuse to replace another review receipt", receipt)
        self.assertIn("git rebase --abort", receipt)
        self.assertIn("::error::Receipt push failed after 3 bounded attempts", receipt)
        self.assertEqual(receipt.count("git push"), 1)
        for forbidden in (
            "--force", "push -f", "+HEAD", "git pull", "git add -A", "git add .",
            "-X theirs", "-X ours", "--autostash", "git reset", "git stash",
        ):
            self.assertNotIn(forbidden, receipt)
        # The post-push database and output immutability checks still close the step.
        self.assertGreater(
            receipt.index("git diff --exit-code -- pla_watch.db output/"),
            receipt.index("Receipt push failed after 3 bounded attempts"),
        )


if __name__ == "__main__":
    unittest.main()
