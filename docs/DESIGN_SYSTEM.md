# Design System — Indo-Pacific Record / The PLA Watch

Durable doctrine. Active IPR tokens live in `site/preview/styles.css`; current
historical articles share that shell. The earlier Night Desk and Paper Ledger
tables are retained as rollback/history references. The 2026-10-14 coastal
ruling in §3 governs active colour representation; the October photograph-led
direction and source/route verification remain in
`docs/FRONTEND_PRODUCTION_2026-10-09.md`.
Motion and flagship visual components: docs/VISUAL_AND_MOTION_SYSTEM.md.

## Restored editorial identity — 14 December 2026 (standing standard)

The founder approved this direction on 14 December 2026, after reviewing the
rendered pages and the revised reading folio and catalogue opening (#1227). It
is the standing visual standard for these surfaces: keep it, and change it only
through a reviewed design decision, not as part of unrelated work.

This section governs the homepage (`index.html`), the Analysis catalogue
(`analysis.html`) and every Brief page, native and earlier. On those three
surfaces it wins over the parallel text identity below wherever they differ;
every other page keeps that section. It restores the material treatment of two
earlier checkpoints: the homepage of the October 11 Expressive Frontend
(PR #391, `c9b2c380`) and the Briefs of the October 14 Cartographic Journal
(PR #570, `64e88541`). It builds them on current main: current data, search,
desk coverage, captions, notices, credits and issue navigation are unchanged.
The coastal tokens in §3, the accessibility standards in §7 and the byte
budgets in §8 still apply.

**Materials.** The existing files in `site/assets/material/` and the emblem
sprite `site/assets/geo/emblems.svg`; nothing new is drawn. `navy-paper.png`
lies under navy planes, `chart-paper.png` under paper planes, and the
`chart-shelf.svg` soundings mark the foot of a navy plane or the top of a shelf
band. Texture never sits behind small type where it would cost contrast: every
on-navy label and caption meets 4.5:1 against the lightest pixel of the navy
paper.

**Relief.** A raised surface sits on a hard, offset under-plate: navy
`#081a20` under navy, pale `#c9d6d3` under paper. It never uses `box-shadow`,
and there is no glassmorphism. One ambient motion is allowed on the homepage,
the drawn rule. It runs only with scripting enabled and reduced motion off.

**Homepage.** The photograph opens the page on navy. Below it, the finder is a
raised chart-paper plane with the title search, the Archive and the desk links.
"Newest from each desk" is a set of staggered record cards; a desk that has a
regional emblem shows it, purely as decoration (`aria-hidden`), and a desk
without one gets a plain card. Analysis is a navy coast band with a curved
upper-left edge and the soundings behind the label. The latest Brief sits in it
as a raised plane. The newest-records and method shelves keep the chart band.

**Analysis catalogue.** The head is a navy band (`.catalog-head.band`) read
top to bottom: a compact, full-width publication heading (title with the lede
beside it), then the latest Brief as one balanced feature, with the label,
headline, description, byline and turquoise "Read this Brief" button on the
left and the credited photograph with its compact caption on the right. Nothing
stacks under the introduction, so the band leaves no empty navy. Soundings fill
only its bottom padding, never behind text, and an ivory shelf curves under it. "All Briefs" is a grid of mounted
cards with the photograph first: three columns at 1040px and wider, two from
640px, one below that. A Brief whose cover is not admitted shows no picture.
Issue order, dates, credits and catalogue-media admission are unchanged.

**Brief pages.** The opening is a navy band (`.brief-hero.band`) with the title
beside the credited photograph, all text in band colours, and a chart-paper
strip under the soundings. The article is a folio on paper, with a hairline border
and generous top and bottom padding, set on chart paper, with the contents in a
turquoise-ruled box beside it. The prose measure (`--brief-measure`, 42.5rem)
sets the folio's width: at the 19px reading size Source Serif 4 averages about
9px a character, so a desktop line holds about 75 characters, the comfortable
upper limit. The folio's paper margin widens with the viewport, the gap to the
contents stays at most 48px, and the contents column is 13–16rem, so the pair
fills the desktop canvas instead of floating in it. Judge the measure by
rendered characters per line, not by container width. Findings and
signals are turquoise objects: a tinted plane with a 2px accent rule and a
contour corner. Publisher references, the citation and evidence sit on tinted
source-paper panels. At 600px and narrower the folio border and margins drop
away so the text takes the full width. Print is white with no art, and forced
colors use system colours with the art hidden.

**Departures from the references, kept deliberately.** The October 11 "A record
to explore" panel and the breadcrumb are not revived. The drawn rule runs only
on the homepage Brief plane. Current typography, parallel record titles,
compact captions, mandatory notices, publication and coverage dates, and
issue-number navigation are kept as they are. The author rule stays rule-hard,
so the jade rule appears once per page. Catalogue cards keep current captions
in place of the October Editorial plates and ghost numerals.

## Parallel text identity — 15–16 November 2026 (pending review)

This section governs the active `site/preview/` renderer. Where it conflicts
with the October implementation candidate, the Brief journal candidate, §2, §5,
§6 or §6a below, this section wins for active pages; those sections stay as
history and as the description of the rollback renderer. The coastal colour
tokens and their meanings in §3 are unchanged, and so are the accessibility
standards in §7 and the byte budgets in §8.

**The idea.** The publication's one ornament is the record itself. A record
is set as parallel text: the English heading on the left, the title as the
institution published it on the right, at the same size, in a serif of its own
script, with a hairline between them. A record with only one title spans both
columns. Nothing invents an English title, and the original is never reduced
to a caption. On a narrow screen the original sits under the English behind a
2px rule.

**What a reader can tell at a glance.** Three kinds of text carry three marks,
and the marks survive grayscale and print:

| Kind | Mark | Token |
|---|---|---|
| Source record (what an institution published) | solid ink rule | `.evidence--record` |
| Machine output (translation, summary, classification) | dotted slate rule | `.evidence--model`, `.state--analyzed`, `--machine-ink` |
| Human-controlled analysis (Briefs, dossiers, timelines) | solid jade rule | `.evidence--analysis`, `--editorial-ink` |

**Shell.** One navy masthead (`--band`) and one navy colophon on every page,
including earlier Briefs, with plain paper between them. The masthead carries
the ivory mark, the name on one line and a dateline that states the record
count and the snapshot date. A Record page omits that count and date, and the
site's update dates: it states only its own, so it changes only when the record
does. The colophon opens on the standing qualification:
coverage is selective, and a record shows what an institution published, not
whether its claims are true. Navigation is Records, Briefs, Timelines (when
any exist), Desks, Methodology, About.

**Type.** Instrument Serif for display (page titles, section heads, desk
names), Source Serif 4 for reading text and record headings (600 for English
headings, 400 for titles in their own script), Inter for interface text and
labels. Original-language titles use `--zh-serif`, `--ja-serif` and
`--ko-serif`, which are system font stacks; no font is downloaded for them.
Labels are sentence case with no tracking. Monospace is for hashes and
identifiers only.

**Surface.** Paper, navy bands, rules and type. Shared page heads use a
display title, an optional lede and a ruled edge. Photographs carry their
legibility gradients and full credits.

**Geography.** `scripts/build_atlas.py` produces two palettes from the same
Natural Earth 1:50m geometry (public domain, Miller projection, generalized
de facto boundaries). The site uses the day atlas, `site/assets/geo/atlas.svg`.
The night palette and matching receipt remain in source. Waterlines show
fixed distances from the drawn coast.

- **Desks.** The day atlas sits beside the introduction on wide screens and
  below it on smaller ones. Each seat is a link to its desk row. Its glyph
  identifies the registry state, and the link spells out the state for
  assistive technology. A desk outside the frame is identified at the edge.
  The caption explains what the map represents and credits Natural Earth.
  Labels switch sides when space is tight. The same links move below the
  drawing when their targets would collide, including at enlarged text sizes.
  The desk index and atlas share an order and highlight the matching link
  on hover or keyboard focus.
- **Desk locators.** Desk pages with a seat inside the frame show a regional
  crop of the day atlas, a seat caption and a link to the full chart.
- **Methodology.** The Scope section describes the map geometry and its limits.
  Forced colours present the atlas links as a list.

**Pictures.** Two places carry a photograph, and both are credited
photographs of real scenes, never generated images or illustration:
- **The home opening** is set on one stable photograph: the U.S. Navy
  photograph of the Ronald Reagan Carrier Strike Group with Japan Maritime
  Self-Defense Force ships (manifest `reagan-jmsdf-2015`, public domain,
  routed to `home`). It never changes with the Briefs. `home_hero` verifies
  the manifest entry, the source hash and each derivative's hash, and fails
  closed to plain navy. The photograph sits behind the claim under a CSS-only IPR gradient.
  A paper finder meets its lower edge and carries the title search and
  snapshot count. The gradient is dark enough for the claim to
  clear WCAG AA at every width. Its credit runs beneath it with the label
  "Illustrative photograph, not a record": caption, creator and DoD ID,
  licence, source, the change note and "Visual context, not evidence". It
  carries no record mark, and no record appears in the opening. On phones
  and tablets (900px and narrower) the photograph is a band above the claim,
  clear of the copy column (cropped to the band, not shown whole), and short
  enough that the title search stays on the first screen.
- **Briefs**: catalogue cards and opened-Brief covers, as before. The home
  page's Briefs card carries no picture: covers are granted for those two
  surfaces only.
  **Standing Brief cover presentation (founder direction, 14 December 2026):**
  use a compact caption and attribution immediately beneath the image, not a
  rights dossier. Write new captions as one short, factual sentence whenever
  possible; name the event or distinguish historical context, with the date
  where known. Avoid repeating the same date and context caveat. Keep the
  creator, source link, licence and required change/rights notices visible in
  small, readable type. The full approved caption and supplementary date or
  context remain accessible in a native disclosure when a shorter recorded
  description suffices for a context image. Event captions and uncertain event
  dates remain visible. Never clip or invent facts, obscure a required notice,
  or use this presentation rule to clear an image. Maintain the full provenance,
  rights determination, licence and evidence in the existing manifest, admission
  record and source receipt under CONTENT_AND_DATA_RIGHTS.md §7. No new rights
  approval form or separate public legal essay is required.
Records never carry source media.

**Motion.** The photo and atlas remain still. Button, disclosure and atlas
focus feedback use short transitions when reduced motion is off. See
VISUAL_AND_MOTION_SYSTEM.md for the timing and scope.

**Lists.** Every list of records uses `_records.html`. A list states once,
at the head of its English column, that English titles are machine
translations and human review is not recorded (`records_key`, readable by
screen readers, visible at every width); only rows whose English is
something else carry a mark: "Title published in English" or "Machine-written
headline, not a translation" (`title_kind`). Rows shown outside a list with a
column head (the Desks page) keep "Machine-translated title · human review not
recorded". Singapore metadata-only rows are set quieter (`record-row--metadata`).

**Home.** (Material treatment: see the restored editorial identity above.)
The opening (photograph, claim, paper finder, then the photograph's
credit), then "Newest from each desk": the first row of each public-record
desk's own page (`desk_front_rows`), the desk name in the left column and the
date in the meta line; a line saying how many desks hold public records and,
measured from the counts, that most of the records come from Chinese sources, with a link to
Coverage; one line naming the desks with no public records and their registry
state. A navy spread pairs the latest Brief with a published dossier or
evidence timeline when available. The three kinds of text follow
on paper. The Briefs and Dossiers catalogues share a title and lede spread.
The Brief headline precedes its credited photograph in reading order.

**Stored-summary sentence.** On the home desk rows and the
five newest rows on each desk page except Korea, a row carries the first
complete sentence of the record's stored machine summary, verbatim, under
the dotted mark (`summary_lead`: an exact prefix or nothing; ambiguous
boundaries and sentences over 400 characters get no line). Never on the
Records page, week pages or in the search index.

**Desk pages.** Name and scope; the registry `status_label` verbatim and any
source-specific notice; a closed "Collection notes" disclosure holding the
registry's operating notes verbatim; the newest records; then links,
explanations, numbers, sources and limits. The page head carries the
desk's locator (see Geography). The retired Desks map's plates, country
fills and script are not restored.

**Record page.** Title pair, actions (Open original source, Cite this record,
Copy link), summary, "What this record supports" (before the source text on
narrow screens), source text (one paragraph per stored line; Latin 36em,
CJK 18px with about 36 characters a line, Hangul `keep-all`), citation,
provenance. Metadata-only records get a quieter label-style heading.

**Wording.** Pages name things by what a reader does with them. One path back
to the source everywhere: "Read the record", "Open original source", "Cite
this record". The Records page's default set is "Selected records", with one
sentence saying it is chosen automatically and is not fact-checked or
editor-approved, and a one-step link to every record. Governed labels stay
verbatim: the registry state labels, "Human-controlled analysis", the
guarded record caveat and owner-approved captions. Qualifications stay where
they change a reader's decision: machine output is unreviewed, coverage is
selective, and source-specific notices (MINDEF, KOGL, withheld text, PDL,
image credits and disclaimers) stay beside the material they govern.

## October implementation candidate

The owner's production request adopts design checkpoint `8cb2f23f` as the
visual target for the current frontend. It supersedes the older record-site
compass, masked Ocean Signal, six-record opening and display/metadata typography
rules below. Current display is Instrument Serif, UI is Inter, longform reading
is Source Serif 4 and hashes/IDs use system monospace. Selected turquoise `ipr`
artwork and natural photographs are the identity direction. Historical manuscripts
and provenance retain their original identity; current article chrome follows the
IPR shell and the coastal ruling in §3. Source/route CSS and verification are
specified in `FRONTEND_PRODUCTION_2026-10-09.md`; this records implementation
scope, not merge, deployment or timeline editorial approval.

## Brief journal candidate — 14 October 2026

The owner-supplied editorial-system task applies the current IPR shell to all
historical/native/source-linked Briefs and future approved issues. Its scoped
`--brief-*` paper/object/source tokens and shared `briefs.css` supersede the
older inline historical article presentation for this review candidate.
Findings and Signals use structural turquoise; original evidence, warning and
machine-output meanings remain intact. No new heading, excerpt, photograph or
approval is inferred. Implementation, future-schema limits and exact release
scope are in [the Brief journal specification](BRIEFS_JOURNAL_DESIGN_SYSTEM_2026-10-14.md).
This is a review candidate, not an owner-approved deployment.

## 1. North star

**A living editorial intelligence publication** — the published desk of a
working analyst. It combines the reading comfort and credibility of a serious
journal with the visual clarity of a well-made analytical briefing: source
streams, temporal change, annotated evidence, recurring themes — expressed
abstractly and editorially.

Never: SaaS landing page, crypto dashboard, fake classified terminal,
cyberpunk command center, generic Tailwind blog, floating-card AI template.
Never: classified stamps, redaction bars, radar screens, crosshairs, threat
meters, fake live feeds. The existing faint "PLA WATCH" watermark sits at the
threshold of intelligence cosplay — do not strengthen it.

## 2. Dual-surface identity (confirmed, keep)

Two expressions of one publication, distinguished by editorial function:

- **Paper Ledger (light)** — *the record*. Daily site: homepage, daily brief,
  archive, Signals, Methodology. A modern research journal: warm off-white,
  fine rules, structured density.
- **Night Desk (dark)** — *the analysis*. All `the-pla-watch/` routes:
  editions, PW index/archive, Terms. Focused and deliberate, not cinematic.

Shared DNA that makes them one publication: identical type stack, shared editorial
and machine semantic families, mono for metadata (the masthead kicker, issue
numerals, hashes
and ids), 2px radius, the same ease curve and motion primitives, the same
footer honesty language. Since 2026-09-27 the record surfaces set their
labels in the interface sans, sentence case, each marked by a short rule in
its layer's colour; Night Desk keeps its mono caps labels (DECISION_LOG). The homepage's dark
latest-edition band is the sanctioned crossover: Night Desk material embedded
in the Ledger. The inverse (light panels inside PW pages) is limited to print.

## 3. Color doctrine

### Coastal identity — owner-directed supersession, 2026-10-14

The active IPR shell, including historical opened articles, now uses navy,
turquoise, jade, slate-blue and ivory. This supersedes the crimson/rust meaning
rules below and the obsolete historical chrome descriptions; original publication
identity remains in provenance and citations. Rollback templates, original
source documents, photographs and national flags are excluded.

| Semantic token | Final value | Purpose |
|---|---|---|
| `--editorial-ink` / `--editorial-rule` | #23665B | human analysis labels and solid rules on paper |
| `--editorial-on-dark` | #92D5CC | editorial edge or label on navy |
| `--editorial-tint` | `--accent-tint` (#E1EEEA) | restrained analysis trail tag |
| `--machine-ink` / `--machine-rule` | #446C79 | machine processing labels, dotted rules, square custody marker |
| `--machine-on-dark` | #AACFD0 | machine labels and tall model-flagged SVG ticks on navy |
| `--machine-tint` | #E7EEF0 | machine processing state ground |
| `--visited` | #365F68 | muted blue-teal visited links on paper |

Deep navy #142E38, turquoise #176C6C, ivory #F3F2EC, raised paper #FAFBF7,
body/rule neutrals, positive #1C6450 and warning #87511A are preserved. Warm
tan #C6B79B is a decorative option on dark, not a required new accent. The
machine candidate #456D7A measured 4.46:1 on #DDE7E3; the final #446C79 measures
4.53:1 there. Editorial ink measures at least 5.32:1 on the four light grounds;
the two pale semantic tones exceed 8.4:1 on navy and must not be ordinary paper
text. Print uses white hero grounds, black text/buttons and black semantic
label markers, with button transitions disabled for immediate legibility.
Inventory and measured pairs: `evidence/coastal-identity-2026-10-14/README.md`.

Source evidence stays neutral. Machine output retains descriptive labels and
uses dotted label rules and square custody markers; human analysis uses solid
rules and a horizontal custody mark. Live/blocked statuses retain their words
and distinct glyphs. Editorial trail membership and machine processing state
remain different labels, not identical green success badges. Existing SVG
flagged ticks stay taller than ordinary ticks. Meaning survives grayscale.
`--crimson*` and `--signal*` are removed from active CSS; there are no temporary
compatibility aliases. A `.brief-signal` is human analysis, not machine output. As independently
approved in unified Briefs PR #567, the Briefs-specific Signal and central-finding
rules and labels use the structural turquoise `--accent` / `--accent-ink` rather
than jade. Human-analysis provenance, trail and custody roles elsewhere retain
`--editorial-ink`; machine processing retains slate-blue. This is a semantic
component distinction, not an exception allowing red accents.

### Paper Ledger tokens (`site/templates/base.html` — legacy rollback renderer)

**Not the live record site.** These are the predecessor's tokens, preserved
because the rollback path must still render as it did. The production record
surface is `site/preview/styles.css`, below.
| Token | Value | Role |
|---|---|---|
| `--paper` | #F6F3EC | page ground |
| `--paper-raised` | #FCFAF5 | cards, records, footer |
| `--paper-inset` | #EFEAE0 | recessed panels, tags |
| `--paper-header` | #FBF9F4 | masthead, nav rail |
| `--ink` | #1C2B3A | primary text; structural color; primary buttons |
| `--ink-2` | #4C4A44 | secondary text |
| `--ink-3` | #7B746A | muted text, captions, mono labels |
| `--line` / `--line-soft` | #CFC6B8 / #E2DBCE | rules |
| `--signal` | #A31626 | crimson signal (light surface) |
| `--signal-ink` | #7E0E1B | crimson hover/pressed |
| `--signal-tint` | #F5E7E4 | signal panel background (analyst readout) |
| `--signal-line` | #D9A9A3 | signal borders |

### Night Desk tokens (legacy rollback/reference: pla-watch-base.html)
| Token | Value | Role |
|---|---|---|
| `--color-bg` | #0E1520 | ink-navy page ground |
| `--color-bg-card` | #131C29 | lifted surface |
| `--color-bg-header` | #0A1019 | masthead |
| `--color-bg-sidebar` | #18222F | sidebar surface |
| `--color-text-primary` | #EDE9E0 | warm off-white (never pure white) |
| `--color-text-secondary` | #A8A29A | mid warm gray |
| `--color-text-muted` | #746E67 | quiet gray |
| `--color-border` / `-soft` | #273040 / #1C2534 | dark rules |
| `--color-brand` | #B3132B | crimson (dark surface) |
| `--color-brand-light` | #D8354C | links on dark (contrast-lifted) |
| `--signal-bright` | #E05A6D | focus outlines, flagged badges on dark |

The crimson differs by surface on purpose (#A31626 on paper, #B3132B/#D8354C
on navy) — same family, tuned for contrast. Do not unify them numerically.

### Earlier record-site tokens (snapshot; superseded by coastal tokens above)
| Token | Value | Role |
|---|---|---|
| `--bg` | #F3F2EC | warm page ground |
| `--surface` | #FAFBF7 | raised paper: masthead and data plates |
| `--ink` | #1D2D31 | body text and heavy editorial rules |
| `--ink-2` | #405456 | secondary text |
| `--rule` | #CDD5CF | hairline structure |
| `--accent` | #176C6C | turquoise links, chart marks, focus |
| `--band` | #142E38 | dark analysis band |
| `--focus-band` | #92D5CC | turquoise, on the band only (used on the band): focus there, and the Briefs mark |
| `--surface-inset` | #DDE7E3 | recessed ground (alias `--mist`, `--surface-2`): chart tracks (the Analysis page's former legacy-archive ground was retired 2026-09-30) |
| `--signal` | #9C4B36 | rust: machine-generated material only |
| `--signal-band` | #D4845F | rust on the edition plate's Night Desk ground (6.34 on #0E1520) |
| `--positive` | #1C6450 | live collecting status |
| `--warning` | #87511A | blocked status and warnings |
| `--crimson` | #B3132B | the analysis layer: on paper a label and a rule only (6.10 on bg); fills and rules on dark |
| `--crimson-ink` | #9E1830 | analysis text on paper (7.07 on bg) |

Legacy names (`--paper`, `--graphite`, `--ocean`, `--text-muted` …) remain as
aliases onto these tokens — one place a colour is decided, two names for it.

### Prior meaning rules (superseded for active UI on 2026-10-14)
- **Crimson = the analysis layer.** On Night Desk: editorial emphasis, the
  historical series rule, and primary actions on dark. On the live Paper
  Ledger (since 2026-09-27): the label and rule that mark the
  human-controlled analysis layer, or point to it — the "Analysis" layer label, a record page's "In
  analysis" panel and a record row's "In an analysis source trail" tag, the
  custody line's analysis stage, the analysis column of the home page's
  three-layer explainer, an issue's eyebrow — and nothing else.
  The Ledger uses compass blue for structure and rust for model output.
  Neither surface uses crimson as a decorative paper accent, a data-chart
  fill, or for a machine flag: a model-flagged mark is rust.
- **Briefs identity (2026-09-30).** The current collection, Indo-Pacific
  Record Briefs, is identified by turquoise (`--focus-band`) on the band and
  compass blue (`--accent`) on paper: the Analysis page head, the home
  page's analysis lead, a Brief's hero and its Signal rule. This is an
  identity colour, not a replacement for the meaning rules above: crimson
  still marks the human-analysis layer wherever that layer is labeled
  (including on Briefs and their pages), rust still marks machine output,
  and ink still marks the source record. What changes is only which colour
  names the publication.
- **One analysis publication (2026-09-30).** The PLA Watch has been absorbed
  into Indo-Pacific Record Briefs as the historical portion of one unified
  analysis publication. Historical publication metadata and URLs are
  preserved for provenance and compatibility, but the site does not present
  The PLA Watch as a separate archive product. On the Analysis page and the
  home band the earlier issues are rows of the same catalog; the newest item
  of the whole collection leads, whichever series it began in; and where an
  issue was first published is a secondary line of restrained metadata
  ("From the former series The PLA Watch · published under …"), never a section, a
  boundary, a second masthead or a second colour identity. There is no
  legacy-archive band, no recessed "archive" ground and no large crimson
  section on either surface. The issues' own pages keep the crimson they
  were published with, and the lead's edition plate keeps its governed
  marks (one crimson rule, rust ticks).
- **Three layers, marked the same way everywhere** on the record surfaces:
  source record (ink), machine output (rust), analysis (crimson). A reader
  can tell which layer a line belongs to without reading its label, and the
  label is always there.
- **Evidence is neutral**: source-trail records, quotes, stats render in
  ink/gray. Inference and analyst emphasis may use crimson. This is the
  visual half of the evidence-vs-inference doctrine.
- The muted category-tag palette in base.html (Taiwan terracotta, SCS/ECS
  slate blue, Exercises olive, etc.) is the only sanctioned polychrome; keep
  those chips small and low-saturation.
- Badges: significant (crimson-tinted), routine (neutral outline), pilot
  (amber) — defined once in pla-watch-base.html, reused everywhere.

## 4. Typography doctrine

Stack (both surfaces, Google Fonts, weights capped):
- `--serif` **Source Serif 4** (optical sizing on) — publication identity,
  display and article headlines, deks on PW, long-form body on PW posts and
  Methodology, footer names. Italic serif is reserved for identity moments
  (hero emphasis line, "The" in the PW nameplate) and quotations.
- `--sans` **Inter** — UI: nav, buttons, deks on the daily site, card
  summaries, article body on daily records, footer links.
- `--mono` **IBM Plex Mono** — metadata only: eyebrows/labels (`.label-caps`,
  0.62–0.7rem, letter-spaced, uppercase), timestamps, stats labels, issue
  numerals, masthead kickers, citations. **Cap: mono never exceeds one line
  of content; never headings, never body prose.** This is the guard against
  terminal aesthetics.
- `--zh` PingFang SC / Hiragino Sans GB / Noto Sans CJK SC — all Chinese
  text, always wrapped `lang="zh-Hans"`, never italicized, never letter-
  spaced, minimum 0.8rem rendered size. Chinese headlines in trails render
  under their English titles at secondary color.

Reading rules:
- Long-form measure ~700px (existing PW post body), line-height ~1.7–1.8.
- Base 16px; body drops to 0.9375rem below 900px — keep.
- Headline scale is responsive per template (hero ~3rem desktop → ~1.9rem
  mobile); no fixed global scale. Serif display is **weight 600** on Paper
  Ledger and the Briefs surfaces (the homepage opening title's weight), in
  sentence case with near-neutral tracking (about −0.008em; −0.004em at h2)
  and line-height ≤ 1.15. (Revised 2026-10-05 from 700 / −0.01 to −0.015em;
  DECISION_LOG.) Night Desk PLA Watch pages keep their own settings.
- No more than ~4 type sizes per viewport region.

**Titling register** (2026-10-05, DECISION_LOG). The opening title's setting
(V&M §1.1): `--serif` at `--title-weight` (600), uppercase, letter-spaced
`--title-tracking` (.07em; .06em on page names), line-height ~1.04–1.08.
It is an identity register, used only for short, fixed English names:
- the wordmark (`.brand-name`, `--step-wordmark` re-measured to
  `clamp(1.2rem, 2.4vw, 1.55rem)` so it holds one line at 320px) and the
  footer name (`.footer-name`);
- hub page names, by opt-in class `h1.page-name` (About, Desks, Sources,
  Coverage, Methodology, the record, Corpus Guide, corpus weeks, the
  component gallery, each desk page, the Briefs masthead).

Never in the titling register: a record, source or Brief headline, the
homepage claim, anything carrying Chinese or Japanese (source pages are
excluded because their names include 解放军报, 防衛省), any sentence-length
heading, or the PLA Watch predecessor pages. Source titles keep the
capitalisation they were preserved or translated with. `intro.js` styles
itself and is never restyled from the site sheet; the site borrows from it.

## 5. Grid, spacing, structure

- Shell widths: Ledger `--shell: 1180px`; Night Desk `--shell: 1100px`;
  long-form reading column ~700px inside the PW post grid.
- Page gutters: 2rem desktop → 1.25rem ≤900px → 1rem ≤600px.
- Layouts are asymmetric two-column (main + sidebar) on homepage, daily
  brief, PW index, PW post. **Avoid three-equal-card rows**; the only
  sanctioned card grid is the Signals "how to read this site" 2×2.
- Rules (1px `--line`) do the structural work; radius is 2px everywhere;
  **no box-shadows** except the hairline under the sticky nav rail; flat
  elevation via surface shifts. One ruled exception (DECISION_LOG
  2026-10-10, B1): the three lift tokens in `site/preview/relief.css`, on the
  finder, homepage record cards, the analysis plane, the Brief card, the desk
  plate and the desk source-scope panel only.
- Sticky elements: Ledger nav rail (top), PW reading-progress rail. Nothing
  else sticks.

## 6. Components (inventory of the live system)

Defined in base templates or per-page `extra_styles`; reuse before inventing:

- **Masthead/nameplate** — Ledger: logo + serif wordmark + mono kicker +
  right plate; Night Desk: italic serif nameplate + crimson top rule + mono
  masthead-rule row (Vol. I · issue).
- **Nav rail** (Ledger) / **pw-nav** (Night Desk) — uppercase, crimson
  underline scaleX on hover/active; PW link tinted crimson in Ledger nav.
- **Section rule / eyebrow** (`.section-rule`, `.brief-eyebrow`,
  `.mod-heading`) — mono caps with 18px crimson dash; the standard section
  opener on both surfaces.
- **Analyst readout** — signal-tinted panel, WHAT MATTERED / WHAT WAS
  ROUTINE / WHAT TO WATCH rows. The daily site's only crimson panel.
- **Record card** (`.article-card`) — tags, English title, verbatim 中文
  title, summary, source footer with original link.
- **Ledger stats** (`.hero-ledger`, sidebar stat rows) — mono label +
  tabular numeral rows separated by rules. Not "stat cards."
- **Edition badges** (`.pw-badge--significant/routine/pilot`).
- **Source trail record** — numbered, flagged marker, English + Chinese
  titles, outlet, date, URL.
- **Term plate** — dark card, CJK backdrop motif via `first_cjk` (verbatim
  glyphs only, never invented), term + pinyin + translation + explanation.
- **Citation copy** (`.cite-copy`) on PW posts.
- **Prev/next edition nav**; **progress rail** (CSS scroll-timeline).
- **Signal Field plate** (homepage "How the record is built") and **dark
  edition band** — flagship visuals, spec'd in VISUAL_AND_MOTION_SYSTEM.

### Record surfaces (live record site, 2026-09-27 — "Almanac, with custody layers")

One implementation (`site/preview/styles.css`, `site/preview/templates/`),
and every component is on the maintenance gallery:
`generate_preview.py --out <scratch dir> --snapshot-from-corpus --gallery`
writes `gallery.html` beside a disposable build, from the corpus in the
database. Without `--snapshot-from-corpus` the release guard refuses to build
once the database has outgrown the declared snapshot. Never published. The
same flag writes `gallery-relief.html`: the relief, tactile-control, motion,
geographic-art, flag and source-glyph primitives (`relief.css`,
`_relief.html`), on their own page so each stays within the delivery budget.

- **Day groups and the record row** (`_records.html` `record_days`,
  `record_row`) — records under the source-stated date: a serif numeral,
  the month and weekday. A row is the title (English when a machine
  translation exists, the original otherwise, with its `lang`), the
  original beneath at secondary colour, the processing state, "In an
  analysis source trail" when that is true, and who published it, through
  which source, in what language, from which desk. browse.js `card()` draws
  the same row, field for field; a test holds the two to parity.
- **Week strip** (`_weeks.html`) — stored records per publication week, as
  links: navigation first, a disclosure of collection volume second (never
  activity or output). Hatched: the governed outage; faint: snapshot
  boundary. The key uses the governed labels only.
- **Custody line** (record page) — Published → Collected → Machine reading →
  Analysis, each from a stored field; a stage that did not happen says so.
- **Layer labels** (`.evidence--record/--claim/--model/--analysis`) — a
  short rule and sentence-case words, beside the heading they qualify.
- **"In analysis" panel** (record rail) — the published issues whose source
  trail holds this record's exact URL, with the entry's position.
- **Records finder** — server-rendered newest 50; search, desk, source,
  state, order, institution, language, dates and "in a source trail",
  loaded on first request; state in the URL; chips to remove a filter. A
  page turn moves focus to the range line, because the button pressed may
  now be disabled. The address names the page actually shown, and a value no
  option carries shows that control's default.
- **Edition plate** (`_plate.html`) — an issue drawn from its sidecar
  (VISUAL_AND_MOTION §3.2), at the head of the Analysis page's legacy
  archive. The home band no longer draws it (2026-09-30): the band leads
  with the current collection, and a plate there read as the current lead.
- **Citations** — plain selectable text, never boxed; a copy control and a
  visible status line that says what happened, including failure.

## 6a. Identity assets (added 2026-09-04)

One canonical mark, several derivatives, documented in full in
`site/assets/identity/IDENTITY_ASSETS.md` and built by
`scripts/build_identity_assets.py`.

- **Canonical:** `ipr-compass-logo.png` — owner-supplied, PNG 500 × 500, RGB,
  no alpha, SHA-256 `7e3f3b60…45762f`. Never redrawn, recoloured, cropped or
  stretched. Never served directly.
- **Measured floor: 48 CSS px.** The canonical artwork's two outer rings are
  4 **source** pixels wide with an 11 source-pixel gap in a 500 × 500 image. A
  4 px source feature drawn into an *s*-pixel box covers `4s/500` CSS pixels at
  1×, and that again multiplied by the device-pixel ratio in physical pixels —
  0.38 CSS px / 0.77 physical px at 48 on a 2× display. Below roughly 48 the
  rings merge into a grey halo and the mark stops reading as a compass. The
  floor was set by looking at renders; the arithmetic explains them. It is a
  **CSS-pixel** floor and holds at any DPR. Masthead is 56 px desktop, 48 px
  compact; a test enforces it.
- **Simplified derivative:** `ipr-compass-mark-small.svg` covers favicon sizes
  (16/24/32 px) with one ring, filled points, no ticks. It is a derivative,
  never a replacement, and never presented as the mark at display size.
- **The brand gradient belongs inside the mark itself.** The accent budget
  forbids decorative gradients outside the owner-approved exceptions: the
  Signal Veil (DECISION_LOG 2026-10-01)
  behind the home Indo-Pacific Record Briefs band, pure CSS, token colours,
  inert, never on another surface; and the shared abstract blue topographic
  ground (DECISION_LOG 2026-10-05), with attenuated reading surfaces and slow
  decorative motion under the fallbacks in VISUAL_AND_MOTION_SYSTEM §1.
- `logo-icon.png`, `logo-wordmark.png`, `og-image.png` and `favicon.svg` are
  **retired**: the predecessor's eagle, its wordmark, and a screenshot of its
  homepage. They remain in `output/` only because pages not yet re-rendered
  reference them. They are not current identity assets.

## 7. Accessibility standards (permanent)

- Semantic landmarks (`header/nav/main/footer`), one h1 per page, ordered
  headings; sections labeled via aria where headings are visual-only.
- `:focus-visible` outlines: 2px `--focus` (light) / `--focus-band` (dark) —
  already implemented; never remove.
- Keyboard: all interactive elements reachable; disclosure controls real
  `<button>`/`<details>`; no click-only divs.
- Contrast: body text ≥ 4.5:1 on both surfaces (warm off-white on #0E1520
  passes; #746E67 muted text is for non-essential metadata only).
- Reduced motion: global `prefers-reduced-motion` kill-switch + `.no-anim`
  JS gate + no-JS renders finished state. Every new animation must satisfy
  all three paths (pattern exists in both base templates).
- Chinese text: `lang="zh-Hans"` mandatory (screen readers + font stack).
- SVG plates: `role="img"` + `<title>/<desc>` or `aria-label`; decorative
  SVG `aria-hidden="true"`. Data shown in a plate must also exist as text.
- Touch targets ≥ 40px on mobile nav/buttons; no horizontal scroll at 375px
  (regression-check every change; verified clean 2026-07-09).
- Print: PW posts print as light single-column brief with full URLs — keep
  the print token remap in pla-watch-base.html working.

## 8. Performance budgets

**Measured 2026-09-02 on the production tree.** These replace the 2026-07-11
figures, which described the predecessor's static site:
index 15.6 KB, `archive.html` 15.9 KB, coverage 17.3 KB, desks 13.3 KB,
methodology 9.7 KB, largest generated week page 29.9 KB, largest record page
64.7 KB, PLA Watch post 81.2 KB — all HTML with CSS inlined. JS ≈ 1 KB vanilla
(IntersectionObserver); zero external libraries. **Typography was unified in
the 2026-09-26 source pass:** the live record site now loads the same capped
Source Serif 4, Inter, and IBM Plex Mono families as Night Desk, with
`display=swap` and system fallbacks. The earlier identity tranche left the
record site on fallbacks; this change resolves that open design choice without
adding a font family. External font delivery remains a measured performance
dependency, and the page must retain its layout and legibility when it fails.
Covers remain ~8.5 MB total (~430 KB average) and are the one budget still
missed.

**`archive.html` is no longer a defect.** The 804 KB flat all-records page that
retired roadmap ticket T1 was written against no longer exists: the record
archive is now a compact index of 18 weeks linking out to 85 generated
`week-*.html` surfaces, paginated within a week where needed. Do not carry the
old figure forward.

Budgets for all future work:
- HTML plus all linked local CSS (including recursive imports and inline CSS) per page ≤ 120 KB; ≤ 300 KB for any index or archive
  surface. Re-open archive navigation only if a measurement crosses those.
  Individual dossier pages (`dossier/<slug>.html` only) may reach 200 KB (owner, DECISION_LOG 2026-10-26); the
  dossier collection and every other route keep the limits above. The root Indonesia desk page (`indonesia.html`
  only) has a temporary 130 KB allowance (owner, DECISION_LOG 2026-11-13), as does the root Korea desk page
  (`korea.html` only; owner, DECISION_LOG 2026-11-16); other desk pages keep 120 KB.
- Client JS, including linked modules/imports and inline executable scripts, ≤ 10 KB per page, vanilla only; no frameworks, no chart libs,
  no canvas unless a spec explicitly justifies it.
  The Archive page (`archive.html` only) may reach 10.3 KB, raised 2026-12-25 for reader-chosen search scope.
- Images: explicit width/height (no CLS), `loading="lazy"` below fold,
  cover thumbs ≤ 60 KB, full covers ≤ 250 KB, og-image PNG ≤ 300 KB.
- Current frontend candidate fonts: Instrument Serif (400 regular/italic), Inter (400/600), Source Serif 4 (400/600 regular, 400 italic). Self-hosted Latin WOFF2 subsets, OFL licenses and SHA-256 receipts live in `site/assets/fonts/`; CJK uses system stacks. Historical weekly fonts remain unchanged.
- Animation: transform/opacity only (no layout properties); one ambient
  animation per page maximum.
- No client-side rendering of primary content; the site must read fully
  with JS disabled.

**Measured 2026-09-27 after the record-surface overhaul** (disposable build of
the 2026-09-26 snapshot): `styles.css` 161 KB → 90 KB; the home page no longer
loads the 435 KB cover PNG (the edition plate is inline SVG); `archive.html`
no longer fetches the 668 KB / 269 KB-gzip search index on arrival (it loads
on the first search or filter), and its newest 50 records are server-rendered.
browse.js ≤ 9.9 KB, citation.js ≤ 5 KB; no library.
