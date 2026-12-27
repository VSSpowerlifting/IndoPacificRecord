# China source-use determination — December 2026

Status: engineering determination for issue/PR #978. Restrictive findings
that rest on an explicit publisher notice are adopted and implemented now.
Every permissive or scope-widening question is a founder decision (§6). This
document does not amend `DECISION_LOG.md` or `CONTENT_AND_DATA_RIGHTS.md`.

**Model processing continues unchanged until the founder decides.** This
change does not stop, add or alter any collector, model call, retention
behaviour or spend. It changes only what the rendered public site shows for
the body of new records from three families.

## 1. Families and current holdings

Counts are from a read-only copy of the tracked `pla_watch.db` on
1 December 2026. `scraped_at` is the UTC time the row was first stored.

| Family (slug) | Site | Rows | First stored | Last stored | Non-empty body | English summaries |
|---|---|---:|---|---|---:|---:|
| `mod_china` | mod.gov.cn | 288 | 2026-05-20 | 2026-12-01 04:50:06 | 283 | 264 |
| `pla_daily` | 81.cn | 1,382 | 2026-05-08 | 2026-12-01 15:30:25 | 1,370 | 812 |
| `xinhua_mil` | news.cn | 354 | 2026-09-17 | 2026-12-01 08:55:26 | 354 | 45 |
| `china_mil_online` | eng.chinamil.com.cn | 251 | 2026-05-12 | 2026-12-01 12:05:58 | 251 | 186 |
| `global_times_mil` | globaltimes.cn | 101 | 2026-05-13 | 2026-12-01 08:55:26 | 101 | 100 |

## 2. Evidence

Each page was fetched once, on 1 December 2026 (UTC), with an ordinary GET
and the user agent `IPR-source-use-check/1.0 (research; robots-respecting)`.
The hashes are SHA-256 of the response bytes as received. Quotations are
copied from those bytes, and the source-language text is authoritative. Each
English gloss is IPR's own working translation.

### 2.1 Robots

| Host | Result |
|---|---|
| www.xinhuanet.com, www.news.cn | 200; `User-Agent: *` / `Allow: /` |
| www.81.cn | https 301 to http; http `/robots.txt` returned a redirect to `/404.html` (no robots file) |
| www.mod.gov.cn | https did not connect; http `/robots.txt` returned the same 404 redirect stub |
| eng.chinamil.com.cn | https did not connect; http `/robots.txt` returned the same 404 redirect stub |

No robots file disallows the pages that IPR collects.

### 2.2 Publisher notices

**Ministry of National Defense (`mod_china`).** The copyright statement page
is http://www.mod.gov.cn/zjlm/wzdt_226173/index.html. It returned 200 at
18:12:35Z, sha256 `ad97b65f995db57000cffebed6d46b25359ea66c49e770381a8f7601e0d15b71`.

- Footer: `未经本网书面授权，请勿转载、摘编或建立镜像，否则视为侵权。`
  The gloss is "without this site's written authorization, do not reprint,
  excerpt or mirror; otherwise it is deemed infringement." It is followed by
  `Copyright ©2026 mod.gov.cn All Rights Reserved`.
- On third-party works: `任何媒体或互联网站如需转载，必须与相应提供单位直接联系获得合法授权。`
  The gloss is "any media or website wishing to reprint must contact the
  providing unit directly for lawful authorization." This applies to items
  marked as coming from a non-MOD source.

**81.cn, China Military Online in Chinese (`pla_daily`).**

- The article page http://www.81.cn/yw_208727/16497826.html (record 6007)
  returned 200 at 18:13:46Z, sha256
  `b3171e823f4390048d5337159d97e0687526aa3b59517a906b75271cac828f2d`.
  Its footer reads `本网站刊登的新闻信息和专题专栏资料，均为中国军网版权所有，未经协议授权，禁止下载使用`.
  The gloss is "…all are copyright China Military Online; without an
  agreement, downloading and use are prohibited." The article's byline
  credits `来源：国防部网`, the MOD website.
- The homepage http://www.81.cn/ (https 301 to http) returned 200 at
  18:12:41Z, sha256
  `c7f7204ea4cea27cd77756c1bd581db246c6d56e7a60096d577b2c5b1f52db55`.
  It carries a narrower footer that reaches only items sourced to 中国军网,
  and asks only that they not be used commercially without an agreement
  (`…未经协议授权，请勿作为商业用途使用`).
- The homepage's hidden 版权声明 (copyright statement) link redirects to
  http://www.81.cn/gyjw/bqsm/index.html. That URL returned HTTP 200 at
  18:13:10Z, sha256
  `a0278116b0049349bc56983cb7e7443366bc467aa248b8c29d2ab1908b06a3c2`, but
  the body was a "page does not exist" page.

The two 81.cn notices conflict. The record pages IPR collects carry the
stricter article-page notice, so this determination applies that one. The
conflict itself is listed in §6.

**Xinhua (`xinhua_mil`).**

- The notice page https://www.xinhuanet.com/copyright.htm (GB18030) returned
  200 at 18:12:35Z, sha256
  `7e50f68a6aae77f0417db906f9f7b0456d2e5d3bdbaf74a543b0ad9f19c7f653`. It
  reads `本网站所刊登的新华社及新华网各种新闻、信息和各种专题专栏资料均为新华通讯社版权所有，未经协议授权，禁止下载使用。`
  The gloss is "…all are copyright Xinhua News Agency; without an agreement,
  downloading and use are prohibited." The page's own footer is dated
  `Copyright© 2000-2011 XINHUANET.com`.
- The article https://www.news.cn/milpro/20261201/7fffa7f3c09e47d9b26e2f9753b08f01/c.html
  (record 6911) returned 200 at 18:18:12Z, sha256
  `464243855af8200f872a94db305cb8f70b70f9fc56503089861cbaec107a2500`.
  It credits `来源：新华网` and carries a 新华社 dateline.
- The article's footer is loaded from https://lib.news.cn/common/foot.js,
  which returned 200 at 18:18:23Z, sha256
  `cfb0555d08508fb8921428b6a211d57ef5ec6f3d9e1185329dc2472aedfdb133`. It
  names the same operator (`版权所有：新华网股份有限公司`) and carries
  `All Rights Reserved`, but states no use term on the article page itself.

The notice page is old but still served live by the same operator, and it
is the only use statement that operator publishes. This determination
applies it.

**China Military Online in English (`china_mil_online`).**

- Homepage http://eng.chinamil.com.cn/: 200 at 18:12:36Z, sha256
  `87b747e6e45c73b74f51ad076f425cb92f830732c4d6efe48fd8720ba3bcea86`.
- About Us http://eng.chinamil.com.cn/2025xb/A_251455/index.html: 200 at
  18:13:07Z, sha256
  `79e6902be4ab29f6418c1a28cd742ec93f89499bea4f39565a7a1895ded41773`.

Both pages show only `Copyright © China Military. All rights reserved.` The
About Us page describes the site as the English-language service sponsored
by the PLA News Media Center, the PLA Daily publisher. Neither page states a
specific use restriction, and IPR does not infer the 81.cn notice onto this
site. Treatment is a founder decision (§6).

**Global Times (`global_times_mil`).** No fetch was needed. The founder's
11 November 2026 standing publisher permission (`DECISION_LOG.md`, "standing
publisher permissions for six source families") covers automated and
recurring collection, archival retention, AI-assisted processing, rehosting
and future commercial publication. Global Times is unaffected by this change.

### 2.3 Legal starting points (PRC Copyright Law, 2020 amendment)

Text from the National Copyright Administration publication
https://www.ncac.gov.cn/xxfb/flfg/flfg_532/202103/t20210309_50530.html
(200 at 18:12:38Z, sha256
`e27fccf5c3a0f29439d7e165f09e4e3d148ac301c16f71d0210339c175cca4f3`):

- **Article 5** excludes `（一）法律、法规，国家机关的决议、决定、命令和其他具有立法、行政、司法性质的文件，及其官方正式译文；（二）单纯事实消息`.
  That covers laws, regulations, and resolutions, decisions, orders and other
  documents of state organs of a legislative, administrative or judicial
  nature, with their official translations; and pure factual news.
- **Article 24** permits enumerated uses without permission or payment. The
  user must name the author and the work, must not affect the work's normal
  use, and must not unreasonably prejudice the owner's lawful interests. The
  relevant items are:
  - (一) personal study and research;
  - (二) appropriate quotation to introduce, comment on or illustrate a point;
  - (六) translation or small-scale copying for classroom teaching or
    scientific research, `但不得出版发行` ("but not to be published or
    distributed").

These are starting points recorded from the statute text, not a legal
opinion. Nothing in them supports republishing complete news articles
against an explicit publisher prohibition. Article 24(六) expressly excludes
publication and distribution. Article 5(二) reaches bare factual news, not
the written article. Whether a specific MOD item is an Article 5(一) formal
document is a per-item judgement that is not made here.

## 3. Determination matrix

Legend:

- **Continue** — the current behaviour stands.
- **Status quo** — the current behaviour continues unchanged; whether it is
  permitted is a founder decision.
- **Restricted** — adopted now on the publisher's explicit notice.
- **Permitted** — covered by a recorded founder permission.

| Activity | `mod_china` | `pla_daily` | `xinhua_mil` | `china_mil_online` | `global_times_mil` |
|---|---|---|---|---|---|
| Discovery, official link, issuer, date, IPR record ID, citation metadata | Continue | Continue | Continue | Continue | Permitted |
| Machine English headline (labelled IPR output) | Continue | Continue | Continue | Continue | Permitted |
| Independent machine explanation (labelled IPR output, not a translation of the body) | Continue | Continue | Continue | Continue | Permitted |
| Model input (body sent to the model provider) | Status quo | Status quo | Status quo | Status quo | Permitted |
| Retention of the body by IPR | Status quo — see note | Status quo — see note | Status quo — see note | Status quo | Permitted (private custody) |
| Full body on the public site | **Restricted**, every stored record (§6.1, decided 5 Dec) | **Restricted**, every stored record (§6.1, decided 5 Dec) | **Restricted**, every stored record (§6.1, decided 5 Dec) | Status quo (founder decision) | Permitted |
| Full body in the git-tracked public `pla_watch.db` | **Restricted** — not yet enforced (§5) | **Restricted** — not yet enforced (§5) | **Restricted** — not yet enforced (§5) | Status quo | Permitted |

Note on retention: retention by IPR is not private today. The body is stored
in `pla_watch.db`, which is tracked in a public Git repository. That makes it
a public distribution surface, so it is listed as its own row.

From 2 December the projection covered only rows first stored at or after
the cutover. The founder's 5 December 2026 directive (D7) decided §6.1: it
now covers the rows stored before the cutover as well (§4).

## 4. What is implemented

`core/china_public_projection.py` has one table and one function:

- `RESTRICTED_FAMILIES`: `mod_china`, `pla_daily`, `xinhua_mil`, each with a
  one-sentence English description of its notice.
- `body_withheld_notice(slug, scraped_at=None)` returns the notice for every
  row of a restricted family, whenever it was stored.

History: as first merged (#1135, 2 December) the rule applied only to rows
first stored at or after `2026-12-02 00:00:00` UTC (now kept as the
historical marker `NEW_ROWS_WITHHELD_FROM_UTC`). The 5 December extension
(founder directive D7, decision §6.1) removed that condition. A full render
of the real database at the extension changed exactly the 2,007 Record pages
of pre-cutover restricted rows with a non-blank stored body and no other
generated file; 0 of 95 sampled body sentences (including every row cited by
a Timeline or Dossier) appeared anywhere in the rendered tree, against 99
hits before the change.

The rule is applied in one place, `site/preview/generate_preview.py`
`load_corpus()`. This is the same seam that the MINDEF projection uses. For
an in-scope row, the loader sets `text_original` to `None` and attaches the
notice. The record template (`record.html`) then shows a "Source text"
section that says:

- the publisher's text is not reproduced, followed by the notice sentence;
- the reader can read it on the official page, which is linked;
- any English headline or summary on the page is IPR machine output.

The page keeps its URL, record ID, issuer, date, citation, machine headline
and labelled summary. Existing URLs never 404. The guide's empty-capture
count excludes these rows, because a body withheld from the public is not a
failed capture.

Other public surfaces were checked rather than re-coded:

- `corpus-index.json` refuses body fields (`INDEX_FORBIDDEN_FIELDS`).
- `archive-research-index.json` raises `archive_bulk_text_prohibited` on
  text, summary or source URL in an archive record's exported entry. Since 20
  December 2026 its separate display fields carry the official address, which
  the record page already links and §3 lets continue. They carry no text.
- `data/articles.json` is carried forward and frozen at 633 legacy entries.
- The feeds are editorial only.
- `article/*.html` are redirect stubs.

Timelines and dossiers read the body directly, but only for human-approved
excerpts and hashes under their own scoped grants. They are unchanged.

### Verification

`tests/test_china_public_projection.py` builds the site from a scratch copy
of the tracked database. In that copy, sentinel bodies are planted in
`mod_china`, `pla_daily` and `xinhua_mil` rows first stored both before and
after the 2 December cutover. The test checks that:

- no withheld sentinel appears in any generated file;
- each withheld record page exists with the notice and official link;
- stored ids, URLs and `content_hash` values are untouched;
- Global Times and China Military Online rows stored before and after the
  cutover still render their sentinel body;
- a blank restricted capture stays a disclosed, counted empty capture;
- on the real database, the loader withholds every restricted row with a
  non-blank stored body and no others, however the database grows.

The rest of this subsection records the 1 December verification of the
original new-rows-only rule.

On 1 December 2026, two full renders of the real database (one with this
change, one without) were byte-identical, because no stored row is yet in
scope. `scripts/validate_output.py` passed with the 10 governed baseline
warnings.

A third render set the cutover to 2000-01-01, the decision 6.1 setting. It:

- withheld all 2,024 rows from the three families;
- passed `validate_output.py` with the same 10 warnings;
- contained none of 40 body excerpts sampled from the stored rows. The
  default render contained all 40.

### Limits

- **Render-time only.** Collectors still write the full body into the
  tracked public `pla_watch.db`, and Git history keeps every earlier body.
- **The derived ledger hash changes.** The 5 December extension changes
  the corpus `logical_sha256` the next time it is derived, because
  `text_original` is a logical field read through the same loader. The
  stored rows and `content_hash` do not change.
- **No other behaviour changes.** No collector, model, spend, hold or
  workflow is touched. The `IPR_CHINA_SOURCE_USE_HOLD` switch from #980 is
  unchanged (§6.6).

## 5. Keeping new restricted bodies out of the tracked DB (assessed, not built)

This would follow the pattern already used for Global Times private custody
(22 November) and the Vietnam bridge:

- A private-first collector in the private evidence repository fetches and
  keeps the body there.
- The public pipeline receives only the metadata and machine outputs, and
  stores `text_original` as NULL for these families.
- Model input would come from the private side, or would stop, depending on
  §6.3.

The engineering is moderate. It needs:

- a private workflow for the three families;
- a bridge contract;
- a public-collector change so that it stops fetching and storing bodies for
  those slugs;
- tests that the public DB never receives one.

**Runner cost**, measured from the existing Global Times private collector
(workflow "China Global Times — private-first daily collector"):

- Scheduled successful runs take 109–145 s of wall time over two jobs. In
  run 46702781599, `offline-contracts` took 58 s and `collect` took 80 s.
- Because each job rounds up to the minute, that is about 3 billed minutes
  per day, or about 90 minutes per month.
- One combined workflow for the three families would be the same two jobs
  with a longer collect step. `pla_daily` stores about 13 times as many rows
  as Global Times. The estimate is 3–6 billed minutes per day, roughly 90–180
  minutes per month in private-repository Actions minutes.
- Separate workflows per family would be roughly 270 minutes per month or
  more.
- The account's plan and included minutes were not checked.

This is a founder decision (§6.5) because it changes collection and custody.

## 6. Founder decisions

1. **Extend the site projection to existing rows.** *Decided yes by the
   founder on 5 December 2026 (directive D7) and implemented (§4).* It is
   render-time and deletes nothing; stored rows, ids, URLs and
   `content_hash` are unchanged. It changes the derived `logical_sha256` on
   the next ledger derivation.
2. **China Military Online in English.** Its site shows only a general
   rights reservation, from the same PLA News Media Center that publishes
   81.cn. *Recommended:* add `china_mil_online` to `RESTRICTED_FAMILIES` as a
   one-line change by founder direction. Do not infer it from the 81.cn
   notice.
3. **Model input for the three restricted families.** Both 81.cn's and
   Xinhua's wording, `禁止下载使用`, prohibits downloading and use, not only
   republication. The status quo continues until this is decided.
4. **Retrieval and custody.** Decide whether the same wording reaches
   collection and retention, and whether to move these families to
   private-first custody (§5). Collection continues as the status quo until
   then.
5. **Fund and authorize the §5 private collector,** if decision 4 calls for
   it.
6. **Fix the stale #980 hold set.** `core/china_source_use_hold.py` still
   lists `global_times_mil`, which now has permission. It omits
   `xinhua_mil`. The hold remains off unless enabled.
7. **Historical exposure.** Bodies already sit in the public repository's
   `pla_watch.db` and its Git history. Any rewrite or purge needs its own
   decision; it is not proposed here.
8. **Article 5(一) basis.** Decide whether genuine MOD formal documents
   (orders, decisions or regulations as issued, not news reports about them)
   may be shown in full, on a per-item reviewed basis.
9. **Original Chinese headlines.** Decide whether citations should keep
   displaying them. They are short bibliographic data and are unchanged
   here.
10. **The 81.cn conflict.** The homepage notice restricts only commercial
    use; the article-page notice prohibits downloading and use. This
    determination applies the stricter one. Revisit it if the publisher
    clarifies or if a licence is sought.

## 7. Unchanged

- The Global Times standing permission (11 November).
- The dossier- and timeline-scoped grants.
- The MINDEF and Korea projections and the Vietnam `original_withheld`
  projection.
- All collectors, model calls, spend ceilings, holds and workflows.
