# Korea authenticated prospective seven: action-plus-ledger candidate, no release

> Note (1 December 2026): the manual census workflow described below, `korea_authenticated_actions_census.yml`, was removed as obsolete; the evaluator and the runner script remain.

October 15, 2026. The fixed October 7–13 Day-7 checkpoint historically failed because Korea's October 12 scheduled collection failed. Manual recovery and later lookback are not successful scheduled attempts and cannot rewrite it.

## Separate prospective evidence test

The existing Korea ledger watchdog reports only a rolling ledger-based observation. The existing authenticated manual GitHub Actions census checks all available run attempts and the pinned Korea ledgers but understandably retains a global historical hold after October 12. The new evaluator in scripts/korea_authenticated_prospective_seven.py answers a different question: have the latest seven *matured* logical scheduled dates all acquired independently matched successful first-attempt Actions runs and preserved healthy Korea ledgers?

It computes a 17:47 UTC daily schedule with six-hour grace. For every day it requires exactly one scheduled, completed and successful **first attempt** on the correct workflow and main branch, with only the matching Korea evidence artifact, plus a separately preserved original Korea ledger for the matching run ID, scheduled provenance, matching logical date and healthy success. It refuses a date with missing/failed Actions, reruns, duplicate attempts, manual recovery, missing/incorrect ledger, foreign desk, improper provenance or incorrect artifact. An unclassified scheduled attempt in the combined Indonesia/Korea workflow also blocks either plausible nominal date until the attempt's desk is established; an explicitly identified Indonesia artifact does not contaminate Korea's result. It never fetches a government publisher or content body.

The existing manual read-only authenticated census now calls this pure evaluator with the **same authenticated full GitHub API run and artifact pages** and the identical source-pinned Korea ledgers it already examines. It returns a distinct prospective_seven_slot_observation alongside its unchanged historical attempt census. The operator stdout prints a candidate boolean and hold dates with the October 12 failure reminder, not source contents or personal details. The census workflow was manual-only with actions:read and sparse ledger access; no collector or Sunday work was scheduled by this change. (The manual census workflow was removed on 1 December 2026 as obsolete; the evaluator and the runner script remain.)

## Meaning and limits

The next possible prospective sequence is October 13–19, 2026, *if* all seven scheduled first attempts truly succeed and are corroborated by the GitHub API and original ledgers. The October 19 slot matures at 23:47 UTC, six hours after nominal cron, so no earlier claim is allowed. The historical October 12 failure stays failed no matter what.

Even a positive prospective seven-day candidate is **not** permission to promote the desk, publish an original source, upload HWPX/embedded media, send a model prompt, email the editor or bypass named Korean-language and rights review. Provider retention completeness, captured byte integrity, publisher completeness, actual independent private backup and human signoff remain separate gates.

## Verification

A focused PR-only CI uses synthetic GitHub Actions and ledger objects to test the new clean window with an older failure, current Oct 14 two-day streak, the grace boundary, manual backfill, reruns, duplicates, wrong target date, missing original ledger, failed status, extra artifacts and changed Day 0. Full exact-head repository offline CI remains required. Neither test accesses real publisher data, archival bodies, private vault credentials, paid models, SMTP or website publication.

This is engineering readiness evidence, not production admission. Korea issue #221 and private custody issue #520 remain open.
