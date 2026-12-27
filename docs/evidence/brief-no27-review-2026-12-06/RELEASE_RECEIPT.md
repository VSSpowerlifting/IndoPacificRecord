# Brief No. 27 — publication receipt

**Published:** 6 December 2026.
**Live article:** <https://indopacificrecord.org/briefs/japan-australia-philippines-trilateral-agreements-2026.html>

## The Brief

- **Title:** "The Agreements Behind a New Indo-Pacific Trilateral".
- **Issue:** No. 27, week ending 5 December 2026.
- **Authors:** Benjamin Yang and Dylan Tanzi.
- **Research and analysis:** Peter Nguyen.

## Approvals

- **Editorial review and approval:** Benjamin Yang, 6 December 2026.
- **Fingerprints the approvals are bound to:**
  - editorial: `33880d3b2549f10563c6264e8568c560a7227a9e8d3ba3c8323bbdcb8c51c16e`;
  - presentation: `01bc57d6b51cc8875f6dd3c8f3ca31675658a9db91bc9c0c3edbe81044ac8f5a`.
- **Basis:** he confirmed that these fingerprints cover the version he reviewed, after reference s11 was aligned with published No. 22. See `DECISION_LOG.md` for 2026-12-06.

## Release chain

| Step | Evidence |
| --- | --- |
| Pull request | [#1175](https://github.com/VSSpowerlifting/IndoPacificRecord/pull/1175), head `78834389fb44a1d04d2a48e9dadab5d0a6862e01` |
| Exact-head CI | `offline-checks` succeeded on that head ([run 47697710042](https://github.com/VSSpowerlifting/IndoPacificRecord/actions/runs/47697710042)) |
| Merge | `scripts/merge_when_green.py`, squash `9cb454a09af2e9cb427d73ce5bbed8e6be320855` |
| Deploy | `deploy_output_only.yml` [run 47699473493](https://github.com/VSSpowerlifting/IndoPacificRecord/actions/runs/47699473493) on main `d817f20fbb`. Its `output/` is identical to `9cb454a09a`, because #1176 changed workflows only. The validator ran and the deploy step succeeded. |
| GitHub Pages | gh-pages `62be8df123`; `pages-build-deployment` [run 47699536703](https://github.com/VSSpowerlifting/IndoPacificRecord/actions/runs/47699536703) succeeded |

## Live read-back (6 December 2026, after the Pages build)

Each URL below returned HTTP 200, and each response was byte-identical to `output/` at `9cb454a09a`:

- the article;
- `analysis.html`, `index.html`, `briefs/feed.xml`, and `sitemap.xml`;
- No. 26's page;
- two cited-source record pages;
- the 1600 px cover derivative;
- the catalogue card image.

### Article content

- The page shows "No. 27 · Week ending 5 December 2026", the byline, and the research credit.
- It has 15 cited-record links and a previous-issue link to No. 26. There is no next link and no review notice.
- s11 reads "Japan–Philippines Defense Ministerial Joint Press Statement · Japan Ministry of Defense · 28 October 2026".
- The Analysis page, home page, Briefs feed, sitemap, and No. 26's next link all reference the article.

### Browser check

- At 1280 px and 375 px there is no horizontal overflow.
- The cover image loads.

## Not covered

- The LinkedIn companion copy has not been posted. Posting it is a human action.
