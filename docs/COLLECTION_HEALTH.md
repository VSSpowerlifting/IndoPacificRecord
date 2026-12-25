# Collection health

## The problem this addresses

A green run was evidence of nothing. Five scheduled runs a day report success by
design (one real, four scheduling-guard no-ops), and the aggregate `scrape_runs`
row could not distinguish "MOD China published nothing" from "MOD China could
not be reached". PLA Daily supplies ~87% of the corpus, so the totals never
moved when a smaller source died — MOD China was silent from 2026-07-10 for four
weeks without a single failed run.

## Reports

One module decides whether a source is healthy: `scripts/check_source_liveness.py`.
The daily alarm, the weekend check, and the editor's page all read its verdict, so
they cannot disagree.

```bash
python3 scripts/check_source_liveness.py
python3 scripts/editor_daily_page.py --out page.md
```

The first command prints a verdict for each source. The second writes the same
verdicts, the last finished update, and what reached the public site as one page for
a reader who does not use Git or Actions. Neither calls a model. The page reads the
public site over HTTPS and is never committed or written to `output/`.

The page judges the newest New York date whose update should be complete: before
8 a.m. that is the day before. It says that the day before the judged one did not
run only when stored runs show none for it. It also counts the Korea MND originals
waiting for release, by the Daily's own rule, whether or not a warning exists.
It does not say which items are new. A waiting item carries the stored date of the
last new item, or of the oldest original waiting, when one is held. The first moves
when a new item arrives, so it does not show whether the problem was already sent.

For the Korea originals it reads the completed runs of their publishing workflow on
`main`, and the latest failed run's own warning. A changed licence page is an item
for the owner today. After two or more failed runs in a row, one item waits for
repair: for the owner if the latest run could not read a licence page, and for the
engineer otherwise. One failed run is only a sentence on the page. Evidence that
cannot be read is reported as unread, and the page does not then say that there is
nothing to send.

A green Daily run is not evidence of a collection. Most scheduled runs stop at the
once-a-day guard and still succeed. The run marker,
`.github/state/last_daily_run_date.txt`, is written only when a whole update has
finished.

## Definitions

**Discovered** — candidate references the listing produced.
**Fetched** — references retrieved successfully.
**Extracted** — captures the parser turned into documents.
**Duplicates** — extracted documents already stored (URL or content hash).
**New** — documents stored for the first time this run.
**Relevance rejected** — stored but failed the keyword gate.

**Silence** is measured against the source's own `silence_threshold_days`, taken
from the manifest and measured from the source's own listings — never from our
collection, which is the thing under test.

A source that passes its own threshold is reported. Investigate it; do not assume
that the publisher stopped.

**Not implemented** is not silence and not failure. It means a configured source
has no working collection path. It never degrades a run and is never hidden.

## Per-source results

`source_run_results`, one row per (run, source), written by
`storage.db.record_source_run_result()`. `is_failure` is stored rather than
derived so a later change to the status vocabulary cannot retroactively rewrite
what an old run reported.

Rows cascade when their run is deleted. Articles deliberately do **not** cascade:
a run holding published articles cannot be deleted at all, because article ids
are live `output/article/<id>.html` URLs.

**Reconciliation.** `scripts/reconcile_db.py` merges these rows from both
sides. Local rows whose run was renumbered follow the remap; the natural key is
`(scrape_run_id, source_slug)` after remapping, and on a true conflict the
published/origin row wins. Source identity is the **slug**, which is stored
directly — numeric `sources.id` values are never compared across two
independently evolved databases.

A row whose run lineage cannot be proven **aborts the merge**. It is never
dropped, and never attached to a run that merely shares its numeric id. The
merged table is then compared against an exactly computed expected map, so a
missing, extra or altered observation fails rather than passing unnoticed. Gates
also fail if the table is absent — a missing table is never treated as an empty
one.

**Limitation.** History starts at the first run after migration 0004 — the
report says so rather than implying a longer record than exists.

## Reading a degraded run

`degraded` now has two independent causes:

1. **Analysis** — an account-level API block mid-run (the existing 2026-08-09
   behaviour, unchanged).
2. **Collection** — at least one collectible source failed.

Both write `scrape_runs.status = 'degraded'`; the per-source rows and the run's
`errors` say which. A run that collected nothing at all from every collectible
source is `failed`, not `degraded`.

## Failure classes in the liveness gate (2026-12-01)

`scripts/check_source_liveness.py` separates verified upstream silence from
failures in IPR's own collection, processing and publication. A settled private
bridge (`settled`, `duplicate`) is not proof of silence, and a verdict that was
not refined keeps exactly the wording it had before this change.

The first matching rule decides the verdict:

1. **Broken, `INERT` and `PAUSED`** keep their existing verdicts. Acceptances
   never reach these sources.
2. **Failed latest run.** The verdict is `UNHEALTHY[collection]`, `[processing]`
   or `[publication]`, depending on the first fixed clause of the run's detail.
   Examples: `collection <code> (run R, target D)` and `collector exited` are
   collection; `Vietnam bridge: bridge_failed` is processing; a missing or stale
   signed handoff is publication. A detail that matches none of these stays a
   plain `UNHEALTHY`.
3. **`ACCEPTED_ACCESS_GAP`** is a GitHub notice, and the gate still passes. It
   requires all of the following:
   - an entry in `config/source_health_acceptances.json` (schema
     `ipr-source-health-acceptances/1`) that names this source and this status;
   - an attested clause `collection <same status> (run R, target D)` from the
     attempt ledger;
   - a last healthy run dated before the acceptance's `accepted_on`, so the
     acceptance covers only the gap that was open when it was decided. If the
     source recovers after that date and later fails again, the new gap needs
     a new decision. A source with no recorded healthy run is never accepted;
   - a Daily run within the liveness threshold;
   - a target date no earlier than the collector's expected slot (its cron,
     minus the grace window).

   If any of these fails, the verdict stays `UNHEALTHY[collection]` and gives
   the reason, for example `acceptance not applied: attempt target 2026-11-29
   before expected slot 2026-11-30`. A file that is missing or malformed
   accepts nothing, and the gate prints a `Note:` line.

   The only acceptance today is the founder's 1 December decision on the NSC
   access gap, which allows no bypass of publisher controls.
4. **`QUIET_VERIFIED`** is a notice. It requires a fresh, healthy latest run
   whose detail carries exactly one
   `listing: newest D, coverage complete (run R, target D)` token, and no held,
   screened or published-but-undelivered items. D must also be older than the
   threshold and no newer than IPR's newest delivered item, which is the
   source's `last_seen` article date.

   No signer emits this token yet, so this state cannot occur until a reviewed
   collector change adds it.
5. **Upstream active, undelivered.** This applies to a fresh, healthy latest run
   on a stale source:
   - private-bridge `held_*` or `screened_out` counts above zero produce
     `UNHEALTHY[processing]`;
   - `N published not delivered` produces `UNHEALTHY[publication]`. The
     pipeline writes this when the bridge published more records than crossed
     the signed envelope. Items the owner withholds are counted apart as
     `N owner_withheld`; they are shown and never raise an alarm. Rows stored
     before 24 December 2026 carry the older wording
     `(owner-withheld or deferred)`, which cannot tell the two apart.
6. **`HEALTHY`** and every other verdict are unchanged.

### Failures the freshness rule could not see (2026-12-24)

- **Delivery is dated by everything a source releases:** articles, document
  versions, official links and machine explanations, not articles alone.
- **Three daily runs in a row that failed** make a governed source `UNHEALTHY`
  at once. So do three in a row that left finished items undelivered.
- **A refused read of the private repository**
  (`private_repository_unreadable`: GitHub turned the read down, or sent an
  unusable answer) on the latest run is `UNHEALTHY[publication]` at once, even
  after a good run the same day: an expired credential does not recover by
  waiting. When GitHub never answered (a 5xx, a rate limit, a timeout or no
  connection, after the retries) the code is `private_repository_unanswered`
  instead, and it follows the three-failed-days rule.
- **A replayed capture has an age.** When a run detail names its capture day
  (`capture as of D`), a capture older than 3 days is `UNHEALTHY[collection]`.
  BIS has no governed run, so its stored observations get a line of their own
  with a limit of 7 days; an empty table is unhealthy too.
- **DAPA's official links are judged by their newest release.** They have no
  source row and no governed run, and a stopped collector sends nothing, so a
  newest release more than 10 days old is `UNHEALTHY`.
- **Links do not stand for explanations.** A source whose newest article or
  document version is past its threshold, with `held_*` items reported by any
  run since, is `UNHEALTHY[processing]` while its official links stay current.
  `owner_withheld` items are not held items.
- **Links cannot stand in for ever.** A source that has had an article, whose
  links are current but whose newest article or document version is older than
  three times its silence limit (21 days for most), is
  `UNHEALTHY[processing]`, whatever its runs report. A source with an accepted
  access gap on file is left out.
- **Shared-Daily families** write no articles, so their held items are read from
  `signed_held`. A family is `UNHEALTHY[processing]` when that count is higher
  than it was at its last admitted record and no record has been admitted for
  longer than its silence limit. New links are not records. A run that admits a
  link with its explanation says so (`official_links: N new, N explained`).
- **What cannot be read is not health.** A latest healthy run that says
  `capture date unknown`, `not_retrieved: unknown`, names a capture day that is
  invalid or after the run, or says `dispositions_invalid` or
  `dispositions_missing`, is `UNHEALTHY`. A stored row that says nothing about
  them, as every older row does, is not judged.
- **Korea originals waiting for release** are counted
  (`originals_waiting: N, oldest waiting since D`) and become
  `UNHEALTHY[publication]` once the oldest has waited more than 7 days, even
  while the ministry's links arrive daily. An original that a later release went
  past is held upstream: it is counted and not dated.

**Still not detected, or reported when nothing is wrong:**

- A later Korean release takes the date off every older original still waiting.
  Those are counted in the line and never alarm, so they need a periodic look.
- A Korean original held one by one for a good reason, with nothing newer
  released, keeps the source red until a newer release.
- A shared-Daily family with no held growth is not judged on how long ago its
  last record was. Held items that were already there at the last record, or a
  record whose run stored no count, are compared from the next count stored.
- Rows stored before 24 December 2026 do not say `explained`, so a run whose
  only records explain links new in that run reads as links only.

Only `UNHEALTHY` fails the gate. The step summary counts the unhealthy sources
in each failure class.

### Scraped sources: an outage that lasts (2026-12-19)

The rules above refine governed sources. A source IPR reads directly was judged
only by its newest article, so a refused site looked healthy until its threshold
and one dead section looked healthy for ever. Its runs now count too:

- every run failed on three daily runs in a row: `UNHEALTHY[collection]`;
- the same listing page was unread on three daily runs in a row:
  `UNHEALTHY[partial_listing]`, and the page address is given.

One run that reads the page settles that day. Skipped runs count for nothing. An
unread article page does not turn the gate red while anything else the source
lists, new or stored, can still be read. A quiet source whose listing was read
stays healthy. The weekend report uses the same findings, and the
Daily's "Source health alert" job names the unhealthy sources.

## What is still missing

- No coverage-completeness metric. `coverage_metrics` is Phase 3.
- No alerting of its own. The report is pull-only; the `check_source_liveness.py`
  health gate is the notifying mechanism.
- No per-desk or per-source collection budget. Not needed with one desk;
  required before a second is activated, so one high-volume country cannot
  consume the run.
