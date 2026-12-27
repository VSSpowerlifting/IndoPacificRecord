# Japan Coast Guard — shadow qualification evidence status

> **Tooling retired (6 December 2026, #1185).** `scripts/jcg_shadow_qualification_status.py` and its tests were removed in the engineering simplification: no workflow or runtime module called it. Commands below are historical; recover the tool from Git history (present at `5a317554d1`) if it is needed again.

**Purpose:** a repeatable, read-only progress report showing which UTC days were actually collected, which collection attempts failed, and whether Day +7 / +14 / +30 checkpoints are **due**. It never decides whether Japan can become a production or weekly AI-writer desk.

## Evidence, not elapsed-time promotion

JCG's first persistent shadow state was created by [run 37828199188](https://github.com/VSSpowerlifting/China-Mil-Watch/actions/runs/37828199188) with original state commit `81558026117067cbcf54bd7a7859a2d9db168a0c`, containing three English HTML-body records and a genuine October 8, 2026 Day 0 ledger. The source remains Japan **Coast Guard**, not Japan MOD, and excludes attached PDFs.

The status tool reads the **actual pinned shadow state tree**, validates the Day 0 clock and run ID, checks SHA-256 continuity between successive ledger database states, verifies that every referenced publisher HTTP capture still hashes to its recorded digest, and confirms the final database matches the last ledger. It then calculates a per-date table for every UTC day from the true Day 0 through the explicit cutoff.

It **does not infer collecting days from article publication dates** and never treats a review, parser test, historical upload or GitHub Actions success alone as a collecting-day ledger. A legitimate original listing with zero new publications can count if collection actually completed healthily with no failed source access. Multiple attempts for a single logical day and failed requests remain anomalies requiring documented disposition even if a later replay succeeds.

The contemplated two-release September historical backfill in [PR #230](https://github.com/VSSpowerlifting/China-Mil-Watch/pull/230) would be marked `operation=jcg_2026_09_historical_backfill`, `counts_as_qualifying_shadow_day=false`, and `shadow_day=null`: these entries are counted as **historical content imports**, not as new collection days. Any attempt to relabel a backfill as a collecting day or break the state-hash chain causes the report to refuse the snapshot.

## Outputs and use

The tool is `scripts/jcg_shadow_qualification_status.py`; its acceptance test is `tests/test_jcg_shadow_qualification_status.py` (Day 0 snapshot), run by the shared PR offline checks. The separate Actions report workflow was retired on 2026-12-06 (#1178). To report on demand, check out an **exact** `shadow/japan-jcg` commit and run locally:

```bash
git clone --single-branch --branch shadow/japan-jcg <repo> /tmp/jcg-state
git -C /tmp/jcg-state merge-base --is-ancestor <SHA> shadow/japan-jcg && git -C /tmp/jcg-state checkout --detach <SHA>
python -m scripts.jcg_shadow_qualification_status --state-dir /tmp/jcg-state/state \
  --state-commit <SHA> --as-of YYYY-MM-DD --output jcg-qualification-metadata.json
```

The output is **metadata JSON** only (never original HTML/PDFs, extracted article text, SQLite database or captures).

The report includes:

- frozen state commit, original day-zero run and database digest;
- total stored records and ledger entries;
- true successful collecting days, first-gap consecutive streak, missing/unhealthy days, historical content-import runs and unresolved anomalies;
- Day +7, +14 and +30 checkpoint dates and machine-only verdicts: `not_due`, `evidence_gaps_or_anomalies_require_disposition`, or `human_checkpoint_required_not_approved`.

No value in the machine output can sign off content rights or editorial review. All fields for `human_checkpoint_reviews_completed`, `source_rights_human_review_completed`, `source_pdf_completeness_human_review_completed`, `owner_promotion_authorized`, `production_eligible` and `weekly_writer_eligible` remain **false**.

## Cautions

A gap is a gap. Do not change an older immutable ledger or invent a successful historical collecting day to make a checkpoint green. Scheduling requires the separate owner-controlled `JCG_SHADOW_DAILY_ENABLED=true` repository variable; installing this workflow does not set it.

**9 November founder supersession:** The source-version/identity review and actual recurring acceptance evidence remain essential; historical Day +7/+14/+30 packets and 30-day clocks are **not** mandatory new launch waits under the shared desk acceptance standard. JCG HTML is now an independently eligible **text-only** original under standing PDL qualification. A companion PDF comparison is optional coverage evidence, **not** a prerequisite for the HTML record. This status utility preserves historical observations and holds honestly; it is not an activation or public-release authority.
