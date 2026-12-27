---
description: Indo-Pacific Record Brief workflow — readiness, editorial review, private preview, authorized approval, render and release verification.
---

Use `docs/ARCHITECTURE_AND_PUBLISHING.md` §7 and the full
`EDITORIAL_QA_CHECKLIST.md`. Existing issues retain their historical sources,
addresses and attribution; no new issue is authored as The PLA Watch.

1. Recover existing work and recorded human instructions first. Scaffold only
   if needed with `scripts/author_brief.py scaffold`, choosing the development,
   reporting window ending Saturday, and contributing live desks from the brief.
2. Finish the prose and source trail. `check` validates schema; `ready` also
   requires finished prose, resolvable citations and exact stored source state.
   Neither is editorial approval.
3. Delegate source-to-claim and original-language review to the read-only
   `editorial-integrity-reviewer`. Apply the full checklist and inspect the
   actual article and Analysis pages at 1280 and 375 pixels.
4. Render an unapproved candidate with `site/render.py --review-brief
   briefs/<slug>.json --out <private scratch directory>`. This uses production
   templates with a visible review notice, no number/approval, `noindex`, and
   no native feed or sitemap. Ordinary rendering continues to withhold drafts.
5. Follow authorization already given by the human. If approval is genuinely
   missing, finish the exact review candidate and then ask once, with one
   consolidated owner request. This is the standard form for a Brief, and
   `docs/evidence/brief-ph-vn-logistics-review-2026-12-14/REVIEW_REQUEST.md`
   is the working model. Never infer approval of one artifact from approval of a
   different draft or fabricate it.

   The request states the full article fingerprint and, for a source-linked
   Brief, the full presentation digest:

   ```sh
   .venv/bin/python -c 'import json,sys; from core.brief_source_linked import fingerprint; print(fingerprint(json.load(open(sys.argv[1]))))' briefs/<slug>.json
   .venv/bin/python scripts/brief_presentation.py digest briefs/presentation/<slug>.json
   ```

   It identifies the cover by its file hash and its exact alt text, caption
   and credit, because neither value above binds them. It asks the owner, in one
   reply that names those identifiers, to:
   - approve the text, and any presentation and cover, as identified;
   - confirm each source check actually made, and who made it, listed one by
     one: original language, claim support, chronology, limited source use,
     authorship, manuscript fidelity and rendered review;
   - for a source-linked Brief, confirm each presentation check, also listed
     one by one: headings, excerpts, media and rendered page;
   - see each item the reviewer listed as unchecked, with its URL, and say
     whether a named person has checked it against the original or, where the
     original cannot be reached, against which copy, and whether that limit is
     accepted;
   - for a source-linked Brief, give the evidence ruling on that fingerprint,
     which the release requires even when no point is in doubt, and rule on
     each source-handling point, listed with its evidence and a recommendation;
   - decide any other open item, such as credits or a rights determination;
   - say whether the approval also covers merging and publishing. Without that
     statement it covers only the text, presentation and cover identified above.

   The model's sample reply confirms the source checks in one phrase, omits the
   four presentation checks, and does not say whether it covers merging and
   publishing. Ask for each of these by name instead. The model's steps after
   approval apply only as far as the reply covers them.
6. For a source-linked Brief, record `editorial_review`, `policy_ruling` and
   the presentation approval from that reply. Each carries the person the reply
   names for that check, ruling or approval, the date, the fingerprint or
   digest, and a `reference` that quotes the relevant words and says where the
   reply was made. A check or ruling the reply does not give is not recorded,
   and the release waits for it. An unchecked item that the reply does not
   address stays unchecked. The source check it belongs to is recorded only
   once the owner says who checked the item, the claim is changed or removed,
   or, where the original cannot be reached, the owner also names the copy that
   was checked and accepts that limit; the reference then quotes both. A
   record-backed Brief uses the same single request and has none of these three
   receipts. A change to the text, references, credits, presentation, or the
   cover file or its strings needs a new confirmation.
7. Attach the cover first: the approval records the cover it sees. With
   explicit approval, run `author_brief.py approve` with approving human,
   actual date and approval reference. It assigns the next number from the
   whole collection; repeat execution with identical evidence is unchanged. It
   refuses a work that another approved Brief already holds.

   To correct an approved Brief, follow the numbered correction steps in §7 of
   `docs/ARCHITECTURE_AND_PUBLISHING.md`. Those steps cover a Brief whose
   approval stores a fingerprint. Nos. 15 to 31 store none, so any correction to
   their text or cover is work for an engineer, as is removing or renaming a
   published Brief. Correct one approved Brief at a time: while the text of a
   second one differs from its approval, `check` and `approve` refuse both. For a
   source-linked Brief, run
   `scripts/brief_presentation.py rebind briefs/presentation/<slug>.json` after
   changing the text. It keeps the layout and pictures and returns the
   presentation to draft, so the reply must approve the presentation again. Run
   `author_brief.py check briefs/<slug>.json`, and ask the owner only after it
   passes; anything it still refuses is work for an engineer, apart from a
   remote that cannot be reached. Preview from a throwaway copy, send one new
   request as in step 5, record the reply as in step 6, and run `approve` with
   it. The number stays and the earlier approval is kept under `replaces`. A
   changed or added cover also needs `check`, a new reply, and `approve`.
8. Run the production renderer and deploy validator. Separate source/docs/output
   commits, prepare the PR and follow recorded merge/deploy authorization.
   Existing deploy workflows publish committed output from main; no new
   collection, API call or scheduled authoring flow is required.
9. After deployment, fetch the actual article, Analysis, home, native feed and
   sitemap. Check title, number, citations and version; only then report it as
   published. Record verified release status and remaining work in the existing
   edition issue/PR; do not recreate the retired `PROJECT_STATE.md` diary.
