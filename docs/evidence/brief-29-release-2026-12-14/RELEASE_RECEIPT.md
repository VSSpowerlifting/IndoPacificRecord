# Release receipt — Brief No. 29, "Manila and Hanoi Put Military Logistics on the Bilateral Agenda"

Status: **pre-merge record.** The merge, deploy and live readback sections are
added after publication by a follow-up docs change, as for No. 28.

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

- The Analysis catalogue, Archive, feed order and issue navigation keep reporting-period order.
- Issue navigation therefore runs No. 27 → No. 29 → No. 28. No. 29 covers 6–12 December and No. 28 covers 7–13 December.
- The homepage and Analysis show No. 29 as Latest Brief, and No. 28 stays above it in the list.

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

## Resources

- Paid spend: none. The Firecrawl account had no credits, and no paid retrieval or model API calls were made.
- External correspondence: none.
- LinkedIn: not posted.
