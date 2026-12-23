# The database in Git: storage, merging and recovery

How the database is stored and merged, how CI keeps a damaged or older one from
reaching production, and how to go back to an earlier one.

## How it is stored

Programs read and write one SQLite file, `pla_watch.db`. Git does not track it.
Git tracks `corpus/`: consecutive 1 MiB slices of that file and a manifest with
the SHA-256 of each slice and of the whole (`core/corpus_store.py`). A commit
stores only the slices that changed, and no tracked file grows with the corpus.

`scripts/corpus_commit.py` is the only way in and out:

| Command | Use |
|---|---|
| `open` | Make `pla_watch.db` from this checkout. Python tools do this themselves; run it before using the file from a shell. |
| `pack` | Put changed rows into `corpus/`, then `git add -A corpus` and commit. Refuses the losses listed below. |
| `unchanged` | Fail if the file holds anything `corpus/` does not. |
| `diff A B` | Rows added, changed and removed between two commits. |
| `export REF FILE` | The database of any commit, including those before 24 December 2026. |

A checkout, pull or branch switch that brings another corpus is noticed the next
time the file is read. If the file holds rows that were never packed, reading
stops with an error; nothing is overwritten.

Commits from before 24 December 2026 track `pla_watch.db` itself, and Git
replaces an ignored file without asking when it visits one. The rows are kept in
Git's own folder and come back the next time the file is read on the commit they
belong to. Removing a worktree does delete unpacked rows: pack and commit first.

Never point `git diff`, `git status` or `git add` at `pla_watch.db`: Git ignores
it, so they always report no change. Use `unchanged`.

**Size.** Every pull request check warns when the corpus passes 70% of 512 MiB,
the largest size this path has been measured at, and fails above it. That number
is `LIMIT` in `core/corpus_store.py`; measure opening, merging and rendering at a
larger size before raising it.

**When both sides changed it**, a rebase or merge always stops on
`corpus/manifest.json`. Run `python scripts/corpus_commit.py resolve`, then
continue. This also works for a branch cut before 24 December 2026, whose
conflict is on `pla_watch.db`.

`resolve` compares every table and stops, naming the rows, if anything your side
changed would be missing. If both sides changed the same value it stops too: put
main's value on your side where main is right, or use `--keep-main` to take
main's for all of them. A Daily cannot ask, so it keeps main's value, lands
everything else and names each one in a warning on the run. A branch with several
database commits should be merged, not rebased: a rebase replays each commit, and
article numbers given out in the first can clash in the next.

## Going back to an earlier database

1. Find the commit: `git log --format='%h %ci %s' -- corpus`, and compare with
   `python scripts/corpus_commit.py diff <commit> origin/main`.
2. On a new branch from main, run `python scripts/corpus_commit.py restore <commit>`.
   It returns every existing row to that commit's version, and keeps the rows,
   attempts and retirements recorded since. It lists anything that would still be
   lost and stops there, unless `--decision` names the founder's decision. It
   also names every article whose values go back.
   `--exact` drops the later rows too. An exact copy from late October 2026 fails
   `verify`, because the text of 56 MINDEF rows did not match their hashes then.
3. Commit `corpus/` with the message line it prints, and open a normal pull
   request. Pause the Daily first if one is due before it merges: a run that
   started before a restore refuses to merge, and its database goes to a salvage
   branch.

**Undoing the change of 24 December itself.** While nothing writes to main, run
`corpus_commit.py export origin/main /tmp/pla_watch.db`, revert the merge commit,
copy that file over `pla_watch.db` and commit it with the revert. A Daily that
was running at either moment ends on neither form, so check first that none is
running or queued.

If GitHub's copy itself is gone, the private repository holds a daily copy; its
README has the steps.

## Reconciliation algorithm

Order matters; each step depends on the one before.

0. **Validate every input, read-only** (`validate_inputs()`). Base, origin and
   local must each pass `integrity_check`, have an empty `foreign_key_check`,
   carry the legacy tables, and — for any newer table they *do* have — carry the
   columns needed to read it. A legacy input missing newer tables or the
   migration ledger is valid; that is what step 2 exists for. Corruption or a
   dangling foreign key is not, and merging from it can only produce a wrong
   answer. Validation reads a scratch copy (including any `-wal`), so an input
   cannot be altered even by opening it.

1. **Copy origin to the output path.** Origin is authoritative for identity: its
   article ids are already live as `output/article/<id>.html`.
2. **Migrate the output** (`normalize_schema()`) before a single row is merged.
   The merge target is therefore always current.
3. **Merge scrape runs.** Runs present in local but not in the merge base are
   local-authored; origin may have independently reused those ids, so they are
   renumbered above origin's maximum. The remap is retained.
4. **Merge local-only articles**, matched by `url` (the table's UNIQUE key),
   never by id. Inserted with fresh ids; categories and `scrape_run_id` follow
   the remap.
5. **Backfill analysis onto shared rows** still undecided in origin. Gated on
   `passed_relevance`, not `analyzed_at`: a rejection is a decision that cost a
   paid call (DECISION_LOG 2026-08-04).
   A field group that only the local side changed on an article both sides hold
   is carried whole (`merge_edits()`). If both sides changed it, main's version
   is kept and the article is named in the log.
6. **Merge per-source results** (below).
7. **Run the gates.** Any failure means the merged database is not used.

### Why the schema is normalized first

Without step 2, a legacy origin blob produced a legacy merged database — no
`source_run_results`, no `schema_migrations`, and a `scrape_runs` CHECK that
rejects `'degraded'` — with every gate passing. Worse, a local run whose status
*was* `'degraded'` could not be inserted at all: the write raised and CI got a
raw conflict unattended.

Leaving this to `init_db()` on the next pipeline run is not sufficient. By then
the regressed file has been committed and pushed, and rows the merge dropped are
gone regardless of what a later migration rebuilds.

Migration failure aborts reconciliation. Base, origin and local are never
mutated — only the output copy is written.

### Source-run-result merge

- **Source identity is the slug.** `source_run_results.source_slug` is TEXT.
  Numeric `sources.id` values are never compared across two independently
  evolved databases, so no identity guessing is involved.
- **Run lineage must be proven, never inferred from a coincidence.** A local
  row's run qualifies only if it is local-authored and present in the step-3
  remap, or inherited from the merge base and still present. **Anything else
  aborts reconciliation.** It is emphatically not enough that a run with the
  same numeric id exists in the output: origin allocates ids independently, so a
  dangling local id can coincide with a real and entirely unrelated origin run.
  Attaching an observation there misfiles analytical provenance, which is worse
  than losing it. Nothing is dropped, reattached or guessed.
- **Natural key** is `(scrape_run_id, source_slug)` *after* remapping.
- **Conflict rule: published/origin wins, and only on a true natural-key
  conflict.** That is possible only on a run both sides share (one present in
  the merge base) where each independently recorded the same source. Local-only
  rows are always kept.
- The surrogate `id` is never carried across, so the two sides' independently
  allocated ids cannot collide.

**Exact accounting.** Before writing, an expected map is built — origin's rows,
then mapped local rows, origin winning true conflicts — and the merged table is
compared against it key-for-key and payload-for-payload. Missing, unexpected or
altered rows abort the merge. This replaced a check that asked only whether a
slug appeared *somewhere* in the output, which could not see a dropped row
whenever any other row shared its slug.

Reconciliation is idempotent: it always starts from a fresh copy of origin, so
repeating it cannot accumulate duplicates.

### Article source attribution

A local article's numeric `source_id` is **never** carried into the output. For
each local article the reconciler resolves `loc.sources` → slug → the merged
database's own id for that slug.

Reconciliation stops for human review if the local `source_id` has no local
source row, if the slug is missing from the merged database, if a slug is
ambiguous there, or if a URL held by both sides is attributed to different
slugs. A source that cannot be mapped through tracked manifest/migration
configuration is not invented from local metadata.

Carrying the id verbatim was silently wrong: a local `pla_daily` article whose
`sources.id` happened to equal origin's `mod_china` id merged **as mod_china**,
with every gate green. Numeric ids may now differ freely between databases
provided the slugs map.

## Gates

A green gate result now proves all of:

- `integrity_check` is `ok`; `foreign_key_check` is empty
- every required table exists — **a missing table is a failure, never treated as
  an empty one**
- the migration ledger is complete
- `scrape_runs` accepts every status present in either input
- no duplicate article URLs; no article carried from base changed id
- no article URL lost from either side
- no screening decision lost from either side
- no `source_run_results` row unique to either side lost, **compared exactly by
  natural key and payload**, with local rows compared after their run remap
- no result present in the merge that belongs to neither input
- no origin payload altered by the merge
- no duplicate `(scrape_run_id, source_slug)`; no result orphaned from its run
- every article URL resolves to the source **slug** the inputs agree on

`tests/test_reconcile.py` drives the production `reconcile()` and `gates()` over
legacy/current permutations, colliding run ids, a true natural-key conflict, a
ledgerless database, unprovable run lineage in three shapes, slug/numeric-id
divergence and collision, conflicting shared-URL attribution, malformed inputs,
and deliberately tampered outputs that each gate must reject.

## Failed merges

When reconciliation fails — a malformed input, unprovable lineage, failed
accounting, or any gate — `corpus_commit.py` exits non-zero and leaves `corpus/`,
`pla_watch.db` and Git's conflict exactly as they were. The merge happens in a
temporary folder. A Daily's own database goes to a salvage branch.

## CI ordering

Before any collection, after dependency install:

1. `python -m migrations.cli --apply`
2. `python scripts/verify_db_current.py`
3. `python -m unittest discover -s tests -t .`
4. `python -m unittest tests.test_reconcile` (re-run alone for a clearer failure)
5. assert the suite left `pla_watch.db` unchanged

All carry implicit `success()`, so a failure at any of them stops the pipeline,
the commits and the deploy — before a single network request or paid model call.

### Before anything reaches main

The Daily's commit step starts each attempt from main's newest commit: `land`
puts the run's rows on top, the site is rendered from the result, `check`
compares it with main, and the push is an ordinary fast-forward. If main moved,
the next attempt starts again from the new main, at most three times. If main
gained a migration meanwhile, `verify_db_current.py --repair` applies it before
the rows are packed.

The billing marker, success marker and usage steps commit one state file each
and assert that nothing else is staged. They cannot carry database changes.

Every other workflow that writes the database stops if main moved after it
started, and succeeds on its next run.

No force push is used anywhere. Persist-on-failure commits `corpus/`
only — never `output/`, which would route around the validator gate. The health
gate still runs last and only notifies.

`tests/test_workflow_contract.py` asserts this ordering by parsing the workflow,
so a later edit cannot silently move tests after the pipeline or push before
verification.

### Salvage and the regression check

`scripts/corpus_commit.py` protects the published database at the last step:

- `save` keeps the run's database and its starting commit when the pipeline ends.
- `pack` and `check` refuse a database that lacks a table, column, row, trigger or
  index main has; that empties or reverses a decision, attempt, summary,
  translation or an article's categories; or that changes an article's number,
  source or original text. `check` also refuses a database main has already replaced. Other
  corrections pass, and the row counts are printed. Pull request CI runs `check`
  too. An intended retirement or correction is
  named: `pack --allow KIND:KEY`, and a line `Corpus-Accept: KIND:KEY` in the last
  commit message of the pull request.
- `persist`, after the commit step, runs only when that run did not reach main.
  It merges the saved database with main's current one and commits only
  `corpus/`.

**If a run ends on `salvage/<run>`:** its error message gives the reason. Resolve
it, then on a branch from main run `git merge origin/salvage/<run>` and
`corpus_commit.py resolve`, and open a normal PR.

## Scope

This covers the public database and its history in Git. Moving the database or
raw captures out of Git (issue #342) remains unstarted and unauthorized.
