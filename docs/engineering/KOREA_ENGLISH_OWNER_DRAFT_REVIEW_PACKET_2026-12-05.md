# Korea MND English owner drafts — founder review packet (D4)

**Prepared:** 5 December 2026, from `origin/main` at `b208a826fd`.
**Status:** nothing in this packet is approved or published. Human
editorial review and publication are reserved to the founder.

This packet indexes the 24 machine-generated English translation and
analysis drafts that the Korea owner-draft queue has delivered privately
and that have not yet been published. It gives each draft's source
identity, official URL, publication date, rights basis and integrity hashes,
plus the exact steps that publish one after review.

## 1. Summary

| Count | Meaning |
| ---: | --- |
| 27 | Drafts delivered to the owner (`research/korea_english_draft_handoff_receipts.json`) |
| 3 | Already reviewed and published (`research/korea_english_publications.json`): 156784297, 156785286, 156785444 |
| **24** | **Delivered, not yet reviewed or published — listed in section 7** |
| 0 | Recorded model-output failures (`failed_attempts` absent from the ledger) |

Every one of the 24 drafts was made from the exact Korean original now
on the site: each ledger `source_sha256` equals the current
`original_text_sha256` in `research/korea_published_original_texts.json`.
All 24 were drafted by `claude-sonnet-4-6`.

## 2. Where the draft text is, and why it is not reproduced here

The task asked for "the draft text as stored". The draft text is **not
stored in either repository**:

- `scripts/send_korea_english_owner_drafts.py` (`send_owner`) emails each
  draft as a JSON attachment to the owner address (`IPR_PREVIEW_TO`) and
  writes only hashes to the receipt ledger (`source_sha256`, `draft_sha256`,
  `model_id`, `delivered_at_utc`). The bot commit `5bc10b3abd` ("record
  private English draft owner-delivery SHA only") is an example.
- `.github/workflows/korea_english_owner_draft_handoff.yml` uploads no
  Actions artifact.
- On 5 December the recursive trees of `main` and all 12 Korea-named
  branches of the private evidence repository
  (`VSSpowerlifting/ipr-source-evidence-private`) were scanned. None was
  truncated. No path matched `english`, `draft`, `unreviewed`,
  `translation` or `_en.`/`_en_`, and no path contained a delivered draft
  SHA-256 prefix. Those trees hold MND/DAPA collector, custody and
  manifest files.

The only copy of each draft is the attachment in the owner's mailbox.
Each email is marked "PRIVATE / UNREVIEWED — DO NOT PUBLISH", and this
repository is public. The packet therefore carries identifiers, hashes and
public Korean-original links only. It does not quote, regenerate or
paraphrase any draft. Regenerating a draft would cost model spend, and
because model output is not deterministic its hash would not match the
delivered draft.

## 3. Claim-by-claim check — not performed

The packet cannot mark claims as supported or unsupported because the
claims are only in the private attachments. Any verdict here would be
invented. Section 4 below gives the private, offline steps the reviewer
can use. For each claim in a draft's `analysis.claims[]`, record the
verdict privately in this form:

| Claim `heading_en` | `assessment_type` | Cited paragraphs (`source_indices`) | Korean quote is exact? (code) | Verdict: supported / unsupported / needs judgment | Note |
| --- | --- | --- | --- | --- | --- |

How to judge each claim:

- Read the cited Korean paragraphs in
  `research/korea_published_original_texts/<newsId>.txt`, or on the public
  original page listed in section 7.
- **Supported** means the English claim says no more than the cited
  passage. An `attributed_source_interpretation` claim must stay
  attributed to the ministry. A `bounded_analytical_inference` claim must
  be marked as IPR inference.
- **Unsupported** means the claim adds facts, causes, motives, numbers or
  dates the passage does not contain. It also covers a claim that turns
  the ministry's account into an established fact. The sender's own email
  says the source quotes "do NOT independently corroborate the
  government's claims."
- **Needs judgment** covers interpretation of institutional names,
  chronology or diplomatic framing.
- Also check every translated paragraph (`translations[]`) against its
  Korean paragraph. Pay particular attention to lines the email says were
  filled by Python rather than the model: numeric-only lines copied
  verbatim and repeated lines reusing an earlier translation.
- Where the email reports an excluded publisher contact block, those
  paragraphs carry the fixed English line `FOOTER_TEXT_EN` ("Publisher
  contact details (Korean original retained; not machine-translated).")
  rather than a translation (`scripts/draft_korea_english_analysis.py`).
  Unless you change it, that line is published as is. Keeping it or
  translating the block is an editorial choice.

## 4. Private verification of a saved attachment (offline, no spend)

Save the attachment outside the repository, then run this from a checkout
of `main`. It reads only committed public originals and the local file.

```bash
.venv/bin/python - <<'PY'
import json
from core.korea_published_originals import read_release_index
from core.korea_english_publication import verify_review

NEWS_ID = "156785691"                       # the draft being checked
PATH = "/path/outside/repo/korea-156785691-UNREVIEWED.json"
packet = json.load(open(PATH, encoding="utf-8"))
source = {r["source_identity"]: r for r in read_release_index()}["korea-policy:" + NEWS_ID]
print(json.dumps(verify_review(packet, source, allow_machine=True), sort_keys=True))
PY
```

- `review_sha256` in the output must equal the draft's **Draft canonical
  SHA-256** in section 7. The ledger stores the canonical JSON hash
  (`sort_keys=True`, `separators=(",",":")`), not the hash of the
  indented attachment bytes.
- `paragraphs` must equal the structural expectation in section 7.
- A pass proves only structure. Each `source_quotes_ko` is an exact
  substring of its cited Korean paragraph, the paragraph alignment hashes
  match, and the source version matches. The code does not check meaning
  (`editorial_meaning_verified_by_code` is `false`).

This snippet was checked against the published packet
`research/korea_english_reviewed/156784297.json`. It returned
`review_sha256` `d58554299f26…`, which matches
`research/korea_english_publications.json`.

## 5. Exact publication action, after the founder approves one draft

Nothing below has been run. Each step is the founder's.

1. In the saved JSON, change **only** the `review` object:
   `"status": "editor_approved"`, `"reviewer": "VSSpowerlifting"` (the
   only value in `ALLOWED_REVIEWS`), `"reviewed_at_utc"` (the real UTC
   review time, `YYYY-MM-DDTHH:MM:SSZ`), and set
   `translation_semantics_checked`, `analysis_fact_checked`,
   `attribution_checked` and `source_limitations_checked` to `true`.
   Make any editorial corrections to `translations[].text_en` and
   `analysis` text first. Keep `source_quotes_ko` exact Korean substrings
   and keep the paragraph indices and `original_sha256` values unchanged.
2. Commit it as `research/korea_english_reviewed/<newsId>.json` in a
   reviewed PR and merge it. **Merging makes the reviewed English text
   public in the repository** even before the release workflow runs, so
   finish the review before you open the PR.
3. Recompute the canonical SHA with the section 4 snippet, pointed at the
   committed `research/korea_english_reviewed/<newsId>.json` and with
   `allow_machine=False`, which must pass because the release enforces the
   editorial attestation. It **will differ** from the draft
   SHA-256, because the review stamp changed. The published 156784297 went
   from draft `88eb63cf…` to release `d5855429…`.
4. Dispatch the release from `main`, as `VSSpowerlifting`:

   ```bash
   gh workflow run korea_reviewed_english_release.yml --ref main \
     -f source_identity=korea-policy:<newsId> \
     -f reviewed_packet_sha256=<sha from step 3> \
     -f approve_editorial_translation_and_analysis=true
   ```

   `scripts/admit_korea_reviewed_english.py` holds unless the run is an
   owner `workflow_dispatch` on `refs/heads/main` and the committed
   packet's canonical SHA equals the input. It then appends one row to
   `research/korea_english_publications.json` and commits only that
   registry and the approved Korea English pages. A released packet is
   immutable (`korea_english_published_review_immutable`). The registry
   cap is 50 releases; 3 are used.
5. Verify the live page. `korea_english_deployed_readback.yml` is the
   existing readback.

   Superseded, 19 December 2026 (#1229): that workflow is retired, and `publish_site.yml` reads the live pages back.

## 6. Rights and attribution (identical for all 24)

- Source family `kr_policy_mnd_releases`, policy
  `korea-policy-briefing-kogl-type1-text`
  (`core/standing_source_rights.py`). Two admission paths write
  `research/korea_published_original_texts.json`:
  `scripts/admit_korea_original_text.py` and
  `scripts/admit_korea_standing_original_texts.py`. Both hold unless
  `item_license_replay(source, "KOGL_TYPE_1_TEXT")` returns true for that
  specific item, which means the item is marked **KOGL Type 1**, text
  only. Each of the 24 rows carries the `release_decision_sha256` written
  by its admission. Their `policy_sha256` values differ (10 distinct
  values across the 24) because each one hashes the publisher-terms page
  captured at that admission run. It is not a per-item mark. This packet
  did not re-fetch korea.kr to observe the marks again.
- Permitted scopes: `original_text`, `translation_en`. Excluded:
  `original_pdf`, `original_media`, `embedded_assets`. The drafts
  translate text only, and no images or attachments are involved.
- Attribution is required, and a translation needs a change notice. The
  English page template (`site/preview/templates/korea_translation.html`)
  states that the translation was made from KOGL Type 1 source text with
  attribution and was machine-assisted, then reviewed by an editor.
  Confirm both notices render on the live page in step 5.
- Translation rights do not authorize publication by themselves. The
  editorial attestation in step 1 is still required.
- The publisher contact block was removed from the model input for drafts
  that used footer extraction. The email states the rule, the line range
  and the SHA of the removed lines.

## 7. The 24 pending drafts

These are ordered by publisher posted date, then identity. The issuer for
every draft is the Republic of Korea Ministry of National Defense, and the
publisher is Republic of Korea Policy Briefing (korea.kr).

### 1. `korea-policy:156785691`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156785691>
- Publisher posted date: 2026-10-19 (Korean original released on IPR 2026-10-19T23:55:22Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156785691.html>; stored text `research/korea_published_original_texts/156785691.txt`
- Original text SHA-256: `66931c2d0f4d9d187cbe17d68a124882a3e6ed4a5c059754639dbcd0e1697cf8`
- Draft canonical SHA-256: `5a6834fd182196f296e13dbf83d4831c702974caec54fa18d05213b3d50026d2`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-10-19T23:59:07Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156785691`, attachment `korea-156785691-UNREVIEWED.json`
- Structural expectation: exactly 23 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156785691`

### 2. `korea-policy:156785888`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156785888>
- Publisher posted date: 2026-10-20 (Korean original released on IPR 2026-10-20T23:54:38Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156785888.html>; stored text `research/korea_published_original_texts/156785888.txt`
- Original text SHA-256: `f6f9406c66f102f57895a4f09afcf3fda2958e43d90e87e895af0a64c0288ea7`
- Draft canonical SHA-256: `749640a7a6065ed2dd1255022ad9b39e459c9afdb0c6fbba23c928e308678d13`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-10-21T18:56:11Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156785888`, attachment `korea-156785888-UNREVIEWED.json`
- Structural expectation: exactly 26 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156785888`

### 3. `korea-policy:156785986`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156785986>
- Publisher posted date: 2026-10-21 (Korean original released on IPR 2026-10-22T00:01:28Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156785986.html>; stored text `research/korea_published_original_texts/156785986.txt`
- Original text SHA-256: `88deb40c7ef37ae854e6ed56c4b78ca49ebbbbdaaec7fcb3d2bcc84dbc783b54`
- Draft canonical SHA-256: `d3598f0970952e9cfc23d5f881f2647edbc732db0ebe1bb1428e6a40083c5d40`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-10-22T00:07:06Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156785986`, attachment `korea-156785986-UNREVIEWED.json`
- Structural expectation: exactly 26 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156785986`

### 4. `korea-policy:156785987`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156785987>
- Publisher posted date: 2026-10-21 (Korean original released on IPR 2026-10-22T00:01:28Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156785987.html>; stored text `research/korea_published_original_texts/156785987.txt`
- Original text SHA-256: `09235074d74156328ad258e4680517adc52640d68289aedea0e80b715377d26d`
- Draft canonical SHA-256: `1107fc0cdcef437663d8b0bd6131b1c907aa8312046ca130aa1108401413c60c`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-01T21:17:55Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156785987`, attachment `korea-156785987-UNREVIEWED.json`
- Structural expectation: exactly 151 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156785987`

### 5. `korea-policy:156786043`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786043>
- Publisher posted date: 2026-10-21 (Korean original released on IPR 2026-10-22T00:01:28Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156786043.html>; stored text `research/korea_published_original_texts/156786043.txt`
- Original text SHA-256: `4d7d8df5c9f24680843cc9c9f51a265b24cb027aa9ff7892721d6469ca41b4f1`
- Draft canonical SHA-256: `5e2d662f73071d61bb276eaee9d778f97b6c5885dc204d3bec76009b620870c9`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-01T18:24:50Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156786043`, attachment `korea-156786043-UNREVIEWED.json`
- Structural expectation: exactly 25 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156786043`

### 6. `korea-policy:156786154`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786154>
- Publisher posted date: 2026-10-22 (Korean original released on IPR 2026-10-28T16:24:11Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156786154.html>; stored text `research/korea_published_original_texts/156786154.txt`
- Original text SHA-256: `500e94374f73e5dad3e722534b27696c0a562f60a48af5f3fb5ccf0babed1ff2`
- Draft canonical SHA-256: `25599e0410c549a382ac8abf90c56f6f1a39716d304e3855a5d1c5c43edc7d7c`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-01T18:26:38Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156786154`, attachment `korea-156786154-UNREVIEWED.json`
- Structural expectation: exactly 37 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156786154`

### 7. `korea-policy:156786296`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786296>
- Publisher posted date: 2026-10-23 (Korean original released on IPR 2026-10-28T16:24:11Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156786296.html>; stored text `research/korea_published_original_texts/156786296.txt`
- Original text SHA-256: `84139eeb8119594c2c5acfb0295860ba5baf7633a123730581fd448a5478b933`
- Draft canonical SHA-256: `e79e152c0c4fe1aea782fa460fb8085b0062f7182d9ea5af2dcd17acf5c331c5`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-01T20:58:13Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156786296`, attachment `korea-156786296-UNREVIEWED.json`
- Structural expectation: exactly 24 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156786296`

### 8. `korea-policy:156786306`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786306>
- Publisher posted date: 2026-10-23 (Korean original released on IPR 2026-10-28T16:24:11Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156786306.html>; stored text `research/korea_published_original_texts/156786306.txt`
- Original text SHA-256: `0b7cba94cde304c0786d19787bb1ca6ff0702e116ca695adbf4bb16f03f96fa5`
- Draft canonical SHA-256: `bb2dcbb255f71c61d92f5b994347c4593143aa1dded8fc43a7a1c8c277f30957`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-01T20:59:05Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156786306`, attachment `korea-156786306-UNREVIEWED.json`
- Structural expectation: exactly 23 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156786306`

### 9. `korea-policy:156786587`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786587>
- Publisher posted date: 2026-10-27 (Korean original released on IPR 2026-10-28T16:24:11Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156786587.html>; stored text `research/korea_published_original_texts/156786587.txt`
- Original text SHA-256: `2f206b68a772817e587d8d59df9ba929e8bfe08c5148e0e2c4dca04eaf9d2086`
- Draft canonical SHA-256: `62fa9ad3e27c1c3f6bf14c1887435feeda9c41d418dbb5a2d083ca21ecd3c53f`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-01T21:18:41Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156786587`, attachment `korea-156786587-UNREVIEWED.json`
- Structural expectation: exactly 25 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156786587`

### 10. `korea-policy:156786906`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786906>
- Publisher posted date: 2026-10-28 (Korean original released on IPR 2026-10-31T00:49:59Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156786906.html>; stored text `research/korea_published_original_texts/156786906.txt`
- Original text SHA-256: `cc1c50b11926e252bd38a5ffec0e7ac5ca101c79c619eb83ccf9f33f10ac416a`
- Draft canonical SHA-256: `dca3effa34f69b383d3be7c67c5c752fa201e5ef59d4603649efb48fdf47cc43`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-02T12:41:34Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156786906`, attachment `korea-156786906-UNREVIEWED.json`
- Structural expectation: exactly 26 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156786906`

### 11. `korea-policy:156786935`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786935>
- Publisher posted date: 2026-10-28 (Korean original released on IPR 2026-10-31T00:49:59Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156786935.html>; stored text `research/korea_published_original_texts/156786935.txt`
- Original text SHA-256: `d387c185dfc1d0aabb819109f7c7a2a2db9015f3d5d5ffb276f5606f100ff142`
- Draft canonical SHA-256: `85fe5b108a66c9cb9d8582eab3ceab7186821b1855c5b33768edf152de0c055d`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-02T12:42:39Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156786935`, attachment `korea-156786935-UNREVIEWED.json`
- Structural expectation: exactly 27 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156786935`

### 12. `korea-policy:156786938`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786938>
- Publisher posted date: 2026-10-28 (Korean original released on IPR 2026-10-31T00:49:59Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156786938.html>; stored text `research/korea_published_original_texts/156786938.txt`
- Original text SHA-256: `2c2e5377f5e6ca5733c265abd0111ec6e23ff83fe206e99d65686a7547e538ca`
- Draft canonical SHA-256: `079a71727eeff0c3d8f7fcbc92e4af3ac7080007e822cab6b5d9c8a140fcd651`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-02T17:12:53Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156786938`, attachment `korea-156786938-UNREVIEWED.json`
- Structural expectation: exactly 26 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156786938`

### 13. `korea-policy:156786942`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786942>
- Publisher posted date: 2026-10-28 (Korean original released on IPR 2026-10-31T00:49:59Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156786942.html>; stored text `research/korea_published_original_texts/156786942.txt`
- Original text SHA-256: `06391bfeab928407f819d40e46a71f85c244bec85bcb4196a50887d7143220d2`
- Draft canonical SHA-256: `b3e9aa0e5d1b43f800dfba7f0d2609cc96ee7b60173816d19894011c383e18c6`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-02T17:13:59Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156786942`, attachment `korea-156786942-UNREVIEWED.json`
- Structural expectation: exactly 25 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156786942`

### 14. `korea-policy:156786943`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786943>
- Publisher posted date: 2026-10-28 (Korean original released on IPR 2026-11-01T00:10:07Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156786943.html>; stored text `research/korea_published_original_texts/156786943.txt`
- Original text SHA-256: `f12cda5d239164bbb77b30dda8f90a27ce8b7200cf757a86190fac41a860e196`
- Draft canonical SHA-256: `1d47f441376d71b667d442088ed1329a0a08d98e1818de19fbc2dd2ed7e90178`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-03T16:53:26Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156786943`, attachment `korea-156786943-UNREVIEWED.json`
- Structural expectation: exactly 24 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156786943`

### 15. `korea-policy:156786944`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786944>
- Publisher posted date: 2026-10-28 (Korean original released on IPR 2026-11-01T00:10:07Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156786944.html>; stored text `research/korea_published_original_texts/156786944.txt`
- Original text SHA-256: `d49be8da7adc5b917e959f3576a4066c048dd03ab8f6386d9ec1b47966b97fd7`
- Draft canonical SHA-256: `dfb67c3c3c1d114f13946f66e8e6ace815ea8c1311fa488d02b6cd2f34ec9fd7`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-03T16:54:36Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156786944`, attachment `korea-156786944-UNREVIEWED.json`
- Structural expectation: exactly 26 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156786944`

### 16. `korea-policy:156787126`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156787126>
- Publisher posted date: 2026-10-29 (Korean original released on IPR 2026-11-01T00:10:07Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156787126.html>; stored text `research/korea_published_original_texts/156787126.txt`
- Original text SHA-256: `914e27bd6d4fca9b73fbad2dc79744b8baf86e12f8b99b43280430d9ba57986a`
- Draft canonical SHA-256: `cac5039fc715047f19bc09d44c8bc9056c78ae06157e23b5ac020fd22478def0`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-03T21:05:55Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156787126`, attachment `korea-156787126-UNREVIEWED.json`
- Structural expectation: exactly 26 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156787126`

### 17. `korea-policy:156787473`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156787473>
- Publisher posted date: 2026-11-02 (Korean original released on IPR 2026-11-03T02:56:58Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156787473.html>; stored text `research/korea_published_original_texts/156787473.txt`
- Original text SHA-256: `91f6dc0131f4be2edd14b5881a4c5beb7509abc98d5bef0ada7001e362757118`
- Draft canonical SHA-256: `0c8169039fac4609cbd0c69b508ef8399ab97ff019205043b517bb0642b7a263`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-04T22:12:40Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156787473`, attachment `korea-156787473-UNREVIEWED.json`
- Structural expectation: exactly 33 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156787473`

### 18. `korea-policy:156787474`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156787474>
- Publisher posted date: 2026-11-02 (Korean original released on IPR 2026-11-03T02:56:58Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156787474.html>; stored text `research/korea_published_original_texts/156787474.txt`
- Original text SHA-256: `7fef3fa9eee4902c245095f963d87e5fae42ab9a8a1418e8d22ea857587be2e0`
- Draft canonical SHA-256: `5d6097ccae1092000f8ce28d29042bc9992e71f00c864b3cd0671da6b68cb587`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-04T22:13:44Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156787474`, attachment `korea-156787474-UNREVIEWED.json`
- Structural expectation: exactly 29 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156787474`

### 19. `korea-policy:156787548`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156787548>
- Publisher posted date: 2026-11-02 (Korean original released on IPR 2026-11-03T02:56:58Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156787548.html>; stored text `research/korea_published_original_texts/156787548.txt`
- Original text SHA-256: `3c24054199828e1ab362a6a03960d27cb746c85257395b34bfb9d18a580098a4`
- Draft canonical SHA-256: `bd8018646d9bd25ea49f22db9fc212eef28284e874c907acffd6aef20a9873e2`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-05T03:00:22Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156787548`, attachment `korea-156787548-UNREVIEWED.json`
- Structural expectation: exactly 54 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156787548`

### 20. `korea-policy:156787566`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156787566>
- Publisher posted date: 2026-11-02 (Korean original released on IPR 2026-11-03T02:56:58Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156787566.html>; stored text `research/korea_published_original_texts/156787566.txt`
- Original text SHA-256: `e206fe94ea4eb2e34c22f6194f496d8fdd0506010f991fcd13196e35a894b005`
- Draft canonical SHA-256: `b18b8033ca3a4c5a3a41e2c435494495f30954a1169c120fccbcadbad6aa5b51`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-05T03:01:03Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156787566`, attachment `korea-156787566-UNREVIEWED.json`
- Structural expectation: exactly 23 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156787566`

### 21. `korea-policy:156787567`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156787567>
- Publisher posted date: 2026-11-02 (Korean original released on IPR 2026-11-04T01:24:16Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156787567.html>; stored text `research/korea_published_original_texts/156787567.txt`
- Original text SHA-256: `63c8044cdb89acf3ef0f3f86e9fd5359d09c53ffdd17780c3579c8f21d93c864`
- Draft canonical SHA-256: `c89d63ff44a8a5b58676b9e2279f8148fc27d23140ea3c9a0f68c583a838da80`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-05T19:17:59Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156787567`, attachment `korea-156787567-UNREVIEWED.json`
- Structural expectation: exactly 23 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156787567`

### 22. `korea-policy:156787800`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156787800>
- Publisher posted date: 2026-11-03 (Korean original released on IPR 2026-11-04T01:24:16Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156787800.html>; stored text `research/korea_published_original_texts/156787800.txt`
- Original text SHA-256: `cc8583cd8568e087025319980334da82cbbfa7d53c45eb5c4baa10d27c6774ee`
- Draft canonical SHA-256: `a1bd0e6a6018c09b47d44560d9fc7f61491c5b3ed6e0b0a12022fb92ab91e607`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-05T19:22:02Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156787800`, attachment `korea-156787800-UNREVIEWED.json`
- Structural expectation: exactly 53 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156787800`

### 23. `korea-policy:156787932`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156787932>
- Publisher posted date: 2026-11-04 (Korean original released on IPR 2026-11-05T01:29:20Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156787932.html>; stored text `research/korea_published_original_texts/156787932.txt`
- Original text SHA-256: `5c54f008d283c393c6fb5a45990b72440d37eb394b3bc5fdfa82dd5c3335fed0`
- Draft canonical SHA-256: `732ec57aebf2cb68885de6dc3bef9d5db3d474ea4309b6aad9730a3d8c04f699`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-05T21:00:34Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156787932`, attachment `korea-156787932-UNREVIEWED.json`
- Structural expectation: exactly 43 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156787932`

### 24. `korea-policy:156788054`

- Official original: <https://www.korea.kr/briefing/pressReleaseView.do?newsId=156788054>
- Publisher posted date: 2026-11-05 (Korean original released on IPR 2026-11-06T01:35:14Z)
- Public Korean original on IPR: <https://indopacificrecord.org/korea-originals/156788054.html>; stored text `research/korea_published_original_texts/156788054.txt`
- Original text SHA-256: `502b5936dbc40e07b852a7d355cb12eada68ecdbe9d1af2766b2b82d2fac3be4`
- Draft canonical SHA-256: `4d33c15baae60debce07a5783115aabccdf17d6659df76e8b4d10f013b06b087`
- Model: `claude-sonnet-4-6`; emailed to owner 2026-12-05T21:02:01Z
- Private location: owner mailbox, subject `IPR Korea | PRIVATE translation and analysis review | 156788054`, attachment `korea-156788054-UNREVIEWED.json`
- Structural expectation: exactly 31 translation entries (one per original paragraph)
- Claim check: **not performed** (draft text private; see sections 2 and 3)
- Publish action once approved: section 5 with `NEWS_ID=156788054`

## 8. Out of scope here

- **Already published (3):** 156784297, 156785286 and 156785444 have
  reviewed English on the site.
- **Not yet drafted (23 of the 50 public originals).** An offline,
  no-spend run of `plan_run_with_backoff()` on 5 December selected
  156788070 and 156788097 for the next owner-draft run. It deferred the
  other 21, oldest first, 156788623 through 156791430, under the
  per-run budget. None was held for input budget and none was in
  backoff. They will arrive by private email and need their own review.
