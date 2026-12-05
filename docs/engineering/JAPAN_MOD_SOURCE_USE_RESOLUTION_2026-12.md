# Japan MOD source-use resolution (December 2026)

**Status:** engineering resolution and recommendation for founder decision.
Japan MOD (`jp_mod_news_ja`, `www.mod.go.jp/j/`) stays **links-only** in
production. This document authorizes no collector, model call, spending,
activation, publication or deployment. It resolves which source-use questions
are settled and which remain, and proposes the narrowest way through the one
genuine blocker (publisher-policy evidence that automated clients cannot
reach).

Related: [JAPAN_MOD_OFFICIAL_LINK_PRODUCTION_2026-10-27.md](JAPAN_MOD_OFFICIAL_LINK_PRODUCTION_2026-10-27.md)
(the 7 November first-authentic-PDF HOLD, carried over from PR #997),
[STANDING_TEXT_REUSE_FAST_LANE_2026-10-15.md](STANDING_TEXT_REUSE_FAST_LANE_2026-10-15.md),
`core/standing_source_rights.py` (`jp_mod_news_ja` policy entry),
`core/japan_mod_original_replay.qualify_private_pdf_text` (offline bridge,
recovered from PR #996).

## 1. What is already decided

- **9 November founder ruling (DECISION_LOG.md):** first-party MOD news text
  qualifies from authentic PDFs or authentically served complete HTML, subject
  to source family, version, issuer, actual access and PDL1.0 exceptions.
  Text-only, source-grounded explanations do **not** require custody,
  licensing or reproduction of unrelated photographs, figures or attachment
  media. Challenged MOD HTML pages stay unavailable; nothing circumvents a
  challenge. Model use and unattended publication need their own operating
  checks and authorization.
- The founder accepted MOD's use of the Public Data License 1.0 (PDL1.0) on
  9 November as the standing basis for first-party MOD text.

## 2. What PDL1.0 permits (primary source)

**Source:** Digital Agency, 公共データ利用規約（第1.0版）,
<https://www.digital.go.jp/resources/open_data/public_data_license_v1.0>.
Fetched 2026-12-01T18:21:56Z: HTTP 200, `text/html`, 59,078 bytes, SHA-256
`17580fde0495394fd11d9d35829b633eca3a7500c42ea9a8b6137b346a991d98`. English
glosses below are IPR's unofficial summaries, not official translations.

| Clause | Effect (unofficial gloss) |
|---|---|
| §1 | Content not under separate rules may be used freely by anyone, including commercially: 「複製、公衆送信、翻訳・変形等の翻案等、自由に利用できます」 (reproduction, public transmission, and adaptation including translation). Numerical data and simple tables/graphs are outside copyright and free to use. |
| §1.1 | Attribution is required. Edited or processed use must additionally state that it was edited and by whom, and must not be presented as if it were the unedited product of the government. An adopting body may set its own attribution format in a 「公共データ利用規約（第1.0版）に関する重要情報」 (important-information) notice. |
| §1.2 | Third-party copyright and other rights (the page names portrait and publicity rights in photographs) are **not** licensed; the user must obtain permission. Third-party material is not always marked. Content obtained through external APIs follows its provider's terms. |
| §1.3 | Individual statutes may restrict some content. |
| §1.4 | Not covered: symbol marks, logos and character designs; content expressly placed under other rules with a stated reason. |
| §1.6 | The government accepts no liability; content may change or be removed without notice. |
| §1.7 | Does not restrict lawful quotation. Established 5 July 2024 (令和6年7月5日), subject to change. Compatible with CC BY 4.0, and use under CC BY 4.0 is also licensed. |

**Why the Digital Agency page cannot replace MOD's own notice.** §1.1, §1.2,
§1.3 and §1.4 each let the adopting ministry publish an important-information
notice that changes the attribution format, flags third-party or
statute-restricted content, or places content under other rules. Whether MOD
still adopts PDL1.0, and what its own notice adds, can only be read from MOD's
page (`https://www.mod.go.jp/j/info/contents.html`). On 15 October IPR
recorded that MOD's Japanese notice cites PDL1.0, with attribution, change
description, and exclusions for third-party rights, reserved marks and
content under other notices (STANDING_TEXT_REUSE_FAST_LANE_2026-10-15.md).
That is a prior IPR observation, not a fresh capture.

## 3. Activities PDL1.0 supports for MOD news PDFs

| Activity | Status under PDL1.0 + 9 Nov ruling | Conditions |
|---|---|---|
| Official link, title, RSS date, issuer attribution | **Supported; in production** (27 Oct metadata grant) | Unchanged. |
| Private custody of the authentic PDF and its text layer | **Supported** (reproduction, §1) | Private repository only; hash-bound (`archive/jp-mod-pdf-originals`). |
| Machine explanation in English derived from the first-party **text layer** | **Supported in principle** (adaptation/translation, §1) | PDL attribution with the PDL1.0 link (§1.1); an edit notice naming IPR and stating it is a machine-generated explanation (§1.1); never presented as an unedited MOD product; the Record states it covers the text layer only, not the whole PDF. |
| Sending the first-party text to an external model provider | **Supported by the licence** (reproduction/transmission) | Still needs a founder activation decision, ceilings and the existing operating checks. |
| Photographs, maps, figures, attachment media, logos | **Excluded** (§1.2, §1.4) | Never collected, embedded or described as licensed. Per 9 Nov they are excluded from the artifact, not a blocker for the text. |
| Text that is third-party, co-issued, quoted foreign-government text, under separate terms, or carrying privacy/secrecy markers | **Excluded** (§1.2, §1.3, §1.4) | Version held by the exception screen. |

The 7 November HOLD found the sample PDF is ~95% raster images and concluded
that a text-layer screen "cannot clear anything." Under the 9 November ruling
that conclusion is narrower: the images are outside the released artifact, so
the exception question is limited to what the text layer itself contains.

## 4. Remaining genuine blockers

1. **Publisher-policy evidence freshness without automated access.** The gate
   (`core.standing_source_rights.qualify_standing_text`) requires a trusted
   `policy_replay` for `https://www.mod.go.jp/j/info/contents.html`, observed
   at most 7 days (`MAX_POLICY_AGE`) before qualification. On 2026-12-01 a
   plain request to that page and to `https://www.mod.go.jp/en/notice.html`
   returned HTTP 403; on 2026-11-07 `contents.html`, `/j/` and `/en/` returned
   HTTP 403 with a JavaScript challenge to automated clients. Solving or
   evading the challenge, impersonating a browser, or substituting an archive
   or cache copy is forbidden. JCG's pattern (the collector captures the terms
   page every run) therefore cannot be copied.
2. **Text-layer exception screen.** No MOD `exception_replay` exists. JCG's
   `core/japan_jcg_rights.item_exceptions` shows the pattern: a deterministic,
   **hold-only** screen for rights notations, third-party prose, quotation
   length and privacy/secrecy markers. A Japanese-language equivalent for MOD
   PDF text is needed. It can only add holds, never clear a version by
   inference. The MSIP sensitivity-label metadata seen in the sample PDF needs
   a founder allowlist (decision (b) below).
3. **Japanese-language processing profile.** No Japanese-input processing
   profile exists for model explanation of `jp_mod_news_ja` text. Out of
   scope for this package.
4. **First activation and spend ceiling.** No policy flags, model processing
   or spend are authorized for `jp_mod_news_ja`.

## 5. Recommended resolution for policy evidence

A **human-attested, hash-bound browser capture** of the MOD terms page, never
an automated fetch of the challenged page.

1. **Capture.** A named human opens `https://www.mod.go.jp/j/info/contents.html`
   in their own normal browser session and saves the raw response body of the
   document request from the browser's developer tools (Network panel), not
   "Save Page As". The human records the UTC observation time and confirms
   that the page (a) still adopts PDL1.0 for ministry-owned content, (b)
   permits reproduction and translation, (c) keeps the third-party,
   separate-terms and statutory exclusions, and (d) is not withdrawn or
   materially changed. Any important-information additions are noted.
2. **Custody, not a typed hash.** The raw bytes are committed to the private
   evidence repository with the attestation. A typed hash or a caller-made
   JSON receipt is exactly what the gate's contract rejects. A future
   `policy_replay` verifier would read the bytes at a pinned private commit,
   recompute SHA-256, check the attester, observation time and age, and only
   then return the eight policy fields.
3. **Validity window.** Default: the gate's existing 7-day `MAX_POLICY_AGE`,
   which needs no rule change. The honest cost is one human capture per week
   for as long as MOD text is processed. A longer window for MOD would loosen
   an existing rights-evidence freshness check and would need its own founder
   decision and reviewed change. It is not recommended here.
4. **Expiry is a fail-closed, resumable hold.** When the capture is older than
   the window, every MOD version holds before model input. Following the JCG
   source-wide evidence-lapse pattern (`JCG_RESUMABLE_HOLDS`), queue entries
   keep their attempt counts and outputs, are neither released nor withdrawn,
   and resume after a fresh valid capture. A capture showing changed,
   conflicting or withdrawn terms withdraws affected items, and they never
   resume without review. Health reporting should show the lapse as
   `policy_evidence_expired`, not as a quiet day.
5. **What this does not do.** It does not reset attempts, ledgers or spend
   records, relax any factual check, or authorize model input, activation or
   publication by itself. Adopting it is a founder change to what counts as a
   trusted `policy_replay` for this one family. Building the verifier is a
   separate bounded task.

## 6. State of the code after this package

- `core/japan_mod_original_replay.qualify_private_pdf_text` (from PR #996)
  binds an authenticated private PDF replay to the existing standing gate.
  With no trusted policy and exception verifiers it holds with
  `trusted_source_policy_and_exception_verifiers_required`. It is not wired to
  any collector, workflow or processor.
- `requirements.txt` pins `pypdf>=6.20.0`. A hash-only probe on 2026-12-01
  against the archived 2026-10-23 capture found that 6.16.2 and 6.19.0 do not
  reproduce the archived text hash, while 6.20.0 and 6.21.4 do.
- Unchanged: the `jp_mod_news_ja` policy entry, `MAX_POLICY_AGE`, all
  exclusions, metadata-only production, the activation switch and all
  spending ceilings.
- *5 December (D5 deferred):* two inert, unwired pieces of preparation:
  - `core/japan_mod_policy_attestation.py` reads a §5 record and capture at a
    pinned private commit. It holds with
    `japan_mod_policy_human_attestation_not_adopted` until the founder adopts
    decision (a) and names attesters.
  - `core/japan_mod_msip_screen.py` is a hold-only MSIP check with an empty
    allowlist, for decision (b). It is not an `exception_replay`.

  The founder request is
  [JAPAN_MOD_ATTESTATION_REQUEST_2026-12.md](JAPAN_MOD_ATTESTATION_REQUEST_2026-12.md).

## 7. Next bounded tasks (only after the founder decisions)

1. Human-capture `policy_replay` verifier over private custody (decision (a)).
   *Built, inert (5 December); needs adoption and named attesters.*
2. Japanese hold-only text-layer exception screen, including the MSIP label
   allowlist (decision (b)). *The MSIP hold is built with an empty allowlist;
   the text-layer screen is not.*
3. Japanese-language processing profile.
4. First activation under stated ceilings (decision (c)).
