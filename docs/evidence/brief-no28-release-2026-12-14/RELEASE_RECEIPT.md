# Brief No. 28 — publication receipt

**Published:** 14 December 2026.
**Live article:** <https://indopacificrecord.org/briefs/viettel-vietnam-defense-industrial-ambitions.html>

## The Brief

- **Title:** "Viettel and the Economics of Vietnam's Defense-Industrial Ambitions".
- **Issue:** No. 28, week ending 13 December 2026. It covers 7–13 December 2026, the first source-linked Brief whose period ends on a day other than Saturday.
- **Author:** Peter Nguyen.
- **Editing, and research and analysis:** Benjamin Yang.

## Approvals

- **Who approved, and when:** Benjamin Yang, 14 December 2026. He gave publication approval and approved the cover, source handling, presentation, authorship, and contributor credits.
- **What he said:** in the release session: "Peter has concurred, all required human attestations have been supplied, and I authorize publication. I approve the cover, source-handling approach, presentation, authorship, and contributor credits." Peter Nguyen's concurrence is recorded as Benjamin Yang reported it.
- **Fingerprints the approvals are bound to:**
  - editorial: `769350fdfa093b759ae1efd48c97319b8643dd39ed6057e1b405f1f9ffed104a`;
  - presentation: `7d070b1207c7f5a65328922752c7f0e31b0b2d18a47d4fcbba0d86bf0d23a386`.
- **What changed after the review packet:** `redate-render.diff` in this folder shows the whole rendered difference. Under the reporting-period reform (DECISION_LOG, 2026-12-14), the period moved from 13–19 December to 7–13 December. As a result, six sources dated 10–12 December (s3, s6, s7, s8, s12, s13) changed from background to in-window. The manuscript, sources, citations, and cover are unchanged.
- **Scope of the agent's work:** its source verification and fidelity mapping were preparation only. They are not human source inspection.

## Release chain

| Step | Evidence |
| --- | --- |
| Pull request | [#1222](https://github.com/VSSpowerlifting/IndoPacificRecord/pull/1222), head `caf9c91ddbac41819ad83df01e6c6d8fd0181829` |
| Exact-head CI | `offline-checks` succeeded on that head ([run 49338573883](https://github.com/VSSpowerlifting/IndoPacificRecord/actions/runs/49338573883)) |
| Merge | `scripts/merge_when_green.py`, pinned to the head; squash `760569907508f8ba7f50859e4c0b47ff1815ff0a`, whose tree is identical to the reviewed head |
| Deploy | `deploy_output_only.yml` [run 49343481798](https://github.com/VSSpowerlifting/IndoPacificRecord/actions/runs/49343481798) on main `7605699075`. The validator passed with 10 governed warnings, and the deploy step succeeded. |
| GitHub Pages | gh-pages `7d334d24ec`; `pages-build-deployment` [run 49343614368](https://github.com/VSSpowerlifting/IndoPacificRecord/actions/runs/49343614368) succeeded |

## Output scope

The output commit contains only the files that differ between a local render of the branch and a local render of `origin/main` (`16959711a9`) made in the same environment.

Both renders also produced the same drift, which the commit excludes:
- five Kemhan source-record pages, with their sitemap entries and research-index rows. Main shipped `16959711a9` as page-only and did not include them.
- one unreferenced editorial asset.

The research index committed is HEAD's index plus No. 28's fourteen records. Applying the same procedure to the main render reproduces HEAD's index byte for byte.

## Live read-back (14 December 2026, after the Pages build)

Each URL below returned HTTP 200, and each response was byte-identical to `output/` at `7605699075`:
- the article;
- `analysis.html`, `index.html`, `briefs/feed.xml`, `sitemap.xml`, `archive.html` and `archive-research-index.json`;
- No. 27's page;
- all 13 cited-record pages;
- both cover derivatives (800 and 1600 px WebP);
- the catalogue card image.

### Article content

The live page, in Chromium at 1280 px and 375 px:
- shows "No. 28 · Week ending 13 December 2026";
- has 13 cited-record links;
- has a previous-issue link to No. 27 and no next link;
- has no horizontal overflow and no console errors;
- loads the cover.

No. 27 now links forward to No. 28.

## Coordination

Brief No. 29 (a separate session) covers 6–12 December. It was sent the merge SHA and the deploy run so it can rebase. That session owns the founder's 14 December change, which makes the "Latest Brief" designation follow publication sequence. Release No. 28 did not touch it.

## Not covered

- The LinkedIn companion copy has not been posted. Posting it needs separate authorization.
- The local full suite has six unit failures, and the same six reproduce on a clean `origin/main` checkout, so they are environmental. CI ran the suite and passed.
