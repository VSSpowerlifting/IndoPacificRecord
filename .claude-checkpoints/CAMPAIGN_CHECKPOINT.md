# IPR campaign checkpoint — 6 Dec 2026 ~01:10 UTC

This is session continuity, not a status record. Recheck live state before acting.

## Merged on 5 Dec
- **Public:** #1152, #1153, #1154, #1155, #1156, #1159 (PLA Daily pagination), #1158 (governance: 5 Dec directive), #1164 (D4 packet).
- **Private:** #61, #62 (Global Times gate retry, ed1320f078).

## Batch 1 merged at exact heads (~23:42 UTC, no Vietnam collector run active)
- #1157 929c1a9041, #1160 2c142f2474, #1151 570611c96b, #1130 ba0e0b55a4, #1162 5ec83c3abd, #1161 b2ce2b2717, #1163 c9cd3732b3, #1165 97f2e6b094.
- Full suite on combined tree: 31 failed / 66 errors, identical IDs on main (none new).

## Operations done
- 23:44 UTC: private variable `KR_DAPA_DAILY_ENABLED=true` (DAPA stage 1: private model processing only; main policy has explanation=false, unattended=false).

## Observed, not acted on
- Korea MND private custody 23:28Z failed ("MND source collection failed"); prior 4 runs succeeded. Evidentiary; do not rerun. Watch the next scheduled run.
- Vietnam collector cron 18:17 UTC; today's scheduled run had not fired by 23:45 (GitHub delays of up to ~8 h seen). Check before merging Vietnam-path PRs. Watchdog still red (VPCP latest mature 12-04 failed) until collection resumes.

## Batch 3 merged (6 Dec ~01:05 UTC; independent reviews all "merge", none blocking)
- private #63 ca20c77f04 → public #1169 c6cdb85fc7 (spend aggregates; ledger spend/aggregates.json on state/shared-daily; Vietnam and public daily_update are report-only).
- #1168 deded2dbb3 (Vietnam QA rubric + MPS prompts + bounded repair path; RELEASED unchanged = {1791960707}). Private pin tests pass against public main 04903b073a (16 OK).
- #1166 04903b073a (Korea delegation; allowlist empty; merge triggers one paid owner-draft run).
- Reviewer nonblocking notes: invalid ledger/config would refuse baseline runs too; cancel/timeout loses an uncommitted reservation (≤$0.35/leg); "2 repair attempts" = persisted attempts, so reconcile any failed dispatch before another; stricter VN QA adds ~$0.06/day/family second-pass cost and may hold more VPCP records; Korea deliver step not gated on receipt success; deposit CLI checks privacy by name only.
- Vietnam $3.00 one-time: no Vietnam dispatches since 5 Dec, so $0 used before the repair dispatch.

## Vietnam
- 6 Dec 00:12Z scheduled collection SUCCEEDED (first on fixed code): MPS success, VPCP new=2 for 2026-12-05.
- 6 Dec 00:58Z repair dispatch = private run 47590586391 (`action=daily-bridge`, attempt 1). Do not merge Vietnam-path PRs while it runs. Read outcome codes/hashes only; reconcile cost vs $3.00 before any second dispatch.

## Since batch 3
- #1166 owner-draft push run 47590373251 succeeded: 2 drafts sent to owner, rest deferred by per-run budget; receipt commit 737be06c9d on main.
- JCG private collector 00:58Z succeeded (recurrence); its shared Daily 47590732537 running.
- Batch 4 delegated to an implementer (branch claude/batch4-hardening, one draft PR): resume() preserves attempts; grants config int validation; Korea reviewer-copy step gated on receipts; deposit CLI API privacy check + evidence-repo denylist; mindef_backlog operator-note wording. Retiring dated workflows deferred.

## Since batch 4 (6 Dec ~01:30Z)
- #1170 merged a13f69fafd.
- **Vietnam repair attempt 1** (private run 47590586391), about $0.037 of $3.00:
  - 1791803388 screened_out: repair ended, stays withheld.
  - 1791881212 held_retryable (InvalidModelResponse at second pass).
  - All four MPS second passes failed at 300 tokens; three new MPS records held at attempts=1.
  - The handoff carried only 1791960707.
- **#1171** (MPS second-pass 800 tokens; VPCP stays 300; log-safe detail; a verdict ends the repair): head 76d4468c8c, marked ready, CI running. Local: 551 Vietnam tests and 66 private tests OK.
  - After merge: one daily-bridge dispatch for 1791881212's last attempt.
- **REGRESSION:** private #63's allocation check (`printf '' | grep`) refused every scheduled shared Daily (JCG run 47590732537: spend_allocation_invalid).
  - Fix in private #64 (bash `[[ =~ ]]` plus an executed test; 285 private tests OK). Merge when CI is green.
  - JCG item waits for the next schedule. No ledger entry was ever written.
- Korea MND 23:28Z collect failed (exit 1, no reason code in the attempt artifact). Previous four runs succeeded; watch the next schedule.
- Founder packet draft: scratchpad founder_packet_residual.md. The Vietnam line is filled; post after #1171 and #64 merge.

## DAPA
- #1167 (stage 2) draft, head 0e4c0a370a (registry test fixed). Hold until first stage-1 output reviewed.

## Next
- **DAPA:** review the first private stage-1 output (next DAPA collector schedule → shared Daily). Stages 2 and 3 go in separate PRs.
- **Vietnam repair:** one daily-bridge dispatch (attempt 1); read ledger repair_attempts; second dispatch only for a failed identity after reconciling receipts.
- **Operational verification:**
  - Singapore v10 first Record;
  - USCC R1 grants;
  - Vietnam scheduled collection and the 1791960707 bridge;
  - JCG recurrence;
  - Global Times recurrence after #62;
  - USCC/Treasury metadata after #1153 (next Daily).
- **Batch 4:** remove the `processing_state.resume()` attempt zeroing (after #1162). Retire redundant dated workflows.

## Reserved for the founder (single packet; post on #673)
- NSC publisher allowance;
- D7 destructive removal of the 2,115 restricted bodies from DB/history;
- CMO body rights;
- USCC template widening;
- the two withheld MPS projections;
- D4 review of the 26 Korea drafts; reviewer allowlist and sufficiency (config/korea_english_review_delegation.json sits in an engineering-mergeable path: founder-only by policy); private review repo and token;
- correcting public relevance reasoning of mps-vi:1791960707 (diacritics) and vpcp-vi:220065 (run id); re-review of 8 MPS projections that never had a second pass;
- D5(a)–(c) Japan MOD attestation, attesters, MSIP allowlist and spend line;
- optional zero-data-retention agreement;
- Global Times cutover in-flight guard narrowing (engineering may decide; noted).
