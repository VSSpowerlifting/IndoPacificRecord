# Architecture & Publishing — Indo-Pacific Record

Map of the existing producers, source versus generated artifacts, and release
commands. The mandatory all-desk architecture is
[`desks/README.md`](desks/README.md); this layer map does not override it. Current status is established by actual GitHub code, PRs, Actions and public readback, not the retired PROJECT_STATE diary; durable identity and editorial principles live in PRODUCT_AND_EDITORIAL_DOCTRINE.md.

The published site is **Indo-Pacific Record** at `https://indopacificrecord.org`.
"China Mil Watch" is the retired predecessor identity and appears below only
where it describes the rollback path or historical behaviour.

## 1. Repository boundary

Work in an isolated worktree of the assigned public repository. The explicitly
assigned private source-evidence companion may be changed when the task requires
that custody/orchestration boundary. Never touch unrelated sibling repositories
or another agent's worktree. Local checkout names do not define architecture.

## 2. Layer map

| Layer | Source of truth | Producer | Output |
|---|---|---|---|
| Scrape + analyze | official PRC outlets | `pipeline.py` (scraper/, analysis/, storage/) | `pla_watch.db` (SQLite; committed as `corpus/`) |
| Mode selection | — | **`site/render.py`** — the only place a frontend is chosen; `DEFAULT_SITE_MODE` is `indo-pacific-record` | dispatches to one of the two renderers below |
| Record site (production) | `pla_watch.db` | `site/preview/generate_preview.py`, driven by `render_site()` | `output/index.html`, `record/*.html`, `archive.html`, `coverage.html`, `methodology.html`, desk pages, `article/*.html` compatibility stubs, `data/`, sitemap |
| Legacy site (rollback only) | `pla_watch.db` | `site/generator.py` + `site/templates/{base,index,archive,article,signals,methodology}.html` | the predecessor's tree; **not** the production build |
| Weekly edition (predecessor series) | — | `scripts/generate_pla_watch.py` — **closed to new issues since 2026-09-23**: refuses before any DB read or API call | nothing |
| Brief (human-controlled publication) | `pla_watch.db`, read through a scratch copy (`scripts.reconcile_db.read_only`) | `scripts/author_brief.py` + `core/brief_contract.py`; selection by desk via `storage.db.get_articles_for_desks` | canonical source in `briefs/<slug>.json`; draft/check/readiness/authorized approval; native article, Analysis, homepage, Atom feed and sitemap through the production renderer |
| Weekly re-render (no API) | **sidecar JSON** (canonical edition record: metadata + trail + full body) | `scripts/rerender_pla_watch.py` + `site/templates/pla-watch-*.html` | posts/index/archive/terms HTML + feed.xml |
| Shared weekly env | `scripts/pw_env.py` — one Jinja environment (autoescape ON), `format_date`, `inline_markup` (whitelists bare `<strong>/<em>` only), `first_cjk`, `build_atom_feed` | both weekly renderers | — |
| Evidence Timeline (human-controlled chronology) | `timelines/<slug>.json` + exact preserved DB records via `scripts.reconcile_db.read_only` | `core/timelines.py`, `scripts/validate_timelines.py`, production renderer | approved-only `timelines.html` and `timeline/<slug>.html`; explicit private draft review outside the repository; no feed or DB migration; contract and review in `docs/EVIDENCE_TIMELINES.md` |
| Deploy gate | `scripts/validate_output.py` (stdlib-only) | CI + local | non-zero exit blocks deploy |

**Source (hand-maintained):** `site/templates/`, `scripts/`, `analysis/`,
`scraper/`, `site/render.py`, `site/preview/`, `site/generator.py`,
`pipeline.py`, `config.py`, `desks/`, `shadow/`, `timelines/`, docs, sidecar prose (via
publish flow only).
**Generated (never hand-edit):** everything under `output/` — including
`output/the-pla-watch/posts/*.html`. Fix templates or sidecars, then
re-render. Sidecar JSON under `output/.../posts/*.json` is generated at
publish but is the *canonical record* — edit only via deliberate,
validated migration scripts, never casually.

The shared decorative background source is `site/preview/topography.css`;
the record renderer copies it to the site root. Both the record base and
historical Night Desk base link that stylesheet. `core/topography.py` supplies
deterministic address-specific profiles to both Jinja environments. Historical
HTML still requires its normal sidecar re-render to pick up base-template edits.

## 2a. Mandatory all-desk structure — 30 October 2026

[`desks/README.md`](desks/README.md) governs source definitions, permitted record
components, common lifecycle/admission, qualification versus routine delivery,
repository ownership and acceptance. It supersedes the earlier aspirational
convergence target. [`desks/MIGRATION.md`](desks/MIGRATION.md) records which
existing paths still need migration; they must not be presented as consolidated.

The layer table and workflow descriptions here describe existing code, including
legacy exceptions. Preserve live permitted behavior while replacing those paths.
A public original is optional in the common record interface; restricted source
evidence must not enter the public DB to satisfy the legacy article shape.
Source rights and runtime activation remain independently governed. Human Briefs
and other human-controlled editorial products retain their existing approvals.

Daily resolves reusable full qualification through `scripts/code_qualification.py`.
The trust anchor is its reviewed main checkout, resolved with `git rev-parse HEAD`,
not the queued trigger SHA. It also checks that the executing Daily workflow's
blob at `github.workflow_sha` matches that checkout. The existing PR workflow
remains read-only, secret-free, and checks out the synthetic merge. Qualification
does not authorize a source, model spend, merge or deployment.

Reuse requires authenticated GitHub run and attempt-specific job evidence from
this repository's `pr_offline_checks.yml` on a **push to main**: successful full suite, Chromium launch,
isolated render, validator, tracked DB/output preservation, and applicable source
replay. GitHub's push run/job `head_sha` directly identifies the executed code
and workflow. The verifier reads that immutable Git tree without checking it
out or executing it, requires it to be an ancestor of Daily's actual checkout,
recalculates full scope, and requires exact non-mutable input equivalence.
PR runs still test their synthetic merges but **cannot certify reuse**: their
API head SHA identifies the PR head rather than independently authenticating
the historical executed merge/workflow. A PR-controlled step name claiming a
trusted merge SHA cannot repair that gap. A green badge, uploaded artifact or
PR assertion alone is never accepted. Main qualification happens after the
reviewed merge, including a squash merge; no production secrets are involved.

The input map includes Git paths, modes, types and blob IDs for code, tests,
workflows, dependencies, schemas/migrations, templates/assets, prompts, policies,
source config and unknown paths. Two classes are treated differently:

* **Data** — ordinary non-executable blobs at `corpus/`, `output/**` and
  `.github/state/**` are omitted. Daily, desk handoffs and bot commits rewrite
  them every day (for example `output/indonesia-official-links/2026-11.html`,
  which a closed path list missed). They are gated on the fresh render instead:
  the deploy validator and the full-route page-budget check run before Daily's
  commit, and PR CI renders and validates an isolated tree for every code merge.
  A symlink, executable or submodule at a data path remains an input.
* **Non-execution documentation** — regular non-executable Markdown at the top
  level or under `docs/` (except `docs/evidence/**`), and files under
  `.claude/`, contribute only their presence: wording changes are free, while
  additions, deletions and mode changes still invalidate (tests check that
  linked documents exist). Documents that executed code or tests read stay full
  inputs (`DOCS_READ`); a contract test re-derives quoted document references
  from tracked Python, shell and JavaScript so a new reader cannot fall outside
  that list.

The environment identity (version 2) binds declared pins only: runner OS,
architecture, image name and image **major** version (the weekly build date),
Python major.minor, the SHA-256 of every `requirements*.txt`, the installed
`playwright` version and the Chromium and headless-shell revisions it declares.
Image patch releases, apt package versions and wheel RECORD hashes are not bound:
the apt digest made PR CI (no apt) and Daily (`--with-deps`) differ on every run,
so reuse never matched. Both workflows now run the same
`playwright install chromium` and the same fail-closed launch check. Drift
inside a requirement range is therefore not bound; the fresh-render validator,
page-budget check and the next merge's full PR CI are its backstops.
Checkout/setup actions are pinned to immutable commits.

Every main push that changes an execution input runs the full lane, even when
the same diff would take the docs or focused lane on a PR, so it emits the
receipt. A main push that changes only data or unread document wording runs no
suite and needs no receipt: its input map equals the earlier full run's, which
Daily's search finds directly.
The search is bounded to the latest 100 main-push runs; missing/failed/skipped/cancelled,
non-full, foreign-head, mismatched, expired or unavailable evidence
selects the existing full offline suite before collection. A failed fallback
blocks collection/spending. No manual qualification marker or bypass exists.
The run summary records actual checkout, evidence run/attempt/job, tested commit,
input/environment digests and invalidation reason, plus the fallback outcome.

Every run still migrates and verifies the actual DB, checks preservation and
reconciliation, and enforces existing source/custody/QA/holds/budget/admission
controls. Rendering, output validation, final-snapshot checks, Pages publication,
live readback and success-marker controls remain in place. Data-only growth can
reuse code qualification but cannot make invalid current data or output pass.
Failure recovery still preserves captures/accepted output and excludes invalid
HTML from the DB-only recovery commit. This engineering change does not dispatch
Daily or certify live delivery. Initial reuse requires a successful full
main-push offline run with this workflow version after review/integration;
older runs fall back safely; version-1 receipts never match the version-2
identity. The existing workflow now also handles main
pushes with the same single read-only job. Data-only and wording-only main
diffs skip dependencies, tests and rendering; modes/types/unknown paths still
invalidate that data lane. PR full/focused/docs behavior and required status
are unchanged. Daily also checks every route of its fresh render against the
governed page budgets (`scripts/verify_frontend_delivery.py`) immediately after
`validate_output.py`; a failure holds the commit, deploy and success marker,
and the failure-recovery step still persists the database only.

## 3. Commands

```bash
.venv/bin/python scripts/validate_output.py              # deploy gate (also runs on system python3 — stdlib-only)
.venv/bin/python site/render.py                          # PRODUCTION renderer: daily site from DB
.venv/bin/python scripts/rerender_pla_watch.py --no-covers  # weekly pages from sidecars (refuses empty-body sidecars)
.venv/bin/python scripts/author_brief.py scaffold --desks china,singapore --week-ending YYYY-MM-DD --out PATH  # draft a brief (no API; read-only on disk)
.venv/bin/python scripts/author_brief.py check PATH      # schema/numbering contract; a draft may still have empty prose
.venv/bin/python scripts/author_brief.py ready PATH      # complete prose/citations and exact parity with preserved records
.venv/bin/python site/render.py --review-brief briefs/<slug>.json --out /tmp/<private-review>  # private candidate, no approval or number
.venv/bin/python scripts/validate_timelines.py             # offline shape + preserved-source parity; no approval
.venv/bin/python site/render.py --review-timeline timelines/<slug>.json --out /tmp/<private-review>  # unpublished chronology; no origin/feed/sitemap
# scripts/generate_pla_watch.py authors nothing new: no issue is published as The PLA Watch after No. 14
```

`site/render.py` resolves its mode by precedence — an explicit argument, then
`PLA_WATCH_SITE_MODE`, then `DEFAULT_SITE_MODE` — and no workflow sets the
environment variable. Calling
`site/generator.py` directly builds the **legacy** predecessor tree; it is the
documented rollback path and must never be used as the production build. Mode
mechanics and the rollback procedure are in `docs/SITE_MODES.md`.

Preview: Claude Code sessions use the Browser pane server `pla-watch-site`
(`.claude/launch.json`, port 8765, serves `output/`). Outside Claude Code:
`python3 -m http.server 8765 --directory output`.
Note: the in-app browser's screenshot capture goes stale after scrolling;
for full-page visual review use Playwright (installed in `.venv`) full-page
screenshots at 1280 and 375 widths.

## 4. CI / deployment (`.github/workflows/`)

- `daily_update.yml` — scheduled (five retry windows, one success per NY
  day): verifies reusable full qualification or runs the offline fallback, then
  the pipeline (which renders through
  `site/render.py`), commits `corpus/` + `output/` to main, then runs
  `scripts/publish_site.py`. Python 3.13 on the runner — keep the validator
  and both renderers 3.13-compatible. If the run fails, is cancelled or reaches
  a time limit once the pipeline has started, the rows the pipeline committed
  are still merged into main, or kept on `salvage/<run>`. The pipeline step
  stops after two hours and the job after four.
- `publish_site.yml` — the same script, started when any workflow that changes
  published rows completes, every three hours, and by hand. Dispatch it to
  publish a merged change at once. Its last step turns the run red when no
  Daily has run on a New York date once that date has ended there, and keeps
  doing so until one runs; the site is published first either way. If GitHub
  starts no scheduled workflow at all, this check does not run either, and
  nothing on the Actions page says so.
- `pr_offline_checks.yml` — offline checks on pull requests.
- `japan_shadow.yml` — daily shadow collection into an
  isolated orphan state branch. It publishes nothing, deploys nothing, and
  never opens `pla_watch.db` or `output/`. See `docs/SHADOW_COLLECTION.md`.

**One program writes `gh-pages`: `scripts/publish_site.py`.** Collectors and
reviewed releases commit to main and stop. The publisher renders the whole of
the newest main in a separate checkout, runs the release checks, moves
`gh-pages` forward by one commit (never forced) and reads the live pages back.
Every page that depends on a row — its Record, desk, month index, Archive,
search index and sitemap — therefore changes together. A push that loses a
race starts again from the newer main. A failed site-wide check keeps the last
good site; a failed check on one desk keeps that desk's last published pages,
without any item that has since been withdrawn, retired, held or reworded,
publishes the rest, and turns the run red. Its counts are those of the earlier
page. Each run also reads back the most recent publication that changed the
site, so a change the host has not served stays red until it is served or a
newer one replaces it. `tests/test_publish_site.py` pins this, and that no other
workflow writes `gh-pages`.

**Nothing may reclaim the old domain.** A domain is held by one Pages site at a
time, and `chinamilwatch.org` is served by a separate redirect-only site. The
published `CNAME` names `indopacificrecord.org`. Pinned by test.

**A green Actions run is not evidence that the pipeline executed.** Five
scheduled windows report success each day and a scheduling guard admits one;
the other four skip every step. Read the `Scheduling guard` step, which prints
`should_run=true` or `should_run=false`.

**The daily render is told which day it is.** `Last full update` comes from
`.github/state/last_daily_run_date.txt`, which the workflow writes in its LAST
step — after validation, commit and deploy — so that only a run that finished
everything records one. The render happens well before that, so reading
the marker there published the *previous* run's date. The scheduling
guard's `today_ny` is passed to the pipeline as `PLA_WATCH_DAILY_RUN_DATE`,
through `site/render.py` into `PublicView.freshness()`, and is used instead.
The marker itself is unchanged, unwritten during the render, and still
advances only at `Record successful run`. The publisher passes the later of
the marker and the date already in main's `output/index.html`, so the public
date never steps back. Builds with no run context keep reading the marker.
Pinned by
`tests/test_daily_render_freshness.py`.

**The site is a render of main, not a copy of its `output/`.** The publisher
renders again from main's database, templates and research files, so committed
`output/` can lag without readers seeing it. It is still the input for the
parts `site/render.py` carries forward (The PLA Watch, assets, data). Anything
merged to main is live within about three hours, or at once by dispatching
`publish_site.yml`. Nothing blocks a hand-commit to main; discipline lives in
the checks and the review flow.

## 5. Commit strategy (approved 2026-07-11; nothing auto-commits from sessions)

Do not commit/push/deploy without the analyst's explicit request. When asked:

1. **Docs / operating system** — own commit (`docs: …`).
2. **Source change** (templates, generator, scripts) — own commit with the
   narrowest scope (`Weekly pages: …` / `Homepage: …` style, matching log).
3. **Regenerated output** — separate commit immediately after its source
   commit (`Re-render weekly pages from unchanged sidecars` /
   `Regenerate daily site`). Keeping output separate keeps source diffs
   reviewable; keeping it adjacent keeps main deployable at every point.
4. **Validation / cleanup fixes** where needed — own commit(s) after the
   output commit, narrowest scope.
5. **Never** mix `corpus/` changes into design commits — the daily
   workflow owns DB commits.
6. Run `scripts/validate_output.py` before any commit that touches output,
   and before asking to deploy.

## 6. Validation contract

`validate_output.py` checks: index exists; no unrendered Jinja anywhere;
articles.json parses and paths exist; PW sidecar/HTML pairing; dates =
filenames = week_ending; 6-day week span (pilot exempt); issue numbers
unique + chronological; counts consistent; body text sufficient to
re-render; trail entries carry title/url/source; index + archive + terms
link every edition; feed well-formed. Warnings (do not "fix" by invention —
see PRODUCT_AND_EDITORIAL_DOCTRINE §4): missing LinkedIn files (eds. 1–3),
undated early trail entries, cadence notes. Baseline: **passes with 10
governed warnings** (verified 2026-09-02) — three no-date source-trail
warnings, two `n_significant` warnings with no marked trail entry, one pilot
week-span warning, three missing LinkedIn files for editions 1–3, and one
cadence gap (2026-07-18 → 2026-08-01). Any new warning must be investigated and recorded in the actual issue/PR and governed validation evidence, and none is ever cleared by invention.

## 7. Editorial production flow

Source-linked manuscript reading structure is a separate, fingerprint-bound
presentation manifest. Its private preview, independent approval receipt and
future authoring gates are documented in
[`BRIEFS_EDITORIAL_ARCHITECTURE_V2.md`](BRIEFS_EDITORIAL_ARCHITECTURE_V2.md).
It does not amend canonical manuscript approvals or the native Sunday anatomy.

**Indo-Pacific Record Briefs** (since 2026-09-23; doctrine §5b):

1. `scripts/author_brief.py scaffold --desks … --week-ending …` drafts from the
   named desks' records: explicit identity, per-desk coverage, a candidate
   trail in which every entry keeps its record's desk and language, empty
   analyst fields, no issue number. No API; the database is read through a
   scratch copy; nothing is written under `output/`. Records screened and not
   selected are counted but not offered (`--include-not-selected` offers them).
2. The analyst keeps the trail entries the brief cites, records the
   `development` and each cross-desk claim with its citations, and writes the
   prose in the existing anatomy.
3. `scripts/author_brief.py check PATH` validates schema and whole-collection
   numbering; empty drafts may pass. `ready PATH` requires finished standing
   sections, development and comparison citations, a Saturday reporting endpoint,
   a signal of at most 28 words, source metadata, and exact source-trail and
   per-desk coverage parity with the preserved corpus. Source state conflicts
   are refused with the changed fields; review a fresh scaffold rather than
   silently replacing evidence. A schema check or readiness pass is never an
   editorial sign-off.
4. Complete `EDITORIAL_QA_CHECKLIST.md`, including source-to-claim and original
   language review. Preview the exact candidate with the production renderer:

   ```sh
   .venv/bin/python site/render.py --review-brief briefs/<slug>.json --out /tmp/<private-review>
   ```

   Review mode renders the article, Analysis lead/catalog and homepage in a
   private tree with visible notices, no issue number or invented approval,
   `noindex`, no native feed and no sitemap. It refuses `output/` and legacy
   mode. Ordinary rendering withholds every draft. Inspect actual 1280px and
   375px screenshots, source links, keyboard focus and reduced motion.
5. Once the human has approved this exact editorial version, record that actual
   authorization; do not ask again when the session already supplies it:

   ```sh
   .venv/bin/python scripts/author_brief.py approve briefs/<slug>.json \
     --approved-by 'Benjamin Yang' --approved-on YYYY-MM-DD \
     --approval-reference '<location of actual human approval>'
   ```

   Approval assigns one more than the collection's highest number, including
   native and predecessor issues. A local publication lock serializes assignment,
   and the canonical source is replaced atomically. An identical repeated
   approval is a no-op; changed evidence or a second number is refused, with the
   one exception below. `approve` also refuses a work that another approved
   Brief already holds: the same manuscript, the same title and week, or the
   same body text.

   The approval stores what was approved: a fingerprint of the text, number, and
   approval details, and the cover record that the editorial manifest holds for
   the Brief. That record covers the words, licence, creator, and source shown,
   the retained source file of the cover, and the three resized images made for
   the opened Brief. A source photograph under `briefs/media`, the catalogue
   card image, and the crop position of the cover (`focal`) are not tied to the
   approval. So attach the cover before you run `approve`. Scaffold
   refuses an existing destination. The command records authorization supplied
   by its caller; it cannot independently establish that a human gave it.
   Approval freezes the reviewed evidence snapshot. Later pipeline screening
   does not rewrite an approved Brief or block its ordinary re-render.

   **Correcting an approved Brief.** These steps cover a Brief whose approval
   stores a fingerprint, which every approval recorded by the current `approve`
   does. Nos. 15 to 31 store none, so any correction to their text or cover is
   work for an engineer: restore the approved text, or ask an engineer. Removing
   or renaming a published Brief is also work for an engineer.

   Work on a branch for a pull request. The number stays, and the earlier
   approval is kept under `replaces`. The pull-request checks fail until the new
   approval is recorded.

   Correct one approved Brief at a time. While the text, number, or approval
   record of a second one differs from its approval, `check` and `approve`
   refuse both. Save a copy of the second change, restore that Brief as it is on
   `main`, finish the first, and then make the second change again.

   1. Change the text in `briefs/<slug>.json`. Leave the approval as it is.
   2. For a source-linked Brief, move its presentation to the new text:

      ```sh
      .venv/bin/python scripts/brief_presentation.py rebind briefs/presentation/<slug>.json
      ```

      This keeps the headings, sections, quotes and pictures. It returns the
      presentation to draft, so the owner must approve it again. It never
      writes an approval. It changes nothing when the text is unchanged. If a
      quote or section no longer fits the new text, it names the problem and
      changes nothing: correct that part of the file and run `rebind` again.
   3. Check the new text. Run the second command for a source-linked Brief.

      ```sh
      .venv/bin/python scripts/author_brief.py check briefs/<slug>.json
      .venv/bin/python scripts/brief_presentation.py check briefs/presentation/<slug>.json
      ```

      `check` runs everything that `approve` will run, short of the owner's
      reply, and writes nothing. It reads the database and the remote. **Ask the
      owner only after `check` passes.** Anything that `check` still refuses
      after steps 1 and 2 is work for an engineer. The one exception is a remote
      that cannot be reached: restore the connection and run `check` again.
   4. Preview it from a throwaway copy, because the previews refuse an approved
      Brief whose text changed. Use new, empty folders outside the checkout.

      ```sh
      copy=$(mktemp -d) && view=$(mktemp -d)
      rsync -a --exclude .git --exclude output --exclude .venv ./ "$copy/"
      .venv/bin/python -c 'import json,sys; p=sys.argv[1]; b=json.load(open(p)); b.update(editorial_status="draft", issue_number=None); b.pop("approval"); json.dump(b, open(p,"w"))' "$copy/briefs/<slug>.json"
      # Record-backed Brief:
      .venv/bin/python "$copy/site/render.py" --review-brief "$copy/briefs/<slug>.json" --out "$view/site"
      # Source-linked Brief:
      .venv/bin/python "$copy/scripts/brief_presentation.py" preview "$copy/briefs/presentation/<slug>.json" --out "$view/site"
      ```

      The pages say that the text is unapproved. Never commit from the copy.
   5. Send the owner one new approval request for the changed text, as
      `.claude/commands/publish-edition.md` describes.
   6. After the reply, for a source-linked Brief, record the new
      `editorial_review`, `policy_ruling` and presentation approval. Then run
      `approve` with that reply as `--approval-reference`. It needs a new
      reference and a date no earlier than the recorded one.

   The same `check` and `approve` steps apply when the cover changes, or when a
   cover is attached after approval. The build does not refuse a changed cover:
   only the pull-request check does. The build refuses a changed text. It refuses
   a changed number or approval detail too, except for a source-linked Brief
   approved before approvals stored a fingerprint, where only the pull-request
   check does.

   To give up a correction, restore the Brief and its presentation file from
   Git together. The build shows no reading layout for a draft presentation, and
   the pull-request checks refuse an approved Brief that has one.
6. Render with `.venv/bin/python site/render.py`; validate with
   `.venv/bin/python scripts/validate_output.py`. The native article is
   `briefs/<slug>.html`; Analysis and the homepage use the same unified catalog.
   The All Briefs catalogue runs by descending issue number and shows each
   Brief's recorded publication date before its reporting period. The native
   feed and the Archive sort newest coverage endpoint first, breaking ties by
   number and slug. Numbers remain approval order; Atom dates remain actual
   approval dates. Predecessor feed entries are untouched.
   The validator refuses draft/stale native routes, missing approved pages,
   mismatched title/number, missing canonical, catalog/feed/sitemap entries,
   and a native feed without approved sources. Its historical baseline remains
   10 governed warnings.
7. Prepare source/docs/generated-output commits separately (§5), then use the
   existing PR checks and deployment path (§4) within recorded authorization.
   A PR or successful workflow is not evidence of publication. Fetch the actual
   public article, Analysis, home, native feed and sitemap after deployment and
   verify the correct title, number, source links and editorial version. A
   subsequent ordinary render must preserve it without any paid API call.
   Then record the publication date and commit it with the release receipt:

   ```sh
   git fetch origin gh-pages
   .venv/bin/python scripts/record_brief_publication.py
   ```

   It adds the America/New_York date of the gh-pages commit that first added
   each live Brief page, with that commit and its UTC time, to
   `research/brief_publication_dates.json`. The catalogue shows the date from
   the next render. A test refuses any published Brief left undated behind a
   later dated one.

**The existing issues** (published as *The PLA Watch*) re-render from their
sidecars with `scripts/rerender_pla_watch.py`. `scripts/generate_pla_watch.py`
authors nothing new, and `generate_pla_watch_draft.yml`, which only dispatched
it, is retired (DECISION_LOG 2026-09-23). After an authorized publication, record actual deployed verification in the edition's existing release issue/PR and any constraining owner ruling in DECISION_LOG.md.

## Living Dossiers

`core/dossier_contract.py` owns shape/digest; `core/dossiers.py` reconciles the
exact read-only archive inputs and loads only independently authorized approved
versions. `core/dossier_decisions.py` records actual owner decisions separately
from manuscript assertions. The existing production renderer, Analysis context,
record/Brief backlinks and `core/archive_research.py` metadata projection serve
approved dossiers; drafts use an explicit external, local-only review mode.
The chronology is bound to the existing Timeline manuscript without copying or
approving that product. Private `dossiers/drafts/` revisions preserve the last
approved canonical source. See [LIVING_DOSSIERS.md](LIVING_DOSSIERS.md) for the
maintainer workflow and the real Maritime draft's outstanding decisions.
