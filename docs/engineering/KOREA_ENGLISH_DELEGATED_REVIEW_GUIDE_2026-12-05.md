# Korea MND English drafts: delegated review guide (2026-12-05)

This guide is for research-team reviewers checking the unreviewed English
translation and analysis drafts of Republic of Korea Ministry of National
Defense (MND) releases. It also covers the founder steps that make
delegation possible.

The per-draft batches are in
[KOREA_ENGLISH_REVIEW_ASSIGNMENTS_2026-12-05.md](KOREA_ENGLISH_REVIEW_ASSIGNMENTS_2026-12-05.md).
The original founder packet is
[KOREA_ENGLISH_OWNER_DRAFT_REVIEW_PACKET_2026-12-05.md](KOREA_ENGLISH_OWNER_DRAFT_REVIEW_PACKET_2026-12-05.md).
This guide reuses its claim checklist.

## 1. What stays the same

- **Drafts are private.** Draft JSON, translations, claims and findings
  never go into the public `IndoPacificRecord` repository: not into a
  commit, a public PR, an issue, a comment or a log. In this repository the
  only thing that names a draft is the metadata in the assignment sheet.
- **Publication is the founder's.** The release workflow can be
  dispatched only by `VSSpowerlifting` on `main`. A delegated reviewer
  never opens the public PR that adds `research/korea_english_reviewed/`.
  That PR makes the text public as soon as it is opened.
- **The default is founder-only, and it fails closed.**
  `config/korea_english_review_delegation.json` ships with an empty
  `delegated_reviewers` list and
  `delegated_review_sufficient_for_publication: false`. With those values
  every stamp that does not name the founder holds, with
  `korea_english_editorial_attestation_missing`. A missing, malformed,
  symlinked or oversized file also holds.
- **No draft is regenerated.** Reviewers read exactly the draft delivered
  to the founder, and verify it against the ledger hash in
  `research/korea_english_draft_handoff_receipts.json`.

## 2. How a reviewer obtains a draft without forwarded mail

GitHub cannot grant read access to one path inside a repository. Adding
reviewers to `ipr-source-evidence-private` would expose the whole custody
archive, so reviewer copies go to a **separate, dedicated private
repository** that the founder creates.

1. **Existing backlog (one time, founder).** Save the emailed
   `korea-<newsId>-UNREVIEWED.json` attachments to a private folder outside
   this repository. Clone the dedicated review repository, then run:

   ```bash
   .venv/bin/python -m scripts.korea_english_review_delegation deposit \
     --private-checkout /abs/path/to/review-repo-clone --from-dir /abs/path/to/saved-attachments
   ```

   - The command first checks every file. Each must parse strictly, carry
     the machine-only stamp, pass the structural verifier against the
     committed public original, and match its ledger row exactly on
     identity, `source_sha256` and canonical `draft_sha256`.
   - If any file fails, nothing is written. Drafts that are already
     published, duplicates and unlisted files are all refused.
   - Accepted drafts are written to `korea-english-drafts/<newsId>.json` in
     the private clone. A file whose content differs from an existing copy
     holds with `korea_english_review_copy_conflict`.
   - The output contains reason codes and hashes only.

   The founder then commits and pushes in the private clone.

2. **Future drafts (automatic, once the founder has configured it).** Two
   settings switch this on: the repository variable
   `IPR_KOREA_DRAFT_REVIEW_REPO` (`VSSpowerlifting/<name>`) and the secret
   `IPR_KOREA_DRAFT_REVIEW_WRITE_TOKEN`, a fine-grained token that can
   write contents to that one repository only.
   - When both are set, the owner-draft workflow checks that the target
     repository is private.
   - After each draft is emailed and recorded in the ledger, the workflow
     writes the same bytes as the attachment. It then pushes the ledger-verified
     copies to `korea-english-drafts/`, using a fresh clone with no forced
     push.
   - If both settings are unset (the default), the step does nothing.
   - If the copy fails, the run fails visibly, and the emailed attachment
     remains the recovery source. No spend is repeated and no ledger row
     is rewritten.

**Reviewers: before reading any copy, check it:**

```bash
.venv/bin/python -m scripts.korea_english_review_delegation verify /abs/path/korea-english-drafts/156785691.json
```

- `VERIFIED_DELIVERED_DRAFT` means the file is byte-for-byte the delivered
  draft, by canonical hash. Its `draft_sha256` must match the first 16
  characters shown in the assignment sheet.
- `already_published: true` means the draft needs no review.
- `HOLD` means stop and tell the founder. Do not review a file that does
  not verify.

## 3. Review checklist (per draft)

Read the Korean original in
`research/korea_published_original_texts/<newsId>.txt`, or on the official
page linked in the assignment sheet. Then check the draft in this order.

1. **Translation, paragraph by paragraph (`translations[]`).**
   - Check meaning, names, ranks, units, dates and figures.
   - Look hardest at lines filled by Python rather than the model. These
     are numeric-only lines copied verbatim, and repeated lines that reuse
     an earlier translation. `verify` reports their indices.
   - Paragraphs carrying the fixed `FOOTER_TEXT_EN` line are the excluded
     publisher contact block. Record whether to keep that line or to
     translate the block. That is an editorial recommendation, and the
     founder decides it.
2. **Every claim (`analysis.claims[]`).** Judge each claim against the
   paragraphs it cites in `source_indices`.
   - **Supported** means the claim says no more than the cited passage.
   - **Unsupported** means it adds facts, causes, motives, numbers or
     dates, or it turns the ministry's account into an established fact.
   - **Needs judgment** covers institutional names, chronology and
     diplomatic framing.
   - An `attributed_source_interpretation` claim must stay attributed to
     the ministry. A `bounded_analytical_inference` claim must read as IPR
     inference.
3. **Quotes.** The code has already checked that each `source_quotes_ko`
   is an exact substring of its cited paragraph. It has not checked that
   the quote supports the claim.
4. **Limitations.** Check that the stated source limitations are accurate
   and not overstated.

A structural pass means only structure. `editorial_meaning_verified_by_code`
is always `false`. The verifier checks structure; it is not a factual
review.

## 4. Recording findings (private only)

Record findings in the dedicated private review repository. Use one file
per draft: `findings/<newsId>.md`. Each file starts with a header naming
the reviewer's GitHub login, the date (UTC), the `newsId` and the full
`draft_sha256` from `verify`, so that every finding is tied to one exact
draft version. After the header comes this table:

| Claim `heading_en` or translation `index` | `assessment_type` | `source_indices` | Korean quote exact? (code) | Verdict: supported / unsupported / needs judgment | Proposed correction or note |
| --- | --- | --- | --- | --- | --- |

End each file with one overall line, chosen from:

- `recommend publish as is`
- `recommend publish with corrections`
- `recommend hold`

- Write corrections as proposed wording in the findings file. Do not
  edit the draft JSON. A corrected JSON is a new packet. It must stay
  private until the founder adopts it, and its hash will differ from the
  ledger.
- Leave the assignment sheet in this repository unchanged. Status is
  tracked privately. The founder regenerates the sheet as drafts are
  published.

## 5. Stamp and publication

The release verifier accepts the same 7 stamp keys as before:
`status`, `reviewer`, `reviewed_at_utc`, `translation_semantics_checked`,
`analysis_fact_checked`, `attribution_checked`,
`source_limitations_checked`. Packets already published re-verify
unchanged.

- **Default (no delegation).** The founder reads the private findings,
  applies or rejects the corrections, and stamps the packet as
  `VSSpowerlifting`. Publication then follows section 5 of the founder
  packet.
- **Named reviewers, founder sign-off required**
  (`delegated_review_sufficient_for_publication: false`). A stamp naming a
  listed reviewer holds with
  `korea_english_delegated_review_requires_founder_review`. The founder
  re-stamps the packet personally.
- **Named reviewers, delegated review sufficient** (`true`). A stamp naming
  a listed reviewer passes the verifier. Even so, only the founder can
  open the publication PR and dispatch the owner-only release.

Before the founder opens a publication PR, the following command confirms
offline what the release verifier will decide. Its output carries no draft
text:

```bash
.venv/bin/python -m scripts.korea_english_review_delegation check-stamp /abs/path/stamped.json
```

## 6. Reserved founder decisions

- Whether to delegate at all, and which GitHub logins to list in
  `config/korea_english_review_delegation.json` (at most 20, and never the
  founder's own login).
- Whether a delegated review suffices for publication, or the founder
  signs off on every draft.
- Creating the dedicated private review repository and granting
  collaborators access to it.
- Setting `IPR_KOREA_DRAFT_REVIEW_REPO` and
  `IPR_KOREA_DRAFT_REVIEW_WRITE_TOKEN`.
- The one-time deposit of the saved attachments.
- Every publication.
