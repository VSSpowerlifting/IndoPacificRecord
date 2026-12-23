# Agent Operating Rules — Indo-Pacific Record

Read `CLAUDE.md` for repository operation. For **any desk work**, first read
[`docs/desks/README.md`](docs/desks/README.md), the mandatory all-desk standard,
and the relevant row of [`docs/desks/MIGRATION.md`](docs/desks/MIGRATION.md).
These tracked files are durable Codex/Claude project memory. Do not substitute
old chat history, local auto-memory or a dated rollout plan for current rules.

## Research-first source use — owner decision, 4 November 2026

Read [`CONTENT_AND_DATA_RIGHTS.md` §7](CONTENT_AND_DATA_RIGHTS.md#7-research-first-source-use-standard)
for the canonical source-use rule in both repositories. Establish a defensible
basis for each intended activity; written publisher permission is one alternative,
not a universal prerequisite. Public domain, applicable licences, statutory
exceptions and other demonstrated legal authority must be evaluated in their
actual scope, jurisdiction and binding terms. Public access, private custody,
research purpose and an owner signature do not establish a basis by themselves.

This general reform does not clear unresolved uses or change runtime authority.
Keep source-specific grants, legitimate publisher/access and third-party
restrictions, component-level holds, budgets and activation controls.

**MINDEF:** the 9 November standing source-use decision covers eligible
MINDEF-owned release custody, bounded external-model processing and
independent factual explanations; recurring processing has run since
22 November (`DECISION_LOG.md`). Third-party media and original-text
republication stay excluded.

## Desk status and Record scope (founder decisions D1–D5, 10 December 2026)

Desks are described by actual coverage, public components, source health,
freshness and disclosed limitations. There is no desk certification, readiness
matrix, qualification exercise, minimum-family milestone or launch clock, and
none is to be invented. The sixteen designated families are a nonbinding
coverage roadmap; prioritize by reader value, feasibility, lawful use and
maintenance burden. `docs/desks/EIGHT_DESK_OPERATIONAL_COMPLETION_PLAN.md` is
historical.

One accurate, independently verified substantive claim is enough for an
original-backed Record. Verified, permitted metadata and official links
publish without waiting for AI processing; a later verified component enriches
the same logical Record and URL, and a failed stage holds only its component.
A metadata or official-link Record is labeled as such and is never described
as original-backed or full-text.
Eligible Korea MND machine English publishes unattended after source-grounded
QA. Record counts, input sizes, queue design and scheduling are engineering
parameters. Intact originals, fact-to-passage citation, every per-claim factual
check, source-specific rights and word limits, attempt history and safe holds
are not. Per-run spending ceilings are revisable only within the 5 December
aggregates.

## Standing owner decision — 30 October 2026

Applies to China, Singapore, Korea, Philippines, Indonesia, Vietnam, Japan, the
US reference desk and every future source, in public and assigned private work.

1. **Sources own evidence and policy; desks are views.** One validated source
   definition references the collector/custody, explicit language/profile,
   source-use decisions, permitted public components, limits and activation.
   Rights, display status and activation are separate. One exact publication
   identity has versioned, optional permitted components; a public original is
   not required for a permitted explanation. Private evidence stays private.
2. **Share the lifecycle, admission and public record interface.** Reuse existing
   Analyzer, processing state, custody, projection, DB and renderer. Common
   mechanisms own version/dedup, checkpoints, bounded spend/retry, authenticated
   handoff, allowed fields and atomic admission. Source adapters/profiles keep
   real access, extraction, terminology and QA differences. No new per-country
   engine, queue, signing framework, corpus or renderer. Migrate real callers
   and retire the replaced active path; unused abstractions do not count.
3. **Separate code qualification, routine ingestion and public delivery.**
   Implement trusted exact-revision qualification reuse and runtime validation;
   until that replacement is reviewed and tested, current CI/Daily gates stay.
   Isolated fixtures test code; production checks enforce invariants and must
   survive valid corpus growth. Collection success and deploy success differ.
   Preserve captures on downstream failure and the last verified public site.

These requirements replace older architectural *preferences* and artificial
7/30-day launch programs. Existing dated guidance cannot authorize a competing
system. The standard documents the narrow owner-decided architecture exception;
normal implementation within the shared design needs no extra approval.

### Standing engineering authority (founder directives of 1, 5 and 10 December 2026)

The 1 December directive replaced the earlier merge delegations; the
5 December directive adds operating authority. The 10 December directive (D6,
D7) adds blanket authority to revise, consolidate, replace or retire internal
engineering restrictions and obsolete assets by ordinary reviewed change,
without routine approval. All stand until withdrawn.

**Delegated: internal engineering and its governance.** Without a per-PR founder
decision, the engineering agent may choose the next desk or blocker, and open,
review, merge and release engineering changes in this repository and its private
evidence companion. This covers:

- collector, processing, admission, rendering and application code; tests,
  fixtures and migrations;
- workflows, including consolidating, retiring or adding them;
- internal technical limits: page budgets, run sizes, queue design, scheduling,
  processing architecture and validation implementation;
- CI contracts and engineering standards;
- the engineering-governance text of `AGENTS.md`, `CLAUDE.md` and
  `DECISION_LOG.md`.

The agent may also run existing workflows for activated sources within their
budgets and attempt rules, and release verified changes through the existing
Daily/Pages contract.

**Delegated operations (5 December).** Without a further founder decision, and
recorded in `DECISION_LOG.md` (2026-12-05):

- spend within two aggregates above the existing baseline, $25 one-time and
  $25 a month; family allocations and per-run limits, including cost caps,
  may be revised inside them by reviewed PR, and the configured per-run cap
  stays the enforcement;
- after a material repair, give each affected version up to two attempts
  beyond its ceiling, keeping all attempt, hold and cost history; more needs a
  substantive diagnosis;
- advance staged activation (private processing, public explanation,
  unattended release) of the sixteen designated families under the
  directive's conditions, including the policy switches and variables that
  effect it (and, for DAPA, the approved key). Staging never creates a source
  right or bypasses an access control.

**Historical gates and corpus checks.** A numerical gate written for a completed
operation, such as the 4,300–4,500 China retirement range of 16 October 2026,
is a parameter of that operation and is not a live constraint. Production
checks enforce invariants that survive valid growth, not frozen counts. Corpus
shrinkage is acceptable only when authenticated evidence explains it, for
example `retired_article_urls` tombstones. Unexplained loss still fails and is
reported. Code qualification is separated from historical corpus
reconciliation:

- a failing check that exercises the changed code blocks the change;
- an unrelated historical failure is isolated, kept visible in a tracked issue
  or a retained check, and does not indefinitely block independently verified
  engineering work.

**Risk-proportionate verification.** Verify with what the change can affect:

- focused tests;
- the required CI on the exact final head;
- for production-reaching changes, the deployment validator, last-good-site
  protection and independent HTTPS readback.

Exhaustive review rituals, serial rehearsals and per-record sign-offs are not
required where they add no evidence. A failed post-merge check is repaired or
reverted before other work continues. Merges are pinned to the verified head.
They are never forced past required checks or another session's work. An
autonomous merge goes through `scripts/merge_when_green.py`, which refuses
until every check on that exact head has completed green, `offline-checks`
included. `main` has no branch protection: its publishers push directly.

**A check that decides what is published.** A change that lets previously held
content publish must cite the observed false-hold evidence. It must leave every
factual check at least as strict: numbers, dates, names, attribution, outcome
and inflation claims, and source binding. It must add tests showing that real
substitutions still hold. It must never reset a ledger entry, attempt count or
spending record.

**Binding constraints (not delegated).** These are substantive legal, financial
and editorial obligations, not internal engineering restrictions:

- actual publisher restrictions, robots rules and access controls;
- `CONTENT_AND_DATA_RIGHTS.md` and source rights determinations, including
  raising a rights or word limit;
- legal obligations;
- private-evidence integrity;
- factual accuracy, including removing a factual check;
- new source-rights determinations;
- spending beyond the 5 December aggregates and per-run ceilings;
- activation of anything outside the sixteen designated families;
- external contact, accounts and contractual commitments;
- human editorial approval of Briefs and editorial publication;
- a required human attestation, such as the Japan MOD attestation (5 December D5);
- material strategic changes;
- reversing expressly withheld content, such as `mps-vi:1792026540` and
  Vietnam batch 2;
- destructive actions: force-push, history rewrite, and deletion of custody,
  evidence or attempt records, including resetting an attempt count.
- An agent never originates a reviewer, approver, ruling or human-check field.
  It may transcribe a real human decision with the person, the date, the exact
  artifact identifier and a reference to the message or comment. If no such
  decision exists, the field stays empty.

Access controls are never bypassed and evidence is never manufactured under
any authority. Removing or narrowing a binding constraint, or widening this
authority's own scope, remains a founder decision.

**Decisions and reporting.** When a reserved decision is needed, the agent
advances other work first and then brings the outstanding decisions together.
Routine detail stays in PRs. The founder is told of substantive breakthroughs
and reserved decisions. Claims about delivery stay truthful: unattended
recurrence is not claimed without an authentic unattended cycle, and live
delivery is not claimed without independent HTTPS readback.

## Authority, work admission and completion — owner decision, 30 October 2026

**Default to improving research, not enlarging software.** IPR is a
source-grounded research publication supported by software. Do not add
a major desk, reader surface, model workflow, data store, publishing
mechanism or collector merely because it can be built.

For a *material expansion*, demonstrate in the existing issue or PR
body (not a new approval document):

1. **Research or reader need:** specific evidence, reliability, accessibility,
   editorial or reader problem; how success will be checked.
2. **Reuse:** why the existing source/component architecture, editorial
   product or current system cannot already meet that need.
3. **Cost and maintainer:** ongoing operations, QA, source-use rights,
   model expense, support burden and the person accountable.
4. **Opportunity cost and retirement:** work displaced, and the old active
   path or rule that will be removed instead of indefinitely duplicated.

Defer unclear expansions; the owner can explicitly authorize an exception.
Routine bugs, incident recovery, source-specific protections, security fixes
and low-risk accessibility work are exempt from the expansion justification.
**Do not create a new form, PR gate, CI job, readiness score or launch clock.**

Before starting a material expansion, or when asked to challenge a plan, use
the shared `ipr-proposal-review` skill for a read-only PROCEED, SIMPLIFY, DEFER
or REJECT verdict recorded in that same issue or PR body. It is advice for
the owner, not a gate, and exempt work does not need it.

### Documentation authority by subject

| Subject | Governing reference |
|---|---|
| Mission, audience, editorial/evidence trust, growth decisions | `docs/PRODUCT_AND_EDITORIAL_DOCTRINE.md`, explicit current owner decisions |
| Source-owned all-desk architecture | `docs/desks/README.md`; verified next code phase in `docs/desks/MIGRATION.md` |
| General source-use evaluation; source-specific rights, custody, holds, spending, approval | `CONTENT_AND_DATA_RIGHTS.md` §7; actual applicable law, terms, grants and source decisions; `DECISION_LOG.md` |
| Production and build verification | `docs/ARCHITECTURE_AND_PUBLISHING.md`, actual CI/workflows and code |
| Current strategic priorities | `docs/ROADMAP.md`, checked against real repo/source/site status |
| Agent instructions | This file; `CLAUDE.md` supplies only Claude-specific operating notes; shared skills live in `.agents/skills/` |
| Historic evidence and dated plans | Git history, `PROJECT_STATE.md`, older records; not current authority by default |

If references appear to conflict, preserve the stricter real evidence,
source-rights and activation control pending an explicit owner decision.
A general architecture, roadmap or research-first instruction never establishes
a source-specific legal basis or operational authority. Superseded blanket
publisher-letter rules are not real source restrictions; actual restrictions
and unresolved material questions remain protected under §7.

### Different definitions of done

- **Engineering verified:** actual caller and old-path migration complete,
  relevant checks pass at the final revision, and any retained compatibility
  route is justified and bounded.
- **Operational verified:** *when release is authorized*, a genuine source
  through delivery and appropriate live readback succeed, with failure
  recovery and legitimate holds protected.
- **Research delivered:** *when the assignment is a research capability*,
  a usable, source-grounded output passes the appropriate independent check.

These are different states. Do not substitute merged PRs, documents, test
counts, successful collectors, or readiness percentages for later states.
Stop at the assigned phase; no implicit production authorization.

## Execution and stop rules

- Use an isolated worktree. Read current owner decisions and relevant code/PRs
  once; verify changing state when necessary. Coordinate any essential private
  companion explicitly; do not touch unrelated repositories or another worktree.
- Before building a workaround, use the skills, tools, MCP servers and agents
  actually available in the session. A configured integration is unverified
  until it works; report a missing one instead of reimplementing it.
- Scope one coherent phase with `docs/desks/CHANGE_TEMPLATE.md`. Use focused
  development checks and required CI on the final exact revision. Stop when
  that phase is verified; do not expand into unrelated fixes or deployment.
- Routine eligible machine records run unattended under actual standing
  rights/quality/spend/activation authority. Hold real exceptions individually.
  English originals need no translation; unknown profiles never use China by
  fallback. Briefs and human-controlled editorial work keep their approvals.
- Preserve exact source identities, immutable evidence/version hashes, accepted
  paid output, retry/spending history, URLs/citations and source-specific holds.
  Never invent text, translations, titles, dates, units, ranks, claims or review.
- Never defeat publisher access controls, impersonate a browser or route around
  robots restrictions. Private custody does not itself grant model/public reuse.
- Never hand-edit generated `output/` or canonical edition sidecars. The
  production renderer is `site/render.py`; deployment validator is
  `scripts/validate_output.py`, with 10 governed warnings at this baseline.
- The standing engineering authority above states what an agent may merge,
  release, spend and activate. Do not infer anything beyond it. Reuse authority
  already given; do not ask again.
- Be explicit: policy adopted, code migrated, tested, merged, deployed and live
  verified are different states. This policy change does not migrate runtime.
- Keep continuity in code, commits, PRs and the current migration map. Report the
  exact result, verification and next action; use a fresh session for a substantial
  next phase. No serial rehearsal programs, readiness percentages, certification gates or
  launch prerequisites (10 December D1).

The public identity is **Indo-Pacific Record**. Predecessor names are historical
provenance only. Human Briefs and historical issues retain their genuine bylines,
approvals and original publication attribution under the current IPR shell.
