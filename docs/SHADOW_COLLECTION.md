# Shadow collection

> **Desk architecture/process supersession — 30 October 2026:** the
> [mandatory shared desk standard](desks/README.md) governs every current and future
> desk. This document's older common architecture, onboarding order and launch
> clocks do not override it. Source-specific decisions, restrictions, real
> evidence and still-used commands remain valid in their actual scope. This
> notice does not claim runtime migration, change permissions or activate a source.


A shadow desk is a source under evaluation. It collects into isolated state so
its reliability can be measured before anything it produces is treated as
coverage. Nothing a shadow desk collects appears in the public site, in
`pla_watch.db`, or in any public count.

**Historical initial shadow roster (August–September 2026):** The two
entries below describe the original isolated collectors, not today's desk
status. Singapore was subsequently promoted to the production corpus; always
read `desks/registry.json` and the current production manifest for status.
For future desks, the October 18 owner decision replaces fixed seven-/30-day
*prelaunch* waiting with real end-to-end acceptance and failure/retry evidence
(`docs/engineering/CI_AND_DESK_ACCEPTANCE_2026-10-18.md`). Historical
failed source days remain failed; no shadow collector grants publication rights.

| Desk | State branch | Collector | Workflow | Scope document |
|---|---|---|---|---|
| **Singapore MINDEF** | `shadow/singapore-mindef` | `scripts/shadow_collect.py` | `singapore_shadow.yml` | `shadow/singapore_mindef/README.md` |
| **Japan MOD** | `shadow/jp-mod` | `scripts/shadow_collect_japan.py` | `japan_shadow.yml` | `shadow/jp_mod/README.md` |

Ben approved public Philippines NSC shadow state in this repository on
2026-10-02, using `shadow/ph-nsc`, `scripts/shadow_collect_ph_nsc.py` and
`ph_nsc_shadow.yml`, with the existing full collector identity unchanged. The
activation merged in PR #96; scheduled/manual collection is enabled. The first
[post-merge run](https://github.com/VSSpowerlifting/China-Mil-Watch/actions/runs/37072106688)
verified robots/listing egress and initial state persistence with zero article
requests in a quiet window. “Private” was planning shorthand for nonproduction,
not a confidentiality requirement: Git state and Actions artifacts are public,
and no shadow record enters the published site or production collection. No
private remote or new credentials are needed. The bounded post-merge verification
procedure and remaining evidence gates are in `shadow/ph_nsc/README.md`.

**NSC custody transition (19 October 2026, pending owner merge).** The public
NSC writer is retired, and `shadow/ph-nsc` freezes at its tip on merge
(`1a313e04`, 0 records, as of 2026-10-19).
Collection continues privately on `archive/ph-nsc` in `ipr-source-evidence-private`
(PR #19). Link publication waits on the owner decision in
`docs/philippines/NSC_RIGHTS_AND_RELEASE_DECISION.md`.

Ben authorized committing the Indonesia/South Korea candidates, opening their PR
and establishing fresh durable shadow collection in this repository on 2026-10-06.
The state branches are `shadow/indonesia-kemhan` and `shadow/korea-policy-briefing`;
both use `scripts/shadow_collect_desk.py` from its immutable implementation commit.
Initial native collections from collector `5ddca377e` published fresh state and
were verified from clean remote clones; no rehearsal state was transferred. The
`indonesia_korea_shadow.yml` merged in PR #110 and remains manual-only and
main-only. One bounded October 6 run per desk verified Actions egress and
append-only publication on the existing state branches; all retrieved records
were duplicates and the original clocks stayed unchanged. See
`docs/INDONESIA_KOREA_ACTIONS_VERIFICATION_2026-10-06.md`.
Ben subsequently authorized daily shadow cadence at 17:17 UTC for Indonesia
and 17:47 UTC for South Korea, retaining six lookback days and a forty-record cap.
The dedicated cadence PR is pending; separate owner merge is the activation
boundary. Scheduled runs refuse absent durable branches, databases or clocks,
retain cron-aware dates and publish only successful append-only state. No manual
dispatch, public declaration or promotion is authorized in this cadence phase.
See `docs/INDONESIA_KOREA_CADENCE_PROPOSAL_2026-10-06.md`.
Scope and limitations are in `shadow/id_kemhan/README.md` and
`shadow/kr_policy_briefing/README.md`; DECISION_LOG records the authorization.
Published commits and measured launch results are in
`docs/INDONESIA_KOREA_SHADOW_LAUNCH_2026-10-06.md`.

Each desk's manifest is authoritative for its sources; `desks/registry.json` is
authoritative for its status and public presentation. Both are declared
`shadow` there. Elapsed shadow days live in each desk's ledger and are
deliberately not restated in documentation — a number copied out of a ledger
goes stale the next day and reads as a promise.

**Japan is access-constrained, and that is reported rather than worked around.**
Its two official RSS feeds are served normally and PDF documents retrieve in
full, but HTML documents on the same host are returned behind an interactive
challenge. Those items are stored as titled, dated discovery records with no
body and nothing inferred. Partial retrieval is not coverage, and the challenge
is never to be defeated — see §Access below.

Japan enables only `jp_mod_news_ja` and `jp_mod_siteupdate_ja` in its shadow
manifest. Its runner excludes disabled sources and `_not_collected` entries.
The English MOD and Joint Staff sources remain disabled and not collected.

---

## Access

An institution that wants to refuse this collector must be able to recognise it
and say so. That rule binds every shadow desk:

* honest identification — a user agent naming this project, never browser
  impersonation, never a proxy;
* `robots.txt` is read and obeyed; a source whose `robots.txt` cannot be read
  is not collected;
* **an interactive challenge is never solved, bypassed or worked around.** A
  challenged document is recorded as unretrieved. It is never inferred to be
  absent, and its absence is never filled in from another source.

Defeating a challenge would destroy the capability the rule protects, so it is
prohibited regardless of how much coverage it would unlock.

## Isolation

Four independent barriers, because one of them is the one that fails. Written
below in terms of the Singapore desk, which established them; the Japan desk
carries the same four, with `shadow/jp_mod/`, `scripts/shadow_collect_japan.py`
and the `shadow/jp-mod` branch in the corresponding places. The US desk carries
the same four in code -- `shadow/us_indopacom/`,
`scripts/shadow_collect_us.py` -- but **has not been launched**: it has no state
branch, no workflow and no day zero. See "Built but not launched" below. The
Vietnam desk carries them too -- `shadow/vietnam/`,
`scripts/shadow_collect_vietnam.py` -- and has not been launched: its
workflow is dispatch-only and its state branch does not exist yet.

1. **The manifest is not under `desks/`.** `core.manifests.load_all_desks()`
   globs `desks/*/manifest.json`. A shadow manifest placed there would be
   written into the tracked database by `sync_desk_config()` on the next
   migration run, putting a non-collecting desk into public counts. It lives
   under `shadow/` instead; tests assert Japan, Philippines and Vietnam are
   absent from production discovery.
2. **Shadow enablement is separate from production admission.** Enabling a
   source in a manifest outside `desks/` cannot admit it to production. Each
   runner's source-participation rules are in its own scope document. The
   structural production barrier is the manifest path, not an enabled flag.
3. **The runner refuses to write inside the repository.**
   `scripts/shadow_collect.py` raises if `--state-dir` resolves under the repo
   root, so a state file cannot be committed to `main` by accident.
4. **The runner never names the production database or output directory.** Not
   as a constant, not as a path. A path it never spells is a path it cannot
   open. A test strips docstrings and comments and asserts this of the code
   itself.

Neither collector is referenced by either renderer. The public site renders no
shadow record and no shadow count. Desk pages state that a shadow desk is under
evaluation and has no public records — that is a status disclosure, not
coverage.

## Durable state

Each *launched* desk's state lives on its own dedicated orphan branch —
**`shadow/singapore-mindef`** and **`shadow/jp-mod`** — with the same layout:

```
state/shadow.db          SQLite corpus — the collected documents
state/clock.json         day zero, written once, never rewritten
state/ledger/*.json      one entry per run, append-only
```

**Why a branch rather than a cache.** The 30-day evaluation needs state that
survives longer than any cache guarantee and that can be audited afterwards.
GitHub Actions caches are evictable and are explicitly not a durable store; an
artifact expires. A branch is durable, diffable, and every update is attributable
to the workflow run that made it. The cost is that a branch can be pushed to,
which is why the properties below are enforced rather than assumed.

**Properties, each rehearsed against a local bare remote:**

| Property | How |
|---|---|
| Never merged to `main` | Orphan branch; no PR targets it; no workflow merges it |
| Cannot trigger deployment | No Pages step; the branch has no workflow of its own |
| Bounded content | Only `state/`; the collector writes nothing else |
| Non-force pushes | The workflow has no `--force`, and a test asserts it |
| Concurrency | a per-desk concurrency group, `cancel-in-progress: false` |
| Attributable | Every commit names the run id and the collector SHA |
| No secrets | The ledger holds counts, hashes and statuses only |
| No WAL/SHM | The publish step refuses to commit a sidecar |
| Interrupted-run recovery | A failed run pushes nothing; the next clone is intact |
| Non-fast-forward safety | A stale writer is **rejected**, never fast-forwarded over |

## Built but not launched: the US Indo-Pacific desk

The DVIDS collector exists, is tested and has been rehearsed, and **collects
nothing**. (Superseded: a `shadow/us-indopacom` state branch now exists;
the scheduled September-October 2026 runs failed at `robots.txt`, and
`us_shadow.yml` was retired on 1 December 2026.) Launching it is a separate,
deliberate act: creating the state branch and enabling a workflow on a cron
clear of 21:10 and 22:40 UTC.

Two things must stay true when it is launched, and neither is a formality.

**The route is not the declared target.** `www.pacom.mil` and
`www.defense.gov` still return HTTP 403 for `robots.txt` itself. DVIDS is a
separate host with a readable policy; it is an alternative official route, not
permission that pacom.mil withheld. The `us-indopacific` registry entry stays
`access_blocked` until this desk has actually collected and been reviewed.

**The feed is not what its name suggests.** The required framing, used
everywhere the source is described, is the **DVIDS USINDOPACOM-tagged reference
stream**:

* a **Tier B DoD media-service feed**, published by Defense Media Activity;
* **unit tagging does not imply command authorship or comprehensive
  Indo-Pacific relevance**;
* **not a complete USINDOPACOM command-release wire**;
* **not presently a peer of the China Desk**;
* the public **US Indo-Pacific Reference Desk remains `access_blocked`**;
* shadow collection **evaluates whether this source can support that desk
  later**, and does not presuppose that it can.

Measured 2026-09-17: 428 items, 171 of them `/news/`, and 15 of those 171 titles
carry any Indo-Pacific keyword at all. No record may be called
Indo-Pacific-relevant merely because DVIDS tagged it to the unit.
`shadow/us_indopacom/README.md` holds the measurement and
`tests/test_us_source_scope.py` holds the prose to it.

**The complete eligible stream is collected.** No relevance filter is applied.
Filtering on title keywords at collection would decide the usefulness question
the shadow phase exists to measure; the keyword indicator in the checkpoint
report is a diagnostic, never a gate.

One thing differs from the other two desks and changes how a missed day is
read: the DVIDS window is a fixed item count, not a date range. A collection gap
is **permanent** -- those documents cannot be recovered from this route -- so
`scripts/review_us_shadow_state.py` reports a gap as a failure rather than as
lateness, and has its own reviewer rather than borrowing Singapore's.

## Built but not launched: the Vietnam desk

The Vietnam collector reads one English publication family, the defense tag
page of Viet Nam Government News (`vn_vgp_defense_en`), and **collects nothing
yet**. Its dispatch-only `vietnam_shadow.yml` never ran and was retired on
1 December 2026. There is no
`shadow/vietnam` branch on origin, no `clock.json` and no day zero, and the
registry declares the desk `research` rather than `shadow` until collection
actually runs. A local bare-remote rehearsal tested persistence, not Actions
egress or reliability.

Three things hold wherever the source is described:

* it is **Tier B newsroom reporting**, not a statement of the Ministry of
  National Defence or the People's Army Newspaper, which are separate
  institutions and are not collected;
* a **tag is an editor's label, not a complete defense category**: items the
  tag does not list are neither collected nor accounted for, and no keyword
  or model filter widens or narrows it;
* the English text is **what the newsroom published**, not a Vietnamese
  original, and nothing is translated.

Government News remote dispatch, `shadow/vietnam` creation and public capture
retention remain unapproved. Its rights-notice retention question is a separate
owner decision. The shared Vietnam identity is now the owner-selected
IndoPacificRecord-ShadowCollector/0.1, verified offline only; the identity change
grants no Government News collection permission. Scope, activation and recovery are in
`shadow/vietnam/README.md`; the measured evidence in
`docs/VIETNAM_DESK_FEASIBILITY_2026-10-05.md`. Checkpoint packets come from
`scripts/review_vietnam_shadow_state.py`, never from Singapore's tooling.

The October 7 ministry expansion adds Vietnamese foreign-affairs
RSS collection for Public Security and separate energy/foundational-industry
first-page collection for Industry and Trade. Its manifest remains outside
`desks/`, in `shadow/vietnam_ministries/`. The prepared main-only, dispatch-only
`vietnam_ministry_shadow.yml` runs a serial bounded batch after owner activation.
No remote state or clock exists from readiness work. Each source
has separate state and clock; both MOIT categories share the cross-process
host gate. Defence and Finance remain unreached. See
`docs/VIETNAM_MINISTRY_EXPANSION_2026-10-07.md` for bounded rehearsal evidence;
`docs/VIETNAM_REMOTE_ACTIVATION_PROPOSAL_2026-10-07.md` for exact remote budgets,
approved narrow public ministry retention, the new shared Vietnam identity,
state/publication boundaries and the single 12-request first batch approved only
after separate owner merge. No retry, second dispatch or schedule is approved.

## The ledger and the clock

Every run appends one entry recording start and finish, run id, collector
commit, robots status, listing status, counts (discovered, selected, retrieved,
inserted, updated, duplicates, filtered), failure counts split into **fetch**,
**extraction** and **access** — a source going dark must not read like a parser
bug — content hashes, state hash before and after, the result, and a health
verdict.

Results use the repository's existing taxonomy rather than a new vocabulary:
`ok`, `ok_no_publications`, `ok_all_duplicates`, `ok_all_filtered`,
`listing_failure`, `extraction_failure`, `fetch_failure`, `auth_failure`.

**Day 0 is derived, never hard-coded.** It is the finish time of the first run
whose result is terminal-successful, written once into `clock.json` and never
rewritten. A failed run neither starts nor advances the clock. An expected
empty day is a success: it records history without inventing records.

## Historical thirty-day checkpoint (not a current launch requirement)

Under the original procedure, day 30 triggered a review packet, never an
automatic release. The October 18 owner ruling supersedes the elapsed-time
launch prerequisite. A real source-specific review, permissioned release, and
end-to-end operation remain required where applicable; neither a time counter
nor a historical review alone establishes publication authority.

Historical checks assessed terminal collection results (including genuine
quiet days and failures), robots/access compliance, retrieval completeness,
source identity/deduplication, shadow-production isolation, original Day 7/14/30
human reviews and repair after collection breaks. Preserve those observations
as reliability evidence. New desk launches verify relevant authentic
failure/recovery behavior directly; do not require another arbitrary streak.
See `docs/engineering/CI_AND_DESK_ACCEPTANCE_2026-10-18.md`.

## Rollback

The shadow collector is entirely additive and can be withdrawn in stages,
smallest first:

1. **Stop collecting.** Disable that desk's shadow workflow in the Actions
   tab, or delete it (`singapore_shadow.yml` / `japan_shadow.yml`). Nothing
   else references either.
2. **Discard the evidence.** Delete that desk's state branch
   (`shadow/singapore-mindef` / `shadow/jp-mod`). No other ref depends on it
   and no history is rewritten.
3. **Remove the desk.** Delete its manifest directory, its adapter, its
   collector, its tests and its fixtures — for Singapore,
   `shadow/singapore_mindef/`, `scraper/sources/sg_mindef.py`,
   `scripts/shadow_collect.py`, `tests/test_singapore_shadow.py` and
   `tests/fixtures/sg_mindef/`; for Japan, `shadow/jp_mod/`,
   `scraper/sources/jp_mod.py`, `scripts/shadow_collect_japan.py` and its
   `tests/test_japan_*.py` files.

None of these touches `pla_watch.db`, `output/`, the public site, the daily
China workflow, or the renderer. There is nothing to un-publish, because
nothing was published.
