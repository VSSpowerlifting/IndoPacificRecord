# Singapore recovery fixtures — markup captured 2026-09-29, text synthetic

Used by `tests/test_singapore_image_only_release.py` and
`tests/test_singapore_shadow_media_only_parity.py`. The markup is the
ministry's page layout. **The words are not the ministry's**: headlines,
paragraphs, image descriptions and the infographic's file name were replaced
with synthetic text on 2026-12-24, because this repository is public and the
tests need the structure, not the release. The date lines, breadcrumb and
section labels, links and release addresses are unchanged.

**How they were captured.** Between about 14:12 and 14:19 UTC on 2026-09-29, through
the adapter's own transport (`SGMindefAdapter._get`): the collector's
identifying User-Agent, a fresh `robots.txt` check that allowed the path,
and the adapter's 1.5-second spacing. One GET per page, one for the sitemap, and
two for `robots.txt`. No page was fetched to probe around a restriction.

**How they were trimmed.** Each page is 450–515 KB, almost all script and
site chrome. A fixture keeps the `<meta charset>` and `og:title` tags and the
`<main>…</main>` element, and drops the rest. The build asserted, for
each page, that the trimmed slice gives **the same `document_title()`, the same
`document_body()` and the same `article_evidence()`** as the full capture, so
the extracted text and its hash are identical to the untrimmed page's.

**How the text was replaced.** Each block of text became synthetic text of exactly
the same length. Every tag, class, link, entity (`&#x27;`) and non-ASCII
character stayed where it was. For each page the replaced and the original
version were compared: same tags, same length of every text node, same entities,
same file size, and the same adapter result (status, title and body length,
`article_evidence()`, date, kind and verdict). The same was done for the pages in
`tests/fixtures/sg_mindef/`. Do not put captured text back here.

| Slug | Capture bytes | Fixture bytes | Capture SHA-256 (prefix) | Body chars | Synthetic body SHA-256 (prefix) |
|---|---|---|---|---|---|
| `22sep26-infographic` | 451,543 | 7,130 | `ebe45611017ff628` | 178 | `dc525c702db3` |
| `22sep26-nr` | 481,453 | 23,523 | `44a5603d97cb2830` | 4165 | `2df8bb8131ee` |
| `22sep26-speech` | 513,519 | 36,394 | `7164bebc5c63a5b6` | 13417 | `45e7f2654938` |
| `23sep26-mq` | 450,086 | 6,703 | `17207d9293897d33` | 391 | `cdeec65c0894` |

With the original text in place, the bodies of `22sep26-nr`, `22sep26-speech`
and `23sep26-mq` extracted to the shadow collector's recorded `content_sha256`
for the same releases (`10866200805d`, `0c40feac8102`, `2d0e1a352cba`).

**`sitemap.xml`** keeps 14 `<url>` entries verbatim, real `lastmod` values
included, from a 816,719-byte sitemap (SHA-256 `aa9bbc812f3e7b32`):
the eleven releases the 2026-09-28 window discovers, both governed holds
(`15aug26-speech`, `16sep26-speech`, which MINDEF's sitemap still lists) and
`19sep26-nr` (outside the window). `23sep26-mq` carries `lastmod`
2026-09-25, two days after its slug date.

**Synthetic pages.** The tests also build filler pages in this layout, and a few
sub-200-character pages, in code. They are named `Synthetic …` and make no
claim about any real release. No real Singapore prose release under 200
characters is stored (the shortest is 258), so that case cannot be a capture.

**What is not here.** The image the infographic serves, its file name and its
alt text are not read by the adapter; the tests assert that none is stored.
Nothing was transcribed from the image.
