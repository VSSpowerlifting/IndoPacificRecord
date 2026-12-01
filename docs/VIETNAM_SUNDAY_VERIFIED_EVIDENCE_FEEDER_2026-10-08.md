# Vietnam: recurring, pinned shadow-to-Briefs input

## Why this exists

The user wants a **single thematic Sunday manuscript**, not a Vietnam
supplement. The unified Sunday generator is being implemented in PR #203,
shared with parallel Japan engineering. This Vietnam-only lane supplies a
deterministic source-specific input to **that same writer**, without modifying
Japan's collector, Japan's source choices, or the model's editorial decisions.

## Verified input chain

Use the already-established read-only MPS review queue generator:

```sh
python -m scripts.prepare_vietnam_mps_review_queue \
  --state-repo /path/to/cloned-read-only-state-repo \
  --state-commit <full-exact-MPS-shadow-head-sha> \
  --out-dir /tmp/vietnam-mps-reviewed-queue
```

This verifies the exact Git commit/tree on
`shadow/vietnam-mps-foreign-affairs`, full capture provenance, source clock,
SQLite state, source-version hashes and request/observation chain before
generating **metadata only**. A queue's signed hash proves that its metadata
has not changed since generation; it does **not** independently prove a
source is true or legally reusable.

Then join that audited queue with separately prepared, version-bound editorial
notes. For the October 10 test window, notes live at
`research/vietnam_briefs_candidates/editorial_notes_2026-10-10.json`.

```sh
python -m scripts.prepare_vietnam_briefs_evidence \
  --queue /tmp/vietnam-mps-reviewed-queue/review_queue.json \
  --notes research/vietnam_briefs_candidates/editorial_notes_2026-10-10.json \
  --week-ending 2026-10-10 \
  --existing /tmp/editorial/2026-10-10.json \
  --out /tmp/sunday/2026-10-10.json
```

The `--existing` regional packet is optional, and is how the Vietnam
contribution preserves separate Japan entries **unchanged**. It never edits
that prior input and refuses to overwrite the output.

The output follows `ipr-private-drafting-evidence/1` as implemented in
PR #203. The Sunday writer then loads the temporary packet via its
`--include-research --research-packet /tmp/sunday/2026-10-10.json` flags.
This feeder is a **reusable tool**, not a deployed Sunday action yet.

## Single-step audited runner interface

For future CI, once the source state is available as a **read-only Git checkout**,
the feeder can generate the same unified packet without persisting an unsigned
review queue:

```sh
python -m scripts.build_vietnam_sunday_packet \
  --state-repo /tmp/mps-shadow-clone \
  --state-commit <exact-complete-shadow-Git-SHA> \
  --notes research/vietnam_briefs_candidates/editorial_notes_2026-10-10.json \
  --week-ending 2026-10-10 \
  --existing /tmp/regional/2026-10-10.json \
  --out /tmp/vietnam-unified/2026-10-10.json
```

Both temporary directories must already exist, and output must remain
**outside** the checked-out repository. The command performs the existing
independent full raw-capture, state tree, SQLite and content-version validation
before selecting any source. No local temp JSON is sent anywhere by this
command. It prints only counts and approval=false flags, not source text.

The shared Sunday writer in PR #203 can consume the output using
`--full-week --include-research --research-packet /tmp/vietnam-unified/2026-10-10.json`
after its independent source and cutoff checks. Do not make the Sunday job
depend on a Git source it cannot actually clone: an unavailable immutable
state must fail before invoking the model, not silently act as complete
Vietnam coverage.

## Reusable Sunday step and independent manual proof

PR #211 also provides the private-only composite Action
`.github/actions/vietnam-editorial-evidence/action.yml`. After merging the
PR and checking out `main` in the Sunday workflow, it can be called as:

```yaml
- name: Audited Vietnam source evidence
  id: vn
  uses: ./.github/actions/vietnam-editorial-evidence
  with:
    week-ending: ${{ env.IPR_SUNDAY_WEEK_END }}
    notes: research/vietnam_briefs_candidates/editorial_notes_2026-10-10.json
    existing-packet: research/briefs_editorial_evidence/2026-10-10.json
```

Then append the composite Action's `steps.vn.outputs.packet` to the
shared `scripts.weekly_editorial_handoff` invocation using
`--include-research --research-packet`. The source content and full private
model prompt are never uploaded to a public artifact by the Action.

**These paths are for the October 10, 2026 initial pilot**. Future Sundays
must use newly pinned notes matching the actual reporting Saturday and the
latest verified shadow-version checksums; passing an older file on purpose
will not create a valid new-week Vietnam contribution.

A separate, manually dispatched no-email rehearsal workflow,
`vietnam_sunday_evidence_preview.yml` (run once, 14 October 2026), was
removed on 1 December 2026 as obsolete. The live Sunday handoff
(`sunday_briefs_editorial_handoff.yml`) runs the same composite action, and
`vietnam_mps_real_state_contract.yml` exercises it against the pinned real
state without a model or email.

## Per-Sunday explicit missing-synopsis policy

The default **remains strict**. If this Sunday's source-specific Vietnam
research catalog does not exist, the Action refuses to stage a regional
packet. The live Sunday handoff's Oct 10 branch also sets
`require-vietnam: "true"`: it must prove that at least one source from this
week survives full immutable MPS verification, not merely an empty placeholder.

For future Sundays, the owner can **explicitly** tell the same Action to
preserve other desks' research while Vietnam has no current synopsis:

```yaml
- name: Independently audit MPS and preserve common regional model input
  id: vn
  uses: ./.github/actions/vietnam-editorial-evidence
  with:
    week-ending: ${{ env.IPR_SUNDAY_WEEK_END }}
    notes: research/vietnam_briefs_candidates/editorial_notes_MISSING-WEEK.json
    missing-notes-policy: continue-without-vietnam
    require-vietnam: "false"
    existing-packet: research/briefs_editorial_evidence/2026-10-10.json
```

The `notes` example above is **illustrative**: the real workflow must
construct the exact reporting-Saturday path and same-week regional packet.
If no notes file exists, the exporter still verifies the complete MPS Git
source-state and raw capture chain, writes **zero** Vietnam items in an
unapproved private research packet, preserves existing Japan entries
unchanged and emits a machine-readable
`vietnam-readiness-status` (e.g. `missing-notes-with-eligible-archives`)
and `notes-catalog-missing=true`. It prints an explicit warning. A missing
synopsis is never treated as evidence of Vietnamese government silence.

This **does not silently ignore existing but invalid notes**. A present
catalog that has an obsolete source digest, malformed structure, unsupported
URL, or broken symlink still fails before any output. For a rehearsal that
explicitly **requires** Vietnam to be included, use `require-vietnam: "true"`
and the CLI `--require-vietnam`; zero matching candidates then fails
even if the operator opted into the missing-notes fallback.

This option must not be used to represent Vietnam as a contributing desk in
an article when its source count is zero. The source-count and status outputs
make omission auditable. It exists only so an otherwise source-supported
single regional manuscript can proceed without invented Vietnam claims.
The shared Sunday writer and delivery authorization remain independent.

## Source eligibility, rights and omissions

- Only MPS foreign-affairs Vietnamese originals, exact canonical HTTPS URL
  and ten-digit article identities; no National Defence Journal, inaccessible
  Ministry of National Defence pages, or unreviewed MOIT sources.
- One to three candidates per weekly editorial packet; publication must
  fall within the actual Sunday–Saturday reporting window. If a source has
  no matching synopsis, the producer does **not** invent any analysis.
- Candidate must be machine-reviewable, with no blockers and with original
  text state; the synopsis must pin the **current** source content-version
  digest, URL and publication date. A source revision invalidates an old
  synopsis until someone rechecks it.
- The JSON contains no ministry full text and no raw captures. Version
  hashes use MPS's `mps-vi-content-v1` rule, not the Japan PDF's separate
  `sha256-text-original-utf8` rule.
- Research synopses remain unapproved working interpretations; they have
  **not** received full-body human source-fidelity review or publisher
  reuse authorization simply because they are in this file.
- The output never counts the Vietnam Desk as live, fabricates numeric
  production IDs, grants rights, populates SQLite or approves publication.
- Japan entries are passed through but not reclassified. Japan-specific
  evidence validation and selection remain the responsibility of the
  separate Japan workstream and the shared #203 schema.

## What is and is not automated

Automated here: audited queue ingestion, exact source-version joins,
calendar cutoff, verified metadata handoff and deterministic private packet.

Still needed for genuinely **autonomous Sunday operation**: the runner must
read the exact, current MPS shadow commit after Saturday, execute both
review scripts offline, provide an actually current source-specific synopsis
catalog, join the common Japan packet and pass the result to PR #203's private
drafting CLI. No scheduled workflow or publisher network access is changed in
this PR. Source synopsis preparation needs an independently lawful and verified
process; **do not automatically treat a newly captured headline as its
article summary**.

## Coordination contract with Japan and Sunday writer

- Japan branch owns Japan source review and the entries with `desk=japan`.
- Vietnam branch owns MPS-only review and entries with `desk=vietnam`.
- Shared PR #203 owns editorial theme selection, Claude prompt, citation
  schema, full-week cutoff, email and returned-file checks.
- Final CI/rehearsal must prove both country families can appear in the same
  **one** private model prompt with distinct IDs; a coherent editorial focus
  should permit dropping one country when the stories are unrelated.
- Sunday's message must be a single draft for Dylan, never a compilation
  assignment. All external sources cited publicly still need separate human
  source approval and Brief owner signoff.

Run `python -m unittest tests.test_vietnam_briefs_evidence_feeder`, then
the exact-head full offline CI before merging. Shadow-state validators should
also be run against current immutable state as a separate, external-to-checkout
rehearsal.
