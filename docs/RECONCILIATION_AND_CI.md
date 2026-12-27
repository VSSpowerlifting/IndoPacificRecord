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
| `size` | How much of the size limit is used. Fails from 85%. |
| `diff A B` | Rows added, changed and removed between two commits. |
| `export REF FILE` | The database of any commit, including those before 24 December 2026. |

A checkout, pull or branch switch that brings another corpus is noticed the next
time the file is read. The file is then replaced, but only if a commit holds all
its rows and no other program has it open. Otherwise reading stops and nothing is
changed. That covers rows that were never packed, rows packed but never
committed, and a file that came from somewhere else. Then either

- go back to the commit the rows were made on, `pack` and commit, or
- run `open --set-aside`. It moves the file into Git's own folder, prints where,
  and opens this checkout's database. `open --from FILE` puts such a file back to
  work on, and never changes the file it reads. It says so if the file belongs on
  another commit, and lists every value that differs if nothing tells which.

Commits from before 24 December 2026 track `pla_watch.db` itself, and Git
replaces an ignored file without asking when it visits one. `git clean -x`
deletes it. A second link in Git's folder keeps the file for the next reader, who
is stopped in the same way.

Three things do lose rows that were never committed: removing a worktree;
`git clean -x` while a program still has the file open or after one was killed,
because its last rows may be only in `pla_watch.db-wal`; and `git clean -x` in a
worktree on another disk, where the second link lies in the same folder. The last
one is announced.

Always add with `git add -A corpus`. After a `pack` that made a new part, `git
stash` refuses until you have. Use a full or a shallow clone: one without old
file contents (`--filter=blob:none`) cannot tell which commits hold your rows,
and refuses more often than it needs to.

Commit before pulling. A stash of `corpus/` cannot be applied on top of another
database; the error then says how to put it on a branch of its own.

Never point `git diff`, `git status` or `git add` at `pla_watch.db`: Git ignores
it, so they always report no change. Use `unchanged`.

**Size.** The database held 36 MiB on 24 December 2026 and had grown by about
0.4 MB a day since November. `LIMIT` in `core/corpus_store.py` is 512 MiB, the
largest size measured before the change. Above it nothing can be packed, so a
Daily's rows could not be saved. Two warnings come first:

| Size | What happens | At 0.4 MB a day |
|---|---|---|
| 358 MiB, 70% | A warning on every Daily and pull request check | about April 2029 |
| 435 MiB, 85% | The Daily still publishes, then its alert job fails every day | about November 2029 |
| 512 MiB | `pack` and the pull request check refuse | about May 2030 |

More sources bring these dates forward. To raise the limit:

1. Branch `scratch/corpus-scale-4` holds the size test. Merge main into a copy of
   it, set `LIMIT` there, set the branch name and the sizes in
   `.github/workflows/scratch_corpus_scale.yml`, and push. It grows a copy of the
   database, compares every row after opening it and after the next day's commit,
   and lands a Daily on a moved main.
2. Raise `LIMIT` on main to a size at which no row differs, a Daily lands within
   a few minutes, and memory stays under half of the runner's 16 GB.
   These steps were tried on 24 December 2026 at 900 MiB: no row differed,
   opening took 12 s, landing 131 s, with 2.8 GB of memory.
3. Do not go past 1,000 MiB that way. From part 1,000 on, part names no longer
   sort in number order, and the private backup refuses them. Change `part_name`
   in both repositories first.

If time or memory no longer allows it, the database has to be split or made
smaller. That is a decision of its own, and whatever removes evidence is the
founder's.

**When both sides changed it**, a rebase, merge or cherry-pick always stops on
`corpus/manifest.json`, and nothing reads or packs the database until it is
settled. Run `git fetch origin main`, then `python scripts/corpus_commit.py
resolve`, then continue. This also works for a branch cut before 24 December
2026, whose conflict is on `pla_watch.db`. Taking one side's `corpus/` by hand
does not pass the pull request check: a database must be made from main's. If that
merge is already committed, undo it with `git reset --hard HEAD~1`, merge again
and run `resolve`.

`resolve` compares every table and stops, naming the rows, if anything your side
changed would be missing. If both sides changed the same value it stops too: put
main's value on your side where main is right, or use `--keep-main` to take
main's for all of them. A Daily cannot ask, so it keeps main's value, lands
everything else and names each one in a warning on the run. A branch with several
database commits should be merged, not rebased: a rebase replays each commit, and
article numbers given out in the first can clash in the next.

Some changes cannot be merged and must be made again on a branch from the
current main: a retirement, a deletion of articles, and anything based on rows
that main has since given up, as after a restore.

## Going back to an earlier database

1. Find the commit: `git log --format='%h %ci %s' -- corpus pla_watch.db`, and compare with
   `python scripts/corpus_commit.py diff <commit> origin/main`.
2. On a new branch from main, run `python scripts/corpus_commit.py restore <commit>`.
   It puts back every value that commit held. What it did not hold yet stays:
   later rows, attempts, retirements, holds, withdrawals, and summaries or
   decisions made since. It prints each value that goes back and each row removed
   since that returns (`RETURNS`), each it leaves (`STAYS`) and each that would be
   lost (`LOSES`), and stops at a loss unless `--decision` names the
   founder's decision. Desk settings come from the checkout, not the old copy.
   It cannot reach back past 29 October 2026, when the MINDEF text was withheld.
   `--exact` takes the old database as it was and drops everything since. New
   articles then take numbers the dropped ones had, so an old link can show
   another article.
3. Commit `corpus/` with the message line it prints, and open a normal pull
   request. Pause the Daily first if one is due before it merges: a run that
   started before a restore refuses to merge, and its database goes to a salvage
   branch.

**Undoing the change of 24 December itself.** Check that no Daily or desk writer
is running or queued: one that was running at that moment ends on neither form.
Then, with `<merge>` the commit of pull request 1270 on main:

```bash
git fetch origin && git switch -c undo-stored-parts origin/main
python scripts/corpus_commit.py export HEAD /tmp/pla_watch.db
git revert --no-commit <merge>      # stops on corpus/, as expected
git checkout HEAD -- output DECISION_LOG.md
git rm -rqf --ignore-unmatch corpus && rm -f pla_watch.db.*
cp /tmp/pla_watch.db pla_watch.db && git add -f pla_watch.db
git commit -m "Store the database as one file again"
```

The pages stay as main has them; the next Daily renders them again. If the revert
names any other file, settle that one by hand before the commit. Add an entry to
DECISION_LOG.md.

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
5. **Merge shared articles three ways**, one field group at a time
   (`merge_articles()`). A group only the local side changed since the merge base
   is carried whole; a group origin changed stays as origin has it. A rejection
   counts as a decision (DECISION_LOG 2026-08-04). Attempts go with the analysis
   that ended them. Where both sides tried, main's count stands; if this side's
   is higher, it is reported.
6. **Merge per-source results** (below), then **every other table** by the same
   three-way rule (`merge_rows()`). It reads the tables from the database, so a
   new one is covered without being listed. A local change that ends up nowhere
   stops the merge; a value both sides changed is reported.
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
- `pack` and `check` refuse a database that takes something from main's, and
  print the exact key that would accept it:

  | Key | Loss |
  |---|---|
  | `article:ID`, `row:TABLE/KEY` | A missing article or row |
  | `table:`, `column:`, `schema:NAME` | A missing table or column; a table, trigger, index or view dropped or altered other than by a migration |
  | `decision:ID` | A screening decision emptied or reversed, or an analysis undone |
  | `erased:ID`, `erased:TABLE/KEY` | A value that is now empty, except desk settings, which the desk manifests decide |
  | `hold:ID` | A paused article released without a decision |
  | `attempts:ID`, `attempts:TABLE/KEY` | A lower attempt count |
  | `categories:ID`, `attribution:ID`, `original:ID` | No category left; another source; a changed original title, text or hash |
  | `retired:COUNT` | A retirement of that many articles |

  An intended one is named twice: `pack --allow KEY`, and a line
  `Corpus-Accept: KEY` in the last commit message of the pull request. Other
  corrections pass; the row counts are printed, and changed values outside
  `articles` by name. `check` also refuses a
  database that was not made from the one main holds; the manifest names the last
  64 generations behind it.
- `persist`, after the commit step, runs only when that run did not reach main.
  It merges the saved database with main's current one and commits only
  `corpus/`.

**If a run ends on `salvage/<run>`:** its error message gives the reason. Resolve
it, then on a branch from main run `git merge origin/salvage/<run>`. If the merge
stops on `corpus/`, run `corpus_commit.py resolve` and commit. Open a normal PR.

## Scope

This covers the public database and its history in Git. Moving the database or
raw captures out of Git (issue #342) remains unstarted and unauthorized.
