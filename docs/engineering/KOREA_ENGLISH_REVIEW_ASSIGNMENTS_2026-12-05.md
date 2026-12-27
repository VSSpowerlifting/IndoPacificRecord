# Korea MND English drafts: review assignment sheet (2026-12-05)

This is the working sheet for the delegated review described in
[KOREA_ENGLISH_DELEGATED_REVIEW_GUIDE_2026-12-05.md](KOREA_ENGLISH_DELEGATED_REVIEW_GUIDE_2026-12-05.md).

- It holds metadata only. No draft text, translation or claim is in this
  repository.
- Assignee and Priority are left blank for the founder, because naming
  reviewers is a reserved founder decision.
- Record findings privately, as described in section 4 of the guide. Never
  record them in this file or in a public PR.

How to read the columns:

- **Paragraphs to review** counts an excluded publisher contact block as
  one item. Those paragraphs carry the fixed `FOOTER_TEXT_EN` line rather
  than a translation.
- **Python-filled lines** is what the current drafting code plans for the
  public source: numeric-only lines copied verbatim, plus repeated lines
  that reuse an earlier translation. If it differs from the disclosure in
  the owner email for that draft, the email is authoritative.

Batches hold at most four drafts, are sized to about 100 paragraphs to
review, and start with the oldest posting. Regenerate this sheet rather
than hand-editing it:

```bash
.venv/bin/python -m scripts.korea_english_review_delegation assignments --as-of YYYY-MM-DD
```

Generated 2026-12-05 by `python -m scripts.korea_english_review_delegation assignments` from the delivery ledger, the published-originals index and the English publication registry: 26 delivered drafts awaiting review in 9 batches.

| Batch | Drafts | Paragraphs to review | Posted dates |
| --- | ---: | ---: | --- |
| B01 | 4 | 93 | 2026-10-19 to 2026-10-21 |
| B02 | 3 | 86 | 2026-10-21 to 2026-10-23 |
| B03 | 3 | 74 | 2026-10-23 to 2026-10-28 |
| B04 | 3 | 78 | 2026-10-28 to 2026-10-28 |
| B05 | 3 | 76 | 2026-10-28 to 2026-10-29 |
| B06 | 3 | 86 | 2026-11-02 to 2026-11-02 |
| B07 | 3 | 89 | 2026-11-02 to 2026-11-03 |
| B08 | 2 | 74 | 2026-11-04 to 2026-11-05 |
| B09 | 2 | 56 | 2026-11-05 to 2026-11-05 |

| Batch | # | Draft | Posted | Paragraphs | To review | Footer placeholder lines | Python-filled lines | Draft SHA-256 (first 16) | Delivered (UTC) | Assignee | Priority | Status |
| --- | ---: | --- | --- | ---: | ---: | ---: | ---: | --- | --- | --- | --- | --- |
| B01 | 1 | [`156785691`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156785691) | 2026-10-19 | 23 | 23 | 0 | 0 | `5a6834fd182196f2` | 2026-10-19T23:59:07Z |  |  | open |
| B01 | 2 | [`156785888`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156785888) | 2026-10-20 | 26 | 26 | 0 | 0 | `749640a7a6065ed2` | 2026-10-21T18:56:11Z |  |  | open |
| B01 | 3 | [`156785986`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156785986) | 2026-10-21 | 26 | 26 | 0 | 0 | `d3598f0970952e9c` | 2026-10-22T00:07:06Z |  |  | open |
| B01 | 4 | [`156785987`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156785987) | 2026-10-21 | 151 | 18 | 134 | 0 | `1107fc0cdcef4376` | 2026-12-01T21:17:55Z |  |  | open |
| B02 | 5 | [`156786043`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786043) | 2026-10-21 | 25 | 25 | 0 | 0 | `5e2d662f73071d61` | 2026-12-01T18:24:50Z |  |  | open |
| B02 | 6 | [`156786154`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786154) | 2026-10-22 | 37 | 37 | 0 | 0 | `25599e0410c549a3` | 2026-12-01T18:26:38Z |  |  | open |
| B02 | 7 | [`156786296`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786296) | 2026-10-23 | 24 | 24 | 0 | 0 | `e79e152c0c4fe1ae` | 2026-12-01T20:58:13Z |  |  | open |
| B03 | 8 | [`156786306`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786306) | 2026-10-23 | 23 | 23 | 0 | 0 | `bb2dcbb255f71c61` | 2026-12-01T20:59:05Z |  |  | open |
| B03 | 9 | [`156786587`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786587) | 2026-10-27 | 25 | 25 | 0 | 0 | `62fa9ad3e27c1c3f` | 2026-12-01T21:18:41Z |  |  | open |
| B03 | 10 | [`156786906`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786906) | 2026-10-28 | 26 | 26 | 0 | 0 | `dca3effa34f69b38` | 2026-12-02T12:41:34Z |  |  | open |
| B04 | 11 | [`156786935`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786935) | 2026-10-28 | 27 | 27 | 0 | 0 | `85fe5b108a66c9cb` | 2026-12-02T12:42:39Z |  |  | open |
| B04 | 12 | [`156786938`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786938) | 2026-10-28 | 26 | 26 | 0 | 0 | `079a71727eeff0c3` | 2026-12-02T17:12:53Z |  |  | open |
| B04 | 13 | [`156786942`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786942) | 2026-10-28 | 25 | 25 | 0 | 0 | `b3e9aa0e5d1b43f8` | 2026-12-02T17:13:59Z |  |  | open |
| B05 | 14 | [`156786943`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786943) | 2026-10-28 | 24 | 24 | 0 | 0 | `1d47f441376d71b6` | 2026-12-03T16:53:26Z |  |  | open |
| B05 | 15 | [`156786944`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786944) | 2026-10-28 | 26 | 26 | 0 | 0 | `dfb67c3c3c1d114f` | 2026-12-03T16:54:36Z |  |  | open |
| B05 | 16 | [`156787126`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156787126) | 2026-10-29 | 26 | 26 | 0 | 0 | `cac5039fc715047f` | 2026-12-03T21:05:55Z |  |  | open |
| B06 | 17 | [`156787473`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156787473) | 2026-11-02 | 33 | 33 | 0 | 0 | `0c8169039fac4609` | 2026-12-04T22:12:40Z |  |  | open |
| B06 | 18 | [`156787474`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156787474) | 2026-11-02 | 29 | 29 | 0 | 0 | `5d6097ccae109200` | 2026-12-04T22:13:44Z |  |  | open |
| B06 | 19 | [`156787548`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156787548) | 2026-11-02 | 54 | 24 | 31 | 0 | `bd8018646d9bd25e` | 2026-12-05T03:00:22Z |  |  | open |
| B07 | 20 | [`156787566`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156787566) | 2026-11-02 | 23 | 23 | 0 | 0 | `b18b8033ca3a4c5a` | 2026-12-05T03:01:03Z |  |  | open |
| B07 | 21 | [`156787567`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156787567) | 2026-11-02 | 23 | 23 | 0 | 0 | `c89d63ff44a8a5b5` | 2026-12-05T19:17:59Z |  |  | open |
| B07 | 22 | [`156787800`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156787800) | 2026-11-03 | 53 | 43 | 11 | 0 | `a1bd0e6a6018c09b` | 2026-12-05T19:22:02Z |  |  | open |
| B08 | 23 | [`156787932`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156787932) | 2026-11-04 | 43 | 43 | 0 | 0 | `732ec57aebf2cb68` | 2026-12-05T21:00:34Z |  |  | open |
| B08 | 24 | [`156788054`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156788054) | 2026-11-05 | 31 | 31 | 0 | 0 | `4d33c15baae60deb` | 2026-12-05T21:02:01Z |  |  | open |
| B09 | 25 | [`156788070`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156788070) | 2026-11-05 | 28 | 28 | 0 | 0 | `d0a791fef94dd6bc` | 2026-12-05T22:02:30Z |  |  | open |
| B09 | 26 | [`156788097`](https://www.korea.kr/briefing/pressReleaseView.do?newsId=156788097) | 2026-11-05 | 28 | 28 | 0 | 0 | `3b95451ed800f80e` | 2026-12-05T22:03:41Z |  |  | open |

