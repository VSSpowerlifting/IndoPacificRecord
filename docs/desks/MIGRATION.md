# Desk system migration map

The [mandatory standard](README.md) applies to every desk as an owner
instruction. This map records **code boundaries and source-family state**; desks are
described by coverage, public components, source health, freshness and
limitations, never certified (founder decision D1, 10 December 2026).
Baseline inspected: public `e0c0920cc4628a594df3954556739b6f73915691`,
30 October 2026; runtime migrations 1–4 are recorded in the phase receipts below. Recheck
current main, PRs and actual source decisions before implementation.

## 10 December 2026 founder decisions (D1–D7)

`DECISION_LOG.md` (2026-12-10) records them. Desk certification, the six
gates and the minimum-family milestones are abolished (D1, D5); the sixteen
families are a nonbinding roadmap. Runtime follow-through, each by reviewed
PR:

- D2, one verified fact suffices: MINDEF, USCC and JCG verify under
  `ipr-claims-v3` (#1203). Observed false holds: MINDEF `18nov26-nr` and
  `6dec26-nr` and USCC `departs` attempt 6, each held only by
  `daily_insufficient_passing_claims` with one fully passing claim; none is
  released yet (USCC `departs` has no attempt left; no grant is inferred).
  Still requiring two facts or claims, each needing a new prompt or verifier
  version that keeps every per-claim check: AFP and NSC
  (`processing/daily_intake.py` `min_facts=2`), Kemhan
  (`processing/indonesia_quality.py`), DAPA (`processing/korea_dapa_quality.py`),
  `fact_only` (`analysis/analyzer.py`), VPCP (`processing/vpcp_document.py`)
  and Korea English analysis (`core/korea_english_publication.py`).
- D3, metadata first: MINDEF and JCG metadata Records publish (#1207);
  `singapore.html` lists MINDEF's and `japan.html` lists JCG parents (#1209),
  each reconciled against admitted DB parents. Korea translation and summary
  are separate stages (#1214, migration 0026): a QA-passed translation whose
  summary fails publishes alone. Rows held before 0026, such as
  `korea-policy:156786296` (`qa_summary_agreement_unsupported`, 2 attempts),
  are not reselected by the new stage and stay held. Daily-hosted metadata is
  still held whenever the Daily test or commit step fails; #1208 recovers
  generated-output rebase conflicts.
- D4, Korea MND machine English unattended after source-grounded QA (#1206):
  the owner email handoff is manual dispatch only (#1212); PDF-derived
  originals, DAPA and attachments stay out of English. Per-run spend is capped
  at $4.17, the 4 December four-record worst case (`config/korea_daily_spend.json`).
- D6: retired by reviewed change, history kept: readiness and launch
  machinery (#1205), dead Korea contract workflows and the bibliography job
  (#1210), the Singapore pilot input (#1211), dead owner-draft guards (#1212).
- Daily health: source-liveness problems found after publishing are reported
  by the separate `Source health alert (site published)` job (#1213); the
  `update` job stays green when it published. First observed in run
  48655536029 (10 December, metadata-only): `update` succeeded and deployed
  `44c7811069`; the alert named NSC `access_challenged` and the VPCP governed
  handoff (last healthy 1 December).
- Campaign close, 10 December: main `3eee96a512`, Pages `44c7811069`, DB at
  migration 0026 (committed by `ef7142edef`; `verify_db_current` clean; Korea
  attempts unchanged at 76). Run 48655536029 collected nothing and recorded no
  run date, so the first full Daily on this code is the scheduled New York
  11 December run: it alone can demonstrate collection, the Korea stage
  split, `ipr-claims-v3` releases and conflict recovery.
- Spend, 5–10 December (dispatched Dailies through 14 December):
  - Private ledger: $0.05 monthly (DAPA lane), $0 one-time.
  - Baseline: 23 runs, $0.72.
  - VPCP: $0.35 of $10.
  - Dispatched public Dailies cost $7.85, none ledger-enforced:

    | Run | Cost | Classification (2026-12-10 close-out decision 2) |
    |---|---|---|
    | 47551096529 | $1.40 | Baseline: replaced 5 December, which had no scheduled spend in `llm_usage.jsonl` |
    | 47966321813 | $2.34 | Baseline: replaced 7 December, which had no scheduled spend in `llm_usage.jsonl` |
    | 48504423751 | $2.04 | Baseline: the 10 December run that recorded the date; the scheduled slots failed before any model call |
    | 47707428613 | $0.01 | Incremental: 6 December's scheduled runs had already spent |
    | 48493844343 | $2.06 | Incremental: the failed first 10 December attempt; no usage record, cost from the run log |
    | 49191738620 | $1.93 | Incremental: dispatched 14 December 01:26 UTC to admit the reviewed MINDEF and USCC recoveries; 13 December already had scheduled spend (ledger row recorded 2026-12-14T01:59) |

  - Incremental total: $4.00 of the $7.00 `extra_unscheduled_runs`, inside the
    $25 monthly aggregate. Nothing was reallocated.

## 13 December 2026 — metadata Records and retained readings

The shared Record renderer projects the admitted AFP, NSC and Kemhan link
registers through their source-specific readers, and USCC through the custody
parent joined to the admitted listing. The metadata page uses the same route
as a later explanation. Desk and month link indexes continue to work in the
page-only publisher jobs, which do not deliver new Record pages.

At public `b6b2986d00`, offline rendering adds 250 metadata pages: 87 AFP,
161 Kemhan and two USCC. The existing NSC parent has an explanation. Fifteen
Kemhan references and both USCC links already had Archive entries; those
entries keep their separately permitted labels and citations. The remaining
233 links become searchable. AFP 1418 remains link-only under the 20 October
machine-publication exclusion. No model result is admitted by this projection.

At private queue `4735dd7fb5`, none of the 65 current AFP, Kemhan and DAPA
analysis/quality failures had a fact-count diagnostic. These are first failure
codes. In a replay of six private artifacts per family, reducing a held AFP
or Kemhan reading to a single sentence let unsupported causal wording pass
the existing lexical checks. Automatic salvage on that basis was rejected.
The Korea Daily held rows had no retained English to publish from the
public ledger. The Korea two-claim contract also covers a separate reviewed
editorial product. A count change there does not recover a Daily translation.

In the expanded prepublication audit, 93 matching recent artifacts contained
162 fact-bearing readings. All 77 AFP, 78 Kemhan and seven DAPA readings had
two facts. All ten retained VPCP document drafts had three facts. None of the
12 held VPCP rows had an affirmative review of the complete draft.

Of 35 stored English claim readings replayed under `ipr-claims-v3`, eight
passed. Three of those eight were absent from production at baseline. Four
of ten deliberately unsupported variants also passed. A passing verifier
result alone therefore cannot authorize recovery. Recovery requires an
independent check bound to the exact output.

The four passing variants exposed one gap: no check read the sentence's own
words against its primary passage. `verify_claim` now ends with two
deterministic checks under fixed hold codes. With
`daily_claim_wording_unsupported`, every word outside the attribution must
occur in the primary passage. The only exemptions are plural and
verb-inflection folding (-ed, -ing, -ion; never derivations such as
"secured" for "security"), numbers, months and ordinals (which the date
checks compare), closed-class words, and three phrase linkers. With
`daily_claim_relation_unsupported`, a subject word must precede the
action's first predicate word, or follow it as a passive agent ("reviewed
by ..."). This is a word-order rule, not a parse. Both checks run last, so
every earlier hold keeps its code. `ipr-claims-v3` and every prompt text are
unchanged, so no quality digest moves and no paused item resumes without a
new failure signature.

All four variants now hold, and the six that already held keep their codes.
Of the ten distinct stored claims that previously passed, nine still pass.
The 18 November MINDEF claim now holds, because its "both" appears only
outside its primary passage; the claim is true to the full release. Its
recovered output was signed before this change, and admission does not
re-verify claims.

A later fix covers cited passages that hold only part of a sentence: a
sentence over 480 characters, a claim-grounded sentence wrapped onto the next
line, or one broken at a full stop that does not end it (as in "Brgy."). The
older checks saw only the cited piece, so a word such as "will", "set to", or
"not" elsewhere in the sentence could be lost. A last check now reads the whole
sentence. Each listed word for a plan, a possibility, an ability, a condition,
a negation, a cancellation, or a claim must also appear in the output sentence.
So must the source named after "according to". Otherwise the output holds as
`daily_modality_or_contradiction_hold`. The check runs after the other
word checks, so an output they already hold keeps its code; an output that only
the later category or provenance check held may now carry this code instead.
Cited evidence, passage IDs, prompts, and quality digests are unchanged. A
replay of the 405 retained readings (274 with a relevant reading to check)
changed no verdict, but only 3 of their 390 retained facts cite a cut passage,
so the replay says little about how often this check will hold. The rule is a
word list.
It does not read meaning, it does not see who "said" something, and it adds
nothing to a passage of complete sentences. It matches exact word forms, and a
blank line usually ends a sentence, so a sentence wrapped across one can still
lose a word.

Measurement (13–14 December, blind generators given only the ten stored
claims and their source text). A first round of 40 unsupported and 30
faithful variants shaped the inflection and passive rules, so only the
second, untouched round counts. Of its 40 unsupported variants, the old
checks passed 20 and the new ones pass 7: all out-of-passage additions and
status, scope and frequency shifts now hold, 4 of 7 role swaps hold, and 1
of 5 in-passage recombinations holds. Of its 30 faithful restatements, the
old checks passed 25 and the new ones pass 15. The ten new holds are words a
careful editor adds but the passage does not use ("held", "comprising",
"covering", "located", "the two"). A paused item is not retried at the
same versions, so the cost is withheld explanations, not added model spend.

Not covered: in-passage recombination. A sentence built only from
primary-passage words can still drop a co-actor, swap two counts, narrow a
list or reattach a phrase. For example, "from both armies" shortened to
"from the Singapore Army" passes. The rule above still stands: a passing
result alone cannot authorize recovery.

Live check, 14 December: independent reviewers read each official page
against the 23 live machine explanations from MINDEF, JCG, NSC, AFP and
Kemhan. 16 are fully supported. The NSC page refused the fetch (HTTP 403),
so its summary is unchecked. 6 show wording drift. Two of those were
contested and went to three-lens panels. The 5 December MINDEF speech was
judged not material, 3 to 0. Its summary credits "MINDEF" for President
Tharman's words and writes "the parade square of the SAF" for "this parade
square". The 24 November Kemhan Kendari meeting is unresolved. The panel
voted 2 to 1 against materiality, but the dissent came from the status
lens. The summary says Kemhan and TNI "are working to formulate" a land-use
plan; the page only hopes ("diharapkan") that coordination will produce one.
That is a status overstatement: a hope stated as ongoing work. The founder
approved a correction the same day (DECISION_LOG, 14 December). The Record
now shows the corrected explanation and a dated notice. The correction is
pinned in `config/record_corrections.json`. Two drifts recur: crediting the publisher rather
than the speaker of a published speech, and hardening an Indonesian hope
into ongoing action. Each is a candidate for a reviewed prompt revision,
not for this verifier.

### Verified delivery and saved Archive selections

Daily run [49191738620](https://github.com/VSSpowerlifting/IndoPacificRecord/actions/runs/49191738620)
published `93aa484c7b` to Pages `bcfa2200f0` after #1218. The manual run
admitted the three independently checked, previously paid readings from
the private recovery. The two USCC versions retained seven attempts each
and the MINDEF version retained one. The separate NSC liveness alert fired
after publication. This run does not establish unattended recurrence.

The HTTPS Archive contained 3,678 rows, including every Record URL from
the 3,624-row candidate. All 250 additional pages matched the deployed
revision. Of these, 247 carried only link metadata and three had already
gained explanations (AFP 1473 and both USCC releases). The 18 November
MINDEF release gained its explanation at its existing URL. All three
recovered explanations matched the independently checked output digests,
public DB rows, Archive entries and HTTPS pages.

The Archive research list previously stored only component IDs. Replaying
the published MINDEF transition dropped the saved selection when the
metadata ID became a machine ID. The list now stores the unique canonical
IPR URL where available and reads earlier IDs against the current index.
Exports use the current component and citation. A selection already lost
from browser storage cannot be reconstructed.

## Source-family state — 8 December 2026

Evidence: tracked `pla_watch.db` at `03caa62a2f` (the 7 December Daily),
the private queue `state/shared-daily` at `ec5ce03`, the run receipts named
in "7–8 December" below, and HTTPS readback by `curl`. "Released" counts
admitted machine explanations. Authority for the next actions was then the
5 December directive and the 7 December founder decisions; the 10 December
decisions above supersede its milestone framing (`DECISION_LOG.md`).

| Family | Stage reached | Blocker | Next action |
|---|---|---|---|
| Kemhan Berita | Activated; 5 released; link metadata admitted 8 Dec | 7 signed holds | Diagnose holds; +2 attempts only after a material repair |
| AFP | Activated; 11 released | 19 signed holds | #1155 (replayed original, image-only holds) |
| NSC | Activated; 1 released | Publisher `access_challenged`, last healthy 17 Nov; the only failing check in the 7 Dec Health gate; not bypassed | None in engineering |
| MPS (Vietnam) | Activated; 9 articles; second-pass processing repaired (#1168, #1171) | 2 records held after both repair attempts (`E_SECOND_PASS`) | Founder reconciliation of passing candidates |
| VPCP (Vietnam) | Activated; metadata refreshes daily | Handoff run 47731777626 admitted 0 | Read back the next scheduled handoff |
| MND (Korea) | **54 Korean originals live** (beyond the removed 50 ceiling, #1195); PDF-only releases recovered (#1196) | (8 Dec) English Records needed human review: 43 drafts delivered privately, 40 unreviewed; 44 and 41 by 10 Dec. D4 removes routine review | Standing writer admits 4 a run. Inferred, not shown: 156791981 and 156792298 come next (the 8 Dec run held one candidate it does not name). First unattended PDF collection is the next scheduled MND run. Pagination trigger below |
| DAPA (Korea) | Stage 1 private processing on schedule | Stage-1 private review | #1167 after that review |
| PLA Daily | Live legacy pipeline; 1,943 articles on 20 December | Items posted late are accepted up to 65 days back on the pages read (20 December). Catch-up reaches back up to seven days and 5 listing pages a section, but never further than the publisher still lists (on 19 December top news went back about five days). The 23-30 Nov gap is partly recoverable by dispatch (`recover_source`/`recover_date`/`recover_lookback_days`/`recover_max_listing_pages`: collect only, then the ordinary run drains): about 13 items, mostly from low-volume sections. Top news from those days is no longer listed and is lost; model-input rights open | D7 |
| MOD China | Live; 306 articles | Catch-up reaches back up to 30 days, for one section or the whole site. Model-input rights open | D7 |
| Xinhua Military | Live; 383 articles | Catch-up reaches back up to 12 days. Model-input rights open | D7 |
| China Military Online | Live; 336 articles on 20 December | Items posted late are accepted up to 65 days back, on three pages a section (20 December). Treatment of its rights notice is a founder decision | Unknown until decided |
| Global Times | Collecting again: 126 articles (7 new on 7 Dec), 125 analysed | GT 1375209 stays withheld | None; watch the next runs |
| Japan MOD | Links only | Terms page 403s automation; no MSIP allowlist | D5 deferred |
| JCG | Activated 13 Nov; 2 released | 1 signed hold (9703); 9681 paused as deterministic | Material repair before any extra attempt |
| MINDEF | Recurring; 1 released (20nov26-nr2, `sg-analysis-v10`) | 3 records claim-held in run 47950096270 (model output; the one strict-check case is also a genuine excerpt) | Scheduled retries under existing ceilings; no verifier or prompt change (8 Dec assessment) |
| USCC | Activated 22 Nov; 0 released; grants carried v4→v5 (#1193) and, with founder approval on 8 Dec, v5→v6 (#1199) | `returns` paused at 7/7 (model invented a short name); `departs` pending at 5/7 is the only remaining path | `departs` attempts 6–7 run at `us-uscc-analysis-v6` on schedule |

PACOM is a frozen 9-link reference list with no originals. U.S. desk coverage
is Treasury and BIS official-link metadata, USCC listing metadata and PACOM
links; it has no machine explanation until USCC releases one.

## Research-first governance reconciliation — 4 November 2026

The [canonical source-use standard](../../CONTENT_AND_DATA_RIGHTS.md#7-research-first-source-use-standard)
replaces blanket publisher-letter prerequisites with documented use-specific
legal bases. The [eight-desk account](EIGHT_DESK_OPERATIONAL_COMPLETION_PLAN.md#61-source-use-reconciliation--4-november-2026)
indexes actual policies, supported uses, restrictions and owner decisions.
This candidate reconciles agent/shared-desk/editorial instructions and the
offline typed private-synopsis decision vocabulary; it does not change runtime
source eligibility, manifests, sealed policies, allowed fields, holds or switches.
The synopsis validator retains its owner/source-version checks and all false
dispatch/publication outputs. Its expanded `SYNOPSIS_RIGHTS_BASES` is separate
from the legacy `RIGHTS` imported by Vietnam, so MOIT and existing MPS/VPCP
source-specific limits do not broaden. No shared-engine migration is claimed.

The private governance companion is based on `a3f6299`; founder-approved public
policy merges first, private references second. Final PR/head/check evidence
belongs in the paired PR bodies. Neither merge activates a source or deploys
behavior. ChatGPT Project Source installation is separate from Git changes and must be
verified against actual Project settings and source readback. Use the canonical
[`CONTENT_AND_DATA_RIGHTS.md` §7](../../CONTENT_AND_DATA_RIGHTS.md#7-research-first-source-use-standard)
and source-specific decisions, not the retired 4 November amendment draft.

## Current boundaries and required convergence

| Desk | Existing integration to preserve | Required convergence | Source-specific boundary |
|---|---|---|---|
| China | `pipeline.py`, ordinary article queue, existing collectors and URLs | Adapt the established record path to the common source/component interface without a bulk rewrite | Chinese terminology, source attribution, actual language and publisher-specific rights; no foreign desk inherits these permissions |
| Singapore | MINDEF boundary in `core/mindef_public_boundary.py`, `core/mindef_permissions.py` and pipeline/renderer holds | Express restrictions through the same permitted-component projection; remove scattered special handling only after equal or stronger enforcement | PR #913 merged; retained evidence is private. Founder standing authorization (see [decision](../engineering/SINGAPORE_MINDEF_DAILY_COMPLETION_2026-11-09.md)) lets MINDEF run as one disabled-by-default `DailySource` (`sg_mindef_releases`) with link-only parent table (m0022): private English-original custody, bounded model input, independently written MINDEF-attributed explanations. Original text and media stay private; the two speech releases stay excluded; activation, spend and release remain separately authorized |
| Korea | `core/korea_corpus_bridge.py`, `processing/korea_shared_queue.py`, original-text and reviewed-English registries; [bounded timestamp-admission repair candidate](../engineering/KOREA_DESK_OPERATION.md#current-repair-phase--2-november-2026) | Common checkpoints/admission and a record assembled from permitted components; this repair does not migrate the dispatcher | HWPX fidelity, verified licence scope, source/version exclusions and reviewed English; DAPA metadata permission is separate |
| Philippines | `processing/daily_intake.py`, `processing/daily_runner.py`, AFP/NSC validators, `daily_machine_records`; source-definition pilot merged in PR #928; manual production manifest `desks/philippines/manifest.json` and governed dispatch (runtime migration 3, review candidate) | AFP and NSC registry, lifecycle dispatch, screening and machine-record projection share `core/daily_sources.py` following merged PR #928; admission runs through `pipeline.run_governed_manual_sources` with every other manual source; broader cross-desk convergence remains | AFP first-party title and prose use a separate version-pinned component on the existing Daily Record; first delivery and recurrence require production receipts. NSC originals stay private and the source identities, attribution and holds remain distinct |
| Indonesia | Same private intake/runner as Philippines, Kemhan validator and Indonesian quality checks; source-definition pilot merged in PR #928; manual production manifest `desks/indonesia/manifest.json` (runtime migration 3, review candidate) | Kemhan uses the same shared registry, caller paths and governed dispatch as AFP/NSC; source-specific evidence/policy stays authoritative | Preserve accepted output, version bindings, Yonif TP 880 hold, source-use decisions and bounded spend; no new paid attempts are authorized |
| Vietnam | `core/vietnam_corpus_bridge.py`, `core/vietnam_daily_handoff.py`, MPS/VPCP source decisions and factual QA; run-result reporting through the governed dispatcher in review candidate #953 | Common transport, checkpoints, admission and allowed-component interface; preserve source-specific document checks | Private originals, issuer versus decision-maker distinction, formal-document evidence, sealed source-use decisions and prior held/settled versions |
| Japan | Isolated shadow RSS/PDF collection under `shadow/jp_mod/`, `core/japan_mod_official_links.py` and public link admission; manual production manifest `desks/japan/manifest.json` registering only `jp_mod_news_ja` (runtime migration 3, review candidate) | Same metadata/component projection and delivery contracts; link admission runs through the governed dispatcher rather than a separate Daily step; no separate Japan publisher | Retrieved/verified news-PDF metadata only under current grant; challenged HTML and all excluded original/model/media uses remain excluded; JCG English HTML releases (`jp_jcg_press_en`) are one disabled-by-default `DailySource` on the existing private custody ref `archive/japan-jcg` with a link-only parent table (m0023): published HTML article text only under the PR #1015 standing basis, PDL 1.0 source attribution and edited-content notice on every Record, PDFs/media never collected or admitted. Before model input and signing, `core/japan_jcg_rights.py` binds each stored text to its authenticated raw HTML capture at the pinned custody revision, verifies the captured publisher terms (`/questions/post-1.html`, captured every collector run, at most 7 days old) through the standing contract, and holds item-specific rights notations, third-party prose and privacy/secrecy markers. A failed terms capture does not abort the collector run: it is recorded as `listing_report.site_terms`, the run re-signs, and every row is held on the newer failed attempt. Such a source-wide evidence lapse (`JCG_RESUMABLE_HOLDS`) keeps each queue entry's attempts and output, neither releases nor withdraws it, and resumes it once a later run captures valid terms; changed or conflicting terms and item-specific holds are withdrawn and never resume without review. When the terms page and the listing both fail on transport (503/404, timeout, 401/403, access challenge, or robots.txt unreachable, recorded as `site_terms: not_reached`), the run stays a failure in its ledger (no shadow day) but is marked `jcg_source_outage_hold` and exits 0, so the existing link bridge and shared processing re-sign from it and hold the previously queued output; a listing failure with valid terms still fails the collector. The signed link envelope carries the latest run's `source_evidence` codes, and a failed or refused terms page sets the `jp_jcg_press_en` run-result row (the source-health report) to `fetch_failure`, `timeout`, `auth_failure` or `access_challenged` with `jcg_site_terms_unavailable` / `jcg_site_terms_access_refused`, instead of a quiet day. Not covered: a run that fails before writing its ledger, or a broken private workflow, still leaves the last envelope admissible; the public side has no envelope age bound. PR #1045 (founder activation, merged 13 November as 8cfb75aab1) registers it and turns on its policy; `JP_JCG_LINKS_ENABLED` is the single public rollback switch for both parent links and machine outputs. Since 1 December (#1139) its English output is checked by claim grounding (`ipr-claims-v2`; prompt `jp-jcg-analysis-v5` since 5 December, a 3-4 candidate rule checklist). A failed claims call (the analyzer's relevance-only partial) holds and counts the attempt as `daily_claims_analysis_failed`, not the legacy verifier's misleading `daily_summary_invalid`; the same applies to the MINDEF and USCC claims families. The JCG shadow qualification workflows are redundant once the shared lane is read back live and are retired then (index cross-section rows remain disclosed exclusions, not identities, per `shadow/jp_jcg/README.md`) |
| Taiwan | [MOFA](../../desks/taiwan/manifest.json) in shared Daily. The desk also links two published Briefs and their selected official citations. | Admit corroborated English metadata through the shared document tables. Check maritime access from the editor job. | No body retrieval, automatic writing, defense ministry or Legislative Yuan collection. |
| US reference | Existing `core/us_*` metadata adapters and source-specific release paths | Common source-link identity, projection, admission and delivery | Keep publisher access restrictions and narrow source scopes; this does not authorize a broad US collection program |

Taiwan's `research.related_briefs` selects already published, source-linked
Briefs by slug. The Archive filter applies the topic to the analysis alone.
The desk links only to existing official citation pages for exact
`research.citation_hosts` cited by those Briefs. The selections leave source assignments and
editions intact. The automatic writer receives no evidence from them.
The daily editor page shows the last comparison and recent references on other desks.
The weekly writer receives no new eligible text.

**Owner decision, 26 December 2026.** Benjamin Yang approved Taiwan activation
and separately answered “Approve daily collection and verified metadata publication”
for first-party MOFA feeds, the Bureau’s [open dataset 179037](https://data.gov.tw/dataset/179037)
and Coast Guard news where access checks pass. The [ministry notice](https://en.mofa.gov.tw/cp.aspx?n=1390)
and [Coast Guard notice](https://www.cga.gov.tw/GipOpen/wSite/ct?ctNode=3233&mp=999&xItem=28755)
and the dataset’s terms specify [OGDL-Taiwan 1.0](https://data.gov.tw/license).
Attribute the agency, year, official link and license. Keep the title, date,
URL and verification hashes. Exclude bodies, media, other people’s work,
separately credited or restricted material, and AI use. This decision applies
only to those uses under [§7](../../CONTENT_AND_DATA_RIGHTS.md#7-research-first-source-use-standard).

Only MOFA passes the initial access check. The [feed directory](https://en.mofa.gov.tw/Rss.aspx?n=1447)
identifies Press Releases and Statements and Responses. Daily checks robots,
the grant and the two first-page indexes and feeds, six requests maximum,
spaced by at least two seconds. No item page is requested. Both the index
and its feed must agree on all three fields. Source windows can diverge.
The run receipt counts unmatched index rows and binds the capture hashes.
The first dated admission is separate from scheduled runs and cannot establish
a last successful Daily. A changed grant, bad response, or no overlap stops
admission. The maintainer can set `DAILY_ENABLED` in `core/tw_mofa_links.py`
to false to pause checks while preserving verified history.

The maritime hosts timed out during access checks. The private editor job
checks only their robots rules. Verify access and the publisher’s fields before
adding either family. MND excludes the automated reader. Legislative Yuan
remains a research reference. Neither is probed.

These are required destinations for all desks, not optional per-country plans.
Existing adapters and negative tests are retained where they encode real source
differences. A map entry does not permit deactivation of a working path.

## Implementation order and ownership

**DAPA source-use qualification, 3 November 2026:** five authentic preserved
HWPX versions passed integrity/structure checks; three stored originals replay
exactly. All five article captures carry text-only Type 0 notices, but applying
that scope to DAPA-authored HWPX prose and authorizing substantive source uses
still need the founder decision specified in the
[Korea operation qualification](../engineering/KOREA_DESK_OPERATION.md#dapa-original-source-qualification--3-november-2026).
Existing four public DAPA links,
private custody, failed-batch and semantic holds remain intact. No adapter,
model call, common dispatcher change or activation occurred; #950 stays separate.
Under the founder's offline-only Type 0 working basis, the follow-up
[original-to-record candidate](../engineering/KOREA_DESK_OPERATION.md#offline-original-to-record-candidate--3-november-2026)
selects body prose from SHA-pinned versions: `156786758` is the private
candidate; joint `156786687` and heading-variant `156786759` hold. No semantic
review, model input or public use is authorized. The 4 November
[decision candidate](../engineering/KOREA_DAPA_SOURCE_COMPLETION_DECISION_2026-11-04.md)
adds hash-bound replay of the article's Type 0 text notice (now required for a prose CANDIDATE) and sets
out options A–C for the HWPX prose; nothing is activated and no DAPA
standing-rights policy entry is added.
On 7 November the founder adopted standing conditional eligibility under
option A, and DAPA became one disabled-by-default `DailySource` profile
(`kr_policy_dapa_releases`) in the shared lifecycle, with migration m0021 so
machine rows can reference Korea official-link parents. All policy flags are false and the desk is unregistered.
An offline rehearsal with synthetic processing output carried `156788018` and
`156786758` from candidate to rendered Record in isolation; the
[activation proposal](../engineering/KOREA_DAPA_SOURCE_COMPLETION_DECISION_2026-11-04.md#9-shared-pipeline-integration-7-nov-2026-and-activation-proposal)
lists the remaining owner decisions.

**Indonesia recovery candidate, 2 November 2026:** shared intake preserves
deferred retry/QA dispositions; the existing private runner retains parsed
readings with immutable source/version and attempt context in its already
uploaded private handoff directory. No QA, source policy, retry reset, queue
selection, workflow or activation change. The medical v4 record is already
live; newer ADMM-Plus output remains QA-blocked and historical rejected readings
are unavailable. See the [current source checkpoint](../engineering/INDONESIA_SHARED_DAILY_2026-10-27.md#current-checkpoint--2-november-2026-recovery-review-candidate)
for real run/state pins, no-cost replay, release boundary and exact next action.
This candidate does not certify recurring new delivery or replace #950/#954.

1. **Shared source/component and lifecycle integration:** use the already shared
   Philippines/Indonesia lane as the first bounded implementation. Replace real
   hardcoded registration/handoff behavior, preserve accepted output and budgets,
   and route existing public consumers through the same allowed projection.
   Do not merely add unused abstractions. Review public/private changes together
   where essential; do not change live flags as part of the refactor.
2. **Other current paths:** migrate Vietnam, Korea, Japan, US reference, China
   and Singapore in bounded phases against that proven interface. Every desk is
   in scope of the standard; no one is required to migrate all production lanes
   in one PR. Preserve real source restrictions and remove replaced active
   branches after parity, rather than layering a third path over them.
3. **Qualification and delivery separation:** implement trusted exact-revision
   qualification and runtime checks, then replace Daily's redundant development
   suite gate. It may proceed as its own bounded engineering phase; it must not
   use this documentation as evidence that a reusable qualification exists.
   Coordinate the final snapshot renderer and single public writer with source
   migrations; never allow less-tested code or invalid projections to publish.

Only mark a row or phase implemented when real callers use the common mechanism
and the replaced active path is removed or its temporary compatibility need is
explicit. Record the implementation PR/SHA and applicable verification here,
replacing this baseline rather than appending a session diary. A release requires
separate actual authorization and verified deployment evidence. Do not manufacture
completion percentages or launch clocks.

## Coordination at the baseline

- Public PR #895 is open and proposes exact-identity grouping of public record
  components. Inspect and reuse compatible work; do not assume it is merged,
  overwrite its branch or duplicate its proposed `core/public_records.py`.
- Public PR #919 is open for model-task controls. This migration does not change
  incumbents, qualify cheaper models, or take over that PR.
- PR #913 and #920 are merged at this baseline. Their merge is not a fresh
  production/readback certification. Verify the relevant live state only when a
  release task needs it.
- Preserve current private custody refs, signatures, ledgers, accepted Kemhan
  results and all prior model spending/holds. Use the explicitly assigned private
  companion; never copy private source evidence into a public PR.

## Current phase receipt

**Architecture guidance merged:** public PR #925 at `a8f151973b4e1a68103a3f77f5b250e7c3e6ee8a` and private
PR #33 at `f956de3ded4cd23ae52ddcce58055fb125fea8f3`. These are engineering
rules only; no production source/model or workflow flags changed.

**Runtime pilot PR #928 merged (30 October 2026; merge commit `d2feb72b4ca6a7d55700abad0b3659a6785b5cd5`):** AFP, NSC and Kemhan register
in `core/daily_sources.py`. Actual Daily intake, processing, runner, screening,
fetch and machine-record projection callers consume the shared definitions.
Replaced family branching, repeated prompt allowlists and NSC checks were
removed; private signer `REFS` is intentionally a derived compatibility view.
All six existing released-machine-record projections are byte-identical in the
frozen comparison. Unchanged source-policy bytes, custody, holds, budgets and
activation remain mandatory. The pilot's independent pre-integration CI passed
8,291 tests, isolated rendering/validation and tracked DB/output preservation;
pre-integration CI alone is not evidence of a production release or live delivery.

**Shared Daily throughput (11 November 2026 candidate):** `processing/daily_intake.py`
processes up to the source policy's `max_records_per_run` (validator maximum 8)
inside one unchanged per-run estimated-cost reservation; a record that does not
fit waits without a counted attempt. Every committed source value stays 1 until
a source-specific founder decision raises it. The released-Record policy binding
hashes that count at its original value, so a capacity decision does not
withdraw released Records while any other policy drift still does. English
evidence passages are whole neighbouring sentences (from `ph-analysis-v14`,
`sg-analysis-v3`); factual QA is unchanged and no model call was made.

**Runtime migration 2 (official-link read-path candidate):** the actual
readers for Japan MOD, Vietnam ministry official links, Philippines AFP/NSC and
Indonesia Kemhan all request admitted SQLite rows through
`core.regional_official_link_release.read_admitted_link_rows`, one
parameterized read from the existing regional official-link table. The
replaced per-country/per-family SQL queries have been removed.
All source-specific URL, attribution, policy, hold, issuer, proof and
date verification stays with the original readers; this shared transport
does not infer new public components, perform admission or authorize source
reuse. One focused synthetic family-isolation test supplements the
existing real migration/renderer/negative fixtures. This work is a
**review candidate**, not a merged, deployed or live-verified release.

**Qualification/Daily split ([PR #935](https://github.com/VSSpowerlifting/IndoPacificRecord/pull/935), engineering review candidate):** Daily calls
`scripts/code_qualification.py` to compare its actual checkout and environment
with authenticated full main-push run/attempt/job evidence. PR synthetic-merge
assertions cannot certify themselves; reviewed code is qualified on main and
that qualification survives explicitly classified data growth.
Unknown changes, environment drift or unavailable evidence retain the original
full-suite fallback. Runtime migration/schema, DB preservation, reconciliation,
admission, rendering, output validation and publication/readback controls remain.
Offline tests use disposable snapshots and mocked GitHub evidence; final PR CI
must pass before integration. No production workflow or source activation is
authorized by this phase. Initial reuse requires a full successful main-push
offline run with the new workflow version after integration; old runs cannot
certify themselves. The existing offline workflow gains the main-push trigger
and a bounded data-only lane, with no new job or required status.

**Runtime migration 3 (manual production registration and one governed
dispatch; review candidate on `claude/indo-pacific-record-desks-c2452e`):**
`desks/philippines/manifest.json`, `desks/indonesia/manifest.json` and
`desks/japan/manifest.json` register AFP, NSC, Kemhan and the Japan MOD news
feed (`jp_mod_news_ja` only) as **manual** production sources on desks whose
registry status stays `shadow` and non-collecting; `desks/registry.json` now
points at these manifests instead of `shadow/` ones, and `shadow/*/manifest.json`
stay separate and unchanged. `migrations.runner.apply_all` syncs the rows into
`desks`/`institutions`/`sources` at Daily's migration step, so every manual
source has a production source row before the pipeline runs.
`pipeline.run_governed_manual_sources` dispatches every manual source through
one `GovernedAdmission` table (`_governed_admissions()`): the Korea bridge, the
three Daily families through `processing.daily_runner.intake_family`, and Japan
official links through `scripts.admit_japan_mod_official_links.run`. Each writes
a `source_run_results` row with the shared disposition: `SKIPPED_DISABLED`
while the existing owner activation variable (`IPR_PRIVATE_DAILY_ENABLED`,
`JAPAN_MOD_OFFICIAL_LINKS_ENABLED`, `KOREA_DAILY_AUTOMATION_ENABLED`) is absent
or source-use policy withholds unattended release; `OK`, `OK_ALL_DUPLICATES`,
`OK_NO_PUBLICATIONS` or `OK_ALL_FILTERED` (`held: <codes>`) from the receipt;
`ADAPTER_ERROR` carrying only the fixed hold code on a hold, never source text;
`FETCH_FAILURE` when activation is on but no signed envelope arrived;
`LISTING_FAILURE` when `refs/remotes/origin/shadow/jp-mod` is not fetched.
Replaced paths removed: `processing.daily_runner.public_intake` and its Stage 14
call, and Daily's separate `python -m scripts.admit_japan_mod_official_links`
step (that workflow step now only fetches the collector ref; the pipeline step
receives the same activation variables, whose values are unchanged). The public
Daily still fetches nothing from these publishers; only verified link metadata
or signed machine output enters through these rows, and no original document
reaches the public record. `core.viewmodel.SourceView` carries `access_method`
so desk and source pages label these rows "enabled for governed admission".
The four manual slugs also carry authority tier A in `processing/dedup.py` beside
the other registered sources.
Verification: new `tests/test_manual_source_definitions.py` (registration,
dispatch dispositions, liveness) plus the updated roster/contract tests, the
full offline suite (its only failures also fail on the unchanged base commit:
macOS WAL `-shm` retention in the NSC/Vietnam sidecar tests, `/private/var`
realpath pins, missing Playwright/gpg/docx/evidence-store fixtures),
`scripts/validate_output.py` at the 10 governed warnings, and a local
`site/render.py` inspection (new desk/source wording; the three shadow-era
Japan source pages are no longer rendered). Generated `output/` and the
tracked `pla_watch.db` are deliberately not committed in this change: Daily's
migration step inserts the rows and its render republishes the pages.

**Runtime migration 4 (US reference families through the same dispatcher;
review candidate on `claude/indo-pacific-record-desks-c2452e`):**
`desks/us-indopacific/manifest.json` registers `uscc_press_official_metadata`
and `us_treasury_press_official_metadata` as **manual** production sources
(authority tier A, `official_statement`, institutions `us_uscc` and
`us_treasury`, English) on a desk whose registry status stays `access_blocked`
and non-collecting. `desks/registry.json` points at that manifest and its first
limit sentence now says what the two registrations are; `has_production_records`
stays false, the owner-approved Pacific Command wording is unchanged, and the
shadow DVIDS manifest under `shadow/us_indopacom` stays unwired.
`pipeline._us_metadata_admission` adds one `GovernedAdmission` per family that
reuses the existing importers (`scripts.admit_uscc_official_metadata.run`,
`scripts.admit_us_treasury_official_metadata.run`) and their fixed-code holds
(`USCCAdmissionHold`, `TreasuryAdmissionHold`) unchanged. Dispositions:
`SKIPPED_DISABLED` ("preserved source history not delivered to this run") when
the workflow hands the pipeline no checkout path (`IPR_USCC_SOURCE_CHECKOUT`,
`IPR_US_TREASURY_SOURCE_CHECKOUT`); `LISTING_FAILURE` with
`uscc_source_checkout_unavailable` / `treasury_source_checkout_unavailable`
when the path has no `.git`; `OK` with the receipt's new-record count or
`OK_ALL_DUPLICATES` when it admitted nothing new; `ADAPTER_ERROR` carrying only
the fixed hold code on a hold; any other exception reported by type name only.
No new activation variable exists: the standing owner approval of 15 October
2026 (`docs/engineering/USCC_METADATA_ONLY_PRODUCTION_RELEASE_2026-10-15.md`,
`docs/engineering/US_TREASURY_LIVE_METADATA_ADMISSION_2026-10-15.md`) governs
these admissions exactly as it governed the retired jobs, and the gate is
whether Daily delivered the preserved history. Daily gains one
`continue-on-error` step after the Japan collector fetch that clones
`shadow/uscc-press` and `shadow/us-treasury-press` into `runner.temp` with the
workflow token, and its pipeline step receives the two paths, so one job runs
migrate → verify → clone → admit → render → commit `pla_watch.db output/` →
deploy. Retired from `uscc_verified_official_links_release.yml` and
`treasury_verified_official_links_release.yml`: the `production-metadata-page-only`
writer jobs, their `push`/`workflow_run`/`schedule` (22:17 and 22:31 UTC)/
`workflow_dispatch` triggers and the `daily-update` concurrency claim; each
keeps only its `isolated-render-contract` pull-request rehearsal, which writes
nothing to main, the database or Pages. `us_metadata_migration_preflight.yml`
now also runs for Daily edits. (6 December 2026: both rehearsals and
`us_metadata_migration_preflight.yml` were retired as duplicates of
`offline-checks`, whose full suite runs their test modules on every code
change; Daily's admission path is unchanged.) Two operational consequences are deliberate:
admission follows Daily's schedule (nominal 12:23–14:23 UTC crons; GitHub
scheduling delays actual starts by hours) instead of the evening
crons, so an observation committed after Daily is admitted on the next run
(the importers are append-only and idempotent; since 19 December 2026 a day
may hold several captures, read in capture order, and a link listed with a
different date is held alone as `admitted_source_identity_changed` in the run
detail while the rest are admitted); and the retired jobs'
refusal of a moving source branch is replaced by the importer pinning each
run to the clone's HEAD (`source_commit_sha` in its receipt). BIS is excluded
on purpose: its release is bound by its owner document and
`tests/test_us_bis_verified_official_links_release.py` to a `workflow_run`
event with REST-authenticated run attestation, which this dispatcher does not
reproduce. Both slugs carry tier A in `processing/dedup.py`.
Verification: `tests/test_manual_source_definitions.py` gains
`TestUSMetadataGovernedDispatch` (importer/hold reuse, no activation variable
awaited, missing clone, dry run, receipt statuses with pinned importer
arguments, hold codes without source text, exception type only, family
independence) and the roster now includes `pipeline._US_METADATA_FAMILIES`;
`tests/test_us_metadata_migration_preflight.py` pins Daily's
migrate → verify → clone → pipeline → commit order and the retired writers'
PR-only shape; roster/contract pins moved to 8 desks and 15 registered sources;
the affected modules (832 tests) pass, `scripts/validate_output.py` reports
the 10 governed warnings, and a local `site/render.py` inspection shows the
desks table at 2 configured / 2 enabled for the US desk, the desk page listing
both sources as enabled with no records, and the two new source pages. The
full offline suite result is recorded in the commit message. PR CI then
showed eight workflow guards still pinning the pre-migration registry (no
Japan production manifest; Indonesia and US `manifest` null); they now assert
the registered state (Japan's manifest lists `jp_mod_news_ja` only and no
Coast Guard source, Indonesia's lists `id_kemhan_news` only, the US desk's
two sources are manual and none is Pacific Command, and the
country-research loop records Vietnam as live with records), while Korea's
deliberately refusing guard in `korea_pages_file_only_release.yml` was
untouched (that workflow retired on 6 December 2026). The push-only `release` job of
`country_research_render_only_release.yml` last ran on `main` on 23 October
2026 and failed at the editorial-research gate; commit `13e658653b`, merged
later that day, repaired the Vietnam page for that gate, and the job has not
been retriggered since. Its later page-scope step still pinned headings the
desks no longer render (`Shadow evaluation` for Indonesia and Japan, the
pre-live Vietnam research heading, and the old `8 declared / 3 collecting`
summary wording); those pins now name each desk's current status-panel lane,
the research section by its heading id, Japan's admitted-links lane, and the
desks summary markup (8 declared, 4 collecting), all checked against a fresh
`site/render.py` build of this branch. The Japan Coast Guard live adapter probe
(`japan_jcg_adapter_proof.yml`, retired 2026-12-06 in #1178) failed on every
branch from 1 November 2026 for a publisher-side reason unrelated to this branch. Generated
`output/` and the tracked `pla_watch.db` are deliberately not committed:
Daily's migration step inserts the desk/institution/source rows and its render
republishes.

(19 December 2026: the desk-only Pages writers, including
`country_research_render_only_release.yml` and
`us_pacom_pages_file_only_release.yml`, were retired. Every row writer named in
this file now commits to main and stops; `publish_site.yml` renders and
publishes the whole site. See `DECISION_LOG.md`, 19 December 2026.)

**USCC narrative path (review candidate, 14 November 2026; built disabled, not
activated):** the 7 November qualifier now runs inside the shared Daily lifecycle
as family `us_uscc_press_en` (`core/daily_sources.py`). It is not a separate
receipts table, which this candidate retires. The links adapter
(`core/uscc_press_links.links_from_custody`) re-qualifies each custody row
against its pinned capture. Eligible rows carry the unquoted narrative
privately and held rows carry a hold code. Migration m0024 adds the link-only
parent `uscc_press_source_records`. Admission also requires the same identity,
URL and date in the existing `uscc_official_source_records` metadata lane,
which is unchanged. The U.S. desk renders admitted machine records, annotates
the matching official links, and feeds the Archive and search projection.

Built with every switch off. **Founder first activation, 22 November 2026**
(`DECISION_LOG.md`): the three policy flags are true within the unchanged
ceilings, `desk_registered=True`, the source is registered in
`desks/us-indopacific/manifest.json`, and the private collector
(`uscc_private_first_collector.yml`, VSSpowerlifting/ipr-source-evidence-private#50)
writes custody and its run ledger on `archive/uscc-press`. Ledgers up to
`20261122T183844Z-45056204824-1.json` are pre-schema and sit below
`USCC_LEDGER_AFTER`; later ones use the shared schema (see the cadence note
below). Nothing runs until
the owner variables are set; `US_USCC_LINKS_ENABLED` unset withholds both public
halves. Seeding production custody from the 3 November archive and any backfill
are not authorized.

**Not complete:** BIS keeps its separate `workflow_run`-bound release and has no
manifest/registry entry; folding it in needs a dispatcher-side run attestation
or an owner decision to drop that binding. The first scheduled Daily run on the
merged branch must show one `source_run_results` row for each of the nine
registered manual source slugs (Korea, AFP, NSC, Kemhan, Japan MOD, USCC,
Treasury, Vietnam MPS and VPCP). The two U.S. families require an
`OK`/`OK_ALL_DUPLICATES` receipt or truthful `LISTING_FAILURE` after a failed
clone. Under runtime migration 5 (#953), the Vietnam families must report
their actual signed-handoff and bibliographic-collector outcomes rather
than the previous artificial `SKIPPED_DISABLED` "no governed admission"
disposition. The Vietnam admission steps still run separately, because the
signed handoff replaces the DB atomically: the governed dispatcher records
their outcomes, rather than repeating admission. The first real scheduled
Daily cycle after integration must verify each family and the failure/quiet
distinction; code integration alone does not certify live recurrence.
MOIT stays unregistered.
`scripts/check_source_liveness.py` is keyed on `articles`, so manual
link/metadata/machine-record sources stay `INERT` even when their
`source_run_results` rows are `OK`; the W1 stop condition needs a liveness
check keyed on `source_run_results`. A missing Daily envelope with activation
on is reported as `FETCH_FAILURE` because the public pipeline cannot
distinguish a private-side outage from a run that produced nothing. Tracked DB
rows for the four manual-source desks appear only after Daily's migration
step; registry-only source views render without institution names until then
(Daily renders after migration, so the public site is unaffected). Remaining
from earlier phases: China and Singapore migrations,
`core/source_publication_contract.py` convergence, source-component grouping
in #895 and model controls in #919. The qualification/Daily split and runtime
migrations 3 and 4 are review candidates, not merged or operationally verified
releases. The #928 merge did not authorize deployment or prove a live HTTPS
publication. Verify final-head checks and any operational readback from actual
CI and release evidence; do not mark the remaining work done.

**Runtime migration 5 — Vietnam source-run reporting (PR #953; 5 November
2026 review candidate):** Reconciled the draft Vietnam-only reporting phase
against merged #950 and current main. MPS reports the signed handoff's
versioned per-family disposition; VPCP combines its own bibliographic
collector's run record with its handoff outcome, with failures never hidden
by successful or quiet peers. No ingestion step, issuer, policy, schedule,
activation or publisher source changed. Required final-head CI and genuine
post-integration scheduled outcomes remain separate evidence.

**Shared private-output fetch recovery ([PR #954](https://github.com/VSSpowerlifting/IndoPacificRecord/pull/954), review candidate):**
*Status 3 November 2026:* merged at `dc7beaa76c` (16:54 UTC); post-merge CI
passed. Scheduled Daily [41705243710](https://github.com/VSSpowerlifting/IndoPacificRecord/actions/runs/41705243710)
processed and published on 3 November: AFP/NSC/Kemhan each admitted zero with
no holds; shared fetch failures were zero. This is authentic authenticated
duplicate-replay evidence, not new-record admission or proof of every recovery
case. The Health gate failed on Vietnam article recency after delivery. Pages
build [41709726446](https://github.com/VSSpowerlifting/IndoPacificRecord/actions/runs/41709726446)
succeeded for `9e729b827feb4f1d7035613b2d3b8329f0cd93be`. Independent HTTPS
readback of `vietnam.html` on 3 November matched its deployed SHA-256
`e34d488b0abcd7c22a6b5f2500531bf086d3cdfed72e5109204f4f013b3fe958`.
Later guard-skipped Daily runs add no operational evidence. #950 originally
merged #954 main in `2dfaa0b4ec`.
AFP/NSC/Kemhan fetching removes stale invocation-local inputs before refresh,
installs valid JSON objects atomically (including isolated rejection of deeply
nested JSON), and reports failed-family counts to the existing post-delivery
Health gate. Authentication, source/version/policy checks and accepted DB rows
remain in the existing admission path; no rights, QA, retries or spending change.

The 3 November integration combines original #954 head
`fc965dbe6c9165035bd638fef1cc2f609a588a48`, correction `38a39e0` and main
`3d78978abe2d1234db4ce1c2382cd843b2cdf530`, preserving #964 and #965 (merged as
`20957b582c23439543830cf29a01ba5e2c574940`). No #950/#953 changes are included.
Synthetic tests cover partial AFP/NSC fetch through authenticated admission,
accepted-row preservation, duplicate replay, quiet Kemhan input and the actual
Health shell. The subsequent production run above closes the authentic MAC/duplicate-replay
gap; new-record admission and other recovery cases remain separate claims.

**#950 integration checkpoint — 3 November 2026:** founder explicitly authorized
this integration and its ordinary release, conditional on final qualification.
The qualified `520d55d094de66c345f5c13b4652a4b3acf4699d` candidate was merged
locally with main `9095590fa30baccbbaca4bb4f7c312e5591cabba` without conflicts.
Only current production DB/output and run-state advances were incorporated;
no dispatcher, rights, source activation, spend or editorial changes were
needed. One publication-coordination correction removes the country render-only
workflow from its own push trigger: its seven-file publication would otherwise
link to newly registered source pages that it does not stage. Catalog changes
and explicit exact-main manual releases remain supported. Daily owns the full
source-page publication. Final CI at `684a4376a2` ran 8,566 tests and failed
on two corpus-growth fixture defects: the snapshot-race mutation deleted only
publication-hidden rows, and a source's factual participant quantity collided
with the current original-text count. The repair mutates actual visible records
and proves count/fingerprint drift, while distinguishing explicit participant
quantities from archive totals without exempting files or numeric values.
Production code, templates, source policy, DB and output remain unchanged by
that repair. Final revision/check and release evidence belongs in
[PR #950](https://github.com/VSSpowerlifting/IndoPacificRecord/pull/950).
The first genuine scheduled Daily on the integrated revision must still prove
nine manual-source rows and source-specific dispositions, accepted-data
preservation and DB-to-public delivery. Guard-skipped runs do not qualify.
Do not force an additional paid Daily cycle to replace that evidence. #953
remains outside this phase; its integration requires a new bounded session.

**China Desk interim source-use hold (PR #980 merged at `7cc77270`; separately inactive unless configured):**
`core/china_source_use_hold.py` is one exact-`"true"`, call-time switch,
`IPR_CHINA_SOURCE_USE_HOLD`, inert when unset. Enabled, it holds the host
sources `global_times_mil`, `mod_china` and `pla_daily` (never by byline) at
every active route: the source loop (no adapter, no request; the existing
`SKIPPED_DISABLED` with a `source-use hold:` detail, a non-failure), the
`insert_article` and `insert_articles_atomic` write seams (both raise, so
neither can read as a duplicate; the atomic batch is refused before any write
transaction opens), the
relevance screen, the daily analysis queue including stored backlog, headline
translation candidates (also the China title batch scripts that call them), the Sunday and weekly briefs writers' evidence selection, and the
operator scripts `backfill_unscored.py`, `backfill_translations.py` and
`rescreen_desk.py`. It writes no processing state, flips no
`sources.enabled`, and removes, rewrites or regenerates nothing: the 1,513
existing records, their text, hashes, dates and source identities,
`pla_watch.db`, Git history and the private backup are unchanged, and
rendering is untouched. `xinhua_mil`, `china_mil_online` and all other desks
are unaffected.

The one-time `china_title_completion_batch.yml` workflow (completed 18 October
2026) was removed on 1 December 2026 as obsolete.

For `IPR_CHINA_SOURCE_USE_HOLD`, Actions compares strings case-insensitively
while the Python switch requires exactly lowercase `true`; set the variable to
exactly `true`. Every workflow that holds `secrets.ANTHROPIC_API_KEY` must map
the switch or be listed in `tests/test_china_source_use_hold.py` with a reason.

Fail-closed identity: with the hold enabled, a row whose `source_slug` is
absent, null or empty counts as held at the Briefs writers and the relevance
model boundary, so unknown provenance cannot bypass it. Integration
candidate: #979 composed onto #950 (merge order #950, then #979); the held
slugs are not in #950's governed-admission families, and the hold check
precedes its manual dispatch in `pipeline.py`. No new policy packet.

All three adapters retrieve full article bodies, so the hold is a
whole-collection hold, not a metadata-only mode. Whether metadata-only
discovery would be permitted, and for Global Times the difference between
restrictions on automated collection, on linking and on derived content,
awaits the #978 owner decisions.

Closed or inactive, no change needed: `scripts/generate_pla_watch.py` is
refused unconditionally by `refuse_predecessor_authoring()` and no workflow
calls it. Residual risk: an operator script written later that reads stored
text and calls a model without going through the covered seams; content
already public in the database and in Git history is untouched by design.
Nothing here adopts a publisher grant or restriction, activates the hold, or
changes the live site. Activation, legacy-record treatment and publisher
correspondence remain separate founder decisions.

**China Desk: Global Times cutover to private custody (DECISION_LOG
2026-11-22, action D).** `global_times_mil` in `desks/china/manifest.json` now
uses `adapters.global_times_handoff:GlobalTimesHandoffAdapter`. Its slug,
`access_method` (`html`), institution and tier are unchanged. The public Daily
makes no request to the publisher. It replays the signed
`global_times_mil.captures.json`, which is fetched from
`state/global-times-captures` only when `CN_GLOBAL_TIMES_HANDOFF_ENABLED` is
exactly `true`. The fetch is not in the shared-Daily `SOURCES`. Custody
(versions, bytes, ledgers) lives only in the private evidence repository.

The public China source-use hold precedes admission. The separately set private
China hold governs collection and requires an explicit `true` or `false`.
Existing IDs, URLs and hashes remain stable. Cutover order:
1. This public PR merges.
2. Provision the shared signing key, then merge the private collector PR.
3. Set the private hold explicitly, enable the private schedule and dispatch once.
4. Verify the signed capture with an independent fresh clone, then enable
   `CN_GLOBAL_TIMES_HANDOFF_ENABLED` and verify Daily and HTTPS delivery.

Until step 4, the source reports `listing_failure` `gt_handoff_not_delivered`.
For rollback, disable and drain the private collector, revert the public
manifest adapter, then unset the public handoff variable.

## Daily collection attestation (reader first) — 16 November 2026

A fresh signed Daily envelope no longer means a fresh collection: the private
signer re-signs on every success-gated run, and a failed collector attempt
still commits a failure ledger (NSC committed one every day from 5 to 16
November). The public side therefore learns to read signed
`ipr-collection-attempts/1` facts (`core/collection/attempts.py`) and to
report a failed, unledgered or stale collection on the family's own run-result
row, after admission, keeping its counts and `held:` detail.

- Schema `ipr-shared-daily-machine-output/2` carries the 7 existing keys plus
  one `collection` block, MACed under `DOMAIN_V2`. `/1` and its domain are
  unchanged; `admit` returns the same `{admitted, holds}` and does not read the
  block, so a malformed block never blocks records (it reads as not attested).
  Vietnam family entries may carry the same optional block under the
  existing, unbumped handoff MAC; the printed receipt adds
  `collection_by_family`. (22 November: the reader accepts an optional signed
  `dispositions` count per bridge outcome code; the receipt adds
  `dispositions_by_family`, and the run detail appends `private bridge: N code`
  for non-published codes without changing status or counts. The 26 November
  scheduled Daily exercised the compatible reader before the signer flip.
  Older verifiers refuse the key, so disable `SIGN_DISPOSITIONS` and restore
  a compatible handoff before reverting the reader. 24 December: published
  items the owner withholds have their own code, `owner_withheld`.)
- Order: reader (this change; every live envelope is still `/1`, so every
  disposition is unchanged) -> shared and Vietnam producers, only after one
  public Daily has run reader code -> strict flip -> liveness. Cron values are
  mirrored in `core/daily_sources.py` from the private collector workflows and
  must be edited together; the attended Singapore pilot never gets a verdict.
  (22 November: Singapore MINDEF is recurring and declares `10:37`; it signs `/2`
  and gets a verdict. See DECISION_LOG 2026-11-22.)
  USCC declares `collection_cron_utc="11:35"` (private collector `'35 11 * * *'`)
  and signs `/2`, read above `collection_ledger_after`: custody keeps the
  pre-schema ledger(s) of the first collector (results `success`/`hold`, no
  `target_date`, `target_date_source` or `health`), which `read_custody` would
  otherwise report unreadable. It follows the private collector's switch to the
  shared schema (ipr-source-evidence-private#52, `a0ec7e5`). USCC is signed
  only by its own collector's processing run, so the first `/2` envelope comes
  from the next USCC collection; until then the Daily keeps the last `/1`
  envelope, which carries no verdict.
- Strict-flip condition: set `pipeline._REQUIRE_COLLECTION_ATTESTATION` only
  after a structure-only listing shows `/2` for every enabled, non-attended
  family with a declared cadence. Until then a missing block is "no verdict".
- #989 (an unsigned custody-head heartbeat) is superseded: it reads fresh on
  failure days because failed attempts are committed. Close it unmerged.

### Collection attestation, signer side (step 2) — 17 November 2026

The shared Daily private signer now emits the `/2` envelope for exactly the
families with a declared, unattended collection cadence
(`DailySource.signs_collection()`: AFP, NSC, Kemhan, JCG and, from
22 November 2026, recurring Singapore MINDEF). USCC (until its collector
writes the shared ledger schema) and DAPA have no cadence and keep signing `/1`, byte
for byte. `private_run` reads the block after the atomic queue write and just
before signing (`DailySource.collection_attempt` ->
`attempts.read_custody`), so a reader failure never stops signing or alters
queue/state writes; it signs `attested: false` with `collection_reader_failed`.
`sign_outputs(collection=None)` is the unchanged `/1` packet and MAC; a block
that fails `attempts.validate` (or names another family) is replaced by
`collection_attestation_invalid`.

- The reader lists the newest 20 `state/ledger/` files at the pinned custody
  commit and copies only run_id, target_date, target_date_source,
  finished_utc, result and health (rehearsal ledgers skipped). Ordering is by
  parsed `finished_utc`. `latest_healthy_target_date` is the maximum over
  healthy ledgers, so an explicit recovery rerun counts. A non-zero collector
  receipt (`private_attempts/` for AFP and NSC, `state/private_attempts/` for
  Kemhan) newer than the latest ledger and without its own ledger is reported
  as `unledgered_exit`. No ledger reads `no_ledger`; any unreadable, malformed
  or unexpected-valued ledger or newer receipt reads `ledger_unreadable`
  (fail closed, never raises). Error text, URLs and request data are never
  copied.
- No private workflow change is needed for the block to be signed: the
  signer already runs from the public processor against the pinned custody
  checkout. But the private `process` job runs only after a *successful*
  collector `workflow_run` (or a manual dispatch), and Kemhan and JCG are
  processed only on their own collector's run. A failed Kemhan or JCG
  collection is therefore never signed: the last healthy block keeps being
  admitted, so the row reads duplicates within the 14-hour grace and
  `collection stale` after it, not the specific failure code. In practice
  Kemhan's `unledgered_exit` appears only through a manual dispatch. AFP and
  NSC are processed on either one's successful collector, so each one's
  failure is signed by the other's success (NSC's `access_challenged`
  depends on AFP succeeding). Signing after a failed collector run is a
  separate private workflow change (follow-up, not in this step).
- Expected effect once the next shared Daily runs: NSC, whose collector has
  failed every day since 5 November, reports `access_challenged` on its
  run-result row instead of duplicates. Strict flip
  (`_REQUIRE_COLLECTION_ATTESTATION`) stays deferred per the condition above.

Vietnam uses the same collection-fact schema inside its existing signed
handoff. The private bridge signs each enabled family's newest authenticated
scheduled attempt from the same custody tip used for processing. MPS binds
the private attempt to its collection ledger when successful. VPCP binds the
cycle receipt to its original custody commit and the completed collection
step. The scheduling grace remains 14 hours.

An authenticated failure or source-wide processing hold can travel as a
status-only family entry. It carries zero projections and can never authorize
records. A sibling's accepted records still travel in the same handoff.
An authenticated collection failure also withholds that family's projections
while keeping accepted private output available for an eligible later run.
Collection and processing details are reported independently, including when
a new handoff reuses an older collection attempt. Legacy handoffs still
verify and strict enforcement stays off. Enable emission through the
existing private bridge only after the public reader is on main.

## Eight-desk operational completion — 24 November 2026

Progress and evidence are in #673. Engineering fixes that were merged under the standing delegation:

- **Corpus growth reaching tests.** The tracked DB now carries real released Records. Tests that apply synthetic source policies would fail when they loaded those Records under a different policy (`daily_output_schema_or_policy_invalid`). #1098 (Japan) and #1099 (USCC, Singapore) isolate the synthetic families before seeding.
- **Catching the next instance at PR time.** #1105 dates the official-link-index test's synthetic Korea rows from the newest admitted row, after a data-only Korea admission turned main red. #1104 adds `tests/test_corpus_growth_canary.py`. It grows a scratch copy with one released Record per family that `load()` would show, reruns the tracked-DB reader modules against it, and fails only on tests that pass on an ungrown copy. Data and policy gaps never fail. It runs on `pull_request` and `push` only, because Daily re-tests a tree that already passed. It costs the PR suite about 7–9 minutes on the 4-core runner.
- **VPCP liveness.** VPCP records are versioned official documents rather than articles. #1100 lets `scripts/check_source_liveness.py` date a source's latest observation from `official_document_versions`; the article totals do not change. The MPS silence is genuine and stays reported.
- **USCC queue order.** #1101 sets `first_attempts_first`, so a never-attempted release runs before a release that has already been attempted and held.

Boundaries that still hold:

- No attempt history is reset. A new prompt version, such as Singapore `sg-analysis-v6`, applies only to attempts still available.
- No Daily is dispatched for G6 evidence.
- A failed Kemhan or JCG collection is still never signed (see the signer note above).
- The cutover gate exits non-zero while a public Daily is in flight.
- Qualification reuse has not certified a Daily since 11 November, for two reasons: the environment digest differs (`--with-deps`), and the MUTABLE coverage of Daily-generated paths is incomplete. Daily therefore runs the full-suite fallback.

These remain founder or follow-up decisions; none is changed here.

### Shared Daily outage and repairs — 26 November 2026

The Daily of 25 November failed. Its only test failure was the 120,000 B
budget on `philippines.html`. A data-only AFP writer commit (920a66304f) had
grown the page to 123,405 B. Writer commits made with GITHUB_TOKEN start no
push CI, so no PR test saw the growth. Engineering repairs merged under the
standing delegation:

- **#1107** (664924bb4b) fixes the Philippines outage.
  - The desk page lists at most 60 official links and the newest 5 machine
    explanations. "Browse all" links go to the full set.
  - The new route `philippines-official-links.html` lists the full set, with
    month routes. The builders are in `core/official_link_index.py`.
  - The page is now 113,582 B (HTML plus CSS, as the delivery budget counts it). Tests grow the corpus synthetically
    to prove the page stays bounded as the corpus grows.
  - The same merge carries the Japan guard repair, first opened as #1109,
    which closed as superseded. `scripts/guard_japan_official_reference_release.py`
    now checks the JCG machine-explanation section against released
    `daily_machine_records` and `japan_jcg_source_records` instead of a static
    list. This fixes the `contract` job, which had been red on main since
    article 9477 was admitted.
  - The live pages were read back over HTTPS and are byte-identical to
    gh-pages and `output/`. The validator reports 10 warnings, the baseline.
- **#1110** (058f797e16) adds a Korea MND per-item hold.
  - An item that publishes more than one HWPX attachment (156790542, with
    `_게시` and `_제공`) is held with `multiple_hwpx_attachments`. It no
    longer fails the whole custody run.
  - Choosing a variant remains a founder rule.
- **#1111** (9e343a0e68) changes prompts only.
  - The USCC prompt is now `us-uscc-relevance-v1+us-uscc-analysis-v2`. It
    sets sentence openers and bans possessives.
  - The Singapore prompt is now `sg-relevance-v2+sg-analysis-v7`. It gives
    short accurate forms for names and offices of 12 tokens or more.
  - Earlier versions stay admissible. QA is unchanged. The new versions apply
    only to attempts still available: USCC `returns` 2/5 and `departs` 1/5;
    MINDEF `21nov26-nr` 2/5 and `23nov26-nr` 1/5.
- **#1108** (b6e6bda3a7): the JCG sign receipt now lists scope- and
  rights-held rows with their verbatim hold codes. Before, those rows were
  dropped silently at signing.

Not changed:

- No attempts were reset and no ledgers were edited.
- No Daily, collector or processing run was dispatched.
- No paid recovery calls were made.
- No withheld output was released. The 3 Vietnam MPS candidates stay outside
  `RELEASED`.

The next genuine scheduled Daily is the evidence for four expected
admissions:

- Global Times gt:1374958, 1374971, 1374972 and 1374982. Custody 73e5f48445
  is within the 3-day record window, which ends about 28 November 09:52Z.
- JCG 9465.
- 3 AFP Records.
- 1 Kemhan Record.

The U.S. desk had the same unbounded pattern. On 26 November
`us-indopacific.html` was 117,356 B, 2,644 B under the cap, and it listed
every USCC, Treasury (47) and BIS official link.

- **#1113** (ed5a3f0b43) bounds the U.S. desk.
  - The desk shows the newest 10 links for each publisher. PACOM keeps its
    fixed 9. The `uscc_explained` badge now counts only the machine
    explanations actually shown.
  - The new route `us-indopacific-official-links.html` lists every row, with
    month routes. Each row keeps its own publisher's attribution and
    metadata-only disclosure.
  - Checks that pinned every row now compare against `group_latest(...)`
    and keep the floors: USCC at least 10, Treasury at least 10, PACOM
    exactly 9. The BIS and PACOM file-only writers gate the page budget
    before committing and also publish the index routes.
  - The desk is now 101,079 B. A synthetic test with 200 rows per publisher
    measures 116,261 B.
  - Known limits: the U.S. writers do not yet read the index back over
    HTTPS, and month pages are not split. `vietnam.html` has 3,433 B of
    headroom, and its regional link list is unbounded.

### Eight-desk completion mandate — 1 December 2026

This entry follows the founder mandate of 30 November. Evidence and the
consolidated founder decisions are in #673. Engineering merged under the
standing delegation:

- **#1123** (3d51c86a4f). Tests no longer pin corpus facts that change
  legitimately as the corpus grows: counts, the "newest row" and fixed bytes.
  They also compare database text after the same HTML escaping the renderer
  applies.
  - Cause: Daily 46567300056 was blocked before collection because the
    database text `leadership's` did not match the rendered
    `leadership&#39;s` (#1116).
- **#1117** (c3e824db7b). A Korea MND release that publishes no HWPX
  attachment is held per item as before, but it no longer fails the whole
  custody batch.
  - Cause: four scheduled collector runs had failed on PDF-only releases.
- **#1120** (d32c211629). Daily qualification reuse can now match a PR
  receipt. The environment identity no longer hashes apt or dpkg state, and
  bot- and desk-written data paths no longer count as code inputs.
  - The delivery budget gate now measures the fresh render
    (`verify_frontend_delivery.py --receipt`). Before, it measured the tree
    as it was before collection.
- **#1124** (f7280393f1). The Japan and Vietnam desks list a bounded number
  of official links.
  - The full sets move to `japan-official-links.html` and
    `vietnam-official-links.html`, each with month routes.
  - The budget gate warns when any route goes above 90% of its cap.
- **Private #55, #56 and #57** (ipr-source-evidence-private).
  - #55: Global Times signs against public main's corpus, so custody that was
    never admitted is redelivered.
  - #56: the Shared Daily runner burn is cut, and the Vietnam watchdog alarms
    on the last three slots.
  - #57: signed-file writers retry a transient GitHub API failure twice.

- **#1127** (534a9d9ec5). A test no longer treats a source-counted quantity
  as a frozen corpus total.
- **#1128** (56883051ff). Twelve obsolete workflow files (eleven jobs) are
  retired. The seven workflows the audit classed as operating-authority
  changes stay in place for the founder (see #673).
- **#1119** (7a09450774). China legacy collectors catch up through a bounded
  window after a missed day.
  - Catch-up-only items are deduplicated against stored and retired items.
  - The retirement-date floor fails closed: an unreadable ledger holds
    every catch-up-only item.
  - The retired-URL ledger is never written.
  - It went through six review rounds. The last round was test-only, and
    mutation checks confirmed the tests catch each failure.
- **#1122** (a588aaa2c6). MINDEF and USCC English output is checked by
  claim grounding (`ipr-claims-v2`): structured claims are bound to verbatim
  passage spans and normalized deterministically.
  - Every factual check is at least as strict as the legacy `ph-quality-v1`
    and as eed85585dc. Fuzz testing found no input the earlier version held
    that now publishes.
  - Relative dates are held, not resolved.
  - Bare months are always compared with the verified date, because no
    model-supplied field may exempt a month. A genuine month-word name in a
    claim dated another month is an accepted false hold.
  - It went through eight review rounds.

Recoveries, using existing workflows for sources that are already active,
within their caps and attempt rules:

- **Korea MND custody.** Collector run 46631921091 recovered custody after
  the #1117 fix.
  - The standing original-text workflow was dispatched twice after the
    recovery: run 46643917251 and run 46644770376.
  - Run 46643917251 released four KOGL Type 1 originals: 156790541,
    156790578, 156790588 and 156791186. Its commit is 6504fd90a3, and the
    pages returned HTTP 200 over HTTPS.
  - The scheduled run at 09:56Z had preceded the custody recovery, so it
    saw only one, held candidate.
  - Run 46644770376 released three more originals: 156791187, 156791208
    and 156791430. Its commit is 4f2933481f, and those pages also returned
    HTTP 200.
  - The backlog is now drained. One candidate is still held, as before.
  - Daily 46678559945 admitted all seven as Korea articles, and the Korea
    liveness flag cleared (see below).
- **JCG.** Run 46635390220 recovered the official links, using the #57
  signer retry.
- **Vietnam.** The bridge signed a handoff in run 46615840657.
- **Global Times.** The four items stranded on 26 November (gt:1374958,
  1374971, 1374972 and 1374982) are now articles 6786–6789.
- **Daily 46639112296** (main f7280393f1, commit 50279ce1ec).
  - All admissions ran: MINDEF, JCG and USCC admitted nothing new, and every
    row was unchanged.
  - The budget gate checked 4,315 routes with 0 failures.
  - The Vietnam and Japan reconciles succeeded. Vietnam converged after
    Pages propagation.
  - Live HTTPS bytes are identical to `main` and `gh-pages`.
  - The run reports `failure` only because of the notify-only health gate
    (see below).
- **Daily 46678559945** (main a588aaa2c6, commits f70d1a41a6 and
  c7c087e089, Pages deploy ac3bbf4a3b). This was a manual recovery
  Daily: the once-a-day guard already recorded 1 December, so no
  scheduled run could have admitted the drained Korea originals today.
  - Korea Policy Briefing MND: 7 admitted, 38 unchanged, 2 held. The
    source is HEALTHY again, with its newest article from 1 December.
  - The validator passed with 10 warnings.
  - The budget gate on the fresh render checked 4,335 routes with
    0 failures.
  - The Vietnam and Japan reconciles succeeded.
  - Live HTTPS bytes for `index.html`, `korea.html`, `china.html` and
    `singapore.html` are identical to `gh-pages`.
  - MINDEF and USCC admitted no new items. *Corrected later on
    1 December:* that is true of admission, not of processing.
    - MINDEF has at least 9 eligible releases in the private queue that
      have not yet been processed under the per-run cap.
    - USCC `departs` is retriable at 3 of 5 attempts.
    - `ipr-claims-v2` has not yet produced a live outcome.
  - Global Times was reported as stale collection for 1 December. The
    private collector's `17 1 * * *` schedule had not been delivered by
    15:45Z (on earlier days it arrived between 08:46Z and 10:55Z), and
    this Daily was dispatched before it. This is not a new defect.
    Private #55 redelivers custody that was never admitted, so the next
    collection carries any 1 December items forward. *Corrected later
    on 1 December:* no Global Times collection for 1 December had run at
    that point; run 46585043740 targeted 30 November.

Held, with the remaining evidence named:

- **Health gate.** It reported three sources; two remain:
  - Korea Policy Briefing MND: cleared by Daily 46678559945.
  - Vietnam MPS: it last published on 9 November. *Corrected later on
    1 December:* this is not silence.
    - 22 items were collected and processed after the last publication:
      13 were screened out and 9 are held by QA.
    - The gap is in processing, and the Health gate (#1131) now reports it
      as a processing failure.
  - NSC: `access_challenged`, a publisher access control. It is not
    bypassed.
- **Korea English owner drafts.** Private runs 46644707909 and 46645497996
  ended with "Korea private draft HOLD". Since about 2 November one
  over-budget item at the head of the queue has blocked every later item,
  because the sender stops at the first hold.
  - Draft PR #909 removes the head-of-line block and changes no limit.
  - Merging it starts paid owner drafts: at most 2 per run, from the 36
    eligible items. That is a founder spending decision (#673). The
    founder approved it on 1 December, and it merged as e2db4330e6 (see
    the next section).
- **Qualification reuse.** Its first certification needs a scheduled Daily
  whose head has a matching PR receipt. Dispatched recovery Dailies run the
  full suite by design.
- **Page headroom near caps:**
  - `philippines.html` 95.2%
  - `record/476.html` 94.7%
  - `dossier/china-singapore-naval-cooperation.html` 93.8%
  - `vietnam.html` 92.8%
  - archive JS 98.7%
  
  The gate warns on these routes. It fails only above the cap.

Not changed:

- No attempts, ledgers or spending records were reset or edited.
- No source, model lane or public scope was activated.
- No held output was released.

### Engineering governance and historical China checks — 1 December 2026

The founder's directive of 1 December replaces the earlier merge delegations
with the standing engineering authority in `AGENTS.md`. Under it:

- The dated China source-trail and Brief-claim audits now check custody by
  record ID (`core/corpus_custody.py`). They no longer require a frozen
  record count. Every one of the 5,230 October baseline IDs must be live or
  tombstoned in `retired_article_urls`.
  - Today 842 are live and 4,388 are retired; none is missing.
  - 1,688 records have been added since October.
- Four PR-path workflows for completed October China operations were retired:
  batch 01 editorial packet, curation review ledger, full retirement
  preflight and active retirement planner. (6 December 2026:
  `china_retirement_release.yml`, its Pages retry and the one-time cutover
  scripts — planner, atomic stager, release preparer, render, backup-lineage
  and cross-desk verifiers — were retired with their tests. The tombstone
  invariant stays enforced by `core.retired_article_urls` in Daily's
  `verify_db_current`/`reconcile_db` and by
  `china_retirement_postdaily_audit.yml`.)
- Record 2180, cited by the batch 01 packet, was retired with a tombstone on
  16 October. It is not missing, so nothing was regenerated.
- `vietnam_sunday_roster_attestation.yml` was also retired. It re-checked the
  completed 10 October packet against live MPS state. Its script and
  synthetic tests were later removed as unused (6 December 2026, #1185).
- The stored LLM capacity audit now accepts several run receipts on one date.
- The unaltered No. 17 photograph is no longer carried into `output/`, per the
  12 October owner decision.

### Founder direction of 1 December — executed

The founder's 1 December message approved #909, Korea owner drafts within
existing caps, validated footer extraction and stage-specific health
reporting. It delegated internal engineering constraints. Decisions and
merge SHAs are in `DECISION_LOG.md` (2026-12-01, "founder direction of
1 December executed"). Current per-family state is in the sixteen-family
table above; the notes below record what changed from 1 to 5 December.

- **Korea.** Owner drafts run again.
  - Three live runs (46713789037, 46743082673 and 46746723186) delivered
    6 private drafts with 0 public writes.
  - Footer extraction (#1140) took 5 of the 8 items off the budget
    hold. 156790541, 156791187 and 156791430 still exceeded 50 lines.
  - Chunked translation (#1148) admits those 3 for 2, 3 and 3 consecutive
    translation calls of at most 50 lines. Numeric-only lines are copied
    verbatim and identical repeats reuse the first translation; the owner
    email discloses both. Each run is filled against the unchanged
    worst-case envelope (12 calls, 58,000 output tokens), so a chunked item
    runs alone. A source needing more than 3 calls, or whose pre-spend
    analysis input exceeds that of two admissible maximal within-bound
    sources, stays held with the same code.
  - Owner-draft queue (5 December). Unsorted or exactly repeated citations
    are sorted and deduplicated, since each excerpt stays bound to its own
    line. One line cited with two different excerpts gets the single fresh
    analysis retry, then holds. A source whose model output fails is
    appended to `failed_attempts` in the receipt ledger and skipped for 24h,
    then 48h, doubling to at most 16 days, so it neither repays every run
    nor blocks the queue. Rows are never reset. Above 148 rows the run holds
    before spending (`korea_english_owner_failure_ledger_full`). The
    owner-draft pre-spend readback alone re-reads a Pages lag at the newest
    earlier main commit with HEAD's exact registry; publication readbacks
    keep exact HEAD parity.
  - DAPA: the founder approved staged activation on 5 December, subject to
    verified provider terms, established rights and a clean private review.
- **China.** From 2 December, stored bodies of `mod_china`, `pla_daily` and
  `xinhua_mil` rows are withheld from public pages (#1135). Cross-run stub
  duplicates are dequeued without deleting rows (#1137).
- **Japan.** JCG English uses claim grounding (#1139). MOD stays
  links-only. A human-attested terms capture, an MSIP label allowlist and
  first activation are founder decisions (D5, deferred 5 December; #1158).
  - The inert policy-evidence slot (`core/japan_mod_policy_attestation.py`)
    and the hold-only MSIP check (`core/japan_mod_msip_screen.py`) are built
    and unwired.
  - What the founder would attest is listed in
    `docs/engineering/JAPAN_MOD_ATTESTATION_REQUEST_2026-12.md`.
- **Vietnam.** VPCP's pending-phrasing allow-list (#1133) follows the
  held-content clause. *Corrected 5 December:* from 2 to 5 December both
  MPS and VPCP were stopped at collection, not processing. Public #1122 added
  `processing/claim_grounding.py` to the private collector's import closure,
  so the private pin-guard test failed, offline-contracts failed, and every
  private-first collection was skipped. Private #61 extends the guard. Of the three recovery projections in #1130, only mps-vi:1791960707
  passed the 5 December source-to-claim reconciliation and is released;
  1791803388 and 1791881212 stay held. mps-vi:1792026540 is never released, under the owner decision of
  3 November.
  - *5 December:* the private collector's static import closure is 44
    files, down from 121. `processing/vpcp_policy` now takes `BridgeError`
    from the import-free `core/vietnam_bridge_errors`, not from the bridge,
    which pulled in the Analyzer and every desk's processing. A public PR
    that changes the closure now fails
    `tests/test_vietnam_collector_closure.py` against
    `tests/fixtures/vietnam_collector_import_closure.txt`. Any path it adds
    needs private `COLLECTOR_PATHS` coverage merged first. The private test
    also requires more than 40 files, so shrinking the closure further needs
    that floor lowered privately first; the public test checks it too.
  - *5 December, repair of the two held recoveries:* both failures came
    from QA gaps, not only model error. The second pass reviewed only
    flagged records and advanced stages, so 1791803388 (an unflagged
    meeting) had no claim-level review. Neither QA layer read the stored
    relevance reasoning, where 1791881212's unsupported claim sits. Rubric
    `vn-qa-2026-12-05.1` checks every public field in both layers and sends
    every relevant record to the second pass. That pass now names inferred
    links, unstated contents and weakened hedges. MPS prompts move to
    `vn-mps-relevance-v2+vn-mps-analysis-v4`. `processing/mps_recovery.REPAIR`
    allows each of the two versions at most two manual reprocessing
    attempts. Each attempt is appended to the private ledger's
    `repair_attempts`. The withheld projection and its recovery history are
    never rewritten, and nothing is inserted or signed. Releasing a passing
    repair stays a founder decision.
- **Singapore and the U.S. Indo-Pacific Reference.** MINDEF and USCC run
  under `ipr-claims-v2`, which has no live outcome yet.
  - *5 December:* private MINDEF readings under `sg-analysis-v8` returned
    only two candidates, each breaking a stated span, passage, name or
    status rule, so every item was held as `insufficient`. The prompt is now
    `sg-relevance-v2+sg-analysis-v9` (3 or 4 candidates plus a rule
    checklist). The verifier, record count, ceiling and attempts are
    unchanged; v2-v8 stay admissible, and JCG/USCC prompts are byte-identical.
  - *5 December, later:* JCG `jp-jcg-analysis-v5` and USCC
    `us-uscc-analysis-v4` adopt the same 3-4 candidate checklist, restated
    from the unchanged `ipr-claims-v2` checks. JCG 9681 (deterministically
    paused on v4 at 3 of 5 attempts) resumes on v5 with its attempts kept;
    JCG 9519 and both USCC items are paused at the 5-attempt ceiling and stay
    paused, so USCC v4 applies only to new releases. The shared name check
    now exempts a hyphen-joined publisher word (`U.S.-China`) only where it
    occurs whole; `China` alone still needs evidence.
  - *Corrected later on 1 December:* PACOM is a frozen reference list of 9
    links. It has no originals, no schedule and
    `has_production_records: false`, so it does not qualify under the
    original-backed operational standard.
  - The U.S. desk has no qualifying family until a USCC explanation is
    released or a second family is activated.
- **Health.** Unhealthy sources name the failed stage (#1131). The NSC
  `access_challenged` gap already open on 1 December is accepted under the
  narrowest reading. A later episode fails the gate.
- **Page headroom.** `philippines.html` is at 89.2% of its cap (#1136).
  The delivery gate's cap for archive and index JS is 12 KB.
- **Workflows.** `us_shadow`, `vietnam_shadow` and the private one-shot
  DAPA handoff are retired (#1138, private #60). Editorial, backup and
  recovery workflows are kept.

Open founder decisions are consolidated in #673. Engineering's next
reliability task is the attested Pages writer and parity witness (#1068,
#725 and #740, for #346).

### Python 3.13 runtime and 5 December Daily

- **Runtime.** #943 moved CI and the Daily to Python 3.13 (merge
  `5cb275d11b`). It also fixed the `UNHEALTHY[stage]` test regex that had
  failed every Daily on 3 and 4 December. Daily 47551096529 (dispatched
  manually) published 2026-12-05, deployed Pages and reconciled Japan and
  Vietnam on 3.13. The live index reads "Last full update 2026-12-05". The
  Health gate failed only on the stale Vietnam MPS handoff; it notifies and
  does not block publishing. The private repo's workflows still pin 3.9.
- **Merged on 5 December.**
  - #1149: Singapore `sg-analysis-v9`.
  - #1148: Korea chunked translation.
  - #1147: a failed claims call is now recorded as
    `daily_claims_analysis_failed`.
  - Private #61: the Vietnam pin-guard closure.
- **Open defects found on 5 December.**
  - The USCC and Treasury official-metadata admissions fail inside the Daily
    with `OperationalError` (`SQLITE_BUSY`, "database is locked"). Cause: a
    `with sqlite3.connect()` block never closes its connection. On 3.9
    reference counting closed it at once; from 3.11 it sits in a reference
    cycle until cyclic GC. The Daily intake and Japan connections were still
    open when the U.S. importers forced `journal_mode=DELETE` on the WAL
    database. The fix closes those connections, keeps WAL with a busy
    timeout, and logs the SQLite result-code name.
  - Global Times is stale. Its private cutover gate holds on an
    unauthenticated API read that it never retries.
  - The weekend Brief trigger refuses any scheduled Daily whose conclusion is
    not `success`. A Health-gate notification therefore blocks weekly Brief
    work.
  - Wave-2 PRs address each of these.


### 6 December: aggregate spend, a regression, and the Vietnam repair

- **Spend enforcement.**
  - #1169 and private #63 enforce the 5 December aggregates before any model call in the shared Daily.
  - Private #63's allocation check piped an empty `printf` into `grep`. That refused every scheduled run, whose allocation is empty. The first failure was the JCG run 47590732537.
  - Private #64 (`e9ea7c24e7`) replaces the check with a bash regex test and executes the check in a test.
  - No ledger entry was written before #64. The first entries came from the scheduled DAPA shared Daily 47602629234 (6 December 03:19Z): a $0.35 reservation on the `dapa_lane` monthly allocation, settled at $0.001448 for one relevance call.
- **DAPA stage 1** (private processing only) ran on schedule: 22 records verified, one queued, none fully analysed yet. Stage 2 (#1167) waits on review of that private output.
- **Vietnam MPS repair** (directive: up to 2 attempts per version after a material repair). #1168 added the repair path.
  - Attempt 1 (private run 47590586391) cost about $0.037 of the $3.00 Vietnam one-time allocation.
    - `mps-vi:1791803388`: screened out by the repaired relevance check. It stays withheld; the repair is ended.
    - `mps-vi:1791881212`: the second-pass check returned an invalid response.
  - All four MPS second-pass calls in that run failed at a 300-token ceiling. Three new MPS records are held for retry.
  - #1171 raises the MPS second-pass ceiling to 800 tokens and keeps VPCP at 300, which its cost policy requires. It also records the log-safe failure message and ends a repair on any verdict.
  - Attempt 2 (private run 47605084674, after #1171 merged as `22f6c41408`) cost $0.039. The second-pass reviewer now returned a valid verdict and held `mps-vi:1791881212` for review (`E_SECOND_PASS`). Both repair attempts are used; it stays withheld and the repair is ended. Repair spend is $0.076 of the $3.00 allocation.
  - The same run retried the three MPS records held by the 300-token defect. `mps-vi:1796107206` and `mps-vi:1796185596` passed and joined `mps-vi:1791960707` in the signed handoff, which the next public `daily_update` admits. `mps-vi:1796113947` is held for review (`E_SECOND_PASS`).
  - A candidate that passes reconciliation goes to the founder; engineering does not release it.
- **Attempt history on resume (#1170).**
  - #1170 made `resume_paused_article()` keep the attempt count, which the directive requires.
  - It was merged while its `offline-checks` run was still in progress, and that run then failed. One October contract test still asserted the reset to 0, so main's offline suite has failed that test since the merge.
  - Keeping the count was not enough. A record resumed at its ceiling got one more paid attempt, and each further resume bought another.
  - #1172 makes resume refuse any record at its ceiling: the base budget, or a current dated grant's ceiling. A pause below the ceiling still resumes with its count kept. Tests interleave repeated resumes with runs and show no call past 5, or past 7 under a grant.
  - `scripts/merge_when_green.py` is now the autonomous merge path. It refuses until every check on the exact head has completed green, then merges pinned to that head. `main` has no branch protection, because the daily publishers push to it directly with the workflow token.
- **Korea MND.** The 5 December 23:28Z collection failed with exit status 1. Its private attempt record carries no reason code. The four runs before it succeeded.
- **Global Times.** The last scheduled collection (5 December 09:03Z) stopped at its private cutover gate with `input_unavailable_or_unsafe`; nothing was collected or published. JCG, MINDEF and USCC collected on their latest schedules.

### 7–8 December: Korea PDFs recovered, 50 ceiling passed, claim holds diagnosed

Labels follow the mandate: *inspected* (read directly from a receipt, file or
page), *reproduced* (re-run independently), *inferred*, *missing*.

- **Founder decisions of 7 December** (`DECISION_LOG.md`):
  - #1195 removes the 50-original ceiling.
  - #1196 collects MND PDF-only releases into private custody, with PDF text serving as the original where no HWPX exists. There is no public PDF redistribution and no model or English expansion. Unreliable extraction is held.
  - #1193 carries the USCC v4 attempt grants to `us-uscc-analysis-v5`. The ceiling stays at 7 and the history is kept.
- **MND recovery** (*inspected*).
  - Private run 47965690339 (`target_date=2026-12-07`, window 1–7 Dec): 9 retrieved and extracted, 4 inserted, 0 attachment holds, 0 failures, 74 stored. Archive `777a174`.
  - 156792298, 156791981 and 156791788 are stored as `published_pdf_text` (rule `ipr-korean-pdf-text/1`, pypdf 6.21.4). 156791795 is stored as `published_hwpx_text`; it was an ordinary size on this capture.
  - Extracted text is 60–70% Hangul, with no control or private-use characters.
  - This run was dispatched. The first unattended PDF collection is the next scheduled MND run.
- **Standing writer** (*inspected*; pages *reproduced* by `curl`).
  - Scheduled run 48007864841 (8 Dec 07:07Z, commit `9e0c5b1744`) admitted 156791506, 156791787, 156791788 and 156791795, and held one candidate that the receipt does not name.
  - Main now carries 54 Korean originals, which shows admission past the old 50 ceiling.
  - All four new pages return 200. 156791981 and 156792298 return 404. That they are next under the 4-per-run cap is *inferred*.
  - Readback runs 48014153783 and 48114340497 passed: 100 Korea HTML paths, 45 record pages, and main-to-Pages parity.
- **Korea page size** (*reproduced*). `korea.html` (91,828 B) plus its CSS (49,240 B) totals 141,068 B, which is 88.2% of the 160,000 B budget. Each original adds about 1.04 KB, so the 90% advisory arrives after about 3 more originals and the hard cap after about 18. This is not yet obstructive. **Paginate the Korea originals list when the 90% advisory first fires.**
- **Korea English.** The handoff receipts show 43 drafts delivered privately (*inspected*). Only the three owner releases of 16–17 October are reviewed, so 40 are unreviewed. Delivery is not approval; nothing is inferred about review.
- **7 December Daily.**
  - No 7 December slot had fired by 01:53Z on 8 December. Dropped-slot recovery 47966321813 published `03caa62a2f` and wrote the marker `2026-12-07` (`d1cef7bfdf`).
  - The late scheduled slots (47975710265, 47977063927, 47980587695; 03:03–03:40Z) correctly declined with "already ran successfully today". This was platform delay of about 15 hours, not a dropped schedule (*inspected*).
  - The Health gate failed on one item only: NSC `access_challenged`, last healthy 17 November. That is the known publisher block and is not bypassed. Every other source is healthy.
  - Article deltas from 6 to 7 December: PLA Daily +34, MOD +8, Xinhua +2, Global Times +7 (126, 125 analysed), CMO +9, Korea and MPS unchanged.
- **"Last full update" date.** The 6 December dispatch 47707428613 ran metadata-only. Before #1189 it rendered the run date while the marker stayed at 5 December. #1189 unsets the date on metadata-only runs, and the 7 December Daily moved the marker forward. Nothing more is needed (*inspected*).
- **Claim holds** (MINDEF run 47950096270 at `sg-analysis-v10`; USCC run 47956640174 at `us-uscc-analysis-v5`).
  - The private run artifacts carry the raw readings. Re-running `verify_claim` on those exact claims reproduces all seven recorded hold codes (*reproduced*).
  - **Every reading returned exactly 2 claims**, although the prompts ask for 3–4 (MINDEF) or exactly 4 (USCC). Release therefore needed both claims to pass, so a single failure sank each record.
  - **USCC `returns` C1 and C2:** both list an invented short name, "USCC delegation", which is not in the source. That correctly raises `daily_slot_span_unverified`. Without it, C2 passes and C1 still copies a 12-word run (excerpt hold). The apostrophe was not the cause: the ASCII apostrophe in "People's" normalizes and its span verified. Classification: model output.
  - **MINDEF 5dec26-nr and 5dec26-speech:** the excerpt holds are genuine runs of 12 or more source words. The 5dec26-nr C2 status hold, on "marked the completion of 38 weeks…" with status `completed`, reproduces. Its exact sub-check was not traced. Classification: model output, with the sub-check *missing*.
  - **MINDEF 6dec26-nr C2:** a faithful claim whose action span is "took the opportunity to visit", written in the sentence as "visited". The status check at `processing/claim_grounding.py:639-641` needs an exact action word, so it holds the claim. This is a strict-check case, not a rights or excerpt safeguard.
  - **No verifier change was made.** Options, all without weakening the 12-word or source-copy rules:
    1. A prompt version telling the model to repeat an action-span word exactly and not to invent short names.
    2. Enforcing each family's requested candidate count.
  - For USCC, any new prompt version needs the founder to re-point the grants again, as #1193 did. Without that, `departs` falls back to the base ceiling 5 and stops.
  - Until a decision is made, `departs` (pending, 5/7) runs attempt 6 at v5 on its next schedule. The evidenced risks for it are the same model-output ones: invented short names and readings of only two claims.
  - **8 December, later: USCC v6 merged** (#1199, `14a7129a4d`). The founder approved option 1 for USCC together with the grant re-point.
    - `us-uscc-analysis-v6` keeps exactly four candidates.
    - It adds three rules: every span, short_names included, is copied verbatim from the cited passage; the USCC delegation is sentence wording only, never a span; the sentence repeats one action-span content word in the same form, and the prompt lists the verifier's non-counting function words.
    - Both grants require v6. Ceiling 7, `repointed` history kept (7 and 8 December), no attempt reset; `departs` stays at 5/7 (*inspected* `state/shared-daily` `7f1690d`).
    - Verifier and 12-word rule unchanged.
    - Replay on the stored `returns` reading: hand-written v6-shaped claims pass and the invented short name still holds (*reproduced*). Whether the model follows v6 is *missing* until `departs` attempt 6 runs.
    - Candidate-count enforcement and the MINDEF strict-status case remain undecided.
- **Spend.**
  - Ledger-enforced aggregates (`state/shared-daily` `ec5ce03`, *inspected*):
    - One-time: $0.00 ledgered, plus $0.076 of Vietnam MPS repair, which is reported rather than ledgered.
    - Monthly: $0.026350 (DAPA lane).
  - Scheduled baseline family processing, 6–8 December: $0.422140.
  - The dispatched 7 December Daily cost $2.339226 in legacy China processing (`llm_usage.jsonl`). It replaced the scheduled run, whose slots then declined, so it is reported here as baseline rather than as an extra run. Dispatched public Daily runs are not ledger-enforced.
- **Resume here:**
  1. Read back the next standing-writer run (156791981, 156792298).
  2. Read back the next scheduled MND collection (unattended PDF path).
  3. Read the receipt of `departs` attempt 6 (first v6 reading; expected after the 9 December 11:35Z USCC collection).
  4. Candidate counts: decided 8 December, not enforced (see the claim-grounding assessment below and DECISION_LOG).
  5. Paginate Korea when the 90% page-size advisory fires.

### 8 December, evening: claim-grounding assessment and operations check

- **Verifier change rejected; baseline kept** (*independently reproduced* by lead replay).
  - Removing the action-word rule flips one of the 10 stored claims (MINDEF `6dec26-nr` C2).
  - That claim then fails on a genuine 13-word excerpt, so no Record would be released.
  - Full reasoning, the falsifying evidence and the reopen condition are in DECISION_LOG (8 December).
- **MINDEF reliability** (*inspected*, `state/shared-daily` 7f1690d).
  - Queue: 1 complete, 13 retriable (attempts 1–4), 3 pending at 0 attempts (15, 18 and 19 November), 1 held `original_input_bound`, 2 not selected.
  - The leading hold is copied excerpts, then unsupported quantities or dates, names, slot spans and cross-passage relations. These are model-output failures, not verifier false rejections.
  - `sg-analysis-v10` already forbids copied runs of 12 or more words. Another revision is not justified on current evidence; scheduled retries continue under the existing ceilings.
- **Operations** (*inspected*, 20:25Z).
  - Scheduled Daily runs on 8 December succeeded. Pages deployments and Korea deployed readbacks succeeded. No failed run appeared among the last 40 public runs.
  - Korea `korea.html` is 91,828 B, so the 88.2% budget figure stands and the pagination trigger has not fired; no change was made.
  - The first unattended MND PDF collection is still awaiting the next scheduled run.
- **USCC.** `departs` is pending at 5/7 and `returns` is paused at 7/7. Attempt 6 runs at v6 after the 9 December 11:35Z collection, with the verifier unchanged. v6 compliance is *missing* until that reading is read.
