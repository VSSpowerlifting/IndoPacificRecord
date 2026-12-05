# IPR campaign checkpoint — 5 Dec 2026 ~23:50 UTC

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

## Next
- **DAPA:** review the first private stage-1 output (next DAPA collector schedule → shared Daily). Stages 2 and 3 go in separate PRs.
- **Batch 3 workflow (wf_cdd77cef-9f9), three items:**
  - spend aggregates enforcement;
  - Vietnam held projections 1791803388/1791881212 (diagnose and repair only; no release);
  - Korea backlog delegation.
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
- D4 review of the 24 Korea drafts and the reviewer allowlist;
- D5(a)–(c) Japan MOD attestation, attesters, MSIP allowlist and spend line;
- optional zero-data-retention agreement;
- Global Times cutover in-flight guard narrowing (engineering may decide; noted).
