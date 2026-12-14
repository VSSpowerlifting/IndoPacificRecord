# Release receipt — Brief No. 29, "Manila and Hanoi Put Military Logistics on the Bilateral Agenda"

Status: **published 14 December 2026.**
Live article: <https://indopacificrecord.org/briefs/philippines-vietnam-military-logistics-memorandum.html>

The authorization, version, cover and render sections below were written before
merge. The release chain, live read-back and publication date were added after
deployment.

## Authorization

Benjamin Yang authorized publication on 14 December 2026: "Proceed through the
complete publication of: Manila and Hanoi Put Military Logistics on the
Bilateral Agenda." He gave these decisions in the same message:

| Item | Decision |
| --- | --- |
| Byline | Sole author Dylan Tanzi (Lead Research Analyst). Dylan concurred with publication under his sole byline (founder attestation). |
| Credits | Research and analysis: Benjamin Yang. Editing: Benjamin Yang. |
| Text | Frozen manuscript's content, argument and four reading sections approved. |
| Source handling | The four REVIEW_REQUEST.md item 5 decisions approved: s8 syndicated Reuters copy; pco.gov.ph not cited (403); s11 undated FRUS note; s2/s3 attributed to DND via PNA. |
| AI disclosure | Existing institutional methodology retained; no per-Brief field. |
| Confidentiality | Unpublished editorial exchanges and tracked changes stay out of the repository. |
| Cover | Option A, subject to a defensible rights determination (made; see below). |
| Latest Brief | Follows actual publication sequence; reporting-period chronology preserved. |
| LinkedIn | Companion is a draft only. Posting needs separate authorization. |

Human attestation, recorded verbatim in `editorial_review.reference`: "I,
Benjamin Yang, confirm that I have personally reviewed the manuscript, its
supporting sources, and rendered presentation. I confirm the seven required
editorial checks …"

This receipt supersedes the credit recommendation in
`docs/evidence/brief-ph-vn-logistics-review-2026-12-14/REVIEW_REQUEST.md`
(item 2) and the credits shown in `FIDELITY_MAP.md`, and records how cover A was
taken up from `COVER_CANDIDATES.md`.

## Exact version approved

| Binding | Value |
| --- | --- |
| Editorial fingerprint | `e308dd1e4e98fc779e8acc5118d76c47e40cd9fd11d7b70aa08e28f9e7f23abf` |
| Presentation fingerprint | `c9a32553fe075a51e4bc6c6f3451b45ff8d930b47d950ee1a9ed3a1ded1a7d81` |
| Frozen manuscript SHA-256 | `d1a54816f4f5f3de2de0aaa8816a18dd65bc0b9cd99de514e700ceb31acb4be8` |
| Change since review packet (f0cfb913) | Attribution fields and the manuscript byline line only. Body, sources and sections are unchanged. |
| Reporting period | 6–12 December 2026 |
| Number | No. 29, assigned by `scripts/author_brief.py approve` on 2026-12-14, after No. 28 merged as `760569907508f8ba7f50859e4c0b47ff1815ff0a` |

`editorial_review`, `policy_ruling`, the presentation approval and the top-level
`approval` each quote the founder and bind these values.

## Cover

- **Image:** Presidential Communications Office photograph, 1 June 2026 state visit (Phan Van Giang, To Lam, Ferdinand Marcos Jr., Gilberto Teodoro Jr.).
- **Use:** context image with a gradient treatment, on the article and its catalogue card.
- **Provenance:** source bytes retained unaltered at `site/assets/editorial/pco-ph-vn-2026-06-01-02.jpg`. SHA-1 `062c45dc…c599` matches Commons; SHA-256 `ba16f963…26ad`.
- **Rights:** RA 8293 §176.1 (no copyright in Philippine Government works; the prior-approval clause reaches only exploitation for profit). IPR's use is not-for-profit editorial illustration with credit, with a U.S. fair-use backup.
- **Access:** the PCO's own page returned HTTP 403. It was not circumvented and was not read.
- **Full record:** `docs/evidence/brief-cover-ph-vn-2026-12-14/receipt.json`.
- **Caption:** states only what the sources establish: ministers holding signed documents at the June visit, explicitly "not the December 9 signing."

## Latest Brief designation

`core.brief_collection.latest_row` picks the lead in this order: a review
candidate first, then the highest issue number, then the newest period.

- At release, the Analysis catalogue, Archive, feed order and issue navigation kept reporting-period order. Navigation ran No. 27 → No. 29 → No. 28, because No. 29 covers 6–12 December and No. 28 covers 7–13 December.
- The homepage and Analysis showed No. 29 as Latest Brief.
- Later the same day, the founder directed issue-number navigation and an issue-number catalogue. [#1224](https://github.com/VSSpowerlifting/IndoPacificRecord/pull/1224) made that change (see below). Navigation now runs No. 27 → No. 28 → No. 29, with no next link from No. 29, and the All Briefs catalogue lists No. 29 first. The Archive and feed keep reporting-period order.

## Render scope

`site/render.py`, then `scripts/rerender_pla_watch.py --no-covers`. Same
environmental drift excluded as in No. 28's render:

- five Kemhan 2026-12-13 source-record pages, with their sitemap entries and research-index rows;
- the unreferenced `trident-resolve-basarnas-drone.jpg` original.

The research index is HEAD's plus No. 29's twelve records (the analysis and 11
cited sources). Its digest, holds, display and days are recomputed with
`core.archive_research`'s formulas, which reproduce HEAD's index byte for byte.
`scripts/validate_output.py` passed with the 10 governed warnings.

## Checks before PR

| Check | Result |
| --- | --- |
| `scripts/author_brief.py ready` | Passes release readiness |
| `scripts/brief_presentation.py check --release` | Approved presentation |
| `scripts/build_brief_cover.py --check` | Clean |
| `scripts/build_catalogue_media.py --check` | Clean |
| Focused suites | `test_article_media`, `test_catalogue_media`, `test_brief_cover`, `test_briefs_collection`, `test_brief_source_linked`, `test_brief_presentation`, `test_brief_publication`: 220 OK |
| Earlier Brief release and frontend suites | 766 OK, 1 skipped, on the Latest Brief change |

## Release chain

| Step | Evidence |
| --- | --- |
| Pull request | [#1225](https://github.com/VSSpowerlifting/IndoPacificRecord/pull/1225), head `30dc517f71f952fdc842377ae0911aea5c98327d` |
| Exact-head CI | `offline-checks` succeeded on that head ([run 49344913836](https://github.com/VSSpowerlifting/IndoPacificRecord/actions/runs/49344913836)) |
| Merge | `scripts/merge_when_green.py`, pinned to the head; squash `7ed9226a5aaf2cf4c08e102d74483d93a7471bff` at 2026-12-14T17:27:05Z |
| Deploy | `deploy_output_only.yml` [run 49347841988](https://github.com/VSSpowerlifting/IndoPacificRecord/actions/runs/49347841988) on main `7ed9226a5a` succeeded |
| GitHub Pages | gh-pages `fef524ca3292b07413e429b1a541f18eb0238486` (2026-12-14T17:27:55Z); `pages-build-deployment` [run 49348004635](https://github.com/VSSpowerlifting/IndoPacificRecord/actions/runs/49348004635) succeeded |

## Live read-back

- **After the No. 29 deploy:** the article and its discovery surfaces returned HTTP 200 and were byte-identical to `output/` at `7ed9226a5a`.
- **After #1224 (merged as `76d99a11e91bead97ac8c0aac4a309ff693fb7a7`):**
  - Deploy: [run 49364430780](https://github.com/VSSpowerlifting/IndoPacificRecord/actions/runs/49364430780), gh-pages `e2bc8a4668`, `pages-build-deployment` [run 49364565923](https://github.com/VSSpowerlifting/IndoPacificRecord/actions/runs/49364565923) succeeded.
  - Twenty URLs returned HTTP 200 and were byte-identical to `output/` at `76d99a11e9`: every file #1224 changed (No. 29 and the other eleven Brief pages from No. 18 onward, `analysis.html`, `briefs.css`, `briefs-catalog.css`), plus `index.html`, `archive.html`, `archive-research-index.json`, `briefs/feed.xml` and `sitemap.xml`.
  - The live Analysis lead reads "Latest Brief · No. 29 · Published 14 December 2026 · Covers 6 December 2026 – 12 December 2026".
  - In Chromium at 1280 px and 375 px, No. 29's cover caption is compact: one caption line, the photo credit and public-domain notice, and collapsed "Photo details". There is no horizontal overflow.

## Publication date

14 December 2026, America/New_York. This is the date of gh-pages `fef524ca32`, which first added the article at 2026-12-14T17:27:55Z. It is recorded in `research/brief_publication_dates.json`. `scripts/record_brief_publication.py --check` reports nothing left to record.

## Resources

- Paid spend: none. The Firecrawl account had no credits, and no paid retrieval or model API calls were made.
- External correspondence: none.
- LinkedIn: not posted.
