# Review request: "Manila and Hanoi Put Military Logistics on the Bilateral Agenda"

Single, exact-version request for the founder. Prepared 14 December 2026. Until the decisions below are recorded, the Brief stays a draft: unnumbered, unapproved and unpublished.

## Exact version under review

| Item | Value |
|---|---|
| Brief | `briefs/philippines-vietnam-military-logistics-memorandum.json` (draft, `issue_number: null`) |
| Article fingerprint | `2e7c19b0192246a7c53ebfd26ba316a7607b50bbec0f3279a757837a1cf0742a` |
| Manuscript SHA-256 (`manuscript-frozen.md`) | `09a856baada37bf7531817c0635cbb92ebcfac18d0a00d91f6deefa68e4cdef9` |
| Presentation digest | `cb3a09ba4a388a1111c6423d645cf40c052e1778e8bf8c0920be35b69ed566f1` |
| Reporting week | Sunday 6 – Saturday 12 December 2026 |
| Private previews | `preview-desktop-1280.jpg`, `preview-mobile-375.jpg` in this folder (no console errors, no horizontal overflow at either width) |
| What changed and why | `FIDELITY_MAP.md` in this folder |

Any edit to the text, references or credits changes the fingerprint and requires the review to be repeated.

## Decisions requested

**1. Editorial approval of the text.** Please read `manuscript-frozen.md` (about 1,270 words) or the previews. Points most worth your judgment:

- P11 is new. It says Manila and Hanoi present the memorandum in different terms, and stays descriptive about why.
- Dylan's P2 "central purpose", P3 "established procedures", P10 closing sentence and P13 ending were **not** adopted. Reasons are in the fidelity map.
- Recommendation: approve as frozen.

**2. Byline and credits.** The candidate shows "By Benjamin Yang" and "Edited by Dylan Tanzi".

- Dylan's revision is substantial line editing, and much of it is retained.
- It did not add research, sources or argument. Several of his factual changes were reverted to what the sources support.
- On that record, an Editing credit is accurate and co-authorship is not supported.
- No. 27 credited Dylan as co-author through `research_contributor` (Lead Research Analyst) and Peter Nguyen with "Research and analysis". Neither credit fits here: the source research for this Brief was done in this session, not by either of them.
- If you consider Dylan's contribution larger than line editing, the alternative is the No. 27 co-author form. That is your call, and nothing has been assumed.
- Recommendation: approve as shown. Please also decide whether Dylan should see the final text and the list of edits not adopted before publication. I have not contacted him.

**3. AI-assistance disclosure.** The Google Doc's untracked status line reads "AI-assisted draft; SEM applied directly". The Brief schema has no disclosure field, and No. 27 carried none.

- Options: (a) publish as other Briefs do and rely on the site's standing methodology; (b) add a disclosure line, which needs a small separate engineering change to the Brief contract and renderer.
- Recommendation: (a) for this release. Raise (b) as a separate change if you want it for all Briefs.

**4. Human source review (seven checks).** Each must be true for the reviewer you name: authorship, chronology, claim support, limited source use, manuscript fidelity, original language and rendered review.

- The original-language source is s7, a Vietnamese Coast Guard page, used for one fact: the 7 August 2024 training plan.
- The fidelity map's reconciliation table and the reference locators give the evidence for each check.

**5. Source-linked evidence policy ruling.** These cases need your explicit ruling:

- **s8.** Reuters' own page refused direct retrieval (HTTP 401). The candidate cites The Star's syndicated Reuters copy, marked `syndicated`, and uses only the two openly served paragraphs. Radio Free Asia (s9) independently corroborates the same event.
- **pco.gov.ph** refused access (HTTP 403) and is not cited. The same June 2026 joint statement is cited from Vietnam's Government Portal (s4).
- **s11, the FRUS editorial note**, has no document date. It is recorded with `date: null` as background, and no date is substituted.
- **s2 and s3** are the DND's statements as carried by PNA. The original DND release was not retrieved, and the text attributes accordingly.

**6. Cover image.** Choose one. Staging waits for No. 28's merge, because the manifest and cover tests are shared files.

- **A (most relevant).** Presidential Communications Office photo, 1 June 2026. Phan and Teodoro hold the defense cooperation MOU beside To Lam and Marcos. Wikimedia Commons file "2026-06-01 – Joint Statement on the Enhanced Strategic Partnership … (02).jpg", SHA-1 `062c45dc8ec2c4b7f752e9632a2c508c9071c599`, 2048×1536.
  - Rights: a Philippine government work. CONTENT_AND_DATA_RIGHTS.md flags RA 8293 §§175–176 (no copyright, but prior approval for exploitation for profit) as needing your determination.
  - Provenance: the PCO's own page refused access, so provenance rests on Commons. The image carries a PCO watermark.
  - Caption must say it shows the June MOU exchange, not the December signing.
- **B (cleanest rights).** U.S. Navy photo 260621-N-WN039-1014: BRP Gabriela Silang, the Philippine Coast Guard vessel named in P5, arriving at Pearl Harbor for RIMPAC, 21 June 2026. U.S. federal public domain.
  - Commons SHA-1 `7f50d259e6c04fda6530594669407ff09e437d9d`, 6048×4024.
  - The DVIDS original page was not located: DVIDS search answered our client with a challenge, and that was not circumvented.
  - Caption must say it is context and shows no Vietnamese activity.
- **C.** No photo. The preview shows the article reads well without one.
- Recommendation: **B**, unless you are content to make the §176 determination for A.

**7. Presentation.** Four reading sections: Introduction; From strategic partnership to practical cooperation; What mutual logistics support can accomplish; Cooperation within the limits of the Four Nos. The second heading is Dylan's. Recommendation: approve.

**8. Catalogue order.** Under No. 28's reporting-period reform, No. 28 covers 7–13 December. The collection sorts by week ending, so No. 28 will stay first as "Latest Brief" after No. 29 publishes. No rule is broken. Recommendation: accept, with no code change.

**9. Dylan's unpublished suggestions.** This repository is public. His tracked-change text is therefore not committed. Only hashes and a decision table are committed, and the table quotes no more than short phrases. The full views and the API export are kept locally at `~/pla-watch/tmp/brief-29-private/` (git-ignored), and Drive revision 3211 remains the authoritative record. Recommendation: confirm this handling.

**10. LinkedIn.** `briefs/philippines-vietnam-military-logistics-memorandum-linkedin.txt` is a draft only. Posting needs your separate authorization after the live URL is verified.

## Reply format

A reply covering the items above is enough. For example:

> No. 29 review, 14 December 2026: I, Benjamin Yang, approve the Brief at article fingerprint 2e7c19b0…742a and presentation digest cb3a09ba…66f1 as frozen; all seven source-review checks are satisfied; I rule the source-handling cases in item 5 acceptable as described; credits as shown; disclosure option (a); cover option B; catalogue order accepted; private-text handling confirmed.

## What happens after approval

No further questions will be asked unless something fails.

1. Wait for No. 28 to merge.
2. Rebase onto main and stage the chosen cover.
3. Run `author_brief.py approve`, which assigns the next number, expected to be 29.
4. Record `editorial_review`, `policy_ruling` and the presentation approval, all quoting your reply.
5. Render production output, validate it (10 governed warnings expected) and open the PR.
6. Wait for exact-head CI, then merge with `merge_when_green.py` pinned to that head.
7. Deploy and read the live pages back over HTTPS.
8. Record the release receipt.
