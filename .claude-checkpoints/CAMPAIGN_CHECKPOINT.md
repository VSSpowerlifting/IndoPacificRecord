# IPR campaign checkpoint — 5 Dec 2026 ~23:35 UTC

This is session continuity, not a status record. Recheck live state before acting.

## Merged on 5 Dec
- **Public:** #1152, #1153, #1154, #1155, #1156, #1159 (PLA Daily pagination), #1158 (governance: 5 Dec directive), #1164 (D4 packet).
- **Private:** #61, #62 (Global Times gate retry, ed1320f078).

## Ready to merge (all reviewed "merge"; trial-merged together on main)
- **Clean, with CI green:** #1130 (b6? see gh), #1151, #1157, #1160, #1161, #1162, #1163 and #1165 (D5 prep, head b6178563bc).
- **Private pin-closure test:** passes on the combined tree.
- **Full-suite comparison:** running (combo vs main) to separate pre-existing failures.
- **Merge order:** 1157, 1160, 1151, 1130, 1162, 1161, 1163, 1165.
- **Vietnam timing:** #1130, #1162 and #1163 touch Vietnam COLLECTOR_PATHS. Merge only while no `vietnam_private_first_collector.yml` run is queued or in progress.

## Next
- **DAPA stage 1:** after #1161 merges, set the private repo variable `KR_DAPA_DAILY_ENABLED=true`, then review the first private stage-1 output. Stages 2 and 3 go in separate PRs.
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
