# Sunday IPR Briefs — full-week draft to Dylan (staged migration)

## Saturday provisional draft and Sunday recheck (Phase A, disabled by default)

When the owner sets the repository variable `IPR_WEEKEND_EDITORIAL_ENABLED=true`,
this workflow stops running on its own Sunday schedule or manual dispatch and runs
only after the **Daily PLA Watch Update** workflow completes (`workflow_run`).
`scripts/weekend_collection_trigger.py` reads the upstream run and its job steps and
continues only for the original scheduled `main` run (attempt 1) whose pipeline,
validation, deploy and "Record successful run" steps all succeeded, and only when
`.github/state/last_daily_run_date.txt` still equals that run's own New York
"Scheduling guard" date (never the time the event is delivered). Weekdays and
guard-skipped green runs end with `mode=none`. Reruns of either workflow are refused.
A Daily run that is red only for a source-health notification after the site was
published still counts. In the current shape the `update` job is green and the
separate job "Source health alert (site published)" is the only failure; historical
runs, red at the final "Health gate" step of a single `update` job (after commit,
deploy and the success marker), are still recognised. Either way the attempt-1 jobs
must show that as the sole failure, every other step succeeded or was skipped, and
`.github/state/last_billing_failure_date.txt` must not name the collection day. Any
other failure, or unreadable evidence, holds.

Accepting that run never conceals the source deficiency behind it. Before the
reservation step the draft job runs `scripts.weekend_source_liveness` at the
pinned corpus commit, as of the collection day, offline and without a model. It
applies `scripts.check_source_liveness` (the Health gate's own rules) and names
every deficient source on its desk with a fixed machine reason and its last
good date (last stored item observed, last successful governed run).
Deficient means UNHEALTHY[stage], accepted access gap, paused, inert, verified
quiet, or HEALTHY with a failed latest run. The last case is how a failed
shared-output fetch appears in the corpus (`fetch_failure`, "no signed envelope
delivered this run"), so such a family is named although one missed day is
inside its threshold. The same reasons become per-desk coverage gaps for the
writer's `omission_rationale`, and are printed verbatim in the packet header,
the owner-only preview body, the editor's email body and the job summary under
"COLLECTION AND SOURCE HEALTH". That block keeps three things apart:
collection and publication (the triggering Daily, green or red only for its
source-health alert), source deficiencies, and research readiness (never established by
automation).

Liveness that cannot be determined fails closed by disclosure, never by
silence: a checker error, missing database, or a missing, unreadable, wrong-day
or tampered record, and a red source-health alert with no UNHEALTHY source and no
failed latest run to explain it, all become "liveness UNKNOWN" for every desk,
in the writer's coverage and in the packet. Green runs disclose too; an
all-healthy green run leaves the writer's input unchanged. Only a failure to
write the record at all, or an inconsistent collection day or Daily outcome,
holds with `source_liveness_unavailable`, before the reservation or any paid
call. The handoff refuses a Saturday draft without `--source-liveness` and a
triggering Daily outcome. A Sunday collection writes no draft; its recheck
notice states whether the triggering Daily was green or red only for its
source-health alert.

The Saturday draft is attempted **at most once per reporting week** (ported from
#957). Immediately before the model call the draft job runs a step named
`Model attempt ipr-weekend-saturday-<Saturday>`; the trigger reads this workflow's
recent `workflow_run` history (every attempt's jobs) and refuses any later run that
finds that step started, whether the earlier attempt succeeded, failed or was
cancelled. There is no artifact or repository write, an unreadable history fails
closed, and there is no automatic retry or override while the variable is on.

- **Saturday:** the existing job drafts once for `IPR-<Saturday>` with
  `--saturday-provisional`. The packet header reads `SATURDAY PROVISIONAL; THROUGH
  SATURDAY DAILY COLLECTION; SUNDAY RECHECK REQUIRED`, the Word copy carries the label
  and the `ipr-saturday-provisional` keyword, and the before-model gate requires
  Saturday's own marker (Friday's never substitutes). The email to Dylan is labelled
  provisional. A failed send is never regenerated: resend the exact bytes with
  `scripts/sunday_send_reviewed_packet.py --saturday-provisional`.
- **Sunday:** no second draft and no model call. A metadata-only job writes a step
  summary saying the Sunday collection exists. The owner then runs, locally:

  ```sh
  .venv/bin/python -m scripts.weekly_briefs_saturday_audit --saturday <YYYY-MM-DD> \
    --saturday-packet <private TXT> --candidate <imported sidecar JSON> \
    --revised-docx <Dylan's DOCX> --reviewed-by <name> --review-reference <note> \
    --receipt-out <new private path> --sidecar-out <new private path>
  ```

  Any editorial packet (Saturday provisional, Friday provisional or complete week)
  with a discovery receipt can be reconciled; the kind is read from the packet's
  as-of line, not from the DOCX. The recheck needs a production collection recorded
  after the week ended (Sunday or later) and compares the packet with that corpus:
  late Saturday arrivals, backdated items, removals, metadata or eligibility changes,
  changed or ineligible pinned originals, newly eligible originals, appendix changes
  and changed rights/source policy files. It also checks the revised DOCX for
  comments or tracked changes and requires a named source-to-claim review. Any
  finding is **HELD** (exit 3) unless the named reviewer adjudicates that exact diff
  with `--acknowledge-diff <diff_sha256>`. Receipts must be written outside the
  repository.
- **Optional research analyst:** when the week also went to an analyst through
  `scripts/brief_analyst_review.py` ([IPR_RESEARCH_ANALYST_HANDOFF.md](IPR_RESEARCH_ANALYST_HANDOFF.md)),
  add `--analyst-manifest <assignment manifest> --analyst-feedback <reconciled report>`.
  The recheck refuses a report that is altered, belongs to another assignment or names
  another week or another Brief of the week. It binds the manifest and feedback hashes
  and the report state into the
  receipt and holds while any finding is unresolved. Weeks without an analyst omit both
  flags. Analyst credit stays an owner decision; nothing here assigns a byline.
- **Readiness and approval:** a PASS writes the candidate sidecar with a
  `saturday_sunday_cycle` receipt binding the manuscript digest, the revised DOCX
  SHA-256, the packet and the week's inventory/policy fingerprint
  (`core/brief_editorial_cycle.py`). `author_brief.py ready` recomputes the
  inventory fingerprint, so a later corpus or policy change needs a fresh
  reconciliation.
- **Who needs a receipt (participation, not date):** a Brief derived from a weekend
  editorial cycle carries `editorial_cycle` provenance naming its packet identity.
  The recheck always stamps it, and `validate_readiness` and `validate_brief`
  refuse a marked Brief without its own valid receipt. Provenance is inside the
  manuscript digest, so a companion Brief, a human rewrite or an analyst-reconciled
  version needs its own receipt, and removing the marker breaks the receipt it had.
  A Brief with neither marker nor receipt was authored independently and keeps the
  existing publication safeguards; shared source URLs are not provenance. All
  accepted Briefs are unmarked and unchanged.
- **Import carries provenance, fail closed:** the Saturday DOCX also holds its
  identity in a custom document property and a document variable, which survive
  deleting the visible labels or changing the author in Word. The importer copies
  either one into `editorial_cycle`; carriers that disagree, or that name a
  different Brief than a declared packet, are refused. A DOCX without them must be
  declared: `--saturday-packet <packet>` for a cycle-derived manuscript (including
  an ordinary complete-week packet), or `--independent`, which is refused while any
  carrier or visible Saturday label remains. The import JSON is a snapshot, not
  the sidecar: the owner copies `editorial_cycle` by hand into the canonical
  `briefs/<slug>.json` with the other imported fields. The recheck stamps it again
  and refuses a candidate or revised DOCX that names another Brief. Policy:
  `DECISION_LOG.md`, 2026-11-02 "Sunday reconciliation by weekend-cycle
  participation".
- **Several Briefs in one week (#946):** each Brief is reconciled on its own. The
  receipt takes its identity from the packet's `Packet:` line, `IPR-<Saturday>` for
  the primary or `IPR-<Saturday>-<slug>` (slug `[a-z][a-z0-9-]{0,79}`) for an
  additional Brief, and each needs its own receipt.

The receipt never claims a complete week, grants credit or authorizes publication.
Research pins are listed for human checking, not recomputed. Disabling the variable
restores the legacy Sunday path unchanged. Activation, recipients and spend remain
separate owner decisions.

## Narrative reform — article-first manuscript (25 October 2026)

The writer now asks for one cohesive article (lead on the concrete development, optional
story-specific subheads, no forced sections) plus a private `audit` block, under the
standard in `docs/IPR_BRIEFS_WRITING_STANDARD.md`. Dylan's TXT/Word/email show the title,
dek, article and (TXT only) the editorial questions; the audit notes, source accounting,
limitations ledger, source-use receipt and a **NARRATIVE QUALITY REPORT** stay in the
private appendix. The owner preview adds a counts-only quality line. Mechanical failures
(placeholder, truncation, doubled words, duplicated or forced material) mark a hold that
is enforced in `send_packet` (the October 10 pilot gate does not cover later weeks): a
held draft is **never mailed to Dylan**. Instead the identical TXT and Word bytes go to the
owner-only `IPR_PREVIEW_TO` address as a "HELD BY QUALITY GATE" notice stating the SHA-256,
and the job then fails visibly. If `IPR_PREVIEW_TO` is missing or equals the editor
address, nothing is sent. To release, Ben saves the TXT from that notice, reviews or
corrects it, and runs `scripts.sunday_send_reviewed_packet` with the file, the week and
`IPR_SUNDAY_OWNER_REVIEWED_WEEK` / `IPR_SUNDAY_OWNER_REVIEWED_SHA256` set to its digest
(dry run first; `--send --confirm-owner-reviewed` to mail Dylan). That path sends exactly
those bytes, makes no model call and accepts article-first and legacy worksheets.
Limitations: **do not rerun the scheduled delivery for a held week**; a rerun
regenerates a different draft (a new model call) and, if clean, could email Dylan
separately. The manual sender cannot detect an earlier Dylan send, so check Gmail Sent
before releasing. Owner previews now attach both TXT and Word; they go only to the
owner. Style findings are advisory and never trigger a second model call. Nothing in this
reform sends, numbers, publishes or spends; the first live use is a separate
owner-authorized step.

## Scheduled-delivery correction — October 11, 2026

After this change, the Sunday 19:17 UTC schedule **attempts one guarded
provisional Dylan delivery by default**. The variable
IPR_SUNDAY_EDITOR_DELIVERY_ENABLED=true remains required for an explicit
manual workflow_dispatch editor send, not scheduled runs.

Safeguards remain unchanged: the October 10 first-pilot edition still
requires exact owner-reviewed week and attachment SHA-256; never regenerate
that issue for automatic delivery after the manual handoff. Later editions
still require same-Sunday successful collection, eligible source evidence,
non-conflicting delivery modes and valid SMTP credentials. No Brief is
automatically approved, numbered or published.

Before next Sunday, the owner should:
- Confirm the Sunday workflow is ENABLED in GitHub Actions; missing schedule
  executions cannot be diagnosed solely from the repository YAML.
- Keep legacy Friday IPR_EDITOR_DELIVERY_ENABLED=false. The old
  IPR_SUNDAY_OWNER_PREVIEW_ENABLED variable is ignored by scheduled runs;
  Sunday sends one manuscript to Dylan. Use manual workflow_dispatch for
  owner-only previews, never together with editor delivery.
- Verify ANTHROPIC_API_KEY, IPR_EDITOR_TO, IPR_SMTP_USER and
  IPR_SMTP_APP_PASSWORD are configured (never log or share secret values).
- Inspect the real Sunday Actions execution and one SMTP receipt. GitHub
  schedules can be delayed or silently skipped; changing the default does
  not guarantee a schedule was triggered or that SMTP credentials work.
- Do not add a second sending cron without a durable, week-specific
  de-duplication receipt.

The older staged-migration instructions below remain background only where
they say the scheduled Sunday job needs a separately enabled delivery flag.


## Operating schedule

The new, **separately gated** Sunday workflow is designed for this cycle:

- **Sunday at 19:17 UTC:** approximately 3:17 p.m. EDT or 2:17 p.m.
  EST. This is a best-effort GitHub Actions schedule, not a guaranteed
  clock-time commitment; Actions can start late.
- **Sunday before any Claude call:** require the main branch's existing
  .github/state/last_daily_run_date.txt to equal **today's Sunday date in
  New York**. That state marker is written only after the daily production
  pipeline/validation has succeeded. A green daily workflow that skipped
  collection is NOT sufficient by itself.
- **Sunday afternoon after that gate:** read the stored official-source
  corpus dated Sunday through **Saturday inclusive**, select a maximum of
  10 validated full-text bodies across at least two live desks, compose
  source-cited full prose with Claude Sonnet 4.6, validate the actual
  record IDs and per-section prose, and email Dylan one editable text file.
- **Monday 8 p.m. Eastern:** Dylan replies to the original message with
  his edited text file attached. He may reply early, or tell Ben promptly
  if he cannot meet the deadline. This is a turnaround target, not an
  automatically enforced rejection of late editorial work.
- **Tuesday:** Ben asks ChatGPT to find Dylan's reply in the connected
  Gmail account, inspect the attachment and compare against the original
  (see scripts/validate_editorial_return.py). Ben independently checks
  that cited source bodies support claims and that the week is sufficiently
  covered.
- **Wednesday target:** Ben may authorize final prose, the native
  unnumbered briefs/<slug>.json sidecar, approval, numbering and release
  through the existing governed workflow. Nothing publishes automatically.

## Important: full week != exhaustive source capture

Saturday has elapsed and Saturday-dated archived records may be included.
The daily state marker proves a **successful Sunday production pipeline**,
not that every government website has published and been captured by Sunday.
Late-collected/backdated documents, source outages and unverified
translations require additional human editorial judgment. The system does
not assert a complete global news survey or infer silence from a missing
record.

## Safe migration from the working Friday service

The **existing Friday workflow remains unmodified**. Do not activate both
delivery services at once.

1. Merge this PR only after focused tests and complete PR CI pass.
2. On **Actions**, manually run **Sunday IPR Briefs Full-Week Draft to Dylan**
   on main with **Email Dylan unchecked** and an explicit past Saturday
   (for example 2026-10-03). The Sunday workflow will use the Anthropic
   API for this preview, but will not email Dylan. No public article
   artifact is uploaded.
3. If the preview passes, set existing repository variable
   IPR_EDITOR_DELIVERY_ENABLED to **false**, disabling the Friday
   automatic sends.
4. Set the *new* repository variable
   IPR_SUNDAY_EDITOR_DELIVERY_ENABLED to **true**, enabling the Sunday
   workflow. If the old Friday variable is still true, the new Sunday
   code **refuses email**, even when triggered manually.
5. On the next Sunday, check the daily update and Sunday handoff jobs.
   Do not manually send another copy of the same week unless you
   explicitly want a duplicate and have coordinated with Dylan.

For manual previews, leave the historical date blank to select the latest
reached Saturday. On Sunday, that particular Saturday cannot be previewed
until Sunday's daily success marker exists. Older week previews are allowed
without Sunday's marker, but **manual email** outside the current Sunday
requires both the separate historical-send checkbox and the Sunday delivery
variable. Full-week generation for an unfinished Saturday is refused.

If Sunday collection is incomplete or the GitHub scheduled job starts on
Monday, the automatic job **fails closed**: no Claude cost, no email. The
operator can rerun manually after examining the now-current corpus and
authorizing a historical send. A small missed dispatch is preferable to
sending Dylan a misleading or incomplete edition.

## Gmail reply intake

Dylan's reply goes to the SMTP sending account because the email uses its
address as Reply-To. The ChatGPT Gmail connector can find and read the
reply and attachment **only if that particular mailbox is connected**.
Currently the owner intends to connect benyang0313@gmail.com; do not
assume access or claim an automated inbox listener is active.

Neither this PR nor the Gmail connector automatically polls Dylan's
inbox, imports the reply into GitHub, prepares a final Brief, assigns an
issue number, approves editorial text or publishes the site. Ben must
explicitly request and authorize subsequent actions. The original sent
text file should remain accessible privately, since the return validator
requires both the original and the edited versions.

## Permissions and secrets

This is a **new, manual-disabled-by-default** workflow. The only new
configuration needed for scheduled sending is the repository variable
IPR_SUNDAY_EDITOR_DELIVERY_ENABLED=true. It reuses the existing
ANTHROPIC_API_KEY, IPR_EDITOR_TO, IPR_SMTP_USER and
IPR_SMTP_APP_PASSWORD secrets. No plain passwords, inbox credentials,
unpublished article artifacts, source DB changes, Git writes, or
publication rights are added.

The existing GitHub Actions token is contents: read. Automated writing
uses a private runner temporary directory; invalid model output aborts
without SMTP delivery. No automatic retries are made after network errors;
invalid completed drafts may undergo one bounded correction attempt.

## Unified Japan/Vietnam drafting research (this successor PR)

The Sunday editor's single synthesized manuscript may use a strict, week-specific research packet of **short, attributed editorial synopses** from Japan/Vietnam official sources (not copied source bodies). The private model sees the source URLs, dates, original-language headlines, short summaries, source-state hashes where an actual shadow extraction exists, and prominent human-review cautions. It can choose a single theme and cite sources by **typed external IDs**. It is told to omit any country material that does not genuinely fit that theme.

The returned text includes a unified immutable appendix that distinguishes real production record IDs from external, publisher-hosted source IDs. Dylan edits ONE draft and reviews any external citations; no separate national supplement is expected. The external material does not qualify the desks as live, does not become a production DB record, and is **not preapproved for publication**. Before a final Brief, human editorial checking and the independent publication contract still apply.

The Sunday workflow uses `--full-week --include-research` and **cannot send** before the owner enables the new Sunday delivery variable. Do not activate until the current-week full CI and no-send Sunday preview pass.

### Synchronization with the Vietnam desk-page publisher-link lane

This Sunday editorial draft lane is separate from the individually reviewed
publisher-link feature merged in PR #195. The branch's explicit mainline
synchronization preserves both: the public Vietnam desk may display vetted
publisher bibliography links, while the private Sunday writer uses separately
typed, clearly unapproved candidate evidence. Neither feature promotes the
Vietnam Desk to live production coverage or grants a source's reuse rights.

## Private owner preview before emailing Dylan

A no-send manual rehearsal writes its draft only into GitHub Actions temporary
storage. The workflow **does not** publicly upload an unpublished draft, so
a no-send execution alone cannot supply a human-readable file to the owner.

For an actual private manuscript quality review, configure a GitHub Actions
repository **secret** called `IPR_PREVIEW_TO` with the owner's email address,
distinct from `IPR_EDITOR_TO` (Dylan). Keep SMTP secrets on the existing
read-only source workflow. On the Sunday after a real successful daily
production update, select **Run workflow** on `main` and enter:

- `send_email=false` (must remain false)
- `preview_to_owner=true`
- `reporting_saturday=2026-10-10` for the first reporting week, or blank
  to choose the most recent completed Saturday
- `allow_historical_send=false`

This branch requires the regular full-week evidence gates and generates a
real, private, automatically drafted `.txt`. It **sends only to
`IPR_PREVIEW_TO`**, not Dylan. It explicitly refuses an owner-preview
address identical to Dylan's editor address, a missing preview secret,
simultaneous send-to-editor and owner preview, or a preview with no full-week
model draft. No manuscript content is placed in Actions artifacts or logs.

A normal `send_email=false`, `preview_to_owner=false` rehearsal remains
a true no-email run and yields no downloadable plaintext artifact. The
owner-only preview is a *separately authorized email*, not a proof of factual
source accuracy or official source-use approval.

After independently reviewing the actual manuscript and source citations,
switch off the legacy Friday delivery option (the Friday cron is separately
retired by PR #238). Only with explicit owner authorization may
`IPR_SUNDAY_EDITOR_DELIVERY_ENABLED=true` be set for Dylan's Sunday send.
