# DECISION_LOG — Indo-Pacific Record

## 2026-12-28 — Owner approves Briefs No. 32 and No. 33

Benjamin Yang authorized publication under his sole byline, with research
and analysis by Peter Nguyen and Dylan Tanzi on both Briefs. He confirmed
human review and approved the exact v4 manuscripts, linked sources, reporting
periods, rendered presentations, covers, and catalogue crops. The manuscript
and presentation records identify the versions he reviewed.

No. 32, “Why Japan Wants to Own Defense Factories,” covers December 20–26.
The photograph by Dori Whipple of Scranton Army Ammunition Plant shows the
U.S. example discussed in the article. DVIDS image 9601652 is marked public
domain. The article and catalogue carry the required nonendorsement notice.

No. 33, “Competing Instructions for Ships East of Taiwan,” covers December
21–27, including Taipei’s Sunday response. Jordanroderick’s April 2024
photograph of patrol boat PP-3567 is available under CC0 1.0 via Wikimedia
Commons. Its caption distinguishes the boat from the Hsinbei.

Both approvals cover the photographs in their editorial context and the
corresponding 3:2 catalogue crops. The existing Briefs workflow assigned
the issue numbers. The approvals make no change to collection permissions.

## 2026-12-25 — Engineering: weekend drafting accepts a full week, and never a withdrawn Record

Recorded under the delegated engineering authority.

**Evidence.** The input limit for weekend story selection was 280,000
characters, set on 25 October. Measured on the stored corpus, the weeks ending
12 and 19 December need 368,806 and 322,085 characters for 172 and 147 records,
so story selection would have refused both. The three weeks before them fit.

**Changed.** The limit is 560,000 characters. At the measured 2,150 to 2,250
characters for each record, it and the unchanged 256-record limit both stop a
week of roughly 250 records.
Nothing is sampled or shortened, and an oversize week still refuses before any
paid request. There is still at most one request for each draft, with the same
output limit. At the listed input price the added text should cost less than one
dollar a draft; this is an estimate from characters, not a bill.

A Record on the withdrawal list is no longer offered to Brief drafting, counted
toward the two-desk check, or named to the writer. The list is empty today. A
missing or misspelled list now stops the reader instead of meaning "none".

**Unchanged.** The two-desk check, every factual check, and human approval.

## 2026-12-25 — Engineering: Archive search scope and script budget

Recorded under the delegated engineering authority. PR #1301 supersedes parts
of the 1 December 2026 entry "Archive search reaches published material from
the homepage and from an empty scope". A search or filter with no chosen scope
now covers all published material; the unfiltered opening list and addresses
that name a scope are unchanged. Matching is no longer title-only: it also
reads source and issuer names and the summaries the rows show. Clearing the
search and filters now returns to the opening list instead of keeping the
scope. The build and test budgets are now 10,300 bytes for the Archive page's
script and 9,900 for `browse.js`; the 12,000-byte delivery limit for
`archive.html` in `scripts/verify_frontend_delivery.py` is unchanged. The
current rules are in `docs/ARCHIVE_PRODUCTION_INTEGRATION.md`.

## 2026-12-24 — Indonesia Kemhan QA: a sentence-opening word no longer hides the institution after it

**Evidence.** A replay of retained private readings found three, one attempt
each, held on `daily_institution_form_not_local` only because the passage
opened with "Bersama", "Kehadiran" or "Keberadaan", which QA read as the first
word of the institution's name.

**Decision.** At a sentence start, and on the source side only, the name that
follows one of those three words is also local. The list is closed: taking the
rule from the passage fails ("Kehadiran" and "Keberadaan" never appear in
lowercase in the originals concerned), and dropping any first word would
shorten names such as "Badan Pusat Statistik". Numbers, names, ranks, offices
and every other check are unchanged, as are the prompt, attempts, holds and
spend. The quality digest moves to `id-quality-v9`. The replay flips those
three readings to a pass and no others; no paused item changes. This is not a
delivery claim: a scheduled retry makes a fresh model reading.

Correction, 25 December 2026: the three replayed passages open with
"Keberadaan", "Bersama", and "Keberadaan". None opens with "Kehadiran", which is
listed as a word of the same kind without an observed false hold. Review also
narrowed the rule (`id-quality-v10`): a period after an abbreviation or a single
line break does not start a sentence, and the word is set aside only before an
institution word, an office word, a unit word, or an initialism, so a name such
as one beginning with "Bersama" is not shortened.

## 2026-12-24 — Engineering: Git stores the database in parts

Supersedes the merge driver of 2 August 2026. `pla_watch.db` stays the working
file, with the same schema, ids and rows; only its stored form changes.

The tracked file was 34.8 MiB and grows by about 0.5 MB a day. GitHub warns at
50 MiB and refuses 100 MiB, which the file would have reached between May and
June 2027. From then on no Daily could have been saved.

- Git holds the database as 1 MiB slices and a manifest of their digests, under
  `corpus/`. The largest stored file no longer depends on the corpus.
- `scripts/corpus_commit.py` is the one way to store, check, merge and restore
  it. The seven workflows that write the database use it. The Git merge driver
  and the Daily's rebase script are removed.
- Every pull request and every database push is checked for rows, decisions,
  values, attempts, originals and write guards that it would remove, and must
  carry a database made from main's present one. An intended loss is named in the
  commit; restoring an earlier database needs a founder decision for whatever it
  drops. Run over all 493 database changes since May, the rules stop no routine
  run after 1 November. Those they stop earlier had lost something, such as 117
  analyses on 3 August and the MINDEF write guards on 29 October.
- Every table is merged three ways from the commit both sides started from, and
  a local change that ends up nowhere stops the merge. Where both changed one
  value, main's stays: a person must accept that, and a Daily reports it. Before,
  a Daily could undo a correction made on main while it ran.
- The publisher may read back files up to 100 MB. It stopped at 25 MB, which the
  archive index would have reached in summer 2027.

Considered: a database outside Git (a new provider, credentials and a second
authority), one text file per record (changes bytes and every reader), and Git
LFS (metered, and each day's version stored whole). Slices keep one authority,
the existing readers and a byte-exact database.

This does not shrink Git history. Generated pages were the main cause of its
growth, and the previous entry on Record pages addresses that.

Execution record: issue #1267.

## 2026-12-23 — Engineering: one owner request per Brief, and agent rules kept in one place

No approval, rights, publication or release authority changes.

Brief approvals could be requested piece by piece, instruction files repeated
each other and held stale facts, and the merge and CI tools had gaps that could
let an unchecked or unrun job read as acceptable.

- A Brief now gets one consolidated owner request. The reply names the article
  fingerprint and presentation digest, confirms each source and presentation
  check by name and rules on the listed points. The same receipts are recorded
  from it, and a check the reply does not give stays unrecorded. The request
  also asks who checked each item the reviewer left unchecked, and whether the
  approval covers merging and publishing. Without that statement it does not.
- A new binding constraint: an agent never originates a reviewer, approver,
  ruling or human-check field. It only transcribes a real decision with its
  reference.
- The editorial checklist states the 14 December reporting-period rule, records
  gaps in the edition's issue or PR and names agents that exist. The release
  check points to `AGENTS.md` for release authority.
- `CLAUDE.md` imports `AGENTS.md` and drops text that `AGENTS.md` already
  states. The editorial reviewer also checks source-linked Briefs, and only a stored
  original of the same publication confirms its original-language text.
- `scripts/merge_when_green.py` refuses when no required check is named, and
  lists skipped and neutral checks apart from successes. `--require` adds to the
  repository's default check and never replaces it, and an incomplete list of
  commit statuses is refused.
- The two retired-source jobs have different check names, and a test requires
  pull-request job names to be unique.
- Added or modified Markdown under `.claude/` takes the documentation CI lane.
  Settings, hooks, scripts, deletions, renames and symlinks stay full.
- The private-vault tests create their fixture GPG homes under `/tmp`, so a
  long temporary directory no longer stops them from running.

## 2026-12-23 — Engineering: a Record page changes only when its own record does

Supersedes the as-held citation wording in the 2026-11-13 entry (item 3).

Every Record page carried the sitewide record count, the snapshot date and the
site's update dates. One new record therefore rewrote about 4,000 pages in each
Daily, which was most of the repository's growth.

- A Record page no longer states sitewide figures. They stay on Home, the
  archive, the desks and the other pages that describe the site.
- The IPR citation gives the record's own dates: "As held. Indo-Pacific Record,
  Record 847, collected 2026-05-30, analyzed 2026-05-30." A citation of the
  whole corpus still gives the snapshot date and count.
- Citations that readers already copied stay accurate: the record numbers and
  addresses are unchanged.

For the real Daily of 22 December, the published pages that change fall from
4,234 to 330, and the push from 6.8 MB to 2.2 MB.

Execution record: issue #1267.

## 2026-12-23 — Engineering: a finished Daily is never discarded, and an older database never replaces a newer one

Two Dailies this quarter (18 November and 10 December) collected and paid for
analysis, then failed in the commit step. The salvage step ran before the
commit step, so it could not see that failure. Separately, nothing on the push
path refused an older but valid database.

- The Daily saves its database, and the commit it started from, as soon as the
  pipeline ends. The salvage step now follows the commit step. It merges that
  saved copy with main's current database and commits it directly, without the
  working tree, so an unfinished rebase cannot stop it. A database main cannot
  accept is kept on `salvage/<run>` and the run fails.
- After salvage the runner returns to main. Before, the later telemetry step
  could push the run's leftover, unvalidated commit.
- `scripts/corpus_commit.py check` refuses to publish a database that drops a
  row main holds, a screening decision or a recorded attempt, or that changes a
  preserved original. It covers every table by its primary key, so a new table
  is protected without being listed. The last 149 database commits all pass it.
- A merge keeps a correction made to an article main had already screened. When
  both sides changed the same fields, main wins and the article is named.

Execution record: issue #1267.

## 2026-12-21 — Owner approves Brief No. 31 and its cover

Benjamin Yang approved the exact source-linked manuscript and rendered
presentation of “Singapore’s Rules on Fighting Abroad,” including the
December 13–19 reporting window, cover, catalogue crop and documented
source-access limitations. Dylan Tanzi is the sole author. Benjamin Yang
receives the editing and research and analysis credits. The authoring
command assigned No. 31 after the editorial and presentation receipts
were recorded.

The 1931 commentary cited at PDF page 141 was checked against indexed
text of the original scan after direct retrieval timed out. The
parliamentary citations use reproduced Hansard. All 25 inline links
retain their exact destinations. The existing MINDEF citation Record
hold remains in force.

The owner approved Chainwit.’s CC BY 4.0 photograph of Singapore
Parliament House for the article and catalogue. It accompanies the
discussion of Singaporean law. The paired admissions record the credit,
licence, context and hashes of the photo and the 3:2 catalogue crop.

## 2026-12-21 — Owner approves Brief No. 30 and its cover

Benjamin Yang approved the exact source-linked manuscript and private
presentation of “Taiwan’s F-16 Deliveries and the Costs of Delay,” including
the December 13–19 reporting window. He confirmed completion of human source
review and authorized publication under his sole byline. The manuscript and
presentation receipts bind the approved versions. The locked authoring command
assigned No. 30.

The owner approved Duncan Kirk’s photograph of F-16V 93-0814 in Tucson,
Arizona, for the article and catalogue card, with the photograph treatment
and 3:2 catalogue crop. The cover is training context from the earlier
Block 20 fleet. The photographer’s Flickr entry and the Commons licence
review identify CC BY 4.0. The cover and card records retain the credit,
source and licence links, modification notice, and file hashes.

## 2026-12-21 — Owner: preserve complete source-linked Brief citations

The owner approved removing the arbitrary 20-publisher-reference ceiling and
supporting precise PDF page links after the editorial manuscript required 32
distinct publisher addresses. A source-linked Brief must still cite at least
one source and validate each reference, its unique URL and identity, source
metadata, chronology, all paragraph support, and the exact-version human
review and policy ruling. Only positive ASCII `#page=N` locators are admitted;
arbitrary fragments and previously unsafe URLs remain refused. The full
publisher URL remains bound to the manuscript and rendered link. Citation-only
Record identity continues to ignore the fragment, preserving one Record per
document; no source-use permissions, public-source holds, or publication
authorizations change.

## 2026-12-20 — Engineering: the site says what each source's collector reads

- **Fault.** An independent reader test looked for recent publisher items on the
  live site. Where an item was absent because it sits in a section IPR never reads,
  no page said so, and Coverage showed the source as "Collected". A pasted official
  address found no stored record, though every record page shows its address.
  Coverage's "New" left out stored items that did not meet the topic filter.
- **Source pages.** Each states what IPR reads there and what that leaves out. The
  text is in `core/source_scope.py`, and `tests/test_source_scope.py` compares it with
  the sections and addresses the collectors declare.
- **Archive search.** A search by web address now finds stored records. The address
  goes only into the index's display fields. The exported record still has none.
  This replaces the 19 December note that such a search leaves these records out.
  The China source-use determination lets official links continue, and the guard it
  relies on, which keeps text out of the index, does not change.
- **Coverage.** "New" counts every stored item, and the note says how many did not
  meet the topic filter and that later screening can rule out more. The stored run
  results do not change.
- **Vietnam.** The pages say how Ministry of Public Security releases are scored
  and that a low score keeps one off the site. They name the exception: three links
  approved on 21 October, before the model scored them. The rule does not change.
- **Not changed.** No section, source or publisher request is added. Whether to
  read more sections is a separate scope decision.

## 2026-12-20 — Engineering: the owner is told before a GitHub token runs out

- **Fault.** The token that reads Vietnam's signed handoff was saved on 20 November
  2026. GitHub refused it with HTTP 401 on 20 December, 30 days later. The Daily
  recorded `unclassified_hold` for both Vietnam sources. Its health check allows seven
  days without a healthy run, so a dead token alone can go unreported for a week.
  Nothing was lost: the private bridge offers each item again until it is public.
- **Rule.** `credential_expiry.yml` reads GitHub's own expiry date for each token a
  running workflow needs. It fails from 14 days before that date until a new token
  is saved, and names the token, its permissions and what stops. The private
  repository checks its own token with the same script. No value is printed.
  For that token, which starts public workflows, only the date can be checked.
- **Daily.** When GitHub does not give the handoff, the reason is now
  `private_repository_unreadable`.
- **Not covered.** The Anthropic API keys, which can also have an expiry date.
- **Reserved.** Only the owner can create or renew a token. The Vietnam token is not
  replaced with another that can read the same repository:
  `docs/engineering/VIETNAM_FULL_OPERATION_2026-10-19.md` forbids that reuse.
- Pinned by `tests/test_credential_expiry.py`.

## 2026-12-20 — Engineering: China Military Online and PLA Daily items posted late are found

- **Fault.** China Military Online posts most Training & Exercise items, and some
  in other sections, days or weeks after the date it prints on them. The daily run
  accepted two dates on page 1. On 20 December, 33 items dated 17 October to
  4 December were listed and not held. No page or check said so. PLA Daily's
  section pages do it now and then: a document dated 4 November carries an
  identifier of 1 December.
- **Basis.** Internal technical limits, under the standing engineering authority
  in `AGENTS.md`. Same sites, sections, pages and permissions.
- **Rule.** Besides its window, a run accepts listed items dated up to 65 days
  back. It reads up to three pages of each China Military Online section, and only
  the pages it already read for PLA Daily. It requests an older item only if its
  address is not stored and no article of that date has the same title, unless a
  fuller text could still replace that article under the duplicate rules.
- **Links without a date.** On PLA Daily, a second link in a listed row ("答记者问")
  takes the row's date. The three items featured above the Central Military
  Commission section's list are requested like listed articles until they are
  stored, and take the date on their own pages. One that IPR already holds under
  another address is read and set aside each day while featured. One dated after
  the day being collected waits for a run that reaches its date. One of them was the only listed copy
  of the Commission's measures on personnel selection, issued on 3 December, a day
  with no daily run. One that cannot be read, or prints no date, is named as an
  unread article each day while featured. Items featured in other sections are
  mostly photographs and copies of listed articles, and are not read.
- **Unchanged.** The catch-up window and its cap of seven days, which the 19
  December entry on MOD China set for these two sources. The duplicate rules. The
  retirement rule: nothing dated on or before the latest retirement, 16 October
  2026, is stored, and no listed item of that age is requested. A featured item's
  age is known only from its page, so an old one is read and set aside.
- **Cost.** About eight more listing requests a day. On the first day about 50
  articles. After that, the few posted late, and about 15 that IPR already holds
  but cannot recognize from the listing alone; they are read and set aside each
  day while listed. The daily analysis cap does not change.
- **Limits.** A listed item posted more than 65 days late, or that has left the pages
  read, is not found. PLA Daily's Top News page shows about two days, so a late
  item there can be missed. A dead late item is asked for and named every day until
  it is 65 days old, and for its first week it also keeps the catch-up window open,
  so ordinary days are read again. A copy under a different title is stored twice,
  as on an ordinary day. Xinhua and Global Times keep a margin of two days.
- **Rollback.** Set `PRODUCTION_LATE_DAYS` to 0 in either scraper.
- Pinned by `tests/test_china_late_listings.py`.

## 2026-12-19 — Engineering: DAPA releases listed late are found

- **Fault.** The Korean Policy Briefing portal adds some DAPA releases to a past
  day late. Newsids 156785913, 156788399, 156788855, 156791726 and 156792587
  were absent when their day was read, 10 to 26 hours after it ended. One such
  listing finished a day, so no run went back.
- **Basis.** Internal technical limits, under the standing engineering authority
  in `AGENTS.md`. The same public search form, issuer filter and access
  approval; about three requests more on a quiet day.
- **Rule.** A day is finished only by a listing read at least 30 days after it
  ended. A run lists its own day, then one range from the earliest unfinished
  day, at most 92 days and the existing ten pages. If the range cannot be read,
  the run lists days one by one, as before. If it is refused, the run stops and
  the range is tried daily, then weekly.
- **Signing.** The bridge accepts a range for a day's listing only when the
  ledger says it was read and every page of it was preserved. Its limit on
  requests now counts at most eight days listed alone, plus one range.
- **Unchanged.** Five originals a run, oldest first; release retries; every
  identity, hash, rights and link-only check; attempts and ledgers.
- **Limits.** A release added more than 30 days late is not seen. If the portal
  refuses every range, late releases are found one day a run and ever later, and
  one run a week is red: look into it, do not wait.
- **Rollback.** Revert the collector first. Keep the bridge change until every
  attempt that used a range is public, or the old bridge will refuse to sign it.
- Details: `docs/engineering/KOREA_DESK_OPERATION.md`, "DAPA carry-over". Pinned
  by `tests/test_korea_dapa_carry_over.py`.

## 2026-12-19 — Engineering: a Korea ministry release keeps its link when IPR cannot use its attachment

- **Fault.** A ministry release whose attachment failed as original text got no
  official link, and no public page named or counted it. Known on 19 December:
  156794155 (unreliable PDF text), 156794100 and 156793143 (no HWPX and no PDF
  with the ministry's release label).
- **Basis.** Founder decision D3 of 10 December 2026 (below): verified, permitted
  metadata publishes without waiting for processing, and a failed stage holds
  only its component. The link is already a permitted MND component. The 7
  December decision on PDF originals governs their text. The 16 November entry,
  which records the founder's 15 November direction, says a held release is
  "never stored as a record, signed or published". D3 is later, and this entry
  applies it to the link only. The line still holds for text, title, original
  and English.
- **Rule.** Staging rereads the preserved release page named by the ledger. If
  address, issuer and date are proven and the hold is for no usable attachment,
  unreliable PDF text or size, the release is linked and marked "Text not
  captured". Migration 0028 stores the page's hash and no title, text or
  document hash. When the text is stored later, the same row is upgraded.
- **Limits.** No text, title, original or English. Several HWPX variants stay an
  owner decision. Refusals, unknown reasons and any mismatch get no link. The
  156785161 chronology hold and the other held notices do not change.
- **Rollback.** Revert the change and delete the `not_captured` rows. Earlier
  code would list them without the "Text not captured" mark, and would hold the
  whole link run once custody stored the text of one. The wider table can stay.
  Details: `docs/engineering/KOREA_DESK_OPERATION.md`.

## 2026-12-19 — Engineering: Coverage counts the Japan MOD items behind the site's block

- The run result of `jp_mod_news_ja` now says how many listed items its
  collector did not retrieve, how many of those are behind the site's block on
  automated access, the date of the newest blocked one and the collection that
  counted them. Coverage, the source page and the Japan desk give it in words.
- **Why.** Coverage said "Nothing new" while the collector's 19 December ledger
  listed 328 items as `access_challenged`. That total covers two feeds and one
  item of unknown feed. This source's own number was 175, the newest dated
  17 December. All 175 are web pages. The site puts those behind a challenge, so
  the collector marks them without a request. The pages say so, and do not say
  that each request was refused. A PDF that the site refuses has the same code.
- **Basis.** The aggregate uses the RSS date, a field the standing metadata
  policy permits. No title, address or identity of an unretrieved item is stored.
- **Rule.** The count comes from the collection that the same run authenticated,
  and only if it agrees with that ledger's own totals. Without one the result
  says "unknown", never zero. A count from an earlier collection than the one
  expected says so. The result's status does not change, and a count that fails
  for any reason cannot report the admitted links as lost.
- **Limits.** Not counted: the site-update feed (152 items that day), which has
  no Coverage row, items whose feed was never recorded (1), and items older than
  the collector's start. If no document at all is served, the collector's result
  is `access_challenged`, link admission refuses that ledger as before, and the
  count reads "unknown" although the ledger holds one.
- **Rollback.** Revert the change. No stored record, ledger or retrieval rule
  depends on it. Pinned by `tests/test_japan_not_retrieved.py`.

## 2026-12-19 — Engineering: a MOD China outage is caught up and reported by name

**Fault.** MOD China's six section pages were read with a fixed window of seven
dates. A section that was refused, moved or timed out while the others answered
left the run `ok`, and after seven dates its releases were lost. A refusal of
the whole site lost them too. The Health gate looked only at the newest article,
so it stayed healthy, and the alert did not say which source was at fault.

**Rule.**

- Each scraper states one catch-up bound. It limits the window, how long an
  unread page is owed and `--lookback-days`. The default stays seven days.
- MOD China: 30 days, for one section or the whole site. An ordinary day still
  reads seven dates. Each section is one page, so a wider window adds no listing
  request. On the saved pages checked, sections reached back 25 days or more.
- Xinhua Military: 12 days, the shorter of the two reaches measured for its one
  page, at about five items a day. This replaces "up to seven days" in "an
  MPS link publishes while its explanation is held" below.
- China Military Online stays at seven. Its volume is as low, but about 70% of
  its stored items come from a section that shows only three or four days.
- PLA Daily stays at seven. It stores about 25 items a day and up to 47, at about
  3.3 seconds a page. Thirty days would add 40 minutes or more to a run, and its
  listing limit does not reach that far.
- A window is widened once the gap is longer than the dates the source always
  reads, and then keeps those dates as a margin for late posting. Under a bound
  above seven, the dates it adds cost only the articles not yet stored. The
  ordinary dates are read again as on any day. Nothing stored is analyzed again.
- An article that fails on the day its section returns is owed back to the start
  of that section's outage, so the next run asks for it again. This holds for
  every source with a catch-up.
- One dead article page does not fail a run. If such a widened window leaves
  nothing else to read, the run reads up to three stored articles: if one gives
  text, the source works and the dead page is named. If two or more articles of the
  ordinary dates were requested and none could be read, the run failed.
- A section page with no dated item counts as unread. If at least one section
  was read, a run with nothing to collect is not a failure.
- The stored result names a listing that ends inside a widened window, and one
  that was unread for longer than the bound. PLA Daily only logs the first case.
  While an article is also owed, the first case names only a listing that some
  run marked unread, so after an outage of the whole site it can go unnamed.
- A source whose every run failed, or that left the same listing page unread, on
  three daily runs in a row is `UNHEALTHY` in the gate and the weekend report.
  The alert prints the source names. Coverage says "Partly read", also when one
  listed article could not be read.

**Limits.** After 30 days a dead section no longer widens the window. It stays
reported. If it returns later, the ordinary run takes the last seven dates and
`pipeline.py --source mod_china --lookback-days 30` can collect the rest that is
still listed. Items that have left a section page are lost. So is an item posted
under a date before an outage that was no longer than the ordinary dates, because
only a widened window has the margin for late posting. A recovery through
the Daily's dispatch form is still offered for PLA Daily only.

**Unchanged.** Page caps, the analysis cap, source-use holds, withheld items,
attempts and the retirement rules. A later retirement of any URL still holds
catch-up items dated on or before it.

**Rollback.** Remove `PRODUCTION_CATCHUP` from `MODChinaScraper` and
`PRODUCTION_CATCHUP_MAX_DAYS` from `XinhuaMilScraper`, and set the latter's
`MAX_LOOKBACK_DAYS` to 7. Set `UNREAD_RUNS` high to silence the new gate rule. No
data migration. Pinned by `tests/test_mod_china_outage_recovery.py`.

## 2026-12-20 — Engineering: an unanswered GitHub read does not stop a Vietnam run

- One failed GitHub API read stopped a Vietnam run on 6, 11, 14 and 19 December.
  `GithubRead.get` now repeats a read that got no answer, a 5xx or a rate limit
  after 5, 20 and 60 seconds, and prints why each attempt failed.
- A denial, a missing object, a redirect, or an oversized or malformed answer
  still holds at once. What must be proven before collection is unchanged.
- Pinned by `tests/test_vietnam_run_state_attestation.py`.

## 2026-12-19 — Engineering: pages separate withheld, missing and unlisted

- The records guide counts withheld titles and texts by the Record page's rule.
  Only a capture with no text is called a defect.
- Vietnam pages and Coverage say that a release the relevance check screens out
  is not listed. No count: the public data holds only single runs' numbers.
- The Korea desk and Coverage say when the last Korean text was added, from the
  release index, once that is more than three days before the latest daily run.
- The Korea desk names every reason a published Korean text makes no article
  record, and no longer says that each such release is machine-translated.
- The Japan desk says what its shadow status means beside what it publishes. No
  right or sign-off is added.
- An address search still leaves out archive records. `core/archive_research.py`
  refuses their addresses, and the China source-use determination relies on
  that guard. The page now says how else to look.
- Each Source option in the Archive says what it holds, because one publisher's
  archive records and links can sit under two names. No stored name changed.
- Pinned by `tests/test_reader_truth.py`.

## 2026-12-19 — Engineering: the Japan desk lists its Coast Guard links

- The Japan desk lists its newest 10 Coast Guard links that have no machine
  explanation, and links the archive view that lists every Japan official link.
- **Why.** It listed five, did not say so and linked nothing further. Three new
  links on 19 December pushed three older ones off the desk. They kept their
  Record pages and archive entries. The release guard still forbids the
  unfiltered Japan archive link. Pinned by `tests/test_regional_live_site_wiring.py`.

## 2026-12-19 — Engineering: one edited Korea ministry release costs only itself

- An edit to a stored Korea ministry release no longer discards the batch. The
  stored version stays, the changed capture is held and named in the ledger.
- A release that leaves the six-day window unstored is named and requested
  again: daily until three failures, then weekly. After missed runs the listing
  looks back 30 days at most. Every release request stays within the existing
  limit for one run.
- A refusal by the publisher still fails the run and stores nothing. If it
  refuses a late release, late releases wait seven days. Then they go one a run
  while a refused one is still owed. The size limit and the rule that picks the
  original attachment did not change.
- DAPA did not change: its schedule never requests a stored release again.
- Details: `docs/engineering/KOREA_DESK_OPERATION.md`. Pinned by
  `tests/test_korea_mnd_edited_release.py`.

## 2026-12-19 — Engineering: Korea MND attachment cap raised to 10,000,000 bytes

Internal technical limit, under the standing engineering authority in
`AGENTS.md` and D6/D7. It supersedes the value in the 7 December entry, not
its rules.

- **Change.** `KoreaPolicyAdapter.ATTACHMENT_MAX_BYTES` goes from 5,000,000 to
  10,000,000 bytes and the expanded-archive limit in `hwpx_text()` from
  10,000,000 to 15,000,000.
- **Why.** newsId 156793054 (the ministry's Nuclear Consultative Group joint
  statement of 10 December) declared 8,619,677 bytes and was refused on every
  run until it left the six-day window, so IPR had no link to it.
  `audit_korea_source_fidelity` already accepts captures up to 10,000,000
  bytes. Stored MND files expand by less than 1 MB over their packed size.
- **Unchanged.** HTML, robots, DAPA, Indonesia and JCG limits; the per-release
  hold; which attachment is the original; every rights and factual check.
- **Recovery.** Releases refused under an earlier cap come back through the
  existing dated manual run of the private collector, at no model cost.

## 2026-12-19 — Engineering: a busy month of official links continues on another page

- An official-link index page lists at most 50 rows (Vietnam 25). A fuller
  month continues at `<month>-2.html`, `<month>-3.html` and so on. The month's
  own address still opens its newest rows, and the hub lists every page.
- **Why.** A month was one page with no row limit. Indonesia's December page
  held 68 links after 19 days. At about 112 it would have passed the 120,000
  byte page cap, and the cap holds the writer, so the desk would have stopped
  updating around 31 December. No page cap changed.
- Supersedes "month pages are not split" in the 26 November entry of
  `docs/desks/MIGRATION.md`. Pinned by `tests/test_official_link_index.py`.

## 2026-12-19 — Engineering: pages state what the record data shows about itself

- A stored run result for a source with its own collector is worded as what
  that collector delivered, never as what the publisher's listing offered.
  The recorded cause (stale, not confirmed, not delivered) picks the label.
- A Korean Record whose English is withheld has one processing state, taken
  from its ledger, on every page and in both search indexes.
- A link that names a count opens a list of that count. The Archive's default
  list says what it leaves out and links to everything published.
- Singapore releases use the same month index as other desks' links.
- Coverage lists every day without a recorded daily run, single days
  included, and how many releases each source holds back. It gives no reason
  where the public data has none, and no identity. It says the list is
  incomplete, because some collectors report no number.
- A result that IPR's checks held is worded as held, never as off topic. A
  fault in the separate official-link step is worded as a link fault and says
  nothing about the source's other results.
- A China record with no captured text, or on which processing has stopped, has
  its own state. Neither is "Awaiting screening". The stored columns do not
  change.
- A source with published links shows their number and dates, never zero. A
  source whose text IPR does not show is not described as showing it.
- A publisher's refusal is read from its stored run results. Only a successful
  run ends it; any other failure neither ends nor extends it. For the NSC the
  recorded refusals begin on 18 November; the 5 November date below is not in
  them.
- Korean releases without text are counted over every ministry release the desk
  links, including the one in the fixed list that is held out of the database.
- A Korean release over the translation length limit is "Too long to
  translate". It was never attempted, so it is not counted as held for QA.
- A Philippine or Indonesian link row also links the release's own Record.
  `verify_regional_source_index_readback` accepts that one extra link only when
  it names that source's Record and the page exists.
- The Archive's first search field also matches the official web address when
  the query has a dot or a slash.
- Source Trail entries carry the ids that record pages link to. The 14 issue
  pages were regenerated with `rerender_pla_watch.py --no-covers`; only those
  ids changed.
- No rights rule, hold, collector, workflow or page budget changed.
- Pinned by `tests/test_reader_truth.py`.

## 2026-12-19 — Engineering: an MPS link publishes while its explanation is held

**Fault.** Vietnam MPS releases reached the site only as finished machine
explanations. When a check held the explanation, the official link was held
with it. On 19 December 22 releases had no public trace for that reason.

**Basis.** Founder decision D3 of 10 December 2026 (below): verified, permitted
metadata and official links publish without waiting for processing, and a held
stage holds only that component. D3 covers these links, so the older per-link
human seal in `core/vietnam_official_link_admission.py` is not required for
them. No new source right is claimed. Only the identity, official URL,
publisher date, issuer and hashes cross. Titles, text, translations and held
explanations stay private.

**Rule.** A link is offered only when every recorded failure comes from a check
on finished model output (`_OUTPUT_CODES` in `core/vietnam_corpus_bridge.py`).
A source, rights or relevance hold, a suspected prompt injection, an incomplete
analysis or an unknown code gets no link. A later accepted explanation takes
the same identity and URL.

**Withheld items.** Nine identities stay out entirely: every entry in
`processing/mps_recovery.py` `RECORDS` that is not in `RELEASED`. The signer
skips them and the public reader refuses them.

**A later withhold.** Adding an identity to `RECORDS` stops its link from being
signed or admitted. If an envelope signed earlier still names it, the public
side refuses that whole Vietnam envelope for the run, and the next signing
clears it. A link that is already public is not removed automatically. Its row
in `regional_official_source_links` has to be deleted in a reviewed database
change, after the identity is in `RECORDS`.

**Rollback.** Set `SIGN_LINKS = False` in `core/vietnam_daily_handoff.py` and
let one private run sign before reverting the reader. Links already public stay.

**In the same change.** Link steps report to the Daily source row. Xinhua reads
back to its last successful collection, up to seven days. A stored row with no
body now records why; this does not recover its text. On 19 December 21 China
rows had none: ten still queued, which need a manual re-extraction, and eleven
already screened out. The link indexes said that held records cannot appear in
them. That was untrue on every desk with machine explanations, and they now say
what is listed.

## 2026-12-19 — Engineering: three collectors no longer lose items in silence

- **BIS.** A release address may end in "." or contain one ("plexon-inc.").
  A press-release card that still cannot be used is named in the receipt and
  in the run's warnings. Other teasers are still skipped.
- **China catch-up.** A page a run could not read is named in the stored
  result, and the next run reaches back to it. This lasts at most seven days
  from its first failure, for each page on its own. After that an article is
  named once as lost. A section listing that stays down is named in every
  result but no longer widens the window. The longest catch-up and the request
  limits did not change.
- **Kemhan and AFP links.** One source may hold 5,000 records instead of 300.
  The signed envelope keeps its 48 KiB limit and leaves out records that are
  already public; the public side rebuilds the packet and must match its signed
  digest.
- No hold, rights rule, attempt count, spend cap or page-size cap changed.

## 2026-12-19 — Engineering: one program publishes the site

**Fault.** Fourteen workflows wrote `gh-pages`. Ten of them published only
one desk's pages, so an admitted item reached its desk page but not its
Record, the Archive, the search index or the sitemap until the next Daily. On
19 December three admitted Kemhan items (`source-1683de1d18a1684e830048a6`,
`source-995e070a4d90416c472e613f`, `source-e5ad51dbcd8ab78eb4e6b98c`) were
linked from the Indonesia desk while their Records returned 404. Since Records
launched on 14 December, 29 earlier items had waited the same way, for about 5
to 27.5 hours. "Output-only" deploys repeated the gap, because committed
`output/` carried it too. A run that committed to main and then failed before
Pages waited for a later run to repair it.

**Decision** (engineering delegation of 10 December; the founder's recovery
assignment of 19 December). `scripts/publish_site.py` is the only writer of
`gh-pages`. Every other workflow commits to main and stops. `publish_site.yml`
runs the script when a row writer completes, every three hours, and by hand;
Daily runs the same script before its success marker. Behaviour and limits:
`docs/ARCHITECTURE_AND_PUBLISHING.md` §4.

**Alternatives rejected.** Adding the missing pages to each desk writer keeps
ten copies of one rule. Extending the overlay in PR #1068 keeps two site
states to reconcile.

**Retired.** `deploy_output_only.yml`,
`country_research_render_only_release.yml`,
`us_pacom_pages_file_only_release.yml`, `china_retirement_postdaily_audit.yml`,
`us_bis_deployed_metadata_readback.yml`, `korea_english_deployed_readback.yml`,
`korea_original_deployed_readback.yml`, Daily's separate Vietnam and Japan
readbacks, and the scripts only they used. The publisher runs the same desk
checks on the full render before publishing and reads the live bytes back
after. Admission, source, rights and factual checks are unchanged.

**Consequence.** A merge to main that changes a page goes live within about
three hours instead of at the next Daily.

## 2026-12-19 — Engineering: a desk's reader state comes from what it has published

One registry `status` had been read as three facts: whether originals enter the
article corpus, whether a publisher refuses collection, and what a reader can
open. Home therefore listed Japan, the Philippines, Indonesia and the United
States under "No public records yet" while their pages linked published Records,
and U.S. Pacific Command's refusal was printed as the state of the whole U.S.
desk.

- `status` keeps one meaning: corpus admission. It promotes no source.
- `source_restrictions` in `desks/registry.json` records a refusal or pause
  against the publisher it belongs to. U.S. Pacific Command stays blocked and
  DVIDS stays paused; the U.S. desk's own status moves from `access_blocked` to
  `shadow`, the status of the other desks without an article corpus.
- What a desk has published is counted from the Archive index
  (`core/desk_availability.py`), kind by kind. Official links, licensed
  originals and machine explanations are never added to archive-record totals.
- The Philippines' `public_status_label` is removed; the computed state says it.

No collection, admission, rights, spending or factual-check rule changed.

## 2026-12-14 — Owner: compact Brief photo captions; issue-number navigation and catalogue

Benjamin Yang directed, on 14 December 2026, a permanent simplification of
Brief cover captions and attribution across the Briefs collection (#1224),
preserving "required image credits, rights notices, and factual context", and
navigation by issue number. A later instruction the same day, before #1224
merged, replaced "Retain reporting-date chronology in the catalogue" with:
"sort the All Briefs catalogue by descending published issue number. No. 29
should appear above No. 28. Display publication dates as the primary dates,
where verified, while retaining reporting periods separately. Preserve the
Archive's independent research chronology."

**Captions.** One macro, `compact_caption` in
`site/preview/templates/_catalogue_credit.html`, serves opened Brief covers,
the Analysis lead and catalogue cards. A long caption on a context photograph
shows "Context photo (not the reported event)" and the recorded image
description; the complete approved caption and date note stay one click away
in a native disclosure. Event and unclassified captions and their dates stay
visible verbatim. Creator, licence and source links, IPR's change note,
"Visual context, not evidence" and any required notice stay visible beside
every image. Historical issue pages keep their one-line captions in the same
smaller type. No media, manifest, admission, receipt, rights determination or
approved sidecar changed. Standing rule: `docs/DESIGN_SYSTEM.md`.

**Navigation.** `core.brief_collection.adjacent_items` and
`brief_after_issue` now link the next lower and next higher published issue
number (an unnumbered item keeps its collection-order neighbours). Numbers
absent from the published collection are skipped, so No. 14 still leads to
No. 18. Only Nos. 27-29 change: No. 28 now leads to No. 29, which has no Next
Brief. This supersedes the No. 29 release's chronological navigation (the
entry below).

**Catalogue.** `core.brief_collection.catalogue_rows` orders the Analysis
catalogue: a private review candidate first, then the highest issue number
down. Only the catalogue takes that order. `collection.rows`, `briefs/feed.xml`
and the Archive keep their reporting-period chronology (owner ruling
2026-09-30), and Latest Brief stays the item published last.

**Publication dates.** A catalogue card and the Analysis lead show
"Published" first, then the reporting period ("Covers 6 December 2026 –
12 December 2026", or "Week ending" for an earlier issue). Benjamin Yang then
set the convention: "Use America/New_York as IPR's consistent publication-date
convention. Preserve the exact UTC deployment timestamps as evidence".

- Briefs: `research/brief_publication_dates.json` holds the America/New_York
  date of the gh-pages commit that first added each live page, with that
  commit and its UTC time. Nos. 23 and 24 first deployed on the evening of
  7 November Eastern time (8 November UTC) and show 7 November.
  `scripts/record_brief_publication.py` derives the whole record from gh-pages
  history and adds each new release after deployment
  (`docs/ARCHITECTURE_AND_PUBLISHING.md` §7). Approval is not publication:
  Nos. 19 and 20 were approved on 18 and 25 October and first deployed just
  after midnight on 19 and 26 October.
- Earlier issues: the `published_date` their own sidecar records, which is
  Nos. 1 and 2 only.

No sidecar changed. The feed's `<published>` stamps (approval dates) and the
Archive's dates are unchanged.

## 2026-12-14 — Owner: Brief No. 29 credits, cover and Latest Brief designation

Benjamin Yang authorized, on 14 December 2026, publication of "Manila and
Hanoi Put Military Logistics on the Bilateral Agenda" with these decisions:
"Sole author: Dylan Tanzi. Research and analysis: Benjamin Yang. Editing:
Benjamin Yang." He approved the frozen manuscript's content, argument and four
reading sections, the four source-handling decisions in the review request,
and the existing institutional AI-assistance disclosure. He asked that
unpublished editorial exchanges and tracked changes stay confidential.

**Credits.** The byline is Dylan Tanzi (Lead Research Analyst, with the profile
published on No. 24). Benjamin Yang is credited for Editing and for Research and
analysis. The article body is unchanged from the reviewed text. Only the
attribution fields and the frozen manuscript's byline line changed, giving
fingerprint e308dd1e, manuscript d1a54816 and presentation digest c9a32553. The
review packet's credit recommendation is marked superseded.

**Cover.** "Prefer cover option A, subject to a defensible rights
determination." The cover is the Presidential Communications Office photograph
of the 1 June 2026 state visit, used as a context image. The rights basis is
RA 8293 §176.1: no copyright subsists in Philippine Government works, and the
prior-approval clause reaches only exploitation for profit. IPR's use is
not-for-profit editorial illustration with credit, and there is a U.S.
fair-use backup. Provenance rests on the Commons record and the PCO seal in the
photograph. The PCO page refused automated retrieval with a 403, and that was
not circumvented. The caption states only what the sources establish: signed
documents held, the June visit, not the December signing. The determination,
its limits and the alternatives considered are in
`docs/evidence/brief-cover-ph-vn-2026-12-14/receipt.json`.

**Latest Brief.** "The latest Brief designation should reflect actual
publication sequence. Preserve reporting-period information and historical
chronology." The collection keeps its reporting-period order (owner ruling
2026-09-30) in the Analysis catalogue, the Archive and the feed. Only the lead,
`Collection.lead` / `lead_row` via `core.brief_collection.latest_row`, now
names the item published last. Numbers are assigned on approval in
publication order, so that is the highest number; a private review candidate
still leads its own preview. The homepage check in
`scripts/validate_output.py` uses the same rule. No. 29 covers 6–12 December
and was published after No. 28 (7–13 December). No. 29 therefore leads as
Latest Brief, and No. 28 stays above it in the chronological list.

## 2026-12-14 — Owner: source-linked Brief reporting periods may end on any date

Benjamin Yang directed, on 14 December 2026: "Implement the approved
reporting-period reform, allowing source-linked Briefs to cover completed
periods ending on any date. Preserve historical compatibility and factual,
chronological, and editorial safeguards."

Implementation (`core/brief_source_linked.py`): a source-linked Brief's
`week_start`–`week_ending` must still span exactly seven consecutive days,
so every "Week ending" label and catalogue date stays literally true, but the
last day no longer has to be a Saturday. Unchanged safeguards: in-window
sources must fall inside the period and background sources before it; human
review and the policy ruling must be dated on or after the last day, and on
or before approval, so only a completed period can be released; exact-version
fingerprints still bind both. Every published source-linked Brief (all
Sunday–Saturday) still validates. Corpus-derived Briefs
(`brief_contract.validate_readiness`), the Saturday–Sunday editorial cycle,
and the weekly automation keep their Sunday-through-Saturday rule. Numbering
is unaffected (dates play no part), and the collection still sorts newest
period first, so periods ending mid-week can place a lower-numbered Brief
above a higher-numbered one.

Brief No. 28 (Viettel; week ending Sunday 13 December) was released the same
day under this rule: #1222 merged at `7605699075` after exact-head CI passed;
the output-only deploy and Pages build succeeded and the article and its
discovery surfaces read back byte-identical to the merged output. See
`docs/evidence/brief-no28-release-2026-12-14/RELEASE_RECEIPT.md`.

## 2026-12-14 — Owner: Kendari Record correction

Benjamin Yang approved one correction, for one Record only:
`record/source-ccf043a7dc8be4b09cc6c91a.html`, Kemhan identity
`kemhan:/2026/11/25/wamenhan-jenderal-tni-richard-bahas-pemanfaatan-lahan-lanud-haluoleo-kendari-untuk-mendukung-penguatan-pertahanan.html`.
The released machine explanation said Kemhan and TNI "are working to
formulate" a land-use plan. The release says only that further coordination
is hoped ("diharapkan") to enable one. That is a status overstatement.

Published explanation (66 words): "Indonesia's Ministry of Defense (Kemhan)
reported that Deputy Defense Minister Richard T.H. Tampubolon chaired a
meeting on November 24, 2026, concerning the proposed use of land at
Haluoleo Air Base in Kendari for strategic defense purposes. The discussion
addressed the land's status and legality. The ministry expressed hope that
further coordination with relevant government bodies and other parties
would enable formulation of a comprehensive land-use plan." The owner
approved adding "(Kemhan)" so the text meets Kemhan's existing attribution
check. Notice: "An earlier machine explanation described formulation of the
land-use plan as ongoing work. The official release expressed hope that
further coordination would enable its formulation. The explanation has been
corrected against the original source."

Verification: every clause was checked against the retained capture
(private commit `1330ac6f`, capture SHA-256 `5b41fcaf…868`): the meeting,
the date (Tuesday 24 November 2026), the status and legality discussion, and
the hope of coordination with ministries, agencies and related parties. No
material discrepancy remains. The official page still answered HTTP 200 on
14 December.

Source use: the owner authorized this human-approved, AI-assisted
correction under the existing 27 October Kemhan restrictions. Those
restrictions cover a short, independently worded factual explanation,
precisely attributed to Kemhan, of at most 90 words, with the canonical
link, the source date, the version binding and a truthful processing
disclosure. Quotations, translations, originals, media, human Briefs and
editorial analysis remain excluded. The corrected text passes the same
public-output contract as machine text (`validate_output`, including
Kemhan's attribution check). The basis is unchanged: the factual-reporting
analysis in `docs/engineering/INDONESIA_SHARED_DAILY_2026-10-27.md`. The
AI assistance ran in the owner's Claude Code session. That session's account
terms were not checked against the 27 October acceptance of commercial API
handling. This is recorded as a limitation, not a publication condition.

Mechanism: `config/record_corrections.json`, read by
`core/record_corrections.py`. The entry is pinned to the Record's signed
row (evidence, quality and policy hashes) and to the SHA-256 of the
superseded summary. The signed row, the private envelope, the policy binding
and the URL are unchanged. The superseded text stays in that history and is
not republished. If any pin drifts, the Record falls back to its metadata
page at the same URL. No source-family rebind, paid processing or separate
pipeline. The page labels the explanation as corrected by IPR's editor,
AI-assisted and human-approved, and shows the dated notice.

## 2026-12-10 — Founder: campaign close-out (artifact custody, make-up runs, deferred retries)

The founder made four decisions in chat on 10 December 2026, at the close of
the D1–D7 campaign.

1. **Public Indonesia artifacts deleted after preservation.** The founder
   authorized deleting exactly the 57 Indonesia Actions artifacts held in the
   public repository, provided their IDs and the integrity of their private
   copies were verified first.
   - **Private copies:** all 57 are in `ipr-source-evidence-private`, branch
     `archive/indonesia-actions-zips-20261210`, commit `523b67a9b7`, with
     manifests and `SHA256SUMS`. That branch also holds the 30 Kemhan and
     Indonesia artifacts from the private repository.
   - **Checks before deletion:** a fresh clone matched all 57 checksums, and
     the IDs, names and sizes matched the archived manifest.
   - **Deletion:** after those checks the 57 artifacts were deleted. Each now
     returns 404, and no Indonesia or Kemhan artifact remains in the public
     repository.
   - **Not deleted:** workflow runs and their logs, private copies, manifests
     and checksums.
2. **Make-up Daily runs.** A manual Daily counts toward the baseline when it
   demonstrably replaces a missed scheduled run without duplicating that run's
   allowance. Any other manual run counts against incremental spending
   (`extra_unscheduled_runs`).
3. **Paid retries deferred.** Additional paid retries for Kemhan and USCC are
   deferred. The standing operating authority is unchanged.
4. **Future scheduled verification is routine.** It is left to ordinary
   operations, including the first full Daily on the campaign's code.

## 2026-12-10 — Founder: radical simplification and operational delivery (decisions D1–D7)

The founder approved seven decisions individually on 10 December 2026, in the
directive "Radical Simplification and Operational Delivery". Within their
stated scope they supersede earlier internal requirements that conflict.
They change internal engineering and editorial-process requirements. They do
not create source rights, raise spending authority, or relax a factual check.

- **D1 — Desk certification abolished.** The six-gate certification, the
  qualification exercises, readiness matrices, historical launch requirements
  and the minimum-family operational program no longer apply. A desk is
  described by its actual coverage, public components, source health,
  freshness and disclosed limitations. The substantive obligations those gates
  restated (authentic collection, provenance, source use, factual accuracy,
  production integrity, reliability) still bind, but not as a separate
  certification exercise. No replacement certification, readiness score or
  launch clock is to be created.
- **D2 — One verified fact is enough.** One accurate, useful, independently
  verified substantive claim is sufficient for an original-backed Record. The
  two-distinct-passing-claims requirement and fixed structural-completeness or
  minimum-output conditions are removed. Every per-claim check (numbers,
  dates, names, attribution, negation, action status, slot spans, the excerpt
  rule and source-version binding) stays at least as strict. Unsupported
  claims stay prohibited. The 8 December entry's "target is two" is superseded;
  its rejection of relaxing the action-word rule stands.
- **D3 — Metadata first.** Verified, permitted source metadata and official
  links publish without waiting for successful AI processing. A later verified
  component enriches the same logical Record, keeping its identity and URL. A
  failed processing stage ordinarily holds only that component. Metadata-only,
  machine-generated and human-controlled material stay distinguishable, and no
  prohibited field is exposed. The earlier rule "a metadata-only link is not an
  original-backed Record" remains true as a description; it is no longer a
  reason to withhold permitted metadata.
- **D4 — Korea machine English publishes unattended.** Eligible machine English
  translations and factual explanations of Korea MND originals may publish
  unattended after source-grounded QA. The routine founder or editor review
  imposed only because the output is English is removed. Previously generated
  outputs may be reused where rights, provenance and verification permit.
  Machine output is labelled as such; genuinely human-reviewed output keeps its
  attribution. Item-level KOGL conditions, source-version binding, extraction
  integrity, provider terms and withheld material are unchanged. D4 grants no
  new rights for PDF-derived inputs, DAPA components or attachments.
- **D5 — The sixteen families are a nonbinding roadmap.** Neither sixteen-family
  completion nor one substantive family per desk is an engineering completion
  milestone. The eight public desk identities and existing coverage stay.
  Further source work is prioritized by reader value, feasibility, lawful use
  and maintenance burden; a restricted or low-value source may remain a
  disclosed limitation. Activation outside the designated families still
  needs separate authorization.
- **D6 — Aggressive retirement.** Obsolete or redundant engineering assets may
  be retired through ordinary reviewed Git changes: workflows, watchdogs, pilot
  and rollout machinery, unused scripts, superseded paths, tests that enforce
  obsolete internal requirements, redundant registries and documents,
  artificial technical ceilings and unnecessary approval mechanisms. Source
  evidence, custody, attempt and spending history, canonical editorial
  artifacts, publication history and stable citations are preserved. No
  history rewrite, force-push or evidence deletion.
- **D7 — Blanket internal simplification authority.** The engineering agent may
  revise, consolidate, replace or retire internal engineering restrictions
  (architecture, implementation, internal limits, scheduling, queues,
  workflows, CI contracts, validation implementations, engineering governance)
  without further routine approval. The 1 and 5 December delegations remain in
  force where compatible. Still reserved: new source rights, spending beyond
  the 5 December aggregates, bypassing access controls, removing substantive
  factual protection, reversing withheld content, changing human editorial
  publication authority, destructive evidence operations and external
  commitments.

**Governance reconciled in the same change:** `AGENTS.md`, `CLAUDE.md`,
`docs/desks/README.md` and `docs/desks/EIGHT_DESK_OPERATIONAL_COMPLETION_PLAN.md`
(now marked historical), with the private repository's instructions in its
companion PR. Implementation lands in separate PRs, each recorded there.

## 2026-12-08 — Founder: candidate counts not enforced; claim-grounding change assessed and rejected; USCC v6 retained

The founder's bounded operational-completion brief of 8 December 2026 decided three things.

- **Candidate counts are not enforced.** Prompts may keep asking for extra
  candidates, but a reading with fewer candidates is accepted when its claims
  meet the substantive contract. The target is two genuinely supported,
  complementary claims. `select()` / `parse_claims` already accept 2–5 claims,
  so nothing changes in code.
- **Claim-grounding improvement was authorized, bounded, and is not adopted.**
  - **Hypothesis.** The action-word rule in `processing/claim_grounding.py`
    (`verify_claim`, the exact action-word match after the negation check)
    falsely rejects inflected paraphrases. The case was MINDEF `6dec26-nr` C2:
    the action is "took the opportunity to visit" and the sentence says
    "visited".
  - **Expected improvement.** Supported claims would be admitted and Records
    released, with no new unsupported acceptance.
  - **Falsifying evidence, obtained.** The rule was removed entirely, which
    is an upper bound on any normalization, and all 10 stored claims were
    replayed from runs 47950096270 (MINDEF, 3 readings) and 47956640174
    (USCC, 1 reading). Exactly one claim changed: `6dec26-nr` C2. It then
    failed `daily_original_excerpt_prohibited`, because the sentence copies
    "Peace Carvin II Detachment at Luke Air Force Base, Arizona on 4 December"
    (13 consecutive source words). The excerpt check runs last, so the
    stored hold never recorded it. No stored reading would be admitted, and
    no Record released, under any relaxation of this rule.
  - **Delivery impact.** The current MINDEF queue holds come chiefly from
    copied excerpts, then unsupported quantities or dates, names, slot spans
    and cross-passage relations. The action-word rule accounts for one claim,
    and that claim is masked.
  - **Decision.** Keep the baseline. Morphological normalization, a prompt-only
    MINDEF revision and any looser alternative were not implemented. With zero
    authentic payoff, relaxing a guard (the rule also keeps an infinitive
    "to visit" from licensing a past-tense "visited") is not justified.
  - **Evidence not generated.** The independent adversarial evaluation (Agent
    B) and the implementation (Agent A) were not run, because the candidate
    failed its delivery precondition on authentic replay.
  - **Reopen** if a future stored reading fails *only* at this rule, with
    every other check passing.
- **USCC `us-uscc-analysis-v6` is retained** (#1199, #1200). No further USCC
  prompt revision before `departs` attempt 6 is read. The v6 prompt already
  tells the model to repeat an action-span word exactly, which is the
  prompt-only correction for this failure class.

Attempt ceilings, cumulative history, rights limits, the excerpt rule and
spending controls are unchanged. Nothing was spent.

## 2026-12-08 — Founder: USCC `us-uscc-analysis-v6` prompt and grant re-point approved

The founder approved this in chat on 8 December 2026, answering "Do you
approve the USCC v6 prompt and the grant re-point before `departs` spends
attempt 6?" with "Yes".

- **Prompt.** The USCC claims prompt moves to
  `us-uscc-relevance-v1+us-uscc-analysis-v6`. It keeps every v5 rule,
  including exactly four candidates, and adds three:
  - the sentence repeats at least one action-span word exactly;
  - the model never invents short names or abbreviations;
  - every span, short_names included, appears verbatim in the cited passage.
- **Why.** The only v5 reading for the "returns" release (run 47956640174)
  gave two claims. Both listed "USCC delegation" as a short_names span, which
  the passage never writes (`daily_slot_span_unverified`). With that span
  removed, C2 passes and C1 copies too many source words
  (`daily_original_excerpt_prohibited`). These outcomes come from replaying
  the unchanged verifier on the stored reading.
- **Grants.** The two 5 December (D2/R1) attempt grants in
  `config/daily_attempt_grants.json` are re-pointed from `...-analysis-v5`
  to `...-analysis-v6`. A second `repointed` history entry is appended and
  the 7 December entry is kept.
- **Unchanged:** the ceiling (7), the extra attempts (2), the 2026-12-05
  decision, the stored attempt counts (`departs` 5, `returns` paused at 7),
  the spend history, the verifier (`processing/claim_grounding.py`,
  `ipr-claims-v2`) and the 12-word excerpt rule. Versions v1 to v5 stay
  admissible.
- **Effect.** `departs` keeps two remaining attempts, which now run on v6.
  `returns` stays paused at its ceiling. This approval resets no attempts.

## 2026-12-07 — Founder: Korea original-text ceiling removed; MND PDF originals approved; USCC grant transfer confirmed

The founder's 7 December decision, given in chat on 7 December 2026, states
three rulings. They are recorded here as given; the implementation of ruling 1
is in the same PR as this entry.

**1. Korea original-text publication ceiling: removed.**

- The cumulative 50-original ceiling (`MAX_PUBLISHED` in
  `scripts/admit_korea_standing_original_texts.py`) was a historical rollout
  restriction. It was not a substantive research or source-rights
  requirement, and it is removed. The `KOREA_ORIGINAL_ROSTER_CAP_REACHED`
  receipt and its `roster_cap_waiting` field (#1188) go with it.
- **Retained unchanged:** the four-per-run limit (`MAX_NEW_PER_RUN = 4`),
  source eligibility checks, exact-version verification, item-specific rights
  checks (the article-local KOGL Type 1 text-only mark, current-terms replay
  and the exception screen), and every publication safeguard. Per-item holds
  are unchanged.
- **Index and page-size limits must not become another permanent corpus
  ceiling;** when growth requires it, the existing Archive and pagination
  mechanisms are used, and no unnecessary redesign is undertaken now.
  *Implementation (this PR):* the same historical 50 also capped the
  owner-dispatched release path (`scripts/admit_korea_original_text.py`,
  `korea_public_original_roster_full`, and
  `scripts/verify_korea_original_publication.py`, `MAX_LIVE_ORIGINALS = 50`)
  and the standing workflow's no-op parity witness
  (`scripts/verify_korea_standing_noop_parity.py`, `MAX_ROWS = 50`); all
  three are removed too. Every writer and the owner-release verifier now share
  one bound, `core/korea_published_originals.index_fits`: the
  registry-format limits that `read_release_index` already enforces
  (250,000 bytes, 1,000 records), checked before any write. If the next
  standing admission would breach them, the run admits nothing
  more and writes nothing beyond what fits; the receipt reports
  `index_capacity_waiting` and the run log carries a warning annotation. When
  nothing fits, the status is `KOREA_ORIGINAL_INDEX_CAPACITY_HOLD` and the
  script exits non-zero so the scheduled run fails visibly. That status means "use the
  existing Archive and pagination mechanisms". It does not mean the corpus is
  full. The 160 KB desk-page gate is also unchanged. No desk-page or index
  redesign was undertaken. Pagination is expected to be needed soon:
  `korea.html` lists every published original, and on 7 December it measured 136,896 of its 160,000
  HTML+CSS bytes with 50 originals (about 590 bytes each), so the page gate
  will hold the publication run after roughly 39 more originals.

**2. Korea MND PDF acquisition and extraction: approved as a narrow
extension of the existing MND original-text program.**

- **(A)** When a release has no HWPX, its single official MND release PDF
  (the `[국방부 보도자료]` attachment) may be retained in private custody.
- **(B)** Where an HWPX original is unavailable, accurately extracted PDF text
  may satisfy the original-text evidence requirement (condition 2 of
  `docs/engineering/KOREA_STANDING_ORIGINAL_TEXT_PRODUCTION_2026-10-15.md`).
- **Conditions.** The applicable legal basis and publisher terms must be
  verified, which means the existing item-level KOGL Type 1 mark check and
  current-terms replay still run for every item. Item-level KOGL
  qualification, exact source-version binding, extraction integrity,
  attribution, third-party and privacy exclusions, and all existing factual
  safeguards are preserved. Incomplete or unreliable extraction is held.
- **Not approved.** No public redistribution of PDF binaries, images, ZIPs or
  other excluded components. The approval does not expand external-model
  processing or English-publication authority. The Korea English handoff must
  not start consuming PDF-derived originals unless it already would under the
  unchanged rules; where that is uncertain, PDF-derived rows are excluded
  from it.
- **Recovery.** The three identified PDF-only releases (newsId 156792298,
  156791981 and 156791788) are to be recovered through the existing
  authorized collection mechanism, the private collector dispatched with an
  explicit `target_date`.
  *Engineering note (not part of the ruling):* the documented explicit-date
  recovery window is publication date plus six days
  (`docs/engineering/KOREA_DESK_OPERATION.md`, MND attachment size hold), so
  the implementation PR should confirm the three dates are still recoverable.
  This entry does not claim that they are.
- **Reuse.** Extraction reuses the shared PDF infrastructure
  (`processing/pdf_text.py`, pypdf). No new extractor.
- **Status.** Recorded here only. The implementation follows in a separate
  engineering PR. Until that PR merges, the standing writer still requires
  HWPX.

**3. USCC: v4-to-v5 grant transfer confirmed.**

- The founder confirms that the two 5 December (D2/R1) attempt grants in
  `config/daily_attempt_grants.json` were transferred from
  `us-uscc-relevance-v1+us-uscc-analysis-v4` to `...-analysis-v5`. #1193 made
  that change under standing engineering authority and recorded it in the
  grants' `repointed` entries. The config is not edited again.
- **Unchanged:** the seven-attempt ceiling, the existing cumulative attempt
  counts, the expenditure history, and the 12-word excerpt restriction
  (`processing/daily_intake.check_no_excerpt`, `daily_original_excerpt_prohibited`).

**Correction.** #1188 added a line to `docs/engineering/KOREA_DESK_OPERATION.md`
saying that raising the 50-original ceiling was "the owner's decision, not
engineering's". That overstated its basis: the ceiling was a rollout
restriction, not an owner-reserved rights limit. The line is corrected in the
same PR as this entry.

## 2026-12-07 — Engineering: Korea MND HWPX attachment cap raised to 5,000,000 bytes

Internal technical limit, under the standing engineering authority in
`AGENTS.md` (1 and 5 December). It supersedes "Not decided or done: any change
to the cap" in the 16 November entry, for the cap only.

- **Change.** MND HWPX attachment requests only
  (`KoreaPolicyAdapter.ATTACHMENT_MAX_BYTES = 5_000_000`, used when
  `binary=True`). Robots, listing and release-page HTML, and the DAPA,
  Indonesia and JCG adapters, keep the shared 2,000,000-byte `MAX_BYTES`.
  DAPA sets its own value explicitly so it does not inherit the MND cap.
- **Why this value.** Every size refusal observed on the MND desk was an
  ordinary HTTP 200 `application/x-download` HWPX response: newsId 156788921
  (3,907,779 bytes), 156789190 (3,480,632), 156791068 (3,924,648), 156790641
  (3,290,935) and 156791795 (3,464,124). 5,000,000 is about 27% above the
  largest. The stored MND HWPX captures expand at most about 1.15x above
  1 MB, so the unchanged 10,000,000-byte expanded limit in `hwpx_text()`
  still applies with margin. That expansion figure is measured on stored
  captures, not on the refused files.
- **Unchanged.** The per-release hold rule, its scope and the rule that a run
  with holds and nothing new to store is recorded as failed. No ledger entry,
  attempt or clock is reset; refused releases already outside the scheduled
  six-day window are collected only by a separately authorized dispatch with
  a target date.

## 2026-12-06 — Brief "The Agreements Behind a New Indo-Pacific Trilateral": credits, context cover and source access

Benjamin Yang approved the reconciled manuscript (SHA-256
`57e500545c5e897ef8a7251407f6d290c1e71f01062562cc016a5f71b9083b0c`, recovered
from the Google Doc review tab) and authorized publication on 6 December 2026,
subject to the mandatory release requirements. The instruction was given in the
release session; the Brief's own receipts bind review and ruling to the exact
version.

- **Credits.** Authors Benjamin Yang and Dylan Tanzi (co-author);
  Peter Nguyen credited for research and analysis. This supersedes an earlier
  instruction in the same session.
- **Cover.** Use DVIDS image 8326462 (VIRIN 240407-N-XF387-1038) with the
  standard Brief gradient on the article and catalogue. It shows the
  Australia–Japan–Philippines–United States Maritime Cooperative Activity in
  the South China Sea on April 7, 2024: a context image that does not depict
  the December 2026 meeting. The page marks the photograph public domain; the
  photographer credit and DVIDS non-endorsement notice are preserved.
  [Cover receipt](docs/evidence/brief-cover-no27-2026-12-06/receipt.json)
  While the Brief is an unnumbered draft the grant is staged on the article
  only; the catalogue surface and its admission are added when the Brief is
  approved and numbered.
- **Source access.** For publishers that refuse identified automated
  retrieval (mod.go.jp, mofa.go.jp, minister.defence.gov.au, dfat.gov.au), link
  to the publisher page, record an honest verification note, and use
  independently accessible corroboration. Do not rely on improperly retrieved
  copies or route around the access controls. The disclosure that the original
  research read some of these pages in a browser on 5 December is preserved.
- **Founder approval of the final review request (6 December).** Benjamin
  Yang approved every recommendation in
  [the review request](docs/evidence/brief-no27-review-2026-12-06/REVIEW_REQUEST.md):
  - the source-handling approach (§2), recorded as the Brief's `policy_ruling`
    against editorial fingerprint `9af7ded3…`;
  - the presentation (§3): the "Introduction" heading, the cover, the No. 25
    link to the published reader page, the "Research and analysis" credit, and
    the LinkedIn companion copy. These are recorded as the presentation
    approval against fingerprint `b009607e…`.

  His approval rests on the review packet and its 1280 px and 375 px
  screenshots. In his words, it is not to be represented as independent source
  inspection that he did not perform. The request's factual items (§4 A–F)
  all defaulted to no change, so no factual corrections were made.

  The Brief's `editorial_review` is therefore still unrecorded. The release
  gate requires a named human's own reading of the 13 access-limited pages;
  the agent's source comparison is preparation only (precedent: 2026-10-25).
  The Brief stays an unnumbered draft until that review is recorded. If the
  reviewer finds a sentence unsupported, the founder's instruction is to
  correct it through permitted evidence or remove it.
- **Founder-authorized factual corrections (6 December, second
  instruction).** Benjamin Yang directed that the corrections be made before
  the human review rather than left at "no change". This supersedes the
  statement above that no factual corrections were made.
  - Removed: the Japan–New Zealand ACSA date sentence and its MOFA reference
    (s14). The only accessible support was a reposted MOFA notice and a
    business-press report, not independent substantiation.
  - Removed: Koizumi's "consulted on numerous occasions" remark. No
    accessible account corroborates it.
  - Narrowed: "Central to the discussion" now reads "Japan's readout named two
    agreements … among the frameworks …". This matches the readout's quoted
    "frameworks and initiatives such as" (Anadolu) and the "building on"
    wording of DND/PNA.
  - Adjusted to match that narrowing: the wording of ¶7, ¶8, and ¶9.
  - Moved: the SOVFA "since 2012" citation, from the unreadable DFAT country
    brief (s8, removed) to PNA (s9), which states the agreement "entered into
    force in 2012".
  - LinkedIn: no longer claims access and logistics agreements "across all
    three bilateral relationships"; it now names only the two RAAs the
    readouts cited and the separate Australia–Philippines agreement.
  - Style: the Oxford comma is applied throughout IPR-authored text,
    including the cover caption; verbatim source titles are unchanged.

  The Brief now has 15 references. The founder stated that his policy,
  presentation, credit, and publication approvals remain valid within this
  scope, so `policy_ruling` and the presentation approval were rebound,
  each with a note recording that basis:
  - editorial fingerprint `7992e0d7…`;
  - presentation fingerprint `790efa3f…`.

  One [consolidated source-review request](docs/evidence/brief-no27-review-2026-12-06/REVIEW_REQUEST.md)
  replaces the earlier one. It lists the 11 access-limited pages, with each
  one's citing sentences, points to confirm, and links to accessible
  corroboration. `editorial_review` remains the sole release blocker, and
  PR #1175 stays open until it is recorded.

  Research note: Firecrawl credits ran out during the corroboration pass,
  which then fell back to direct fetches by the identified client. An audit
  of that pass's transcripts found no request to mod.go.jp, mofa.go.jp,
  minister.defence.gov.au, or dfat.gov.au after the recorded refusals.
- **Founder editorial review and publication approval (6 December).**
  Benjamin Yang replied to the consolidated request: "I have personally
  reviewed the source materials and approve the corrected Brief". His reply
  names editorial fingerprint `7992e0d7…` and presentation fingerprint
  `790efa3f…`, requests no further corrections and confirms his earlier
  approvals. His words are recorded as the Brief's `editorial_review`. The
  Brief is approved as No. 27, and the DVIDS 8326462 cover is admitted to the
  catalogue card.

  The production render then refused the release with
  `cited_source_metadata_conflict`. No. 27's s11 and the published No. 22's
  s1 cite the same MOD joint press statement with a different issuer and a
  hyphen where No. 22 has an en dash in the title. No other reference
  overlaps differ. Aligning s11 to the published record changes both
  fingerprints. The human review is bound to `7992e0d7…`, so it is not
  rebound without the reviewer's own confirmation of the new values.

  s11 was aligned to No. 22's values ("Japan Ministry of Defense";
  "Japan–Philippines Defense Ministerial Joint Press Statement", en dash).
  Prose, citations, and URL are unchanged. Asked to confirm that his review
  applies to the aligned version, editorial `33880d3b…` and presentation
  `01bc57d6…`, the founder replied "Confirmed". The review, policy ruling,
  presentation approval, and publication approval are rebound to those
  fingerprints, each citing that reply.

  Released the same day. #1175 merged at `9cb454a09a` after exact-head CI
  passed. The output-only deploy and the Pages build succeeded, and the live
  article and its discovery surfaces read back byte-identical to the merged
  output. See `docs/evidence/brief-no27-review-2026-12-06/RELEASE_RECEIPT.md`.

## 2026-12-05 — Founder: 5 December directive — approvals, spending, retries and staged activation

**Authority.** The founder's 5 December 2026 directive, answering the
consolidated packet in #673. It stands until the founder withdraws it.

**Approved.**
- **D1, Vietnam MPS (#1130).** Release `mps-vi:1791803388`, `1791881212` and
  `1791960707` after a final source-to-claim reconciliation, merged at its
  reviewed head outside a Vietnam collection run.
  *Outcome:* the reconciliation passed only `mps-vi:1791960707`, so #1130
  releases that identity alone. `1791803388` (unsupported claims in its title
  and summary) and `1791881212` (an unsupported claim in its stored relevance
  reasoning) stay held.
- **D2, USCC R1–R3.** R1: two further attempts each for the 18 July `departs`
  and 25 July `returns` identities after the USCC prompt repair merges, with the
  5-of-5 history kept. R2: an exact trailing `###` paragraph is excluded
  boilerplate, and a release without a social-label paragraph is accepted.
  R3: narrative paragraphs linking to USCC reports are processed with anchors
  removed and text kept; the reports stay excluded and claims must be grounded
  in the release text.
- **D3, Korea DAPA, all three stages,** including secure provisioning of
  `DAILY_KR_POLICY_DAPA_RELEASES_KEY`. Each stage is subject to verifying the
  provider's actual terms, the established source-use rights (7 November
  option A) and a successful review of the private stage-1 output.
- **D6.** One bounded, robots-compliant PLA Daily listing-pagination probe on
  81.cn, then pagination in catch-up if the pages exist.
- **D7.** The #1135 body withholding extends to `mod_china`, `pla_daily` and
  `xinhua_mil` rows stored before 2 December.
- **D4** (Korea MND English drafts) is prepared for the founder's human
  review. **D5** (Japan MOD human-attested terms capture and MSIP allowlist)
  is deferred.

**Spending authority.** Two aggregate ceilings, in addition to the existing
per-run limits: **$25 one-time** for recovery, processing, backlog and
qualification, and **$25 a month** recurring above the existing baseline.
They are ceilings, not targets. The **baseline** is the scheduled runs of the
families active on 4 December at their configured per-run ceilings; work inside
it (for example USCC R3 releases, or more MINDEF records per run within $0.35)
costs nothing against the aggregates. One-time money pays for extra dispatched
runs for recovery, backlog and qualification. Monthly money pays for newly
activated lanes and for extra runs outside the schedule; a per-run cap raised
above its 4 December value counts the difference here. Engineering may revise
the allocation and per-run limits by reviewed PR within the aggregates. The
configured per-run caps (`max_estimated_cost_usd_per_run`, VPCP's run/day/month
caps) and the private cost receipts remain the enforcement; no code yet sums
the aggregates, so they are reconciled from per-run receipts.
*Implementation:* `config/spend_aggregates.json` now records this table and the
baseline, and `processing/spend_aggregates.py` refuses a paid shared Daily run,
before any model call, when its row or aggregate cannot cover the run's per-run
cap. It records each such run in an append-only private ledger, and
`scripts/spend_aggregate_report.py` reports spend read-only. Vietnam MPS/VPCP and
dispatched public `daily_update` runs are reported, not ledger-enforced.

| Use | One-time | Monthly | Basis |
|---|---|---|---|
| USCC R1 | $1.40 | $0 | 4 extra runs × $0.35 |
| Singapore MINDEF backlog drain | $4.90 | $0 | 14 extra runs × $0.35 |
| Korea DAPA (stage 1; 6 preserved items) | $2.45 | $10.50 | 7 extra runs × $0.35; new lane, 30 runs × $0.35 |
| Vietnam MPS/VPCP recovery | $3.00 | $0 | 6 extra runs × $0.50 (VPCP run cap) |
| Japan JCG repaired holds | $1.40 | $0 | 4 extra runs × $0.35 |
| AFP, Kemhan, NSC repaired holds | $2.80 | $0 | 8 extra runs × $0.35 |
| Global Times | $0 | $0 | collection repair; no new paid lane |
| Extra unscheduled runs, any active family | — | $7.00 | 20 runs × $0.35 |
| Unallocated reserve | $9.05 | $7.50 | |
| **Total** | **$25.00** | **$25.00** | |

**Retry authority.** After a material repair, each affected version may
receive up to **two attempts beyond its ceiling**. Engineering reads "material
repair" as a merged code, prompt, rule or evidence change that addresses the
recorded hold. Further retries need a
substantive diagnosis of why the repaired attempts held. Attempt, hold and
cost history is preserved; nothing is reset.

**Advance staged activation.** Engineering may advance staged activation
(private processing, then public explanation, then unattended release) for
all sixteen designated families, without a further per-stage founder
decision, where:
1. the applicable source-specific rights determination explicitly permits
   the intended use;
2. actual publisher restrictions and access controls are respected;
3. applicable model-provider terms and data-handling requirements have been
   verified;
4. existing substantive factual and production safeguards pass;
5. required credentials can be securely provisioned within authorized
   access; and
6. processing remains within the approved financial limits.

A stage advances only after the preceding stage is verified. This creates
no source rights: where rights or access are unresolved (model input for the restricted
China families, Japan MOD's terms capture and MSIP list, NSC's access
challenge), the stage stays held.

**Process removed.** Approval gates that protect no genuine factual, legal,
financial, security, evidence-integrity or editorial requirement are removed.
The audit is in the PR that records this entry.

**Reserved to the founder.**
- new source-rights determinations;
- spending beyond the aggregates above;
- external contracts and accounts;
- human editorial publication;
- reversing expressly withheld content, such as `mps-vi:1792026540` and
  Vietnam batch 2;
- destructive evidence operations.

## 2026-12-01 — Engineering: founder direction of 1 December executed

**Context.** The founder's 1 December message approved:
- merging #909 and resuming eligible Korea owner drafts within the
  existing caps;
- validated footer extraction for oversized Korea documents;
- health reporting that separates verified upstream silence from
  collection, processing and publication failures;
- engineering discretion over internal constraints;
- retiring genuinely redundant workflows;
- resolving the China, Japan MOD and DAPA source-use questions.

Engineering merged the work under that direction and the standing
engineering authority in `AGENTS.md` (12 November, expanded 1 December). Each merge was a squash pinned to its reviewed head with green
CI, and the PR records the head and production effect. The post-merge
validator passes with the 10 governed warnings.

**Decisions.**
- **Korea owner drafts (#909, e2db4330e6).**
  - A held item no longer blocks the queue.
  - First live run 46713789037: 2 private drafts delivered (156786043,
    156786154), 8 oversized items held, 0 public writes. Receipts are in
    51925b1da5.
- **Korea receipt race (#1141, fcbc55dab0).**
  - The receipt commit rebases over unrelated main advances, up to 3
    attempts.
  - It never force-pushes, and it still refuses when the receipts ledger
    changed upstream.
  - Live run 46743082673: 2 drafts delivered (156786296, 156786306),
    8 held, 0 public writes. Receipts are in 3b9747419f.
- **Korea footer extraction (#1140, 23a24bcce7; rule
  `kr-mnd-contact-block/1`).**
  - Only a ministry contact block that the grammar validates is withheld
    from model input. Each removed line is re-inserted with fixed
    placeholder text.
  - The owner email discloses the removed line range and its SHA-256.
  - MAX_TEXT, MAX_PARA, MAX_DRAFTS and max_tokens are unchanged.
  - Live run 46746723186 delivered 156785987 (footer-rescued; a 134-line
    contact block) and 156786587. 0 public writes. Receipts are in
    c9fc7a3080.
  - The budget hold fell from 8 items to 3: 156790541, 156791187 and
    156791430, as predicted offline. 156787548, 156787800, 156789950 and
    156790578 are no longer budget-held and wait for later runs under
    MAX_DRAFTS=2.
- **Source health classes (#1131, df40e145c6).**
  - Every unhealthy source names its failed stage: collection, processing
    or publication.
  - "Quiet" requires listing evidence. A settled bridge never qualifies.
  - `config/source_health_acceptances.json` records the NSC
    `access_challenged` gap under the narrowest reading:
    - It covers only a gap that was already open on 1 December (the last
      healthy run is strictly earlier than `accepted_on`).
    - A later episode fails the gate until a new acceptance is recorded.
    - A malformed file accepts nothing.
- **China source use (#1135, b8e7521d6b; determination
  `docs/engineering/CHINA_SOURCE_USE_DETERMINATION_2026-12.md`).**
  - For `mod_china`, `pla_daily` and `xinhua_mil` rows first stored on or
    after 2026-12-02 00:00 UTC, the stored body is withheld from public
    pages, because these publishers post explicit restriction notices.
  - Metadata, links and machine explanations are unaffected.
  - It is render-time only and reversible through one constant. The site
    rendered byte-identical at merge.
  - Extending it to existing rows remains a founder decision.
- **Japan MOD (#1132, 23533edfdf;
  `docs/engineering/JAPAN_MOD_SOURCE_USE_RESOLUTION_2026-12.md`).**
  - #996's offline PDF text-rights bridge is recovered, unwired.
  - `pypdf>=6.20.0` is pinned, because replay of the archived 2026-10-23
    capture fails closed below 6.20.
  - The MOD terms pages return 403 to automated clients, and nothing
    bypasses that.
  - Japan MOD stays links-only until the founder adopts a human-attested
    policy capture.
- **DAPA (#1134, c5c9bc1f00; private #59, 881b88456e).**
  - A whitespace-only headline difference now counts as a match.
  - A rollback switch and the private shared-daily wiring are added.
  - Both are inert: every DAPA policy flag and `KR_DAPA_DAILY_ENABLED`
    stay off.
  - An offline evaluation gives 6 candidates.
- **Vietnam processing (#1133, 49b2b6156e).** This change lets previously
  held content publish, so it follows the held-content clause:
  - **Narrowed check.** VPCP `document_implementation_claim` treats only an
    allow-list of pending phrasings as pending:
    - modal "be";
    - is/are/due/set/scheduled/expected/required/planned "to be";
    - "with <Named Body> to be <term> before/by/within/until <date>".

    Every other phrasing holds.
  - **False-hold evidence.** vpcp-vi:220361 held in private run
    46099185588-1 on "to be completed first, before" a date. It is the only
    ledger item held at that check.
  - **Real claims still hold.** Thirty real implementation and declarative
    claims are pinned as hold tests.
  - **No resets.** No ledger entry, attempt count or spending record was
    reset. The retained-draft second pass is reserved through the real
    spend guard and counts against the per-run cap.
  - **Bridge guard.** A recovery item whose projection is stale settles as
    `E_RECOVERY_PROJECTION_STALE` instead of being re-analysed.
  - **Prompt bumps.** New attempts use VPCP v6 and MPS v3. The checks are
    unchanged.
- **China cross-run duplicates (#1137, 2b5e5d7dc8).**
  - An unanalyzed short stub is dequeued after a fuller copy from the
    *same* authority tier is stored. No row is deleted.
  - Catch-up-only items keep rule-1 blocking and the retirement floor.
- **JCG claim grounding (#1139, 47ed31a9f3).**
  - `jp_jcg_press_en` moves to `jp-jcg-analysis-v4` under `ipr-claims-v2`,
    mirroring #1122.
  - Every check that `english_official_quality` calls also runs per claim.
  - v1–v3 readings stay admissible.
  - jcg-en:9519 stays paused at its attempt ceiling; nothing was reset.
- **Budgets and hygiene (#1136, 40fcdf5e0c).**
  - The Philippines desk lists 40 links, taking the route from 95.2% to
    89.2% of its cap.
  - The delivery-gate cap for archive and index JS is 12 KB.
  - The orphan `DEFAULT_DESK` constant is removed.
- **Workflow retirement (#1138, 22ec4a07c4; private #60, 5fc608a403).**
  Three unused or completed workflows are retired:
  - `us_shadow.yml`: last ran on 7 October; it hit robots.txt failures and
    the DVIDS egress pause.
  - `vietnam_shadow.yml`: never ran.
  - private `korea_dapa_historical_owner_handoff.yml`: a one-shot handoff
    that completed on 18 October.

  Editorial, backup, break-glass and recovery workflows are kept:
  `weekly_briefs_editorial_handoff`, `deploy_output_only`,
  `jcg_september_historical_backfill`, `vietnam_ministry_shadow` and
  private `china_active_corpus_private_backup`.
- **Recovered outstanding work.**
  - #1143 (3612652d2b) recovers #1058 (see the next entry).
  - #1142 (ad86282627) recovers #993. The Sunday Briefs writer validates
    against the requested shape, not the shape the model returned. Forged,
    mistyped and extra top-level fields are refused on the production
    article-first path.
  - #1145 (0767a0a905) recovers #736 and #940. The copy is made truthful;
    no status, activation or data changed.
    - The U.S. desk names only the link families that have rows, and says
      no U.S. military or command source is collected.
    - It discloses that USCC text is collected privately and not
      republished.
    - It states PACOM is a fixed reference list with no originals.
    - The Japan and Indonesia registry copy reflects the JCG and Indonesia
      links and explanations that are already admitted.
- **Owner decision of 3 November, recorded here.**
  - Vietnam MPS recovery projection mps-vi:1792026540 (content_sha256
    020b852f…530ecd, recovered in run 41578652903-1) is never released.
    The recorded reason is "unsupported location and two softened
    attributions".
  - Its private output, ledger entry and $0.021025 recovery cost stay
    preserved.
  - Only 1791803388, 1791881212 and 1791960707 are proposed for release
    (draft #1130 for founder merge; private packet #58).

**Superseded PRs closed** (branches kept; each closing comment names what
supersedes it):
- Public: #996 and #997 (into #1132); #971 (into #1130); #978 (into
  #1135); #1058 and #1056 (into #1143); #993 (into #1142); #736 and #940 (into
  #1145);
  #976, #970, #961, #1013, #966, #907, #838, #989, #1009, #201, #225, #148,
  #146, #192, #746, #741, #932, #967, #990, #977, #1016, #1012, #712, #710,
  #689, #672, #895, #892, #643 and #606.
- Private: #31.

**Not changed.**
- No ledger, attempt or spending record was reset.
- No source, model lane, var or public scope was activated.
- No cap or word limit was raised.
- No held output was released.

## 2026-12-01 — Archive search reaches published material from the homepage and from an empty scope

This supersedes items 4 and 5 of the 2026-11-13 reader-polish entry. It was
recovered from #1058 in #1143 (3612652d2b). Every address, default and index
is unchanged.

1. **Home search** submits `scope=published` with the same title-contains
   `q`. That scope holds:
   - every preserved record;
   - Briefs and Dossiers;
   - published originals and translations;
   - machine explanations;
   - official-page links;
   - the sources that Briefs cite.

   The caption says so without claiming the list is complete. The figure
   shown is still the preserved-record count; cited material is not added
   to it.
2. **Empty state.** When the current scope has no match but All published
   material does, the finder offers "Search all published material
   (N matching)".
   - The offer keeps the query, records the scope in the address and is
     announced in the live region.
   - When nothing matches anywhere, it offers only to clear the search and
     filters, keeping the scope.
   - Focus returns to the search box either way.
3. **Not changed.** These stay as they were:
   - the Archive default (`scope=focus`);
   - title and keyword matching, and sort order;
   - publisher, source-type, hold and citation display.

   The archive bundle's 10,000- and 9,500-byte build budgets were not
   raised.

## 2026-12-01 — Founder: engineering governance rationalized; standing engineering authority

**Authority.** The founder's chat directive of 1 December 2026 authorizes
rationalizing IPR's internal engineering governance. That includes amending
`AGENTS.md`, `CLAUDE.md`, this log, engineering standards, CI contracts and
historical owner-imposed technical constraints, and merging and releasing
qualified changes without another routine approval.

**Decisions.**
- **One standing engineering authority.** The new section in `AGENTS.md`
  replaces the 9/11 November narrow merge delegation and the 12 November
  eight-desk delegation. It covers internal technical limits, workflows, CI
  contracts and the engineering-governance text itself.
- **What stays binding.** These are not delegated:
  - publisher restrictions and source rights;
  - legal obligations;
  - private-evidence integrity;
  - factual accuracy;
  - spending ceilings;
  - first activations;
  - external contact;
  - human editorial approval;
  - destructive actions.
- **The 4,300–4,500 China retirement range is retired as a live
  constraint.** It was a parameter of the retirement executed on
  16 October 2026 (ee6ca4aaad). That retirement left 4,400 tombstones in
  `retired_article_urls`: pla_daily 3,883, china_mil_online 391 and
  global_times_mil 126, under one selection SHA-256. Any future retirement is
  a new decision with its own parameters.
- **ID-level custody replaces frozen counts.** The dated source-trail and
  Brief-claim audits load the exact 5,230 baseline record IDs from the pinned
  14 October index fixture (blob `fa94525320`). Every baseline ID must be
  live, or tombstoned after the baseline date, so corpus growth cannot mask
  the loss of a baseline record. Each docket baseline is left unchanged. A
  missing ID fails and is named, and so does a retired ID reappearing in the
  live corpus.
  - On 1 December, 842 baseline records were live and 4,388 were tombstoned,
    so none is missing. 1,688 records have been added since.
  - The other 12 of the 4,400 tombstones are records collected after the
    baseline, so they do not count toward it.
- **Code qualification is separate from historical reconciliation.** Four
  read-only PR-path workflows for completed October operations were retired:
  - `china_editorial_batch01.yml`;
  - `china_curation_review_ledger.yml`;
  - `china_retirement_full_preflight.yml`;
  - `china_active_retirement.yml`.

  They failed on any PR that touched them only because the corpus had been
  legitimately retired. Their scripts and tests remain.
- **Other frozen one-off gates.**
  - `vietnam_sunday_roster_attestation.yml` re-attested the 10 October
    Sunday packet against the live MPS shadow branch, which has since moved
    on. That proof was completed in October and is recorded in its doc. The
    workflow is retired. Its synthetic tests still run in two regional
    workflows, and the script remains for manual use.
  - The stored LLM capacity audit assumed one run per date. The tracked
    history legitimately holds 65 run receipts on 53 dates, from recovery
    Dailies and retries. Each receipt is now keyed by date and recording
    time. An exact duplicate receipt is still refused.
  - `desks_p4a_render_only_release.yml` was the one-off October overlay
    release of the Phase 4A Desks map. Phase 4A shipped. The Desks page has
    since been redesigned and is rendered and published by the Daily. The
    guard's frozen page markers ("8 declared", the `dm-country` map) no
    longer exist, and a ready pull request touching the workflow could only
    fail. The workflow, its staging and guard scripts, and its contract test
    are retired. Current Desks output is covered by the validator and the
    Daily's render.
- **No. 17 source photograph withdrawn from output.** The 18 November
  regeneration copied the unaltered Trident Resolve photograph into
  `output/assets/editorial/`. That contradicts the 12 October owner decision
  that it is not shipped, and the Briefs release contract caught it. No page
  referenced it. `site/render.py` now refuses to carry it forward, and the
  canonical render removed it. The same render also brought the Philippines
  desk page up to its governed 40-link list (#1136).
- **Risk-proportionate verification** replaces exhaustive review rituals:
  - focused tests;
  - required CI on the exact final head;
  - for production-reaching changes, the validator, last-good-site
    protection and HTTPS readback.

**Evidence, not reconciliation by assertion.**
- Every ID cited by the four China dockets is either live or tombstoned;
  none is missing.
- Batch 01's Record 2180 was tombstoned on 16 October, and its page is
  no longer generated.
- No docket, ledger, attempt or spending record was edited or reset.
- No output was hand-edited.

**Not changed.** No source, model lane or public scope was activated. No
spending ceiling, rights limit or factual check was changed.

## 2026-12-01 — Engineering: eight-desk mandate, delegated merges and month rule

**Context.** This follows the founder mandate of 30 November ("Complete the
Eight Desks"). Engineering merged under the standing 12 November delegation.
Reserved items are consolidated, with recommendations, in #673.

**Decisions.**
- **Claim grounding (#1122).** No model-supplied field may exempt a month.
  Every bare month that the date grammar parses in a claim sentence is
  compared with the verified date.
  - Round 7 exempted a month inside a model-supplied name. A reviewer showed
    a model could exploit that, so round 8 deleted the exemption.
  - The accepted cost is a false hold for a genuine month-word name (for
    example "Ms May Lim") in a claim dated another month.
  - Relative dates are held, not resolved.
  - Every factual check stays at least as strict as `ph-quality-v1` and
    eed85585dc.
- **China catch-up (#1119).**
  - After a missed day, the legacy collectors widen to a bounded window.
  - Catch-up-only items are deduplicated against stored and retired items.
  - The retirement floor fails closed: an unreadable ledger holds every
    catch-up-only item.
  - The retired-URL ledger is never written.
- **Recovery Dailies.** When the once-a-day guard has already recorded the
  NY day, a manual dispatch on main is the only way to admit newly
  released custody that day. It uses the existing workflow and caps.

**Not changed.**
- No ledger, attempt or spending record was reset.
- No source, model lane or public scope was activated.
- No limit was raised.
- No held output was released.
- No policy file was edited.

Details and run evidence are in `docs/desks/MIGRATION.md` under "Eight-desk
completion mandate — 1 December 2026".

## 2026-11-22 — Founder: Global Times custody in the private evidence repo (action D)

**Decision.** On 22 November 2026 the founder chose action D for
`global_times_mil`: collection and custody of Global Times pages move to the
private evidence repository, and the public Daily stops requesting the
publisher. The public side only replays what the private collector signed.
This entry records the public half; the private collector is a separate change.

**Design.**
- Private `core.collection.global_times_handoff collect` (cron `'17 1 * * *'`,
  window [target-2, target]) runs the unchanged scraper and records every
  observation in `capture_versions`, append-only and ordered by `version_seq`:
  a new version whenever `(capture_sha256, text_held)` differs from the
  article's latest one. It keeps the exact wire bytes as
  `captures/<sha>.bin`. A held page (`text_held`, another agency's byline) keeps
  no bytes and a blank body.
- Every attempt writes an `ipr-collection-attempts/1` ledger, initialised as a
  failure, plus an exit receipt. The private `IPR_CHINA_SOURCE_USE_HOLD`
  governs collection. It must be exactly `true` (hold) or `false` (allow).
  A private hold or invalid setting makes no publisher request. The public
  variable of the same name independently governs public admission.
- `verify` checks the fresh clone's hashes and append-only history. `sign` builds the envelope
  from that clone only: the latest version per article fetched in the last
  3 days, with HMAC key `DAILY_GLOBAL_TIMES_MIL_KEY`, at most 512,000 bytes.
  The running parser must reproduce each candidate from verified bytes.
  Parser mismatches and holds without bytes are excluded and counted. It
  is published as `global_times_mil.captures.json` on
  `state/global-times-captures`.
- Public: the fetch step copies the envelope only when
  `CN_GLOBAL_TIMES_HANDOFF_ENABLED` is exactly `true`.
  `adapters.global_times_handoff` authenticates it, imports no network
  library, and yields the legacy `parse_article` dicts. Source-run receipts
  bind replay to the signed envelope digest and custody commit, which identify
  the exact capture even when distinct HTML versions normalize identically.
- An absent, unauthenticated, unattested, failed or stale envelope fails the
  source closed with a named status. Stale means the slot plus 14 hours has
  passed.
- A held row's `content_hash` folds in its URL, so two held pages with one
  headline are not reposts of each other. No existing hash changes: the old
  scraper never set `text_held` on a stored row.

**Unchanged.** Every spend cap, word or character limit, rights flag, factual
check, model and retry ceiling is unchanged. `IPR_CHINA_SOURCE_USE_HOLD` still
skips the source before its adapter is built, and `insert_article` still
asserts it. URL dedup, content-hash dedup and the id allocator are unchanged,
so existing record ids and Record URLs are unchanged. A canonical URL must
match `https://www.globaltimes.cn/page/YYYYMM/<id>.shtml` exactly and is
refused, never rewritten. The public database gains no custody table, migration
or write path.

**Release and rollback order.** This public PR merges first. Until the private
collector is live and the variable is `true`, the Daily records
`global_times_mil` as `listing_failure` `gt_handoff_not_delivered`, which
degrades it exactly as an unreachable listing did. Rollback order:
1. Turn off `CN_GLOBAL_TIMES_PRIVATE_COLLECTION_ENABLED` in the private
   repository, stop dispatches and wait for any in-flight collection to finish.
2. Revert the public manifest `adapter` through the reviewed PR path to
   `scraper.sources.global_times_mil:GlobalTimesMilScraper`.
3. Unset the public `CN_GLOBAL_TIMES_HANDOFF_ENABLED`.

Legacy collection keeps reporting the parser's hold reasons. Recovery reports
the matched version's hold even when an unheld version references the same
bytes. Preserve private custody and attempt history throughout rollback.

## 2026-11-22 — Founder: USCC press releases first activation approved

**Authority.** On 22 November 2026 the founder approved, in chat, "USCC first
activation of us_uscc_press_en: policy flags, owner decision,
US_USCC_LINKS_ENABLED, key and desk registration". It builds on the founder
decisions of 3, 4 and 7 November already quoted in
`config/philippines_daily_policy.json` (`owner_decision` for
`us_uscc_press_en`) and on the shared-Daily path recorded on 14 November.

**Ceilings (unchanged).** USD 0.35 estimated per run; 1 record per run; 16,000
input characters; 5 attempts per version (the existing retry budget);
independently worded, USCC-attributed machine explanations of at most 90 words.
Exclusions, factual checks and rights limits are unchanged, including the
individually held identities and the six-check qualifier.

**What this change does.**
- Sets `private_model_processing`, `public_machine_explanation` and
  `unattended_release` to true for `us_uscc_press_en` and appends this decision
  to its `owner_decision`; the earlier text stays as history and its activation
  hold is superseded.
- Registers the source in `desks/us-indopacific/manifest.json` (manual, English
  release text, existing `us_uscc` institution) and sets `desk_registered=True`.
  It does not declare a collection cadence. The private collector,
  `uscc_private_first_collector.yml` `'35 11 * * *'`
  (VSSpowerlifting/ipr-source-evidence-private#50, merge commit `37b4aa2`), writes
  ledger results `success`/`hold` without `target_date`, `target_date_source` or
  `health`. The shared reader cannot read that shape, so a declared cron would
  report `collection_not_attested` on every Daily. USCC keeps signing `/1`
  (no freshness verdict) until the collector writes the shared ledger schema.
- Desk status is unchanged: `us-indopacific` stays `shadow`, inactive and
  `access_blocked` in the registry.

**What goes live, and behind which variable.** Nothing runs until the variables
are set:
- private collection by the private collector: `US_USCC_PRIVATE_COLLECTION_ENABLED`;
- the signed official-link bridge: `US_USCC_LINKS_BRIDGE_ENABLED`;
- private processing (model input and signed outputs): `US_USCC_DAILY_ENABLED`;
- public admission of parent links and machine explanations:
  `US_USCC_LINKS_ENABLED`.

**Rollback.** Unset or set any of those variables to anything but `true`.
`US_USCC_LINKS_ENABLED` withholds both public halves (links and machine
explanations); the others stop collection, link signing and model use.

**Not authorized.** No backfill of older releases; no PDFs, media, linked
reports, testimony or attachments; no change to any ceiling, word limit,
exclusion, factual check or rights limit; no second record per run. This entry
does not itself set a variable, run a collector, spend, deploy or publish.

## 2026-11-22 — Singapore MINDEF: attended-pilot gate removed; recurring processing begins

**Authority.** Action B of the founder's 22 November approval (entry below):
recurring unattended processing and release of eligible MINDEF-owned official
releases inside the existing per-run limits. This change merges only after
action A's single attended run has been signed.

**Action A result (attended run, held).** Private run 44993720678
(dispatch, 06:26Z) made exactly 2 model calls, estimated USD 0.013113
(3,537 input and 392 output tokens). The other five family jobs made no
model calls. State commit `093f8e7a86` (after `a00eaf7503`) changed only
the MINDEF queue and envelope. `sg_mindef_releases:6nov26-nr2` is
`retriable`, 3 of 5 attempts, hold `daily_quantity_or_date_unsupported`
(reading file `6b65918e…`). The hold is genuine: one sentence carries a date
that its cited passage does not contain. The date appears elsewhere in the
original, but the check binds every number to the sentence's own passage, and
prompt v5 already says so. No check, prompt or policy was changed. Nothing was
admitted. MINDEF still has no live machine explanation, and its processing gate
is not met. `SG_MINDEF_DAILY_ENABLED` was set back to `false` at 06:29:39Z.

**Queue order after this change.** The private runner sorts eligible
releases newest first, and only releases whose links are already admitted
publicly are eligible. With one record per run, a newer unprocessed release
takes the slot ahead of the 6 November retry. On the first recurring day, new
links are admitted only by that evening's Daily. That day's processing will
therefore very likely spend attempt 4 of 5 on `6nov26-nr2`, inside the
existing caps.

**What changed in this PR.**
- `core/daily_sources.ATTENDED_PILOT_ENV` is empty. Scheduled and ordinary
  runs now handle `sg_mindef_releases` under its policy ceilings: one record,
  $0.35 estimated, 16,000 input characters, 90 words, five attempts per
  version. The gate mechanism stays in place for any future pilot.
- `sg_mindef_releases` declares its private collector cron, `10:37` UTC
  (`singapore_mindef_private_first_collector.yml`, `37 10 * * *`). Its
  envelopes therefore carry a signed collection block, and the family gets a
  freshness verdict.
- A private run that names one identity (an operator recovery dispatch) keeps
  the per-identity ledger view. Without the pilot flag it would otherwise
  hold every other MINDEF row as `source_missing_or_metadata_changed`.
- Liveness: a shared-Daily family never writes `articles`. MINDEF's 102
  article rows are the closed corpus of the pre-cutover public scraper (scraped
  19 August to 29 October), so the family is judged on governed runs only.
  It reads UNHEALTHY until its first healthy governed run, which is accurate:
  nothing has been admitted since 29 October.
- The policy object, `owner_decision` and prompt (`sg-analysis-v5`) are
  byte-identical to the A change.

**Runtime switches (private repository variables).**
`SG_MINDEF_PRIVATE_COLLECTION_ENABLED`, `SG_MINDEF_LINKS_BRIDGE_ENABLED`,
`SG_MINDEF_DAILY_ENABLED` and `SG_MINDEF_RECURRING_ENABLED`, plus the public
`SG_MINDEF_LINKS_ENABLED`. Rollback, fastest first:
1. `SG_MINDEF_RECURRING_ENABLED=false` stops model processing and spend.
2. `SG_MINDEF_PRIVATE_COLLECTION_ENABLED=false` stops collection.
3. The links variables stop new parents.

**Not authorized here.** No backfill, no change to the excluded speech
identities, and no ledger or attempt reset. Original text and media stay
private.

## 2026-11-22 — Founder: third attended Singapore MINDEF pilot and recurring release approved

**Authority.** Founder chat reply of 22 November, "Approve all four", to the
lead's list of four reserved actions. Two of them concern Singapore:

- **A.** One attended processing run of `6nov26-nr2` on
  `sg-relevance-v2+sg-analysis-v5`: at most one private dispatch, two model
  calls and $0.35 estimated spend. The exclusions are unchanged.
- **B.** Recurring unattended processing and release of eligible
  MINDEF-owned official releases, inside the existing per-run limits: one
  record, $0.35, 16,000 input characters and the 90-word explanation maximum.

This supersedes the 11 November "pilot ended" entry and the 12 November
"retry held; switches off" entry. It also supersedes the earlier
instructions to return the switches to false after readback or a hold, and
the earlier no-recurrence limit.

**What changed in this PR.**
- The three Singapore policy switches are true.
- `owner_decision` records the approval.
- Caps, exclusions, factual QA, retry history and the attempt ledger are
  unchanged. The committed private ledger stands at two attempts, retriable at
  `daily_explanation_word_limit`. The second attempt was recovered from run
  43276741401 in private commit `1543be4`.
- The attended-pilot gate in `core/daily_sources.py` still limits scheduled
  runs to the named original. Lifting it is B's separate reviewed change.
  "Revert" after A's run means the private run variable, not these policy
  switches.

**Two engineering fixes ship with A.**
- **Private attribution check before signing (Singapore only).**
  `processing/daily_intake.py` now applies the family's public attribution
  check (`output_check`, the same one admission's `validate_output` applies)
  before signing an output "complete", for a family that sets
  `output_check_before_signing`. Only `sg_mindef_releases` sets it. An output that public admission would hold for attribution
  becomes a retriable private QA hold and counts an attempt. Before this, it
  would use the item's completion and never publish. A model flag stays a
  public editorial disposition, as before.
  - No check is loosened. The public Singapore check still requires
    `MINDEF` and an unflagged output.
  - No other family's private attempt behaviour changes.
- **Liveness.** `scripts/check_source_liveness.py` now reports a family as
  paused while the attended-pilot gate holds it, as well as when its policy
  has recurring release off. With the switches on and the gate still in
  place, MINDEF reads PAUSED rather than UNHEALTHY.

**Not authorized here.** No backfill, no second record per run, no change
to the excluded identities or the word limit, and no ledger or attempt reset.

## 2026-11-17 — Regional atlas: geography returns as real coastline, seats and waterlines

**Authority.** Founder brief of 17 November ("Take ownership of the next
visual evolution of Indo-Pacific Record"), which authorizes this bounded
visual phase through merge and deployment under repository governance.

**What changed.**
- One drawing of real geography, `site/assets/geo/atlas.svg`, built by
  `scripts/build_atlas.py`. Its source, `site/assets/geo/atlas-50m.json`, is
  cut from the retired Desks map's committed generated SVG (commit
  `46f7431982`, SHA-256 pinned): Natural Earth 1:50m via world-atlas 2.0.2,
  generalized by `scripts/desk_map.py`. No new data was downloaded. Singapore
  island, dropped from that map's land by its smallest-ring cut, is restored
  from the same file's Singapore polygon.
- The sea is drawn with waterlines: the coastline repeated at five fixed
  distances. They mean distance from the drawn coast, not depth. The retired
  page terrain (invented contours) is not revived.
- Desks page: the atlas sits beside the opening; each seat is a link to its
  row and carries the registry state glyph; rows gain "Seat: <place>".
- Desk pages: a regional locator beside the head, captioned with the seat.
- Page heads: the 2px rule gains two waterline hairlines (`surfaces.css`).

**Placement decisions.**
- Indonesia is placed at Jakarta, where its declared institution (Kemhan)
  is based. It was left unplaced while its status page was new.
- The US Indo-Pacific Reference Desk is no longer drawn at Hawaii. Its
  registered sources are the USCC and the Treasury; nothing from U.S. Pacific
  Command, the Hawaii institution, is configured. The atlas shows an edge
  pointer, "United States, outside this map", in open sea at 6°N, away from
  Hawaii's latitude (a test keeps it off land at every width).
- No country fills: a filled country reads as coverage. A point is a seat.
- `desks/geography.json` loses the retired plate placements and country ids;
  `scripts/desk_map.py` loses the plate layout. `scripts/build_geo_assets.py`
  keeps its Hawaii emblem point as a constant.

**Unchanged.** Every desk state, count, label, limit and scope is read from
the registry and the record as before; `CONTENT_AND_DATA_RIGHTS.md` (whose
"Map base" paragraph covers Natural Earth) is untouched. No script, motion,
source activation or editorial content was added.

## 2026-11-16 — Owner: temporary 130 KB delivery budget for korea.html

In PR #1064 the owner was asked how the Korea desk page should keep room as
its link list grows. The owner answered: "Raise the Korea cap".

**Scope.** The allowance applies only to the root `korea.html` route
(`scripts/verify_frontend_delivery.py`, `KOREA_HTML_CSS_CAP` in
`html_css_cap`). It is 130 KB, the same as the temporary Indonesia allowance,
which was granted for the same reason. Every other desk page keeps 120 KB, as
do the Korea originals, translations and analysis pages, any nested path named
`korea.html`, records, Briefs and week pages. Hubs, dossiers, `indonesia.html`
and `record/476.html` keep their caps, and the JS caps are unchanged.
`tests/test_briefs_enrichment.py` checks two things: the allowance covers only
that route, and `korea.html` is still rejected at 130,001 bytes.

**Why.** Each MND or DAPA official link admitted to the Korea desk page adds
about 510 bytes. With the parallel text redesign the page measured 119,046
bytes after the three links admitted on 16 November (`c9fba5e3ef`), which
left room for about two more. `main` itself had about 4.5 KB. The budget is
enforced in PR CI (`CompleteDelivery` on the committed tree), so a committed
Korea page over the cap would fail every later pull request.

**Not chosen.** Two other options were offered. One was a Korea-only desk
stylesheet without the other desks' reference-list rules, which would change
the Korea and country-research release-scope guards. The other was fewer
newest rows on the Korea page.

## 2026-11-16 — Parallel text redesign (pending review)

**Status.** An engineering and design change awaiting the owner's review in
its pull request. It is not merged, deployed or live, and it creates no
release authority. Several items below reverse earlier owner approvals; they
stand only if the owner accepts them.

**Identity.** Every record is shown as a pair: the English heading (Source
Serif 4, 600) on the left and the title as published on the right in its own
script, with a hairline between; the pair stacks on narrow screens. Three
marks keep the kinds of text apart: source record (solid ink rule), machine
output (dotted slate rule, `--machine-ink`), human-controlled analysis (solid
jade rule, `--editorial-ink`). Navy masthead and colophon, paper between,
radius 0, no pills or cards; Instrument Serif, Source Serif 4 and Inter only.

**Photographic home opening (founder direction, 16 November).** The founder
directed the home page to open on a large photograph, and then to use the
original U.S. Navy photograph of the Ronald Reagan Carrier Strike Group under
way with Japan Maritime Self-Defense Force ships (23 November 2015, MC3
Nathan Burke, DoD 151123-N-OI810-363), which IPR's homepage carried before
this redesign, as a stable homepage asset. It replaces the first choice in
this PR, Brief No. 26's cover (DVIDS 8834151), which followed the latest
Brief and had no home surface grant. Brief covers are back on their own
surfaces only.

- **Rights.** The photograph's manifest entry (`reagan-jmsdf-2015`) routes it
  to `home` and records the basis: public domain as a work of the U.S.
  federal government by a service member in official duties (17 U.S.C.
  § 105). Its Commons file page still carried `{{PD-USGov-Military}}` when
  checked on 16 November. Public domain places no condition on cropping,
  resizing or an overlay. The credit stays visible because IPR credits every
  photograph it shows.
- **The gate.** `home_hero()` opens on it only while the manifest entry
  exists and is routed to `home`, the committed source matches the manifest's
  SHA-256, and every served derivative (`assets/frontend/pacific-fleet-{800,
  1600,2500}.webp`, built by `scripts/build_frontend_assets.py`) matches the
  hash `DELIVERY.json` records for it. Otherwise the opening is plain navy.
  It never changes with the Briefs. `tests/test_home_hero.py` covers each
  gate.
- **Treatment.** A full-colour crop sits behind the claim and title search
  under a CSS-only IPR gradient, dark enough for every text run to clear
  WCAG AA at twelve widths. The retired Ocean Signal Veil (duotone
  derivative, `make_veil.py`) is not restored.
- **Credit.** The credit runs beneath it: "Illustrative photograph, not a
  record.", the manifest caption, the creator with the DoD ID, "Public
  domain" (linked to the § 105 text), "via Wikimedia Commons" (linked to the
  file page), "Cropped and resized by IPR; IPR gradient overlaid." and
  "Visual context, not evidence."

The opening record that used to stand beside the claim now appears once, in
its desk row. Elsewhere pictures stay on Briefs, and records never carry
source media. This supersedes the text-only proposal first made in this PR.

**Home page.** After the photographic opening (claim, title search, the
photograph's credit), one section, "Newest from each desk", shows the first row of each
public-record desk's own page (China, Singapore, South Korea, Vietnam, read
from data), the desk name where a dated list puts the day, a line saying how
many desks hold public records and (computed from the counts) that most of
the records come from Chinese sources, with a link to Coverage, then one quiet line naming the
desks with no public records and their registry state. The
separate home Desks section is removed. The rule is deterministic
(`desk_front_rows`), not editorial selection.

**Stored-summary sentence.** The home desk rows and the five
newest rows on each desk page show the first complete sentence of the
record's stored machine summary, verbatim, under the dotted machine mark.
`summary_lead()` returns an exact prefix of the stored summary or nothing; an
ambiguous boundary or a first sentence over 400 characters means no line.
It reads the shaped record after source holds apply, so MINDEF (summary
withheld) never carries one. Korea MND and Vietnam records already publish
these summaries on their record pages. Not on the Records page, week pages or
the search index. **Korea page headroom:** the Korea desk page carries no
summary lines. Measured on this build with `verify_frontend_delivery` against
its then 120,000-byte HTML-plus-CSS budget: 118,586 bytes without them,
120,058 with them (over the cap), and its link lists grow daily. The owner
has since raised the Korea cap to 130 KB (entry above). That room is kept
for admitted links, so the page still carries no summary lines; adding them
would be a separate change.

**Scaffolding language.** Lists state once, at the head of the English
column, that English titles are machine translations with human review not
recorded (on the Records page always, since search can surface any record),
and mark only rows that differ; the Desks page rows, which have no
column head, keep the per-row label. "Research focus" is named "Selected
records" with one sentence of qualification and a one-step link to all
records. Desk state shows the registry `status_label` verbatim. Registry
operating notes leave `desks.html` and move, verbatim, into a closed
"Collection notes" disclosure on each desk page (this replaces the earlier
plan to leave them in place). One vocabulary for the path to the source:
"Read the record", "Open original source", "Cite this record". Briefs
catalogue rows drop the cover caption; credit, licence, changes and required
notices stay beside each image. The row's provenance line stays, because it
carries the retrospective and source-linked labels a Brief may hold.

Korea's reviewed analysis page carries the "Human-controlled analysis"
mark; its reviewed translation page carries its own "Reviewed translation"
mark (machine colour, solid rule), since a translation an editor reviewed for
meaning is not analysis. The record page's guarded caveat now reads
"The English heading is a machine translation of the title as published.
Human review is not recorded."

**Record page.** Order: title pair, actions, summary, "What this record
supports" (before the source text on narrow screens), source text, citation,
provenance. Metadata-only records (the governed Singapore label from
`core/mindef_permissions.py`, unchanged) get a quieter heading. Stored text
keeps one paragraph per stored line; China texts store no line breaks (record
476: 18,148 characters, none), so they remain one paragraph rather than gain
structure the data does not have.

**Desks without the map.** The desk map, its script and geometry are retired;
`desks.html` is a directory with on-page contents.

**Desk-page lanes kept as deployed.** Below the redesigned head (count line,
verbatim status label, Collection notes, newest rows), every desk-page lane is
`main`'s markup unchanged: official-link and reference lists, the Sources
table with its Authority column, and the comment markers live workflows read
back (Japan MOD links, Indonesia operational health, US BIS metadata, the
regional source index). Those lists keep ISO visible dates, because
`verify_japan_mod_official_links` reads them; `reader_date` applies to the
redesigned rows only. The China selected-records staging guard
(`stage_china_focus_output.py`) reads the new archive wording.

**Retired (reversals of earlier owner approvals where noted).** The homepage
opening title and `intro.js` (approved 2026-10-05); the abstract page terrain
and every page's `--topo-*` inline style (approved 2026-10-05); the desk map;
scroll-reveal (`reveal.js`); relief primitives and sprites; the home Ocean
Signal Veil emission (source assets and manifest entry kept). The withdrawn
J-20 atmosphere record is kept, per the earlier ruling that withdrawn is not
deleted.

**Unchanged.** Every page address and anchor, record identities, citations,
source URLs, rights and source-specific notices (MINDEF, KOGL, Vietnam
withheld text, PDL attribution, DoW image disclaimers), registry data and
Brief editorial content.

## 2026-11-16 — Briefs Nos. 25 and 26 source rulings and context covers

Benjamin Yang approved publication, credits, and both photographs for the
article and catalogue in [PR #1049](https://github.com/VSSpowerlifting/IndoPacificRecord/pull/1049#issuecomment-6908194818)
and [PR #1051](https://github.com/VSSpowerlifting/IndoPacificRecord/pull/1051#issuecomment-6908195484).
He subsequently reviewed both exact rendered presentations and accepted the
source-access limits in the final review packet for
[PR #1061](https://github.com/VSSpowerlifting/IndoPacificRecord/pull/1061).
Dylan Tanzi's manuscript and source reviews were relayed by Benjamin Yang in
the same publication conversation. The Briefs' receipts bind each review and
ruling to the corresponding exact version.

- **No. 25.** Use DVIDS image 9009505 with the standard Brief gradient and the
  reviewed 3:2 catalogue crop. It shows the Balikatan 25 exercise coordination
  center in April 2025. Direct source retrieval was limited for s5–s7, s10,
  s12–s13, s16 and s18. The ruling accepts the packet's documented evidence
  limits. [Cover receipt](docs/evidence/brief-cover-no25-2026-11-16/receipt.json)
- **No. 26.** Use DVIDS image 8834151 with the standard Brief gradient and the
  reviewed 3:2 catalogue crop. It shows the conventional submarine ROKS Ahn
  Jung-Geun in November 2024. The official IAEA agreement was available as an
  indexed original, with direct retrieval returning HTTP 403. The ruling
  accepts that access limit. [Cover receipt](docs/evidence/brief-cover-no26-2026-11-16/receipt.json)

Both image pages mark the photographs public domain. Both surfaces preserve
the photographer's credit, context caption and DVIDS non-endorsement notice.
The reviewed source use is limited to the independently worded reporting,
analysis and citations in these two manuscripts.

## 2026-11-16 — Korea MND: an oversized attachment holds one release, not the batch (engineering record of the founder's 15 November direction)

**Evidence.** Private scheduled runs 43323731703-1 (12 Nov), 43522842740-1
(13 Nov), 43644113227-1 (14 Nov) and 43767278137-1 (15 Nov) each ended
`oversized_response` with no corpus write (ledgers on
`archive/korea-policy-briefing`, rechecked 16 Nov). The collector's own 2,000,000-byte cap refused one HWPX
attachment on 12 Nov (4 selected, 3 retrieved) and two on 13, 14 and 15 Nov
(6 selected, 4 retrieved). Each run discarded the releases it had retrieved in
full. The last successful run is 43121868448-1 (11 Nov, `ok_all_duplicates`,
44 stored). The source refused nothing; no access, rights or factual check
failed.

**Cause.** Any single failure fails the whole run: "success-only atomic
collection" in the 6 October 2026 cadence entry. The byte cap is an engineering
default with no decision record. A release whose attachment is over the cap
therefore blocks every other MND release for as long as it stays in the
six-day window.

**Decision.** The founder directed this fix in the engineering session of
15 November ("Yes, fix Korea", answering "Fix the Korea collector's
all-or-nothing batch rule now, as a draft PR?"). For desk `korea` only, and for
one case only (the collector's own cap refusing a release's single HWPX
attachment, on an HTTP 200 document response, after the release page was
captured and agreed with the listing, for a release not yet in custody), the
runner holds that release and stores the run's complete releases. For that case
this supersedes the "success-only atomic collection" clause of the 6 October
entry, which is otherwise unchanged and is not edited.

- Unchanged: the byte cap; DAPA, Indonesia and JCG; every other failure, which
  still fails the whole batch, including alongside a hold; every access, rights
  and factual check.
- A held release is never stored as a record, signed or published; its
  release-page capture is kept as attempt evidence. It is listed in the
  run ledger (`attachment_holds`, `attachment_hold_items`). Under the standing
  rule that partial degradation "must be recorded in a place that survives the
  runner, and must be loud", the public slot watchdog fails while the latest
  mature scheduled slot has holds and warns on a hold in any in-window ledger
  of any origin, failed runs included; a clean later run never clears it. A
  run with holds and nothing new to store is recorded as failed.
- No ledger entry, attempt or clock is reset. The 12–15 November runs stay
  failed.
- Not decided or done: any change to the cap; collection of the releases held
  so far; any workflow dispatch or recovery run.

**Authority and effect of merge.** The founder directed the fix on 15 November
and, in the 16 November eight-desk program brief, its exact-head review and
release; merge is under the 12 November engineering delegation (collector code
for an already-activated source). The private collector checks out public
`main` unpinned, so merging takes effect at the next scheduled 17:47 UTC run.
Releases stored by a held run then reach two existing scheduled publishers:
the Daily link admission (no numeric cap) and
`korea_standing_original_text_production.yml` (eligible KOGL Type 1 original
text, at most four new per run and fifty in total), which reads the private
archive without a ledger or health gate. No factual, rights or access check
changed, and no ledger entry, attempt or clock was reset.

Details: `docs/engineering/KOREA_DESK_OPERATION.md`, "MND attachment size hold".

## 2026-11-14 — Owner: PCG 97-meter dossier evidence lane

Benjamin Yang selected the evidence approach for the private Philippine Coast
Guard 97-meter Dossier manuscripts in this task: “Option B, press attributed.”
The founder then approved the proposed rule and registry list: “Approve as
drafted.” The approval covers:

1. Attributed press reports may be carried as external sources in
   `philippine-coast-guard-97m-patrol-vessels` and `escoda-shoal-2024` only
   when the official original was unreachable, the claim names the official
   whose statement is relayed, and any characterisation that is the outlet's
   own is labelled as the outlet's.
2. The following 23 institutions are to be registered through a reviewed
   engineering change, with the desk and type assignments set out in the
   desk manifests changed with this entry, including a new
   `independent_media` institution type: `cn_ccg`, `cn_mfa`,
   `cn_embassy_ph`, `jp_jica`, `jp_mhi`, `ph_dfa`, `ph_dof`, `ph_dotr`,
   `ph_nmc`, `ph_ntf_wps`, `ph_pcg`, `ph_pia`, `ph_ptv`, `press_abscbn`,
   `press_bombo`, `press_dzrh`, `press_gma`, `press_inquirer`,
   `press_navalnews`, `press_philstar`, `press_portnews`, `press_tribune` and
   `press_usni`.
3. `reconcile_external_sources` and `docs/LIVING_DOSSIERS.md`, which describe
   external sources as official, are to be amended in the same change so the
   rule is explicit.

The rule applies to these two manuscripts only. That restriction is this
recorded decision, not a code check: once the rows exist,
`reconcile_external_sources` accepts these institutions for any dossier. Not
covered: source-use grants for corpus Records 4574 and 5283 and for the
external sources, a case-study label for `escoda-shoal-2024`, editorial
approval and publication.

Implementation (pending review, not merged): `core/domain.py` adds
`independent_media` to `INSTITUTION_TYPES`; `desks/china`, `desks/japan`,
`desks/philippines` and `desks/us-indopacific` manifests declare the 23
institutions with no sources, so nothing is collected and no desk's status
changes; the `reconcile_external_sources` docstring and
`docs/LIVING_DOSSIERS.md` state the attributed-press rule. The tracked
`pla_watch.db` is not changed: the rows reach the database only after merge,
at Daily's migration step. Public institution counts are derived from sources,
so they do not move.

## 2026-11-14 — USCC narrative path built into the shared Daily, disabled (engineering record; no activation)

**What changed.** The 7 November qualifier-based adoption candidate (PR #1000)
now runs inside the shared Daily lifecycle as family `us_uscc_press_en`, and
its separate receipts table is retired. This PR carries #1000's policy entries
and supersedes it. Adoption stays founder-reserved and takes effect only on
founder merge. The standing engineering merge delegation does not cover it.

Two identities are added to the individual holds the 4 November assessment
already names: the 26 August and 22 September releases, as third-party
expression ("Components that stay held individually", item 1).

**Engineering judgment on viability.** Proceed, as a sparse source. The path is
proven end to end on the two accepted July versions, using authentic captures
and a labelled test-double model. The listing holds 13 releases since April
2025, and only about five are plain institutional announcements; most
report-announcement releases are expected to hold as linked works. Whether to
relax that exclusion is a founder policy question. The code does not decide it.

**Not authorized or done.**
- model transmission, provider or spend;
- recurring capture;
- seeding production custody from the 3 November archive;
- the private collector and processing-matrix row;
- manifest registration;
- setting the policy flags or `US_USCC_LINKS_ENABLED`;
- any production write or publication.

Details: `docs/engineering/USCC_OFFICIAL_METADATA_COLLECTION_2026-10-15.md`,
"Implementation state".

## 2026-11-13 — Owner: temporary 125 KB delivery budget for record/476.html

The owner wrote in this task: "Approve, merge it". That approves PR #1055, which
asked: "Do you approve a temporary 125 KB HTML+CSS cap for record/476.html only
(#1055)?"

**Scope.** The allowance covers only the exact route `record/476.html`
(`RECORD_476_HTML_CSS_CAP` in `html_css_cap`, in
`scripts/verify_frontend_delivery.py`). Every other record keeps 120 KB,
including `record/4760.html`, `record/1476.html`, `nested/record/476.html` and
`record/source-476.html`. Desks, Briefs and week pages keep their caps. Hubs
keep 300 KB, individual dossiers 200 KB and `indonesia.html` 130 KB. JS caps
are unchanged. `tests/test_briefs_enrichment.py` checks two things: the
allowance covers only that route, and the page is still rejected at 125,001
bytes.

**Why.** Record 476 is the 20 May 2026 China–Russia joint statement. Its
preserved stored source text is 54,211 bytes, about 75% of the page HTML. Before
#1053 the route measured 119,344 bytes. #1053 grew `record.css` from 7,869 to
10,811 bytes. The first full Daily render of that stylesheet (`500ddba0b4`) took
the committed route to 122,149 bytes. `tests.test_briefs_enrichment` then failed
on main. That failure would have stopped the 14 Nov Daily at its offline suite,
because no qualification was reusable. The next-largest record is 101,301
bytes.

Three alternatives were rejected:
- Truncating stored source text breaks evidence preservation.
- Removing dead CSS recovers well under 2 KB.
- Compacting the shared `styles.css` is a separate site-wide change.

**Temporary, not a precedent.** The allowance leaves about 2.8 KB of headroom.
If further Record CSS growth would exceed it, reduce shared CSS weight or bring
the route back to the owner rather than raising this cap.

## 2026-11-13 — Owner: China-Singapore naval dossier revision 2 editorial approval

Benjamin Yang replied "Approve A–F", in the preparing Claude Code session, to
the approval package posted on PR #1054
([comment 6871540699](https://github.com/VSSpowerlifting/IndoPacificRecord/pull/1054#issuecomment-6871540699)).
Item A approves revision 2 of the thematic dossier at draft digest
`b4f0c9208d791b2692a819682f0899d695c3d04f08dfc9199aeacd777241b1ad`. Promotion
sets him as editor with review date 13 November and adds the x10–x17
source-use reference. The resulting approved digest is
`27debfde9d3f1f23a8eafba61fac350c94745e062ad44fcc0d2099c41ed347c2`, recorded in
`core/dossier_decisions.py`. Claude prepared the draft; an independent
fresh-context source check preceded approval. The Maritime Cooperation 2026 case
study is unchanged at revision 2 (`3f774c00…`).

## 2026-11-13 — Owner: China-Singapore naval dossier revision 2 source use

Item B of the same approval covers eight more linked official pages, x10–x17,
for this dossier only. The projection is the narrow 26 October one: attribution,
IPR paraphrase, publication date and publisher link, with no titles, text or
translations. The pages:
- MINDEF releases of 1 May 2023, 1 June 2023, 9 June 2022 and 30 May 2024;
- China Military Online (PLA Daily), 4 May 2023;
- PIONEER, MINDEF's magazine, 5 September 2024, on `defencepioneer.sg`;
- two China MND pages from May 2025.

The owner expressly accepted two hosts: the `defencepioneer.sg` link, which lies
outside the `www.mindef.gov.sg` link gate, and the attribution of China Military
Online to `cn_cmc_political_work`. Source projection digest:
`a1d0a66c2f26a82e1f156766d057fd4745c709b4dbdb80044f764f9ba1dd1c22`, covering
13 records and 17 linked pages.

## 2026-11-13 — Owner: dossier-only MINDEF hold refinement, held related Brief, 230 KB dossier budget, release

The same "Approve A–F" reply covers the remaining items.

**C. MINDEF records.** The owner confirms that the 25 and 26 October grants and
the 9 November MINDEF decision cover records 4452, 4454, 4466, 4472, 4849 and
4911 in the dossier projection. He also adopts `core.dossiers.mindef_dossier_hold`.
A MINDEF `sources[]` entry is exempt from the #913 whole-work hold only when its
exact `SOURCE_USES` binding exists; anything else holds the whole dossier.
`editorial_hold()` is unchanged for Briefs and Timelines. False-hold evidence:
on main `4f49720ad5` a clean production render omitted both approved dossiers.

**D. Held related Brief.** Brief No. 15 stays held, because its trail carries
MINDEF titles, and both dossiers render without a link to it.

**E. Budget.** The individual-dossier HTML+CSS cap rises from 200,000 to 230,000
bytes (`scripts/verify_frontend_delivery.py`). Revision 2 measured 217,425 bytes.
Every other route keeps its cap.

**F. Release.** The owner authorizes merging #1054 pinned to a verified exact
head. Release goes through the existing Daily/Pages path as the single public
writer, followed by HTTPS readback and a check that both editions survive the
next normal Daily.

## 2026-11-13 — Reader polish: five-item navigation, Record page order, plain-language citations (pending review)

Supersedes the navigation order in the 2026-09-27 entry ("Navigation", item
2) once merged. Every address is unchanged.

1. **Navigation.** Records · Briefs · Desks · Methodology · About. "Briefs" is
   the destination formerly labelled "Analysis" (`analysis.html`). Sources and
   Coverage are reached from Methodology (which they mark as current, and
   whose header links to both), Team from About. The footer gains "Reusing
   this material" (`about.html#reuse`); it makes no blanket statement about
   who owns source material.
2. **Record page.** Publisher and original source first, then one action row
   (Open original source · Cite this record · Copy link), then a list of the
   material available on that page. Machine output gets one explanation where
   it first appears, linked to `methodology.html#evidence`. Technical
   provenance stays in one closed disclosure (`#record-provenance`).
3. **Citations.** The corpus citation reads "Records archive, snapshot of
   {date}" instead of "Research Atlas corpus"; the as-held citation names the
   archive snapshot and its record count. The source-text citation is
   unchanged.
4. **Home search** submits `scope=all`, so it searches every preserved
   record, as its caption now says, instead of only the Research focus.
5. **Records, not texts.** Archive entries are called records, because some
   hold only a publication's details and no source text. When a search finds
   nothing, the finder offers one recovery that fits its scope: from the
   Research focus, search the full record; from a wider scope, clear the
   search and filters (the scope is kept). Either way, focus returns to the
   search box, as it does after the other filter controls.

Reuse wording on About summarizes `CONTENT_AND_DATA_RIGHTS.md` §1–5 in plain
language and adds no right. It does not say that publishers own every text,
quotation or image: source material stays subject to whatever law, licence or
terms apply. Notices that qualify one source stay beside that source's
material. Whether machine-generated summaries, translations and explanations
may be reused is a separate, undecided policy question; the page says only
that its summary does not cover them.

## 2026-11-13 — Owner: temporary 130 KB delivery budget for indonesia.html

The owner wrote in this task: “I approve a temporary 130,000-byte HTML/CSS
cap for indonesia.html only, with the compaction already on #1052.”

**Scope.** The allowance applies only to the root `indonesia.html` route
(`scripts/verify_frontend_delivery.py`, `INDONESIA_HTML_CSS_CAP` in
`html_css_cap`). Every other desk page keeps 120 KB, as do any nested path
named `indonesia.html`, records, Briefs and week pages. Hubs keep 300 KB,
individual dossiers keep 200 KB and the JS caps are unchanged.
`tests/test_briefs_enrichment.py` checks two things: the allowance covers only
that route, and `indonesia.html` is still rejected at 130,001 bytes.

**Why.** Each verified Kemhan link admitted to the Indonesia desk page adds
another row, and nightly batches have run from 1 to 6 links. Bot commit
`dd89e95e24` took the page to 122,109 bytes, which failed the Daily offline
suite. #1052 compacts each row's markup and keeps, for every link:
- its source identity;
- the official URL with `rel="noopener noreferrer"`;
- the "Kemhan Berita official source" label;
- the publisher;
- the `<time datetime>`.

The links now open in the same tab, and the repeated "Official date" label
appears once, above the list.

**Measured at approval.** The committed route is 119,172 bytes:
- 72,834 bytes of HTML
- `styles.css`, 31,620
- `surfaces.css`, 5,630
- `indonesia-shell.css`, 3,672
- `desk-references.css`, 3,561
- `fonts.css`, 1,855

A fresh preview render measures 118,824 bytes. A new row costs 503 bytes at
the average URL length and 664 at the longest. A simulation on the committed
page measured two scenarios:
- the pending Latopsfib machine card (989 bytes): 120,161;
- that card plus six longest-URL rows: 124,145, which leaves 5,855 bytes
  under the cap.

**Temporary, not a precedent.** At the recent mean of 2.4 links a night
(about 1.2 KB), the headroom left after the card lasts about a week. More
machine cards, up to the desk's five, would use some of it. The lasting fix
is to move older admitted links to their own route. That change touches the
link-production workflow's row check and the readback contracts. Before the
headroom runs out, return to the owner rather than raising this cap.

## 2026-11-13 — Indonesia Kemhan QA: "diselenggarakan" supports held/conducted; "pembinaan latihan" is exercise development

**Evidence.** No Kemhan record has completed since the 23 October Record. The
signed `envelopes/id_kemhan_news.json` on `state/shared-daily` still carries
only that record, and the live queue has one `complete` entry. Every preserved
private reading since 29 October (processing runs 40961161769–43322968930) was
replayed under current `main` with every QA failure collected, not only the
first. Two faithful renderings were held:

- English "held" or "conducted" for `diselenggarakan` ("organised, held"):
  the Japan Self-Defense Forces Day Reception record (run 43156498603) and
  Latopsfib TA 2026 (run 43322968930), on `daily_completed_action_unsupported`.
- "exercise development activities" for `pembinaan latihan` in the Latopsfib
  private translation, on `daily_cross_passage_claim_unsupported`.

**Correction.** The 12 November entry below says Latopsfib held "only
because" of the thousands separator. QA stops at the first failure. With
every check collected, that reading also held on the two codes above, so #1043
alone could not have released it.

**Decision.** `processing/indonesia_quality.py` adds `diselenggarakan` and
`menyelenggarakan` to the passage-local support verbs for "held" and
"conducted". They are the same completed-event class as `digelar` and
`menggelar`. It adds "exercise development" and "training development" ←
`pembinaan latihan` to the existing exact-phrase `LOCAL_DEVELOPMENT` pairs.
The quality digest moves to `id-quality-v8`.

Each rule needs its Indonesian wording in the cited passage itself. New tests
show that the following still hold:
- a planned event (`akan diselenggarakan`);
- a held claim without a local event verb, or with the verb only in another
  passage;
- every other outcome word;
- any other "development" claim.

`melakukan`/`dilakukan` ("do", "carry out") is deliberately not support for
"conducted". So the Magelang record's "conducted an inspection" still holds,
as do its institution-form holds.

With the change, the replay releases only the 12 November Latopsfib reading
through QA, the output validator and signing. Every other hold is unchanged.
The prompt, model, budget, call ceiling, attempt history, ledger and the
Yonif TP 880 exclusion are unchanged. The next scheduled run makes a fresh
model reading, so this replay is not a delivery claim.

## 2026-11-13 — Complete Brief citation-only Archive coverage without expanding source rights

**Founder instruction.** Benjamin Yang requested completion of the outstanding
manual-source-to-Archive workflow after reviewing the explicit distinction
between merged official-source citation Records (#952) and unfinished
independent-source/held-convergence candidates (#970 and #961). The selected
scope is publisher references already included in **approved human Briefs**,
not a standalone intake of arbitrary internet documents.

**Decision for the review candidate.** Eligible official and independent
publisher references may yield typed, metadata-only citation Records in the
existing Archive, with Brief ↔ Record backlinks and one URL-keyed identity.
Independent journalism remains identified as independent reporting, never
as government primary evidence or an IPR-verified Record. Pages may repeat
only the citation metadata already published in the approved Brief; they
contain no copied source body, excerpt, summary, translation, media or
private verification evidence. The prior 1 November independent-reference
external-only rule is proposed to be superseded **only for this bounded
metadata-only publication use** upon adoption of the reviewed implementation.
This records the founder's product decision; it does **not** itself establish
a new legal/publisher use right. Exact source-specific law, terms, restrictions
and applicable releases continue to govern.

**Retained boundaries.** MINDEF standalone citation-page exclusion and
Vietnam MPS/MOIT/VPCP public-title holds remain; both apply to protected
subdomains. An already permitted IPR public Record may receive a citation
backlink rather than be duplicated. Do not treat link metadata as authentic
original-document custody, automatically completed desk operation, or
independent source verification. No new model call, collector, independent
document upload mechanism, database admission, spending, private custody,
source activation, editorial approval or deployment is authorized.

**Implementation and release boundary.** The fresh integration candidate is
[#1046](https://github.com/VSSpowerlifting/IndoPacificRecord/pull/1046),
replacing the stale implementation candidates #970/#961. Review its
source-use change, actual code, held-source negatives, full final-head CI and
Archive render/readback before any authorized merge and release. The wider
eight-desk standing engineering release delegation does not itself approve
this separate editorial/Archive policy change or publish a Brief.

## 2026-11-12 — Indonesia Kemhan QA: a whole number grouped in threes is one value in both languages

**Evidence.** The first `id-analysis-v6` run (private processing run
43322968930) produced no name hold. One record held on
`daily_quantity_or_date_unsupported` only because the cited passage wrote a
count with the Indonesian thousands separator and the English wrote the same
count with a comma; the validator compared the two strings exactly. The other
two holds that run were an institution form and an incomplete analysis.

**Decision.** `processing/indonesia_quality.py` canonicalises a complete
three-digit grouping with one separator throughout to its digits before
comparing. Decimals, times, mixed or partial groupings and leading zeros stay
exact, and a different count still holds. No other check, the prompt, model,
budget or attempt history changes; the held record is retried on its ordinary
schedule, not reset.

## 2026-11-12 — Indonesia Kemhan: id-analysis-v6 adds a final local-name check; QA unchanged

**Evidence.** Fifteen preserved private Kemhan readings (runs 3–12 November)
were replayed against the unchanged validator. Nine were routine relevance
rejections. Of six that passed relevance, none passed QA: four held on
`daily_name_or_office_unsupported` because a sentence carried a personal name
or unit designation absent from its one cited passage (the passage gave only
an office or no unit), one on `daily_institution_form_not_local`, and one on
both that and a missing Kemhan attribution. Retries of one original repeated
the same hold three times. These are model outputs breaking a rule the v5
prompt already states mid-prompt; the validator behaved as designed.

**Decision.** The analysis prompt becomes `id-analysis-v6`: the same rules,
plus a closing check placed directly before the passages that each sentence
contains "Kemhan" and that every personal name, unit name, abbreviation and
identifier is spelled in its cited passage. The validator, model, two-call and
$0.35 per-run bounds, attempt counts, exclusions and the released v4 Record
are unchanged. v5 was never released and is no longer admissible. Whether v6
raises the pass rate is not yet observed.

## 2026-11-12 — Founder: standing engineering merge and release delegation for the eight-desk program (effective on founder merge)

**Direction.** The founder delegated sustained engineering ownership of the
eight-desk operational milestone: choosing priorities, implementing, and
merging and releasing routine engineering changes in the public and private
repositories without a per-PR decision. The founder asked that the delegation
first be reconciled with existing rules and approved once.

**Decision.** `AGENTS.md` gains "Standing engineering merge and release
delegation — eight-desk program". It delegates engineering merges under
exact-head CI, pinned merges, ownership and post-release readback conditions,
and the running of existing workflows for already-activated sources within
existing budgets. It does not delegate governance or policy, source rights,
first activation of a source/model/public release, budgets, the deferred
Singapore pilot, DAPA authority, external contact, human editorial publication
or destructive actions. No runtime behaviour changes with this entry.

## 2026-11-12 — Vietnam Daily: a low-stage flag is withheld, not the record (proposed; adopted by founder merge)

**Evidence.** Private scheduled Vietnam collection missed logical slots 9–11
November because an offline pin-guard test failed after a Singapore
dependency was added; the guard was fixed on 12 November and the three slots
were recovered by manual dispatch (private runs 43287107934, 43288000522,
43288797269), then processed by bridge run 43289878484. Of six new Ministry
of Public Security items, two were screened out, one awaits a second pass and
three were held solely on `E_FLAG_LOW_STAGE`. Across the ledger that code
appears in 13 of 21 MPS holds, and is the only failure in six.

**Cause.** The analysis prompt permits a flag on a meeting or announcement
"only when they record a specific decision"; the rubric held every such flag
for a person. The two rules disagreed, and the disagreement withheld factually
clean summaries.

**Decision.** From rubric `vn-qa-2026-11-12.1` the model's flag on a
`meeting`, `announcement` or `other` report is not published and its flag
reason is dropped; the record itself is no longer held for that alone. Every
factual check (numbers, dates, names, acronyms, inflation, outcome claims,
attribution) is unchanged, and a flagged result still requires the
independent second pass. The withheld flag is recorded in the private QA
detail. Items already held stay held: no ledger entry or attempt is reset.

## 2026-11-12 — Singapore MINDEF pilot retry held; switches off

The authorized single retry of `6nov26-nr2` on `sg-analysis-v3` ran in private
run 43276741401 (two model calls, estimated $0.015 of the $0.35 cap). The
earlier `daily_quantity_or_date_unsupported` hold did not recur, but QA held
the result at `daily_explanation_word_limit` (summary plus flag reason over 90
words). Nothing was signed or published. The three Singapore policy switches
and the private `SG_MINDEF_DAILY_ENABLED` variable are false again.

The run also stopped at `daily_bridge_key_invalid`: no
`DAILY_SG_MINDEF_RELEASES_KEY` secret exists in either repository, so the
private ledger commit was skipped. The second attempt is preserved only in
that run's private artifact; the committed ledger still records one attempt.
A further attempt needs separate founder authorization, the signing secret,
and a prompt or limit decision for the word-limit hold.

## 2026-11-12 — Founder: one retry of the Singapore MINDEF one-original pilot

The 11 November pilot of `6nov26-nr2` held at `daily_quantity_or_date_unsupported`.
The cause was the evidence splitter: under `sg-analysis-v2` passages were cut
mid-sentence, so the model's sentences drew a date and names from neighbouring
passages. Commit `3daf092eb4` packs whole sentences (`sg-analysis-v3`); that
version has never run for Singapore.

The founder authorized **one retry of the same original only**, maximum $0.35
estimated model spend, exclusions `15aug26-speech` and `16sep26-speech`
unchanged. The earlier attempt stays in the private ledger; it is not reset.
The three Singapore policy switches are true for this attended run and return
to false by a reviewed change after public readback or a hold. Singapore
remains a registered attended pilot: the scheduled Daily's gate stays closed,
and no recurrence, additional record or backfill is authorized. Factual QA is
unchanged; a second hold ends the retry.

## 2026-11-11 — Founder: standing publisher permissions for six source families (adopted by founder merge of PR #1033, 12 November UTC)

**Attestation.** In the 11 November eight-desk completion brief the founder
states that standing publisher permission now exists for six families:
**Armed Forces of the Philippines (AFP)**, **Philippine National Security
Council (NSC)**, **Indonesia Kemhan**, **Vietnam MPS**, **Vietnam Government
Office (VPCP)** and **Global Times**. The founder's requests explicitly named
automated and recurring collection, archival retention, AI-assisted
processing, rehosting and future commercial publication, and each institution
affirmatively accepted them. No further publisher confirmation is required
for those uses.

**Scope.** Each permission covers eligible material the publisher itself owns
or controls, across its sources and publications. Kemhan's covers Berita and
Siaran Pers alike. Global Times' covers its publications generally, not only
the Defense section. Do not read any of the six narrowly or impose blanket
restrictions on publisher-owned material. The underlying correspondence is
held by the founder in restricted custody. It is not in this repository, was
not examined by the engineering agent that prepared this entry, and must not
be copied into public files, fixtures, commits or PR text.

**Effect on source-use evaluation.** For these six families the permission is
an evidenced, source-specific legal basis under `CONTENT_AND_DATA_RIGHTS.md`
§7. Agents must not open new permission inquiries for them, treat them as
link-only by default, or cite the earlier "assessment, not publisher licence"
wording as a continuing rights limit. Earlier decisions for the same families
remain the record of what was decided then and of the quality, identity and
exclusion holds they created.

**What this entry does not change.** It is a rights record, not an activation.
Each of the following still needs its own reviewed engineering change and,
where money or publication is involved, the applicable founder authorization:

- deployed runtime controls: the 90-word explanation ceilings, private-original
  boundaries, public title/body/translation/media exclusions, sealed Vietnam
  source-use policies and the Global Times hold switch;
- per-run spending ceilings, retry budgets and attempt history;
- factual-QA, issuer/identity, version and template holds, and existing
  exclusions (`afp:1418`, the Kemhan Yonif TP 880 item, NSC host-versus-issuer
  treatment, VPCP document-type and page/coverage checks);
- material genuinely owned by a third party and embedded in a publisher page
  (for example credited wire copy or agency photographs), which a publisher's
  permission does not by itself cover. This is an exception for identified
  third-party ownership, not a default restriction on the publisher's own
  text, images or media;
- publisher access controls. The NSC host has answered automated requests with
  an access challenge since 5 November; permission to use content is not
  permission to circumvent that, and the remedy is a publisher-side allowance;
- IPR's approved source roster. Broader permission scope (Kemhan Siaran Pers,
  other Global Times sections) does not add a family to the roster or
  authorize production activation; the currently approved families are
  implemented first. Other publishers, including MOIT, are outside this entry.

**Next bounded engineering uses of this record**, each a separate PR: public
original text and titles for AFP, NSC, Kemhan Berita and MPS through the
existing permitted-component projection; VPCP public document text; release
of the Global Times hold with its historical-exposure note; source-specific
replacement of the 90-word ceilings.

## 2026-11-11 — Founder: minimum operational desks and proportional process controls

**Milestones.** The initial desk objective is one genuinely operational
original-backed source family for each of eight desks. All sixteen families
in the original 2 November roster remain the **full-coverage** milestone.
Neither milestone is satisfied by metadata-only links, mock production,
unverified PRs, deployment alone, or false completeness claims. One qualifying
family must have lawful/authentic original retrieval and versioned custody,
accurate permitted substantive processing and QA, authenticated admission
through the existing shared Daily, a real deployed Record/desk/Archive/search
and independent HTTPS readback, and a subsequent genuine unattended cycle
with honest failure/quiet/hold recovery. Family scope and gaps must be visible
to readers; family-specific permissions and holds remain in force.

**Remove obsolete operations friction.** Seven-/thirty-day prelaunch waiting
periods and Day 7/14/30 ceremonial reviews do not govern source promotion.
The former requirement for seven consecutive eight-desk Daily runs before a
new workflow file may even be considered is also retired. Reuse existing
shared workflows before proposing another; new source activation, schedule,
model/provider use, production change, paid work, deployment and editorial
publication still require their actual separate authority. Do not create
parallel engines, recurring per-record founder signatures, repeated publisher
letters for an already established lawful standing scope, needless full-suite
replays on unchanged data-only Daily, duplicate cross-desk integration PRs,
new checklists, or invented qualification streaks. Actual source exception
review, authentic captures, provenance hashes, factual QA, budget/retry history,
CI final-head evidence, recovery and the last-good published site remain.

**Processing-cap review, before throughput changes.** The shared private
intake currently hard-codes exactly one record per run (including an input
policy validator), rejects title+body beyond 16,000 UTF-8 bytes and checks
machine explanations against a shared 90-word limit. These are **not**
universal legal safe harbors, and can strand otherwise eligible originals.
Challenge them with an evidence-based, tested adaptive throughput design
under the *existing* total per-run cost/retry/call budget, and complete,
source-version-aligned processing of longer documents in authorized,
deterministic sections. Allow sufficient independent explanation to preserve
substantive facts without unnecessary filler. Preserve source-specific
binding limits: the attended Singapore pilot was expressly one original
and remains ended/held; NSC and Kemhan decisions explicitly specify the
one-record and 90-word bounds; DAPA model rights remain disabled; each
Vietnam/Korea/China/Japan/USCC policy is evaluated independently. Proposed
capacity changes are not an immediate authority to spend, increase retries,
transmit previously excluded text, extend a licence, alter deployed switches,
or relax evidence coverage and factual QA. Make source-specific decisions
and negative tests before any corresponding runtime change.

**Governance implementation.** Update canonical instructions, the eight-desk
plan, retired legacy launch guidance and its truthful tests in a bounded
reviewable integration. Finish this cleanup phase before a read-only focused
eight-desk original-to-reader review. The adoption of the initial milestone
does not itself certify any desk or authorize the cleanup PR's merge/release.

## 2026-11-11 — Founder: AFP and Kemhan Berita Daily capacity (adopted by founder merge of PR #1032, 12 November UTC)

Under the 11 November processing-cap review, `ph_afp_articles` and
`id_kemhan_news` may process **up to six records per private run**, two model
calls per record, inside the **unchanged $0.35 estimated per-run reservation**.
This supersedes only the words "one record" in the 27 October Kemhan decision
and the one-record value in the AFP policy. Unchanged: the 16,000-character
input bound, the 90-word explanation maximum, factual QA, the five-failure
pause, retry and attempt history, `afp:1418`, the Kemhan Yonif TP 880
exclusion, private-original custody and every activation switch. A record
whose worst-case reservation does not fit the remaining run budget waits for
the next run without a counted attempt, so typical runs complete two to four
records. NSC, Korea DAPA and Singapore MINDEF stay at one record. The
`owner_decision` strings in `config/philippines_daily_policy.json` are left
byte-identical because they are part of the released-Record binding; this
entry is the authoritative capacity decision. This is not authority to spend
outside the scheduled private runs, to backfill, or to reset any hold.

## 2026-11-11 — Founder: Singapore MINDEF one-original pilot ended at the QA hold

The `6nov26-nr2` pilot ran once (estimated $0.0129 of the $0.35 cap) and stopped
at the private quality hold `daily_quantity_or_date_unsupported`; the signed
envelope held no records and no Record was released. The founder accepted the
hold and ended the pilot. All three Singapore policy switches are set false;
`owner_decision`, the exclusions, the spending limits and other desks are
unchanged. No retry or activation without a new explicit founder authorization.

## 2026-11-09 — Founder: Singapore MINDEF standing substantive source-use decision

The founder confirms he has an established written MINDEF media-relations
relationship, including direct contact, and affirms a later standing publisher
reply granting all future linking requests and broader assistance. In IPR's
source-use decision, he expressly accepts **eligible MINDEF-owned official
release original custody**, **bounded external AI processing** and
**independently written, attributed public factual explanations**, in addition
to official outbound links. This supersedes the old assumption that MINDEF
must remain link-only or obtain article-by-article publisher permission.
No contact details, private correspondence or phone number are copied here.

**Evidence classification:** the founder supplies/attests the later wording,
but this public repository has not independently inspected the original
publisher transport or authenticated the later message's complete context.
Do not claim MINDEF enumerated or separately signed off each technical use;
this entry records the founder's source-specific interpretation and decision.
The October 29 two-link reply remains preserved as a historical narrower
grant, while the November 7 standing-link decision is already merged as #1004.

**Implementation scope:** retire the obsolete categorical MINDEF acquisition,
model and machine-Record exclusions and replace them with authenticated
permitted-component processing in the existing shared Daily system. Protect
original text and third-party media from public republication, preserve
damaged-source holds, original identity/version custody, publisher access,
factual QA, cost/retry constraints and governed publication.

**Authority boundary:** this decision authorizes scoped policy/engineering
implementation and review, **not** a new paid model call, production collection
activation, source-hold reset, historical database or Pages mutation, merge,
deployment or human Brief publication. Those operational changes remain
separately authorized and live-verified.

## 2026-11-09 — Founder: Japan original-text scope expansion and JCG HTML-only standing eligibility

Benjamin Yang, Founder & Executive Director, approved advancing Japan based on authentic, genuinely accessible official source text rather than an arbitrary PDF-only certification rule or a requirement to process all attached media. This amends the 2 November eight-desk source scope for **Japan only**; China and other desk scopes are unchanged.

**Japan MOD:** First-party ministry news originals can qualify from authentic PDFs **or** authentically served, complete HTML original pages. Both Japanese and English first-party MOD text are in scope when their source family, version, issuer, actual access and PDL1.0 exceptions qualify. Challenged MOD HTML pages remain honestly unavailable; the policy change does not circumvent a challenge or make the PDF-specific collector an HTML processor. Text-only source-grounded explanations do not require the project's custody, licensing or reproduction of unrelated photographs, figures or attachment media. Actual external-model and unattended publication activation require the relevant existing operating checks and authorization.

**Japan Coast Guard:** Exact first-party English release HTML text is an independently qualifying government original, subject to official JCG PDL1.0, attribution, version integrity and actual text-specific exceptions. Linked PDFs, photographs, inaccessible unrelated HTML routes, and legacy PDF completeness checks are **not prerequisites** to qualify or publish an independent, clearly scoped HTML-text-based Record or machine-labeled explanation. Any material found only in linked PDFs is outside the HTML original; the Record must not claim full HTML-plus-PDF coverage. The existing shared standing-source-rights contract now has a JCG text-only policy. Old Day 7/14/30 checkpoint and 30-day launch waits are retired as compulsory new promotion gates, but real recurring retrieval, integrity, QA, spending and deployed readback remain required. Existing source-specific historical evidence and holds are preserved.

**Other desk priorities reaffirmed:** MND, AFP, Indonesia and Vietnam should progress through current operational evidence and QA; DAPA advances using previously accepted standing conditional Type 0 eligibility and its disabled shared-lifecycle integration, with actual paid model use and live publication separately controlled; NSC should investigate the legitimate PIA-hosted channel while preserving NSC-issuer verification and site-access rules; the U.S. Desk should advance its Commission-authored USCC substantive path; China is **left unchanged**. Singapore's separate founder instruction is recorded in issue #673.

This ruling approves scoped policy implementation/review, **not** a production collector switch, paid model call, source-output release, editorial publication, merge of an unverified implementation, or site deployment. Retire superseded artificial rules while keeping actual publisher access, third-party media, provenance and quality protections.



## 2026-11-07 — Brief No. 24 editing and analysis credit

After Brief No. 24 went live, Benjamin Yang, Founder & Executive Director,
directed and authorized a role-specific **Editing** and **Research and analysis**
credit for Benjamin Yang on this article. Dylan Tanzi remains the **sole
bylined author**; Benjamin Yang is not added as a co-author. These are two
existing non-author credit roles, not a new publication role or author identity.

The correction changes only the `editorial_credits` field, which the existing
Brief renderer displays as "Edited by Benjamin Yang" and "Research and analysis
by Benjamin Yang". The headline, article body, paragraph support, all six
publisher references, source-use terms, issue identity, cover, catalogue photo,
author biography and sole-author citation are unchanged.

Because the canonical editorial fingerprint includes credit fields, the earlier
fingerprint `3b38dbf6…` is superseded by
`3743f5ad02dbf30a5f0f6f8284de48ff917342a726dcc00932334fde211c2453`.
The presentation sections and excerpts are unchanged; only their manuscript
binding changes, yielding digest
`a7c41b95e80011e00d409c56345ff4a1bac051f998fa06efaa4f14c5e3b34bf8`.

The founder's new instruction authorizes the added credit, **not a new review
of the underlying official sources or a new inspection of the revised rendered
page**. The prior source, policy and presentation assessment remains applicable
only because all substantive reporting and image/rights evidence is unchanged.
The revised render and current-commit release checks must pass, and the public
credit display must be independently read back after deployment. Do not count
this correction as a new human fact-check or a second article.

## 2026-11-07 — Brief No. 24 sole authorship: Dylan Tanzi

Benjamin Yang, as Founder, directed and approved on 7 November 2026, in his
written release instructions to the release agent (not posted publicly), that
Dylan Tanzi is the sole author of Brief No. 24, "Singapore and Indonesia Fly
Their First Joint Fighter Patrol". Benjamin Yang is removed from the byline and
from all public author metadata. The approval is the founder's own; it does not
come from Dylan Tanzi or anyone else.

- Credit: `author_name` Dylan Tanzi, `author_title` Lead Research Analyst,
  `author_bio` the canonical `site/preview/staff.json` biography, which Brief
  No. 20 also uses. The separate co-author `research_contributor` record is
  removed, including its different biography.
- Unchanged: headline, dek, all nine paragraphs, including the paragraph 6
  paraphrase, all six publisher references, `paragraph_support`,
  `manuscript_sha256`, issue number, cover and caption. A script compared them
  with the previous revision and found them byte-identical.
- Fingerprints: the editorial fingerprint binds credit fields, so it changed
  from `21ab36ab…` to the value now in the sidecar. The presentation digest
  changed from `d45f371e…` because only its `manuscript_fingerprint` binding
  changed; headings and excerpts did not. The earlier values are superseded, and
  the earlier PR #1005 receipt (comment 6715346963) covered the co-authored
  byline at those digests only.
- What the rebound `editorial_review` checks rest on:
  - `original_language`, `claim_support`, `chronology` and `limited_source_use`
    are carried over from the founder's 7 November review of the unchanged
    reporting. There was no new source review.
  - `authorship` rests on this instruction.
  - `manuscript_fidelity` and `rendered_review` rest on the automated render and
    `manuscript_html_errors` checks of the final revision. They do not rest on a
    new human inspection of the page.
- The `policy_ruling`, presentation approval and publication approval are
  rebound to this entry on the founder's authority in the same instruction.

This entry does not change the factual conclusions or the source-rights position
recorded in `docs/PATKOR_BRIEF_RELEASE_2026-11-07.md`.

## 2026-11-07 — Brief No. 24 Patkor Indopura context cover

Benjamin Yang, as Founder, approved DVIDS photograph 8879603 for both Brief
No. 24 surfaces in his written release instructions of 7 November 2026 (given to
the release agent, not posted publicly). The image shows Indonesian F-16s on a
separate 19 February 2025 refuelling mission, not the November 2026 patrol, and
the caption says so. It uses the centred 3:2 card and the standard CSS gradient.
His separate visual check of the numbered cover and catalogue card is recorded
on PR #1005 when he gives it. See the
[image evidence](docs/evidence/brief-cover-patkor-2026-11-07/README.md) for
source, rights, retrieval and limits. This decision does not attest the patrol.

## 2026-11-07 — Founder: retire MINDEF two-URL outbound-link limit (adopted)

Adopted 7 November 2026 by Benjamin Yang, Founder & Executive Director (PR
#1005, comment 6715346963), "based on the permission wording previously
supplied, with the original later correspondence still unverified". He did not
personally authenticate the later MINDEF reply, and nobody else has. This ruling
satisfies the review requirement below on the founder's authority; it is not an
original-evidence confirmation. Outbound links only; no reproduction rights.

Original candidate text:

Founder supplied text attributed to a new MINDEF response granting all linking
requests, including future requests, and instructed removal of the internal
page-by-page link policy. The underlying message, sender and original channel
have not been independently inspected. Propose replacing the exact two-URL
allowlist with official-host HTTPS URL validation; this is a source-rights
change requiring PR review and original-evidence confirmation before adoption.
No copied correspondence or private contact information is public.
Preserve text/media, model, collection, public-data, source integrity and cost
holds. No Brief editorial attestation, issue number, merge, activation, deploy
or public release is authorized by this policy candidate.


Newest first. Record decisions that constrain future work. Entries below
2026-08-27 were written under the predecessor name, China Mil Watch, and are
preserved as written.

## 2026-11-09 — Founder: Singapore MINDEF standing authorization; disabled integration

**Decided (founder, 9 Nov 2026):** MINDEF runs as one disabled-by-default shared
`DailySource` (`sg_mindef_releases`) under the founder's standing authorization
for private original custody, bounded model processing and independently written,
MINDEF-attributed explanations. The founder's interpretation is recorded as such;
no private correspondence is reproduced. Original text and third-party media stay
private, the two excluded speech releases stay excluded, and Briefs/Dossiers stay
human-controlled. Migration m0022 adds the link-only parent and re-issues the staged
boundary triggers whose permitted-row predicate had been frozen as `0`. **Not authorized:**
merge, deployment, collector or schedule activation, paid processing, production
writes, publication. See
[decision](docs/engineering/SINGAPORE_MINDEF_DAILY_COMPLETION_2026-11-09.md).

## 2026-11-07 — Brief No. 23 archival Liaoning cover

Benjamin Yang approved the Japan Joint Staff May 2022 Liaoning/J-15 image for
both Brief No. 23 surfaces, the centered 3:2 card, restrained CSS gradient and
archival caption in [PR #1003 comment 6712855433](https://github.com/VSSpowerlifting/IndoPacificRecord/issues/1003#issuecomment-6712855433).
The image is context, not the November 2026 deployment. See the
[image evidence](docs/evidence/brief-b-cover-2026-11-07/README.md) for source,
rights, retrieval and limits. This decision does not attest deployment.

## 2026-11-07 — Founder: DAPA standing conditional eligibility; disabled integration

**Decided (founder, 7 Nov 2026):** under option A, standing conditional
eligibility replaces per-release source-use signatures, including for
`156788018` when its exact version qualifies. A version is eligible only when
it authenticates the preserved page's Type 0 text mark, the page-to-HWPX
attachment binding, the sole DAPA issuer and the approved lead/body scope;
joint, ambiguous, changed or excluded material stays held and public
originals stay link-only. Page-to-attachment binding does **not** prove licence
equivalence: this accepts the documented interpretation and does not claim
equivalence was verified. The DAPA profile is integrated into the shared daily
lifecycle **disabled by default** (all policy flags false, desk unregistered;
m0021 is not yet in production; the daily workflow applies it on the first run after merge, and a scratch-copy rehearsal preserved every existing row). **Model pair approved (same day):** `claude-haiku-4-5-20251001` relevance and
`claude-sonnet-4-6` summary under the 0.35 USD per-run guard; this authorizes no
call or spend. **Not authorized:** provider terms, private or public processing, activation, merge or deployment. See
[decision §8–§9](docs/engineering/KOREA_DAPA_SOURCE_COMPLETION_DECISION_2026-11-04.md#9-shared-pipeline-integration-7-nov-2026-and-activation-proposal).

## 2026-11-07 — Founder: USCC standing-family adoption and qualifier prepared for review

Benjamin Yang directed that the standing-family assessment approved on 11-04
be prepared for adoption together with its implementation as one review
candidate, replacing the offline adapter's exact-two-version limit for
qualifying routine releases. `core/uscc_offline_input.py` now implements the
six documented checks (policy `uscc-standing-family/1`) and records each
qualification as a hash-only receipt keyed to an already admitted
`uscc_official_source_records` row. A hold is recorded, never auto-reopened;
a changed version needs explicit supersession of the latest receipt; the
June 25 release stays individually held. The two previously accepted versions
are retained only as a test regression fixture, and the runtime allow-list file
is retired.

**Adoption takes effect only when the candidate PR is merged.** This entry
does not approve the merge and authorizes no model transmission, provider
handling, spending, new acquisition, recurring collection, activation,
publication or deployment. Public scope remains the official metadata link;
the 90-word attributed-note cap is an output limit, not a legal basis.

## 2026-11-04 — Founder: USCC standing-family assessment text approved (PR #987)

Benjamin Yang approved in chat the text of
[PR #987](https://github.com/VSSpowerlifting/IndoPacificRecord/pull/987)'s
standing-family assessment for unsigned, Commission-issued institutional USCC
press releases, as set out in
[the assessment](docs/engineering/USCC_OFFICIAL_METADATA_COLLECTION_2026-10-15.md#standing-family-assessment--founder-approved-text-pending-merge-4-november-2026).
It extends the 11-03 exact-two assessment on a **rebuttable, evidence-based**
footing: 17 U.S.C. §105 as the Copyright Office's Compendium (Third) §313.6(C)(1)
applies it to federal commissions and Congress, with actual release authorship
left an evidence question (no blanket public-domain clearance). A routine new
release qualifies without per-record founder approval only when first-party
identity, official narrative, verifiable structure, Commission-only authorship
indicators, access conditions and source-specific exclusions all pass. A changed
version of an existing release keeps strict version-integrity review. Contractor
or third-party expression, quotations, attachments and linked works, media,
boilerplate and unsupported components stay held individually. The 90-word
attributed-note limit is a size cap, not a legal authorization.

**This approves policy text only.** It does not approve merging PR #987 and
authorizes no code change, family qualifier, model transmission, provider
handling, spending, recurring collection, activation, publication or
deployment; each stays separately governed. The offline adapter still admits
only the two exact accepted versions. June 25 and every excluded component stay
held. The text takes effect in the repository only if PR #987 is merged.

## 2026-11-04 — Owner decision: Korea DAPA source family, option A (partial)

**Decided (Ben, in chat, 4 Nov 2026): option A** of the
[decision candidate](docs/engineering/KOREA_DAPA_SOURCE_COMPLETION_DECISION_2026-11-04.md).
For DAPA-authored prose in the linked HWPX, the published KOGL Type 0 text
notice may be relied on **per version**, only when the notice replays from the
hash-bound preserved page, the issuer is structurally sole, and the candidate's
screens pass. This permits private inference/translation and independently
worded, attributed explanations as source uses. Public originals stay
link-only. Issuer identity rests on the portal statement and HWPX structure,
and the 28 October capture is distinct from today's terms.

**Still open:** (2) whether public originals stay link-only under the 17 October
policy (option A assumes they do; not separately confirmed); (3) model input,
provider and cost; (4) a standing replay-plus-screens rule versus per-version
sign-off. **Not authorized:** source activation, a DAPA policy entry, publisher
contact, model spend, merge or deployment. #975 and #976 are superseded as one
change and are not closed.

## 2026-11-04 — Founder: research-first source-use reform (review implementation)

The executive mandate establishes the general evaluation direction:
written publisher permission is not universal where another demonstrated
lawful basis supports the particular activity. Implemented for founder PR
review in [CONTENT_AND_DATA_RIGHTS.md §7](CONTENT_AND_DATA_RIGHTS.md#7-research-first-source-use-standard),
with [all eight scopes reconciled](docs/desks/EIGHT_DESK_OPERATIONAL_COMPLETION_PLAN.md#61-source-use-reconciliation--4-november-2026).
Applicable public-domain status, licences, actual permission, statutory
exceptions and other legal authorizations are alternatives to investigate,
not blanket grants. Separate access, custody, facts, external-provider input,
independent analysis, quotation/translation, media and every public distribution
surface. Keep binding terms, jurisdiction and contrary primary evidence visible.

Superseded: general publisher-letter prerequisites, licence-only vocabulary in
the offline private-synopsis decision, mandatory JCG correspondence/reply and
obsolete dossier launch signoffs. Retained: actual source grants/restrictions,
MINDEF's specific scoped written-grant rule/two links, China #978 unresolved
decisions and merged #980 switch, source-specific licences/assessments and
exclusions, factual QA, budgets, retries, evidence and accepted paid output.
The synopsis vocabulary is isolated from Vietnam's runtime basis constant.

This entry records the mandate and candidate implementation, not source-use
clearance, a founder policy merge approval or operational certification. No
source configuration, hold activation, model permission, spending, original
evidence, production DB, generated output or historical decision is changed.
No contact, merge, deployment, historical republication/removal or source
activation is authorized. Prior entries remain evidence in their actual scope;
the new general rule cannot silently erase a specific restriction.

## 2026-11-03 — Owner: exact-two USCC narrative source-use assessment accepted

Benjamin Yang accepted in the #973 task chat the documented source-use
assessment for the **unquoted institutional narrative** of the July 18 departure
and July 25 return announcements, exactly as preserved at private commit
`9036f2fc91ff59ddbbfd8f0d6655b00a6efa51ab`. He expressly accepted the disclosed
uncertainty about drafting arrangements. A named drafting employee is not a
prerequisite for these unsigned institutional announcements. This records owner
acceptance of a reasoned official-duty assessment, not publisher permission,
a judicial determination or a grant of third-party rights.

Accepted potential scope: title, canonical URL, visible date and unquoted
institutional narrative as input; an independently worded, attributed factual
note of **at most 90 words per release** as output, confined to what the
permitted narrative reports about Commission travel, with official URL/date
and machine labelling when applicable. No independent corroboration, endorsement,
new policy inference, verbatim passages, original-body republication or full
translation is approved.

Exclude entire quotation-bearing paragraphs (including paraphrases derived
solely from them), institutional boilerplate, social-link labels, linked works,
attachments, media and any actual third-party expression. Exact excluded text
locators at the private commit: departure text
`originals/494261ada2847eeaabf4e44fa2c09dd9af7f6792ff1dbca8bde556ffd57ec549.txt`,
lines 6–7; return text
`originals/0f468f672df1c13d2becbd614957f345cc80194e037eeac75b3a94fc8d856a87.txt`,
lines 4–5. Preserve the authentic complete captures privately; any later derived
input must identify omissions and bind the exact source/version hashes.

**No model transmission, spending, implementation, recurring collection,
activation or publication is authorized.** Existing prohibitions on publisher
contact, merge and deployment remain. Provider/data handling, operational limits
and any subsequent execution need their separately applicable authorization.
June 25, future versions and any wider source family are outside this decision.
Current-version custody remains verified; missing historical revisions are a
provenance limit, not a failed custody result.

This resolves the earlier blanket source-use HELD wording for the accepted July
scope only. Excluded components and all operational holds remain. Evidence and
assessment: [PR #973](https://github.com/VSSpowerlifting/IndoPacificRecord/pull/973),
[private report](https://github.com/VSSpowerlifting/ipr-source-evidence-private/blob/9036f2fc91ff59ddbbfd8f0d6655b00a6efa51ab/qualification/2026-11-03/REPORT.md).
This policy record does not modify runtime configuration or the private evidence.

## 2026-11-02 — Owner: Sunday reconciliation by weekend-cycle participation

Benjamin Yang set, in chat on 2 November 2026, which Briefs need a Sunday
reconciliation receipt (`saturday_sunday_cycle`, checked by
`core/brief_editorial_cycle.py` in `validate_readiness` and `validate_brief`).
It replaces the review candidate's blanket rule for every Brief from the week
ending 7 November 2026 onward. Implemented in PR #963.

1. **Participation decides.** A receipt is required because a Brief took part
   in the weekend editorial cycle, recorded as `editorial_cycle` provenance
   naming its cycle Brief identity. Publication date, stated author and Word
   labels do not decide it.
2. **One receipt per Brief.** Every cycle-derived Brief, including companions,
   human rewrites and analyst-reconciled versions, needs its own receipt bound
   to its exact final manuscript and revised DOCX. A receipt for another
   version or another Brief does not transfer.
3. **Independent Briefs are unchanged.** A Brief with neither provenance nor a
   receipt keeps the existing source, factual, presentation and owner-approval
   requirements. Shared source URLs alone never establish cycle participation.
4. **Import fails closed.** `scripts/import_brief_manuscript.py` carries
   provenance it detects in the DOCX's hidden properties automatically. Without
   it, the editor must declare `--saturday-packet <packet>` or `--independent`;
   `--independent` is refused while any cycle signal, hidden or visible, remains.
5. **The transfer stays manual and explicit.** The import JSON is a snapshot,
   not the sidecar. The owner copies `editorial_cycle` from it into the
   canonical `briefs/<slug>.json` with the other imported fields; the Sunday
   recheck stamps it again on its candidate sidecar.

Disclosed limits stand, and no further authentication is added: someone who
deliberately deletes both the provenance and the receipt from a sidecar makes it
look independent, and whether editors other than python-docx keep the hidden
DOCX properties is untested (if both are lost, import stops and asks for a
declaration). The fail-closed import and owner approval are the safeguards.

This records policy only. `IPR_WEEKEND_EDITORIAL_ENABLED` stays unset; it creates
no merge, activation, schedule, email, model spend, deployment or publication
authority, and it does not lift the 2026-11-01 workflow freeze.

## 2026-11-02 — Owner: eight-desk operational certification scope (planning only)

The founder confirmed the mandatory source-family scopes and real-original-to-reader
acceptance standard in a sequence of eight explicit decisions on 2 November 2026.
See [the single stable scope and completion plan](docs/desks/EIGHT_DESK_OPERATIONAL_COMPLETION_PLAN.md)
and the existing [eight-desk issue #673](https://github.com/VSSpowerlifting/IndoPacificRecord/issues/673).

- **Indonesia:** Kemhan Berita only; not Siaran Pers.
- **Philippines:** AFP **and** NSC, independently qualified.
- **Vietnam:** MPS Foreign Affairs **and** Government Office (VPCP).
- **South Korea:** MND-labeled Korea Policy Briefing originals **and** DAPA.
- **China:** all five existing families — PLA Daily, MOD China, Xinhua Military,
  China Military Online and Global Times Defense — accurately classified.
- **Japan:** accessible MOD news-feed PDFs **and** JCG English release HTML;
  exclude challenged MOD HTML, Joint Staff and unapproved media.
- **Singapore:** MINDEF official releases only. A narrowly bounded additional
  permission request may be prepared for founder review; **do not contact MINDEF yet**.
- **U.S. Indo-Pacific reference:** at least one independently qualified,
  original-backed U.S. institutional family; investigate USCC Commission-authored
  press releases first. Treasury/BIS metadata remains supplemental; PACOM/DVIDS
  restrictions remain.

Full qualification requires authentic permitted original retrieval, versioned
custody, separately authorized and quality-gated substantive processing, safe
shared admission, actual deployed reader readback, then scheduled recurrence
and representative recovery for **every required family**. Metadata-only
references, synthetic tests, PR merges or schedules alone do not qualify a desk.
No arbitrary consecutive-day launch clock is introduced.

**This records source scope and the success criterion only.** No source-use
or publisher permission, commercial-model spend, collection or processing
activation, human publication, external contact, merge, deployment, historical
cleanup or declaration of operational completion is authorized. Actual
source-specific grants/holds, the shared-desk standard, the workflow freeze
and release contracts remain in force.

## 2026-11-02 — Owner: one MPS number-only recovery attempt

Benjamin Yang authorizes, in chat on 2 November 2026, **one** new processing
attempt for each of the ten MPS Foreign Affairs versions held only for
`E_NUMBER_MISMATCH` by the date-reading defect fixed in PR #955. This is a
narrow recovery exception, not a reset or a retry policy. The exact identities,
content hashes and holding runs are pinned in `processing/mps_recovery.py`.

- Existing models, source-use permissions and per-run spending limits apply.
  Prior attempts, outcomes and spending remain in the ledger; each new attempt
  records the prior item, its retained model output and its own token cost.
- Attempts run only in a manually dispatched first-attempt private
  daily-bridge run, one reviewed batch at a time: two records, then four,
  then four. The open batch advances only through a reviewed change, and
  only after the previous batch's outputs are inspected against the originals
  (dates, quantities and units, including same-number unit swaps, names,
  attribution and action status).
- Any non-published outcome, including a retryable provider failure, settles
  that version permanently. A systemic defect or unexpected cost stops the
  phase: no further batch opens. Unexpected cost means more than $0.10 of
  provider-token cost for any one record, the bound of the configured models'
  output ceilings on an MPS article.
- Markers are written only when the run completes and its ledgers are pushed.
  A dispatch that fails or aborts after starting therefore ends its batch's
  exception: it is never re-dispatched without the owner, and that run's cost
  is taken from its log and provider usage rather than the ledger.
- An accepted recovery is withheld from the signed handoff until a reviewed
  change names it in `RELEASED`; only then may the scheduled bridge sign it.
- The seven MPS records with additional QA codes, every VPCP hold and the
  accepted 29–30 October gaps are unchanged. A recovered record does not
  validate any missing historical output.

## 2026-11-01 — Official sources cited by Briefs become link-metadata Records

Benjamin Yang's brief "Complete Source Admission and Editorial–Records
Integration" (2026-11-01) directs that every eligible original-source document
used in an IPR publication be a discoverable Record. It also covers backfill
of approved publications. It does not authorize prose or credit changes. The same
brief delegates this task's engineering and release: merge of the exact head after
green required CI, and deployment through the existing output workflow.
Decision: official publisher references in approved, non-review Briefs become
Records that republish only the Brief's own reference metadata (doctrine §5b).
This is not corpus admission: no source bytes, DB rows, desk coverage, new
collector or rights override. Independent references, every MINDEF URL and the
held Vietnam MPS/MOIT/VPCP families stay external-only. MINDEF's 2026-10-29
permission covers hyperlinks from a Brief, not a standalone IPR page, so even
its two approved links get no Record. A Record's route is keyed on the URL with
scheme/host lowercased and the fragment dropped, so it is stable. When that URL
is later collected as a corpus or machine Record, the cited route becomes a
redirect to it. Any metadata conflict for one URL stops the build. A fresh-context
proposal review returned PROCEED on the core and REJECT on MINDEF admission, and
those fixes are applied. Every source
document in the edition, Dossier and Timeline trails is already a corpus Record.
Edition pages link back now. Dossier and Timeline back-links render only when
those withheld works do. The China–Singapore Dossier's external references
x1–x9 stay external. Their 2026-10-26 grant is linked use inside that Dossier
only, and a Record would extend it. First result: 29 Records from five Briefs.
4 independent references and 1 Vietnam MPS reference were omitted.

## 2026-11-01 — Vietnam: 29–30 October missed slots accepted, not recovered

Benjamin Yang accepted in chat the missing 29–30 October 2026 Vietnam MPS/VPCP
Daily slots as a permanent gap. No owner-reviewed `target_date` recovery run
will be made for them, and no ledger, attempt, hold or retry history is
changed. A Vietnam `FETCH_FAILURE` row caused by the stale
handoff envelope (runtime migration 5, PR #953) is the expected report of the
missed private run, not a defect to suppress.

## 2026-11-01 — Two Briefs: owner source review, presentation and covers

Bylines approved by Benjamin Yang, Founder & Executive Director: **Benjamin
Yang** is the sole author of "Japan and the United States Agree to Establish
AMRAAM Final Assembly in Japan" (`japan-us-amraam-final-assembly-sm3-production`); **Benjamin Yang and
Jophy Lin** (Communications Editor, credited co-author) wrote "Japan and the
Philippines Narrow Their Destroyer Talks to a First Ship"
(`japan-philippines-first-destroyer-2026`). Historical authorship is unchanged.

Benjamin stated in chat that he has "completed my original-source review of both
briefs at commit a6771416" and confirmed `original_language`, `claim_support`,
`chronology` and `limited_source_use` for both manuscripts. In an earlier
statement the same day he gave final editorial and presentation approval of both
briefs at that commit, including the rendered pages, headings, bylines,
citations and cover images, and approved publication under the source-linked
evidence policy. The receipts bind editorial fingerprints
`c2f58de2fb0c6ddfe4581a20454d419ecf4ddad72c3f39e466d7445f5a670eee` (AMRAAM) and
`2102a7fb69b3a1f26ead62c9a74c2fff119f3d4c219834a88bff96bcc11da612` (destroyer).
This is his own attestation, not an AI-assisted or inferred review; the agent's
earlier source comparison is preparation only. The presentation receipts bind
digests `3030a230d219af8a83032c372f4a7ee8772d2319680a2c61579e0d68bfade0d6` and
`a7e8fbaebf5edbca7b753748e18c2347e0aeee3f58f299ca5717edbf5b52f616`.

He explicitly accepted the AMRAAM s3 limitation: the official war.gov readout
returns HTTP 403, and the readout comparison rests on the earlier publisher
verification in PR 938 and the accessible republication. No new successful
retrieval of the official page is claimed.

Covers, approved for each Brief's article and catalogue card with the standard
CSS gradient and retained credit: AMRAAM, DVIDS 9245688 / VIRIN
250805-M-OV696-1094, Lance Cpl. Bryan Giraldo, U.S. Marine Corps, public domain,
with the exact DVIDS notice; 5 August 2025 equipment context, **not** the planned
Japanese facility or the October meeting. The retained file is the public
1000-pixel preview; no master-image access is claimed. Destroyer, JMSDF
photograph of JS Jintsu (DE-230) via Wikimedia Commons, CC BY 4.0; class context
only, not an identified transfer hull, and no event date is asserted. Evidence:
`docs/TWO_BRIEFS_RELEASE_2026-11-01.md`.

## 2026-11-01 — Owner: freeze on new proof and contract workflows until Daily is stable

Benjamin Yang froze the addition of new proof, contract, rehearsal or desk
release workflows. main held 241 workflow files at 077b1a8096, after the
ubuntu-24.04 runner pin (#941). Each new lane adds another schedule, check and
maintenance owner while the shared Daily path is still being repaired. The
freeze stops that coordination load from growing until the path is stable.

1. No PR may add a file under `.github/workflows/` without a later owner entry in
   this log. Four open PRs add one: #710, #712, #740 and #746. They stay open but
   do not merge until the freeze lifts or the owner exempts them.
2. Changes to existing workflows remain allowed when they keep a current lane
   working or apply a standing decision. Examples: runner and dependency pins,
   fixes to a broken check, the W1 integrator's changes to `daily_update.yml`,
   and retiring a workflow the owner approved from the W3 triage list. A change
   must not weaken a check merely to make a run pass.
3. The freeze lifts when the W1 stop condition is met: 7 consecutive scheduled
   Daily runs succeed, with `source_run_results` rows from all eight desks on
   each day. That evidence is recorded in `PROJECT_STATE.md`. The owner may lift
   or amend the freeze earlier by a new entry.

The freeze closes nothing and pauses no existing schedule. It creates no source
rights, spend, retry reset, merge, deployment or publication authority. Closing
workflows, PRs or worktrees still needs owner approval of the W3 list.

## 2026-10-30 — Owner: mandatory shared desk structure across every desk

Benjamin Yang approved all three architecture-review recommendations and directed
that they apply clearly across every desk, the GitHub repository structure,
coding memory and Markdown guidance. Scope: China, Singapore, Korea, Philippines,
Indonesia, Vietnam, Japan, US reference and future desks; include the assigned
private custody companion where needed.

1. Sources own evidence, source-use decisions, language/profile, limits and
   activation. A desk is a view over exact-identity records with optional
   permitted components; public original text is not a prerequisite for an
   independently permitted machine explanation.
2. Reuse one shared lifecycle/admission/public interface: versioned identity,
   deduplication, checkpoints, bounded spend/retry, authenticated handoff,
   allowed-field projection and atomic admission. Keep real source-specific
   access/extraction/terminology/factual checks as adapters/profiles. Retire
   replaced active paths; do not add another country engine, corpus, signing
   framework, queue or renderer under a shared label.
3. Separate exact-revision code qualification from routine ingestion and public
   delivery. Preserve current gates until a tested trusted replacement exists.
   Tests use isolated frozen inputs; production invariant checks survive normal
   corpus growth. Preserve captures on downstream failure and the last verified
   public site; actual deployment/readback is distinct from successful collection.

`docs/desks/README.md` is the authoritative implementation contract;
`docs/desks/MIGRATION.md` records remaining legacy paths and bounded migration
order; tracked root `AGENTS.md`/`CLAUDE.md` carry durable coding instructions.
Older architectural preferences, launch clocks and competing generic desk
procedures are superseded. Source-specific permissions, holds, immutable evidence,
accepted paid results, model limits and human editorial approvals are unchanged.

The instruction authorizes establishing repository guidance and structure in
reviewable changes. This policy phase is not a completed runtime migration and
creates no new source rights, spend, retry reset, schedule activation, merge or
production publication authority. Future implementation must use the actual task
and standing decisions, not infer release permission from this architecture.

## 2026-10-27 — Owner: Kemhan Berita shared Daily release authorization

Benjamin Yang approved the narrow standing source-use proposal in
`docs/engineering/INDONESIA_SHARED_DAILY_2026-10-27.md` for `id_kemhan_news`:
verified first-party text may undergo private commercial API processing and
private evidence translation to produce independently worded, Kemhan-attributed
English machine explanations of at most 90 words. He accepted the documented
API handling and authorized unattended publication of eligible QA-passing
explanations with source links, dates, version bindings and machine disclosures.

Public originals, full translations, quotations, media, third-party
republications, disputed versions, Yonif TP 880 and human Briefs remain excluded.
The existing $0.35 estimated reservation ceiling is authorized per invocation,
with one record and at most two calls, five failed attempts then pause, no
archive-wide backfill and no retry-budget reset.

The owner explicitly authorized recording this decision, changing only Kemhan's
policy switches, merging public #891 and essential private companion #26 after
required final-head checks, and controlled activation with existing credentials
and workflows. The first live run is limited to one record; inspect Indonesian
evidence, private translations, English explanation, attribution, dates,
quantities, negation and action status before publication. Failed gates and
defective output must not be overridden. Verify the actual deployed shared
Daily surfaces and source/version bindings. Report configured follow-on
automation separately from an observed automatic run; no arbitrary waiting
period is required. This decision records authority, not a claimed live result.

## 2026-10-27 — Owner: Japan MOD news PDF-linked metadata authorization

Benjamin Yang approved standing, unattended publication of verified Japan
Ministry of Defense news PDF-linked metadata for `jp_mod_news_ja` through IPR's
existing shared Daily system. The grant covers canonical official URLs, source
identities, Japan MOD attribution, and RSS publication dates explicitly labeled
as RSS dates rather than independently verified document issue dates.

Successfully retrieved and verified news-feed PDFs may be admitted automatically
without per-record approval. Challenged, failed, undated, unassigned or otherwise
unverified records remain excluded. Publisher headlines, original document text,
PDF copies, media, translations, AI-generated explanations and external model
processing are outside the grant. Human Briefs retain their existing approvals.

The owner explicitly stated: “This is standing source-use authorization, not yet
permission to merge, enable production intake, manually dispatch workflows, or
deploy.” A separate release decision after verification is required for those
actions. PR #888 must integrate current main, resolve outstanding CI failures and
verify existing publishing safeguards before release review. This decision
creates no new Japan publishing pipeline, schedule, spending or activation.
`config/japan_mod_official_link_policy.json` references this source-use grant;
the existing Daily activation variable remains unset.

## 2026-10-26 — Owner: 200 KB delivery budget for individual dossier pages

Benjamin Yang wrote in this task: “I authorize a maximum 200,000-byte combined
HTML+CSS delivery budget specifically for individual dossier pages. Preserve
all existing budgets for records, Briefs, weeks and hubs. Do not introduce a
broad exemption.” He added that the dossier stays on one page and that its
content, approved digest and evidence layout must not change to fit.

The cap applies only to `dossier/<slug>.html`
(`scripts/verify_frontend_delivery.py`, `html_css_cap`). The `dossiers.html`
collection, `dossier/index.html` and any nested path under `dossier/` keep
120 KB. Records, Briefs and week pages keep 120 KB, and hubs keep 300 KB. JS
caps are unchanged. `tests/test_briefs_enrichment.py` proves the allowance
covers only those routes and still rejects a dossier at 200,001 bytes.

Measured at approval (approval digest `9e947155…`): 193,118 bytes for
`dossier/china-singapore-naval-cooperation.html`, made up of:
- 133,810 bytes of HTML
- `styles.css`, 31,620
- `dossiers.css`, 18,904
- `surfaces.css`, 5,630
- `fonts.css`, 1,855
- `dossier-shell.css`, 1,299

Dossiers already load the 1.3 KB `dossier-shell.css` in place of the 28.4 KB
`support.css`. The remaining clean reductions, the collection-only rules in
`dossiers.css` and markup whitespace, total about 4 KB. They were not taken.
About 60% of `styles.css` goes unused on this page, but it is the sitewide
base sheet, linked from the single-owner `base.html`, so subsetting it would
be a redesign. Headroom is about 6.9 KB. A future dossier that needs more must
come back to the owner rather than raise this cap.

## 2026-10-26 — Owner: China-Singapore naval dossier editorial approval

Benjamin Yang wrote in this task: “I approve the complete China–Singapore Naval
Cooperation manuscript at content digest:
5ec6b7feddfc75bd971cb150265e432e803afc487e391a811d09223cbe1d9b5e”. That is the
revision 0 draft recorded as pending in the entry below, including its
findings, qualifications, chronology and closing synthesis. This resolves
point 1 of that entry. Claude remains credited for machine-assisted
preparation; Benjamin Yang is the responsible human editor.

Recording the approval sets `editorial_status` to approved, `revision` 1,
`reviewed_on` 26 October and one first-release change note. It adds the
approval object. No finding, source binding, date or sentence of the reviewed
text changes. The resulting approval digest is
`9e9471553354ecfb441c387dc12dc958658d10c8b5db04fb060b39d281462a1a`, pinned in
`core/dossier_decisions.py` `PUBLICATIONS`. In the same message he authorized
generating the production output and, after all required checks pass on the
final release candidate, merging and publishing through the existing release
process.

## 2026-10-26 — Owner: China-Singapore naval dossier source use

Benjamin Yang approved the following in this task, resolving point 2 of the
pending entry below:

1. “Extending the existing Maritime grant to this dossier for R3924, R4102,
   R4164, R4466 and R4472.”
2. “Dossier-specific use of R3513, R3663, R4211, R4452, R4454, R4849, R4911
   and R5528.”
3. “Linked-source use of x1–x9.”

He stated: “All three cover attribution, dates, independent IPR paraphrases and
links only. Originals, translations, excerpts and media remain excluded.”
`core/dossier_decisions.py` records each grant under this entry's anchor. The
13 corpus records are bound to their exact source identity and stored-original
SHA, with the five Maritime public fields. The nine linked official pages x1–x9
are bound to their exact identity without the IPR record-link field, because
IPR holds no record page for them. The grant applies only to China–Singapore
Naval Cooperation. The 25 October Maritime grant remains separate and
unchanged.

## 2026-10-26 — Owner: Maritime Cooperation 2026 becomes an exercise case study

Benjamin Yang wrote in this task: “I approve the structural decision: Maritime
Cooperation 2026 should be labelled "Exercise case study" under China–Singapore
Naval Cooperation, preserving its URL and approved substance.” This approves
structure only. `/dossier/maritime-cooperation-2026.html`, its revision 2
content, its editorial approval and its five-source grant are unchanged. The
label and breadcrumb appear only when the thematic dossier itself is rendered,
so production shows no change until the thematic dossier is approved. He
stated in the same message that editorial approval and additional source-use
approval remain pending; this entry records neither.

## 2026-10-26 — Pending owner decision: China–Singapore thematic dossier

**No approval is recorded here.** This entry records decisions that remain
open. The draft `dossiers/china-singapore-naval-cooperation.json` (revision 0,
content digest `5ec6b7feddfc75bd971cb150265e432e803afc487e391a811d09223cbe1d9b5e`) was prepared with machine assistance (Claude).
It replaces the earlier draft digest `f68063c585e3428f97b3f8f18d60aa72a8817e2ab1b9c1b3522aee32a6559001` after the owner's 26 October
review requested an editorial completion pass, and then `f5afba59…` after the
owner asked for a final correction to the synthesis's wording on the planned
2026 joint surface strike. Neither earlier digest was approved and no approval
carries over from them.
Benjamin Yang is named as the responsible editor but has not approved it. It
stays withheld from production until he decides on two points:

1. editorial approval of that exact digest, including its findings,
   qualifications, chronology and closing synthesis;
2. a source-use decision for the 13 bound corpus records (3513, 3663, 3924,
   4102, 4164, 4211, 4452, 4454, 4466, 4472, 4849, 4911, 5528) and the nine
   linked official pages x1–x9, limited to institutional attribution,
   publication dates, independent IPR paraphrase and official/IPR-record
   links, and excluding original text, translations, excerpts and media.

The third point, the case-study label, was approved on 26 October (entry
above). The Maritime grant of 25 October covers five of these records for that
dossier only; it is not extended to the thematic dossier by this entry.

## 2026-10-25 — Owner: Maritime dossier narrow five-source public projection

Benjamin Yang explicitly answered “Also approve that narrow five-source public
projection” in this task. The scope is institutional attribution, publication
dates, independent IPR paraphrases, official links and links to existing IPR
record pages for the five exact versions bound by Maritime Cooperation 2026
revision 2: records 3924, 4102, 4164, 4466 and 4472 (PLA Daily, China MND and
Singapore MINDEF). `core/dossier_decisions.py` records each complete source
identity and body SHA with only those five public fields. This is an actual
owner source-use decision, separate from the reaffirmed editorial approval.
Original text, translations, excerpts and media are excluded. No source version,
finding, qualification, chronology or reviewed presentation is changed by the
grant. Its references and the resulting exact approval digest are administrative
bindings, not an authored revision. Merge, deployment and publication remain
outside this release-preparation authority.

## 2026-10-25 — Owner: Maritime dossier revision 2 editorial approval reaffirmed

Benjamin Yang reaffirmed in this task that his approval of revision 2 and its
reviewed presentation remains valid, and instructed the maintainer to record
that actual approval and prepare a release candidate. The reviewed repository
head is `38f9f2bf8f45e258ad9592272b865d41cd29d72f`; the reviewed draft content
SHA-256 is `65444d8057e6facdeeb0fc9594cb83ad2f3be2fa4e35ecb9b01a82caff869c45`.
This entry records the 25 October reaffirmation, not an invented earlier review
date. Benjamin Yang is the responsible human editor; Codex remains credited
for machine-assisted preparation. Findings, qualifications, source versions,
chronology and reviewed CSS/template presentation are not reopened.

Approval/status metadata and the resulting exact approval digest may be
recorded through `core/dossier_decisions.py`. The separate source-use registry
must still bind an actual decision for attribution, publication dates,
independent IPR paraphrases and official/canonical-record links for the five
bound versions; editorial approval alone does not invent that decision.
Original text, translations, substantial excerpts and media remain outside this
projection. This instruction does not authorize merge, deployment or publication.
## 2026-10-25 — Briefs narrative reform: article-first drafts, offline editor-feedback loop

Ben ordered a durable fix for the mechanical, over-caveated Sunday manuscript (not a rewrite
of the October 24 draft). Decisions: (1) the machine draft is one article with optional
story-specific headings, a lead on the development, and a private audit block; the fixed
outline is retired for new drafts and retained only so already-sent worksheets still
validate; (2) necessary qualifications stay in the article once, research-process
commentary moves to the audit, and nothing is deleted; (3) a deterministic-plus-heuristic
quality gate reports before handoff, mechanical majors are enforced as a send-time hold
(the pilot-week owner gate did not cover later weeks): a held draft is emailed, as the
identical TXT + DOCX bytes, to the owner-only preview address and never to Dylan, and the
job fails visibly; the owner releases those exact bytes with the existing
`scripts.sunday_send_reviewed_packet` (digest-pinned, `--confirm-owner-reviewed`), which
makes no model call. Style flags are advisory, and there is no second paid call or
unbounded retry; (4) citations
are mapped per block in the hash-validated appendix, so Dylan's reordering cannot corrupt
them; (5) editor returns can be analysed offline, but an analysis never changes a prompt
and promoting a rule needs explicit owner approval. Ben owns accuracy, argument and
publication; Dylan is the language and structure editor. (6) After Dylan substantially
edits an article, final publication requires reconciling every changed claim, figure,
name, quotation and citation against the original records: the unchanged appendix and a
passing `validate_return` are structural only, and the appendix describes the ORIGINAL
text, never the edited paragraphs; the offline analyzer lists the items to reconcile.
This authorizes no model call, send, numbering, merge or publication. See
`docs/IPR_BRIEFS_WRITING_STANDARD.md`.

## 2026-10-25 — Owner task: compare the whole eligible week before Brief composition

The owner requested an October 18–24 reassessment and durable selection repair
within the existing Sunday handoff/PR #805. Compare substantive alternatives
using source content, preserve coverage gaps and separate held/metadata/private
research lanes. Do not force a country quota or multinational thesis; permit
explicit abstention. The implementation keeps the existing score weights as
a baseline and normalizes the other dimensions when connection is inapplicable,
with minimum evidence/novelty floors before commitment. Scores are provisional
judgments, never factual/source-rights approval. The signed thematic-preview
contract and final single-desk publication-exception rule remain unchanged.
The private October 24 recommendation awaits owner review; no second
manuscript, editor message, paid model call, merge or publication is authorized.
See `docs/BRIEFS_WEEKLY_SELECTION.md`; the editorial assessment is retained
outside this public repository. This entry records the task's constraint,
not a claim that the owner approved the replacement article.

## 2026-10-25 — Bersama Lima Brief: sole authorship, source review, headings and cover

Benjamin Yang corrected the Brief's authorship in chat: **Dylan Tanzi, Lead
Research Analyst, is the sole author**; Benjamin remains Founder & Director of
Research and Editorial with final oversight and publication approval and is not a
credited co-author of this issue. Dylan's official title is Lead Research
Analyst, never "Managing Editor". Briefs may alternate lead authorship issue by
issue; co-authorship is not automatic. Historical authorship is unchanged.

Benjamin then attested in chat, against editorial fingerprint
`0d017fb6dec46ab4fe90c615419330a2acfdae7113afb5aedb1b4b27f81d3343`: that he personally reviewed the six original
sources and attests all seven `editorial_review` checks and the source-linked
policy ruling, and that he approves the four headings and the rendered page.
This is his own attestation, not an AI-assisted or inferred review; the
agent's earlier source comparison is preparation only. The presentation receipt
binds digest `4556c3d415283b520996c719e08c1dd8edf5aacdc8ae5d172974641631b2bb01`.

He also described the **HMS Tamar context cover** as approved after seeing the
article preview and the 720 × 480 crop (focal 68% 70%). Image: DVIDS 7379876 /
VIRIN 220811-N-AU520-1096, MC2 Jacob Woitzel, U.S. Navy, public domain, taken
11 August 2022, Puerto Princesa. Scope: this Brief's article and catalogue card,
standard CSS gradient, retained creator/public-domain credit and exact DVIDS
notice. It is context from Pacific Partnership 2022, **not** an image of Bersama
Lima 2026, and the caption says so. The retained file is the public 2000-pixel
preview because DVIDS's master requires a login. No mindef.gov.sg source or
image is used. Evidence: `docs/BERSAMA_LIMA_BRIEF_RELEASE_2026-10-25.md`.

## 2026-10-25 — Owner: one manual 10744 attribution correction

Benjamin Yang explicitly approves one exceptional correction in chat, confirmed
again on 25 October 2026. These confirmations are **one allowance**, not two.
Only `10744/VPCP-CN`, identity `vpcp-vi:220065`, is eligible:

- PDF SHA-256 `121670635f065b0ecb1ef38641c5236d634fc5777dc3aa1cc0330caf7580f575`.
- Immutable content SHA-256 `842585a4cc35857bf6301e55228c7662d03adc3eeb1bed3a3872cfd3916db56e`.
- Metadata SHA-256 `4bf6537753bfdbed85f39359a596b4de6ce17eb6a3c7d3aad9ee76d4f2a7d695`.
- Existing generation `40189202615-1` and factual rejection `40197695872-1`
  remain immutable history; their route reservations are not reset.

Before spending, repair the institutional attribution rule and add regressions
for Prime Ministerial instructions, the Government Office's transmission, and
implementing-ministry versus provincial responsibilities, including the previous
10790 failure without retrying that held document. Source attribution must remain
explicit, but every fact sentence need not repeat "Government Office". Each
substantive actor and action requires page-specific original evidence. Preserve
strict independent factual review and all publication standards.

Authorize **at most one corrected-generation call and one independent factual
review, $0.15 additional reserved spending total**, only in a manually dispatched
private shared Daily bridge run. No new relevance call. All standing per-run,
day/month, document, complete-input, provider and source-use limits remain in
force, including the dated administrative-document and access assessment in
`docs/engineering/VIETNAM_GOVERNMENT_DOCUMENT_TEXT_2026-10-23.md`. No other held
document is reopened. A failed stage retains the final hold with no further
attempt, including no unattended continuation of this correction. Preserve prior
generation, review, rejection and spending evidence. Required exact-head CI and
repository protections apply; a quality-passing result may proceed through the
authorized ordinary production Daily to actual article, Vietnam Desk and Archive
verification. This exception changes no rights seal or other desk policy.

## 2026-10-24 — Owner: Government Office bounded full-document processing and publication

Benjamin Yang explicitly approves `vn_vpcp_official_documents_vi` in chat on
24 October 2026. This standing decision covers verified first-party Government
Office-issued Công văn and Thông báo primary PDFs; administrative Quyết định
requires individual confirmation and is held by the initial implementation.
Unrelated documents hosted on the same portal are excluded.

Authorize compliant collection and private preservation in the existing evidence
repository; complete identity/completeness-verified Vietnamese text to the existing
Anthropic API; and independent, attributed English factual headlines and
explanations of at most 90 words through shared Daily, existing QA, Archive and
Vietnam Desk, without routine per-document approval. Preserve the bibliographic
fallback and hold real authenticity, extraction, rights and factual exceptions.

Binding ceilings: **2 documents/run, $0.50/run, $1/day, $10/calendar month,
32,000 input bytes/document**. UTC defines checkpoint days/months. Hold oversized
inputs; do not truncate. No automatic retries, cap increases, new providers or
alternate paid processing. Exclude public originals/PDF copies, full translations,
substantial excerpts, photographs, embedded materials, additional attachments,
third-party annexes and Firecrawl PDF uploads. No broader classes without review.

Record the decision using the existing source-use seal mechanism, referencing
`docs/engineering/VIETNAM_GOVERNMENT_DOCUMENT_TEXT_2026-10-23.md` and its dated
publisher/access evidence. Owner authorizes release of PR #865 after required
exact-head CI/protections, pinned private-workflow application only after exact
preimage verification, bounded activation and one genuine source-to-live
acceptance. Preserve MPS, other desks and the dossiers worktree. Verify provider
pricing, durable reservations and actual usage; fail closed if these cannot be
verified. Approval is not evidence that publication has occurred.

## 2026-10-23 — Owner: Government Office bibliographic source activated (limited scope)

The owner, in chat on 23 October 2026, **authorizes** the standing
bibliographic-only source-use and publication scope for
`vn_vpcp_official_documents_vi` as defined in PR #863: normal automated
discovery, issuer verification, metadata versioning and publication of
document number, type, issue date, signatory, original subject line, official
issuer attribution and canonical link. It does **not** authorize publishing
PDFs, transmitting document contents to an external model, full-document
translation or AI-generated substantive explanation; those need a separate,
exact owner decision for this family. The owner explicitly does not accept
metadata-only publication as the long-term source: full-document access and
source-use are evaluated as a follow-on (see the entry below once recorded).
This entry records the owner's words, not an engineering determination; it
authorizes activation of `VIETNAM_VPCP_METADATA_ENABLED`.

## 2026-10-23 — Engineering: Government Office documents, bibliographic-only (engineering determination; owner activation recorded above)

`vn_vpcp_official_documents_vi` (documents whose detail page names Văn phòng
Chính phủ as issuer, hosted on vanban.chinhphu.vn) joins the Vietnam Desk
through the shared Daily as **metadata and official links only**: number,
type, issuer, signatory, issue date, official subject line, link. The MPS
decision and the MOIT hold are not inherited. No attachment retrieval (the PDF
host returned 403 for robots.txt), no model transmission, no public body,
translation or machine explanation; a subject line is never presented as
analysis of the document. Basis, limits and operation:
`docs/engineering/VIETNAM_GOVERNMENT_DOCUMENTS_2026-10-23.md`; enforced by
`config/vietnam_vpcp_metadata_policy.json`. Model processing of document text
needs its own owner source-use decision. Reverting the public Vietnamese
subject line is a template/projection change, not a data change.

## 2026-10-22 — Owner: bounded MPS factual AI processing and automatic Daily release

The owner explicitly **approves** the conditional-go policy and residual-risk
acceptance in `docs/engineering/VIETNAM_SOURCE_USE_OWNER_REVIEW_2026-10-21.md`
(PR #851, merged). This is a **standing source-family decision** applying
only to authenticated `vn_mps_foreign_affairs_vi` original releases, not
MOIT, other Vietnam surfaces, or any third-party/embedded publication.

Authorize private preservation under established access/custody rules; bounded
submission of MPS original title/body to the commercial Anthropic API solely
for relevance screening, independently worded English factual explanation,
event classification, model flags and source-grounded QA; and unattended public
release of qualifying, accurately attributed, clearly machine-labeled
English headlines/explanations with official links, dates and publisher credit.

**Not authorized:** public original Vietnamese titles or bodies, substantial
quotes, full English translations, photos/media/attachments, training models,
redistributing source archives, or misrepresenting MPS official claims as
independently corroborated fact. Records with questionable authorship, source
terms/access, provenance, attribution, accuracy, copying or spend stay held
as **individual exceptions**. Weekly Briefs remain human-reviewed.

Use the existing `core.vietnam_source_use` decision format and an independent
`VIETNAM_SOURCE_USE_REVIEW_KEY` in the public/private repos, the existing
shared Analyzer/QA/signed handoff and public Daily renderer. Authorize
necessary narrow MPS-only registry promotion, signing/secret setup, scheduled
workflow flags, limited initial model spending, publication and HTTPS readback
following mandatory CI. No new pipeline or extra review framework. The
source-use determination records accepted **residual uncertainty**, not a
claim of permission from MPS or a legal guarantee.

**State at decision:** 3 authentic MPS metadata links live; no model-analyzed
Vietnam articles yet. Activation and real source-to-site readback must be
independently verified; this decision alone is not evidence of launch.

## 2026-10-20 — Owner: standing Philippine NSC neutral links and attributed factual machine explanations

The owner authorizes authentic first-party NSC Official Statements to enter
the existing shared Philippines Daily, including **neutral metadata** (official
permalink, publisher date, hosting publisher, verified identity) and **bounded
private model processing** of English originals. Qualifying nonverbatim,
source-grounded public explanations may be machine-labeled and attributed to
the **NSC website or the correctly identified issuing institution**, not
misrepresented as independently established fact. Every factual sentence
needs source evidence. The website hosts statements from multiple issuing
offices: NSC hosting/byline is not automatic evidence of original authorship.
Public original titles, bodies, quotations/excerpts, screenshots, photographs,
third-party content or wholesale reproduction remain unauthorized.

Standing NSC limits match AFP: 90 combined explanation/flag words, $0.35
**estimated** per run (not a billing-enforced cap), one record per run, two
intended calls, bounded input/output tokens, zero hidden SDK retries, and
five failed attempts before pausing the individual record. Existing publisher
rights, source/capture/metadata version proof, relevance, topic, attribution,
copying and quality gates remain mandatory. Human-written Briefs still
require editorial approval.

The NSC site category had an anomalous unrelated gambling-content observation.
The Oct 2 official-category investigation did **not** reproduce it. An
independent Oct 20 check of the official NSC category, official article
permalinks, and six recognizable security statements (June 3–July 8)
again found normal official content and no reproduction. The owner resolves
**this historical category-warning for bounded release purposes only**.
No unconditional trust of future NSC content is granted: strict official-host,
WordPress-template, category, canonical permalink, captured body/identity,
date, provenance and version checks must continue to refuse mismatches. Any
new anomaly or ambiguous hosted/issued-content rights holds the specific
record until independently resolved.

Implement through existing private NSC originals custody, signed metadata
admission, shared private Daily, and existing public Daily/Pages. The historical
six statements are **not** yet stored in private custody: a real bounded
historical collection and metadata admission must precede any paid analysis
or public record release. Maintain the initial quiet-source state faithfully.
This is standing policy and production-release authorization **conditional on
these existing verification gates**; it is not evidence that a launch already
occurred, nor authorization to bypass holds.

## 2026-10-20 — Owner: standing AFP factual machine explanations; production held

The owner approved standing private AFP model processing and automatic public
publication of qualifying, independently worded, clearly machine-labeled English
explanations of at most 90 words, with explicit AFP attribution and source links,
subject to applicable source-use rights and existing provenance, relevance,
attribution, copying and quality gates. No original AFP titles, bodies, images
or restricted material may be reproduced. NSC remains separately held.

Initial limits: $0.35 estimated per run, one record per run, at most two intended
model calls, bounded input/output tokens, no SDK retries, and at most five failed
queue attempts before pausing that record. `afp:1418` is explicitly excluded
from machine publication; its failed private trial must never be forced through.
The owner directed another genuine relevant preserved AFP record to be processed
through shared Daily before release. These decisions are pinned in
`config/philippines_daily_policy.json`; **no merge, production secret mutation,
activation or deployment is authorized yet**.

## 2026-10-20 — Owner: one bounded private AFP model trial

The owner authorized private relevance screening and English summary/topics/
model-flag processing of `afp:1418` at private source pin
`442081916b3b41850e958ae75298bf12afe565b6`, after authentic version and
source-use checks, with a **$0.35 total estimated allowance**. Use the shared
Analyzer and Philippines quality gates; no translation, unlimited retries or
public trial result. This is not standing AFP/NSC processing, public derivative
rights, merging, credential mutation, schedule activation or deployment authority.
The trial needs a securely configured private `ANTHROPIC_API_KEY`; do not request
another spending approval or infer successful processing from offline checks.

## 2026-10-20 — Standing owner ruling: finish operating desks; no unnecessary engineering

**Applies to all Indo-Pacific Record desks, all coding agents, and future
sessions.** The owner's purpose is an **operational, unattended public desk**,
not a sequence of audits, rehearsal exercises, qualification checklists, shadow
streaks, PRs or artificial readiness percentages. The prior 19 October shared
Daily convergence decision is reaffirmed as the **default implementation
requirement**, not an indefinitely deferred aspiration.

- Preserve legitimate source-specific, private-first collection and custody;
  bring authenticated, eligible outputs to **one shared Daily article/source-link
  intake**, one desk-specific multilingual model engine, and one public
  record/archive/search/desk renderer. No redundant country article pipelines,
  duplicated scrapers, or routine manual machine-output release workflows.
- For eligible, explicitly authorized records, automate language-appropriate
  translation (none for English originals), source-grounded AI analysis and
  **machine-labeled public output**, with bounded spending and automated rights/
  quality checks. Failed or disallowed versions are **exception holds**; do not
  delay other releases. A source cleared only for metadata remains link-only.
  This does not grant new text, translation, derivative, media, access, model
  processing or publication rights for any particular source family.
- Finish implementation rather than serial preparation: inspect current facts,
  identify the smallest missing production connection, reuse what works, make
  coherent changes, run targeted checks while developing and the **existing
  mandatory PR CI on the final exact revision**, obtain any one-time necessary
  activation approvals, and verify an actual authorized production publication
  and routine unattended behavior. Do not introduce arbitrary seven-/30-day
  waits, duplicate full-suite local runs, extra rehearsal frameworks, or
  unrelated desk expansions. One authentic production result is more meaningful
  than many synthetic gates; do not skip checks that prevent real damage.
- **Stop condition:** the agreed source-to-site service works, or there is one
  named rights/access/external decision that prevents it. Report that blocker
  precisely, rather than creating infrastructure or a fictitious 100% score.
  Maintain real failures after launch. Briefs and human-bylined analysis retain
  their separate editorial approval; do not relabel machine text as reviewed.

This supersedes conflicting older *process preferences* and time-based
prelaunch programs, including the seven-day minimum in the superseded
15 October accelerated-path memo. It does **not** alter historical evidence,
rights or editorial decisions, required repository CI, source access controls,
production write authority, model spending permission or owner approval of a
new exact-scope public activation. Detailed default and flow:
[19 October historical architecture note](https://github.com/VSSpowerlifting/IndoPacificRecord/blob/baf9c09e3a55fbc0500d6ebf7c45515bc80a8058/docs/engineering/SHARED_DAILY_DESK_ARCHITECTURE_2026-10-19.md) (retired as current instruction; shared-desk rules now in `docs/desks/README.md`).

## 2026-10-19 — Engineering rule (proposed in the Vietnam Daily PR; not an owner ruling): Vietnam joins the shared Daily only through sealed per-family source use

Applying the shared-Daily direction above to Vietnam:

- The ministry captures enter the common corpus through
  `core/vietnam_corpus_bridge.py`, using explicit `VIETNAM_*` family profiles
  on the shared analyzer. There is no Vietnam-specific database, analyzer or
  site.
- A record reaches a model only when its family's owner-sealed decision
  (`core/vietnam_source_use.py`) grants both external model transmission and
  public IPR analysis, and the registry has promoted the desk.
- Each public column is projected from its own permission: original title,
  original text, full translation, excerpt and analysis.
- An attribution line or site footer is a condition of use, never a rights
  basis.
- The standing policy holds every permission for MPS and both MOIT families.
  Engineering prepares `owner_decision_request(family)` and never fills in or
  signs a decision.

**Authority limit:** this ruling grants no rights. It also authorizes no model
spend, schedule, promotion, merge or publication.

## 2026-10-19 — Owner direction: converge all desks on one logical Daily

The owner requested that the Philippines Desk and other IPR country desks use
**one common, unattended, source-grounded article-processing and public
publication architecture**, rather than perpetuating Korea-style separate
country AI engines, article corpora, per-record review pipelines and public
renderers. Existing officially authorized, independently scheduled collectors
and private source custody should remain where access, provenance and source
rights require them; validated outputs should converge through shared IPR
Daily intake, explicit desk-specific processing profiles, common source-link/
article distinctions, one public reader experience and coordinated deployment.
"One Daily" is a logical processing and publication architecture, **not** a
requirement for every source to scrape inside one Actions run.

The Philippines example is simpler than Korea: AFP and NSC originals are
English and need **no translation**. Reuse Singapore-style English screening
and the shared analyzer with a distinct Philippines profile, rather than
build a separate translation engine or routine manual review queue. For Korea,
Korean-to-English translation requires its own terminology/quality checks;
China-only PLA prompts must never be the default for unregistered desks.
The desired long-term norm is automatic public release of qualifying,
properly identified **machine-generated source-record explanations** after
source-specific rights, quality, cost and accuracy controls; exceptional
records hold for review. Human-controlled IPR Briefs and bylined analysis
retain editorial acceptance and owner approval.

**Authority limit:** This is a standing **design preference**, not an
immediate authorization to spend on models, republish AFP/NSC text, publish
machine derivatives, widen DAPA/other source rights, merge code, activate
workflows, or bypass signed human editorial decisions. Existing AFP link-only
ruling, unresolved NSC policy/anomaly and all historical source-specific holds
remain unchanged. Implementation is governed by
[19 October historical architecture note](https://github.com/VSSpowerlifting/IndoPacificRecord/blob/baf9c09e3a55fbc0500d6ebf7c45515bc80a8058/docs/engineering/SHARED_DAILY_DESK_ARCHITECTURE_2026-10-19.md) (retired as current instruction; shared-desk rules now in `docs/desks/README.md`) and the real evidence/publishing gates.

## 2026-10-19 — Owner: Vietnam local encrypted backup and isolated restore

Benjamin Yang, Founder and Director of Research and Editorial, Indo-Pacific
Record, selected himself as custodian and authorized the existing-home private
backup and separate restore-validation roots for the three complete Vietnam
histories, original evidence and failed-attempt ZIPs. Permissions must restrict
access to his account; storage must be encrypted and hashes, history/integrity
and an actual isolated restore verified. Do not delete/modify originals, put
backups in public Git/cloud/Actions artifacts, or expose encryption credentials.
The existing FileVault-encrypted Data volume supplies the authorized storage
encryption; no new credential is inferred. This is local same-device resilience,
not a separate-device backup. Production cutover remains held until these checks
actually succeed and the separately reserved activation actions are released.
This storage authorization grants no original/public/AI reuse, collection
activation, public-writer disabling, merge, credential provisioning or publication.

## 2026-10-18 — Owner: standing AFP verified official-link metadata

The owner explicitly authorized **automatic publication of verified neutral official-link
metadata** for existing and future Armed Forces of the Philippines articles
(`ph_afp_articles`), without per-record human approval and without an
elapsed-day waiting period. This is a **Philippines AFP source-family decision**,
separate from the earlier Kemhan-only authorization.

Permitted public fields remain the canonical official URL, publisher-posted
date, attributed official issuer/publisher/republisher, source identity,
immutable source Git commit and metadata digest. Every published row must
pass the established AFP source capture/version, provenance, link-use, rights,
authenticity, anomaly and transactional release checks. A disputed,
materially changed or missing previously released source, conflicting
publisher identity/date/attribution, failed capture validation, or other
substantive anomaly must hold rather than be silently treated as clean.
Earlier editorial source holds and human decisions remain intact.

The decision **does not** claim that post-pin records received individual
human review. Receipt v2 must report such releases under
`released_without_record_specific_review_*` and retain
`record_specific_review_receipts_verified: false`. This authorization
does not cover original AFP titles/bodies, raw captures, photographs,
documents, translations, AI summaries, IPR analysis, NSC or other source
families, or independent editorial publication. It does not authorize
merging a PR, changing production/Pages, activating collectors, enabling
bridge credentials, or bypassing the public→private source-custody cutover.

The decision is pinned in
`config/afp_kemhan_owner_link_activation.json` as a separate
`standing_link_metadata_authorizations` entry for `ph_afp_articles`.
The existing AFP validator and admission lane in draft #816 must be
tested with this active policy before a separately authorized release.

## 2026-10-18 — Japan Brief source review confirmed; No. 19 assigned

After the existing requirement for human Japanese-source/claim/rights review
was explained explicitly, the owner replied “yes. reviewed.” Record that actual
confirmation against editorial fingerprint
`bb1076095be5e02c9f0f5775d638057da1ef9c310f73e007b68edbe14bda182d`
and the exact source-linked policy ruling for this manuscript. Do not attribute
the review to Dylan individually or invent another date. The existing locked
approval command assigned No.19, preserving all existing issue numbers. Reading
presentation and cover acceptance were separately recorded earlier. The paired
catalogue crop equals the already reviewed bytes. No merger, deployment, paid
model call, live-desk promotion or publication has happened in this preparation.

## 2026-10-18 — Japan Brief cover and reading presentation accepted

After reviewing the updated article preview and same-image catalogue crop,
Benjamin Yang replied “yes this works. how to publish?” The selected cover is
DVIDS photo 8080849 / VIRIN 231017-F-VQ804-1198, Tylir Meyer, U.S. Air Force:
a Japanese F-15DJ over the East China Sea on October 17, 2023. Its approved
scope is the Japan Brief article and catalogue card, using the standard CSS
gradient and retained creator, public-domain credit and exact DVIDS notice.
The caption identifies historical context, not an October 2026 scramble.
This also accepts the displayed reading presentation and Dylan's co-author
card. The exact presentation receipt is recorded against its existing digest.
It does not claim that the owner personally reviewed the Japanese originals,
or authorize a merge/deployment. The independent source-review/policy gate
remains explicit in the release dossier; do not manufacture its receipt.

## 2026-10-18 — Owner: every Brief has a cover; Dylan card on the Japan Brief

The owner reaffirmed that **every Brief, including historical Briefs, must
have a cover image**. Carry the selected rights-checked photograph through
the catalogue card and opened article. A fallback plate or text-led page
handles missing/invalid media; it does not fulfill the cover requirement.
Existing source-specific image holds are not blanket reuse permissions:
use separately reviewed replacements where necessary. This Japan release
does not expand into a historical cover backfill.

For **Three Days of Chinese Flights, Six Months of Japanese Scrambles**, the
owner requested Dylan Tanzi's author card and said everything else looked
great, while requiring a cover before publication. Add his existing verified
profile through the co-author-card pattern used for the Laos Brief. The
manuscript's accepted prose, source references and six-month correction stay
unchanged. Exact photograph selection, its paired crops and final modified
credits remain concrete private review work; do not invent image approval or
carry the earlier text-only fingerprint into the changed candidate.

## 2026-10-18 — Owner: finish desks end to end; simplify redundant verification

The owner directed IPR engineering to stop creating serial audit gates and
deliver each desk as one complete, dependable official-source-to-publication
service. A real source end-to-end demonstration and realistic failure/retry
are the engineering acceptance criteria; seven-/30-day histories remain
operational reliability measurements, not mandatory prelaunch waiting periods.
Prior historical failures and human checkpoint reviews remain true and
unchanged. Source-specific access/rights, language/source accuracy, human
editorial approval, safe database operations, and explicit publication
authorization remain mandatory. A reviewer or automation must not treat
simulated data, CI success, or a PR merge as live publication proof.

The owner also authorized a **bounded, fail-closed CI simplification**:
docs-only and allowlisted timeline-presentation diffs use scoped checks;
unknown or high-risk code, models, source custody, workflows, generated
output, and publication paths retain full verification. The production daily
pipeline is unchanged. Do not remove substantive security or source-rights
negative tests, or create another verification framework. Implementation
requires an independently reviewed PR and exact-head CI; this ruling
does not authorize merging an unverified branch or changing deployed content.
Governance details:
`docs/engineering/CI_AND_DESK_ACCEPTANCE_2026-10-18.md`.

## 2026-10-18 — Owner: standing Kemhan Berita link-metadata admission

The owner approved standing automatic publication of verified link metadata
for Kemhan Berita (`id_kemhan_news`) only, for existing and future records,
with no per-record human review and no elapsed-time wait (VSSpowerlifting/
IndoPacificRecord#812, owner comment 6254436315, confirmed in session). The
admitted fields are the canonical official URL, publisher-posted date,
attributed issuer/publisher and identity/version/provenance metadata. This
supersedes the frozen-cohort-only restriction for that projection and
nothing else. It does not assert that any post-pin record was reviewed.

Still held: Yonif TP 880; any disputed or materially changed identity, date
or attribution (including a released record later revised or missing);
conflicting official facts; an unverifiable source, version or capture;
failed access, provenance or authenticity checks; any other substantive
anomaly. A prior human disposition or discrepancy is never silently turned
into a clean record, and genuine failed scheduled runs stay in the record.

Not authorized: headlines, titles, bodies, raw captures, PDFs, images,
translations, AI summaries, editorial articles, other source families, merging
#812 or the private bridge PR, activating credentials or schedules, paid
models, or unrelated production operations. Robots/access compliance,
private-evidence separation, the authenticated bridge, transactional and
idempotent admission, and checked public output all remain required.

Implementation uses the existing contracts: a pinned
`standing_link_metadata_authorizations` entry in
`config/afp_kemhan_owner_link_activation.json` (exact shape enforced by
`load_owner_policy`), receipt v2 fields
`standing_link_metadata_authorization_verified` and
`released_without_record_specific_review_*` beside the unchanged
`record_specific_review_receipts_verified: false`, and an `admit()` check that
every previously released row is still present and unchanged.

## 2026-10-18 — Kemhan Berita official links: no elapsed-day gate; truthful review basis

Applies the owner entry above to the Indonesia official-link lane. No desk is
promoted by this entry. For Kemhan Berita official links, the trusted
validator requires no minimum number of days. It still authenticates every
visible scheduled-run claim, healthy or failed, against GitHub's own run
records and requires at least one authenticated healthy scheduled run, as an
evidence-integrity check, not as a waiting period.

Review basis (engineering reading of existing authority, not a new ruling):
the Oct 15 owner policy covers the pinned frozen cohort (`0595c66`) and
states that no machine-verifiable record-specific review receipts exist. The
release receipt (`ipr-crossdesk-independent-release-proof/2`) says so, and
the frozen cohort's 30 non-held records were admissible on that basis. The
owner's standing authorization (entry above) now admits verified post-pin
Berita link metadata too; Yonif TP 880 stays held. Implementation:
`docs/engineering/INDONESIA_DESK_COMPLETION_2026-10-18.md`.

## 2026-10-18 — Singapore desk analysis path: engineering record, owner adoption pending

This entry is an engineering record. It is **not** an owner ruling, and it
does not adopt anything. The 2026-09-29 repair (§5 of
`docs/SINGAPORE_SCREENING_REPAIR_2026-09-29.md`) held Singapore out of the
daily model queue until the owner decides what Singapore analysis should be.
That hold was in force on `main` before this change.

What the branch `claude/ipr-desk-completion-7e9246` builds:
- **Relevance:** the desk screen `sg-relevance-v1`.
- **Analysis:** one desk call, `sg-analysis-v1`, which returns an English
  summary (concrete development first; official messaging, commitments,
  implementation and inference kept apart) and the model flag with its
  reason.
- **Not produced:** a translation, PLA categories or an `executive_readout`.
- **Rendering:** the record template states that an English-language source
  needs no translation.
- **Failure handling:** an invalid reply writes nothing and is retried as
  pending analysis.
- **Queue:** `SINGAPORE_PROFILE.daily_queue` is `True`; any other non-China
  desk without its own analysis stays held.

Merging that PR is the owner act that adopts the rubric (decision 1) and this
analysis shape (decision 3), and starts paid daily processing of Singapore
records. The estimate is about $1, order of magnitude, for the 71-record
backlog (about $1.85 at the `max_tokens` output ceiling), then about 1–3
cents per release. `sg-analysis-v1` has never run against the live model, so
its first real outputs reach record pages, under machine labels, unsampled. Decision 2 (re-screening the 14 records rejected
under the China rules) is not affected.

Evidence is in §6 of the repair doc. It contains no observed scheduled
analysis, because that can only follow the merge.

## 2026-10-14 — Owner-directed coastal visual identity

The owner explicitly approved replacing active editorial crimson/pink and
machine rust with a navy/turquoise/jade/slate-blue/ivory system, including the
current shell of historical articles. This supersedes the earlier red/rust
colour representation in the September layer rulings and October frontend
direction; those historical decisions are retained below. Source evidence,
machine output, human analysis and warning semantics persist through labels,
solid/dotted rules and distinct markers. Original evidence, national flags and
photographs retain their colours. No new manuscript, image, collector, route or
presentation approval is authorized by this colour ruling.

Final tokens and rationale are in DESIGN_SYSTEM §3. The slate-blue paper tone
was tuned from #456D7A to #446C79 to meet AA on the existing inset ground.
Implementation is based on exact main `216dfbb8babc6a0d4d711494c7787a29f84e201e`,
after #561 merged. Laos's v2 manifest is still draft, tested only in private
preview. Commit, push and one owner-review PR are authorized; merge, deployment
and tracked output regeneration are not. Evidence:
`docs/evidence/coastal-identity-2026-10-14/README.md`.

## 2026-10-13 — Brief reading architecture prepared for owner review

The owner's Editorial Architecture v2 task authorizes implementation, isolated
QA, commit/push and one review PR, with no merge, deployment or editorial approval
amendment. The candidate keeps manuscript and presentation records separate.
New source-linked authoring requires an explicitly selected outline and a
separate exact-content presentation receipt before numbering; existing numbered
publications retain their fallback. No automated heading/excerpt authoring or
inherited manuscript sign-off. Laos's manifest remains draft and is visible only
in the private presentation preview. Its approved manuscript, seven references,
joint byline and admitted photograph are unchanged. This entry records an
implementation-review boundary, **not approval of the proposed headings,
emphasis, evidence classification or public release**. Contract and evidence:
`docs/BRIEFS_EDITORIAL_ARCHITECTURE_V2.md` and
`docs/evidence/briefs-editorial-v2/README.md`.

## 2026-10-13 — Laos Brief No. 18 published and independently verified

The existing fingerprint-bound owner policy/editorial approvals were carried
through the normal locked No. 18 assignment and exact-head full verification.
PR #485 merged with its head guard as `e1f9b003d2`; output-only deployment
`38449191412` succeeded. All five required public routes matched committed
output exactly at 14:46:41 EDT. No manuscript, reference, author or contributor
field changed; fingerprint remains
`ec3da971c0c9ab0ec21e2688b971d419c4a5650a690e49bad380c56763a0e500`.
The known source-access/rights qualifications are retained, not converted into
primary-inspection or broad reproduction claims. No collector or paid writer
was invoked. Detailed receipts are in `docs/LAOS_BRIEF_RELEASE_2026-10-12.md`.

## 2026-10-13 — Laos final production release explicitly authorized

The owner's “Codex — Laos Brief Final Production Release” request in the
current release chat authorizes canonical locked approval/numbering, complete
production regeneration, source/output commits, exact-head full QA, PR #485
merge, `deploy_output_only.yml` on main and actual public-route verification.
It also authorizes updating and closing issue #481 after all acceptance criteria
pass. Existing policy and human editorial approvals bind fingerprint
`ec3da971c0c9ab0ec21e2688b971d419c4a5650a690e49bad380c56763a0e500`;
no further manuscript edit, source licence, desk promotion, collection run,
paid writer or Dylan delivery is authorized. The locked command assigned
No. 18 on October 13 after verifying Nos. 1–17. Publication remains pending
final CI/merge/deployment/live checks; receipts belong in the release dossier.

## 2026-10-13 — Laos owner final editorial review confirmed

The owner expressly answered “yes” to whether they personally reviewed and accepted the documented seven-source limitations, claims, limited-use assessment, revised manuscript and page presentation. The approval is documented in [PR #485](https://github.com/VSSpowerlifting/China-Mil-Watch/pull/485#issuecomment-6138538619) and bound to fingerprint `ec3da971c0c9ab0ec21e2688b971d419c4a5650a690e49bad380c56763a0e500` in the canonical editorial review. The known source-verification and reuse limitations remain unchanged. This does not replace the canonical numbered-approval process or final production validation and deployment.

## 2026-10-13 — Narrow §5b source-linked Laos Brief exception expressly approved

In this conversation the owner explicitly said **yes** when asked to approve the
specific §5b evidence/anatomy exception for the revised “What Is Being Built
in Laos?” candidate. The exact ruling and approved policy language are
memorialized in [PR #485 comment](https://github.com/VSSpowerlifting/China-Mil-Watch/pull/485#issuecomment-6138481576).
The ruling binds only revised candidate fingerprint
`ec3da971c0c9ab0ec21e2688b971d419c4a5650a690e49bad380c56763a0e500`
and is stored in the draft's `policy_ruling`; its revised DOCX SHA-256 is
`43ec5cc44ba724401235d976c73af6485566026d24114146878e0152cce3d0c1`.

**Accepted exception:** For this precisely reviewed manuscript, the
`source-linked-editorial-v1` variant may use publisher-linked evidence and
the intact eleven-paragraph narrative within the *existing* numbered Briefs
collection. Publisher references disclose issuer, date, source language,
verification route and independence; paragraph claims map to those sources.
They are **not** production archive records, create no desk coverage and cannot
be confused with normally collected, record-backed research. All other
record-backed §5b rules, edition identities, release numbering and production
admission requirements remain unchanged. Future manuscripts require
independent fingerprint-specific owner decisions; see
`docs/PRODUCT_AND_EDITORIAL_DOCTRINE.md`, §5b.

**Remaining independent hold:** The owner's yes **did not claim** that they
personally completed the seven-reference original-language/source/translation/
rights, claim, chronology, authorship, fidelity and rendered-page review.
The `editorial_review` field is still `null`; source-linked readiness must
fail closed until an actual reviewer/date/reference and all seven checks are
properly recorded against this fingerprint. No issue number, final release
approval, merge, output regeneration or deployment was authorized by this
policy ruling alone.

## 2026-10-13 — Laos Brief paragraph 1 clarification authorized; release still held

Following a specific editorial recommendation in this conversation, the owner
approved replacing the opening-paragraph sentence

> These events were not coordinated, and the evidence does not suggest otherwise.

with

> The available sources do not establish any coordination among these events.

This narrows an unproved categorical assertion to the actual limit of the
reviewed evidence. **The authorization is for this exact language change only**;
it does not constitute human source/translation/limited-use signoff, acceptance
of Reuters' syndication as a substitute for primary review, approval of the
source-linked §5b evidence/anatomy supplement, release numbering or deployment.

Original publication-candidate DOCX SHA-256:
`54ede4791a46511a332040ab0871dd3fd6b7d3a4479c8aa68a9218810c789b26`.
The revised two-page DOCX, edited without changing its other paragraphs or
seven hyperlink associations, has SHA-256:
`43ec5cc44ba724401235d976c73af6485566026d24114146878e0152cce3d0c1`.
The superseded candidate fingerprint was
`c9c226211309e03dfbceb8c46b6786925731d4725335a24aca85078a4b8c3dc0`;
the revised candidate fingerprint is
`ec3da971c0c9ab0ec21e2688b971d419c4a5650a690e49bad380c56763a0e500`.
Any future actual human review and owner §5b policy ruling must bind to the
**revised** exact fingerprint, and the document still must pass new exact-head
CI and rendered fidelity review before final release consideration.

## 2026-10-12 — Laos release engineering authorized; policy decision remains separate

The owner’s “Laos Brief Production Release” request in Codex chat
`01a13335-2a6f-7c91-878e-b4fd6cee9e6c` (request SHA-256
`7fd70a06c1bcdce894890d8995fcbee0026c78658a8d7eb6b26fc72627191715`) authorizes
narrow engineering, eligible PR merge, output regeneration and deployment of
“What Is Being Built in Laos?” if substantive gates pass. Canonical DOCX:
`54ede4791a46511a332040ab0871dd3fd6b7d3a4479c8aa68a9218810c789b26`.
This supersedes #481’s older implementation-only scope; it does not establish
human source review, grant third-party reproduction rights or silently change
§5b’s production-backed evidence/anatomy rule. The current source-linked
variant is a gated engineering proposal within the same Brief collection.
The exact supplemental rule and source/rights limitations are documented in
`docs/LAOS_BRIEF_RELEASE_2026-10-12.md`; the actual owner ruling and exact-version
human attestations remain required before it can be approved or numbered.
No new issue, desk admission, collector activation or deployment is approved
by this implementation receipt alone.

## 2026-10-13 — Phase 3C source integration; publication pending

Merged integration PR #492 put Phase 3C's article presentation and the No. 17 DVIDS cover implementation into `main` at `22627423c83e7a20ca9b035c9410a3b4d512a8eb`. The combined full `PR offline checks` run #38349385797 passed. PR #489 was closed as superseded after its implementation was verified in the integration merge; it was not merged separately.

This was a source integration, **not a publication**. Tracked `output/` and `gh-pages` remain at the pre-Phase-3C article presentation, and the No. 17 cover is not live. PR #493 proposes a manual, exact-main-SHA release workflow with preview-only default. It renders the historical Briefs and current IPR site, validates the result and database immutability, restores out-of-scope generated pages to their committed baseline, and permits only the explicit Briefs/No. 17 output allow-list into a publish. The preview artifact is not the live site. Do not use the output-only deploy workflow until reviewed generated output has been committed.

## 2026-10-13 — Brief cover photography: standing policy

Owner direction for native Brief covers from No. 17 on. The rules are in
`docs/BRIEF_PHOTOGRAPHY_CONTRACT.md`.

- **Photography first.** Each Brief gets one authentic, verifiably reusable
  photograph, chosen and approved individually. The same photograph serves
  the catalogue card and the opened article, with separate crops, unless the
  owner records an exception. Treatment B (a restrained CSS gradient) is the
  default. The gradient may be adjusted or omitted for legibility or fidelity.
- **Full provenance.** Attribution, source link, image identity, hashes and
  any publisher notice are kept on every surface. Each cover records whether
  it shows the event or context. AI imagery is never presented as documentary.
- **Rights are not a treatment.** Duotone, transparency, a gradient or Signal
  Veil processing never substitutes for image rights. A publisher's required
  notice is enforced per source (`core/source_terms.py`), separately from
  copyright status and from IPR's own use approval.
- **No automatic admission.** Existing 81.cn Signal Veils, Joint Staff
  material, restricted MINDEF images and historical held photographs each
  need their own decision. The protected imagery for Nos. 1, 10, 12 and 15
  and the catalogue admissions for Nos. 8 and 9 are unchanged.
- **Fail closed, together.** A paired cover is shown on both of its surfaces
  or on neither. A catalogue-only approval never grants the article.
- **No. 17 record wording.** The shared caption and date note were shortened
  for the card. They state the same facts, and both DVIDS dates remain.

## 2026-10-12 — No. 17 photograph cover: treatment B and G3

Owner decisions on the No. 17 cover proof of concept. Where this entry
conflicts with the Phase 3C entries below, this entry governs, for No. 17 only.

- **Treatment B selected.** No. 17's catalogue card and article hero show DVIDS
  9957254 (VIRIN 260921-A-XH946-9505, Sgt. 1st Class Timothy Hughes, 18th
  Theater Medical Command, U.S. Army) with the restrained navy-to-transparent
  gradient, applied in CSS only. The image files stay untoned. One manifest
  record (`trident-resolve-basarnas-drone`) and one catalogue admission serve
  both surfaces with separate crops and identical provenance. No. 17 no longer
  opens on the editorial plate. The unaltered photograph (A) and the duotone
  (C) are comparison evidence only and are not shipped.
- **G3 approved for editorial and news use only.** This individually verified
  public-domain photograph may appear in IPR's editorial and news publication,
  subject to the DVIDS published restrictions. It must carry the photographer
  credit, the source link, the recorded hash and the U.S. Department of War
  non-endorsement notice. Use to market, advertise or promote IPR is a
  different use and needs its own review. This does not say that every
  commercial use is prohibited, and it grants nothing to any other DVIDS image.
- **The date discrepancy is preserved.** The DVIDS caption gives 21 September
  2026, and the DVIDS date-taken field gives 20 September 2026. Both are stated
  and no exact capture date is asserted.
- **Not approved:** a card-only photograph for No. 15 (it needs a new editorial
  decision), and any bulk admission. Nos. 2 and 6 come next, each with its own
  Joint Staff rights check.

## 2026-10-12 — Phase 3C review revision

Made within the PR review brief on the Phase 3C PR. Where this entry conflicts
with the Phase 3C entry below, this entry governs.

- **Editorial plates on every image-less Brief; owner sign-off open.** Nos. 4
  and 14 (China Desk) and Nos. 16 and 17 (their own desks) open on the
  labelled editorial plate: the catalogue's regional relief, original IPR
  artwork, `aria-hidden`, captioned "Editorial plate · Original IPR artwork.
  No source photograph. Decorative, not evidence." A plate never replaces a
  photograph, Signal Veil or held image. This meets Phase 0 requirement 7 in
  implementation only. **Gate:** the requirement stays conditional until the
  owner signs off the plate's look in this log. No photograph is admitted, and
  the media-rights rulings are not broadened.
- **No. 8's native credit name is recorded in the manifest.** The editorial
  manifest entry `liaoning-j15-recovery` gains `credit_native` ("統合幕僚監部")
  and `credit_native_lang` ("ja"), from the Commons file page's author field
  (checked 2026-10-12). The credit text is unchanged. Only that name is wrapped
  in `lang`, and only when it occurs exactly once in the credit; a language is
  never guessed from the script. This is a manifest data change for owner
  review. It is not a rights decision and does not read catalogue admissions.
- **One read-only cross-series bridge.** The newest earlier issue (No. 14)
  links "Next Brief" to the published Brief that follows it in the
  approval-gated collection (today No. 15). If the collection fails to load,
  the link is omitted with a warning, never guessed. No other historical href
  changes. This supersedes "No. 14 → No. 15 is not linked" below.
- **Test normalisation is temporary.** The historical shell test turns the
  current render back into the checked-in pre-3C pages only through counted,
  context-built replacements, and a guard test proves that media, alt, source
  and citation changes still fail. After the owner's governed rerender
  (`scripts/rerender_pla_watch.py --no-covers`), the comparison is strict byte
  equality with no normalisation.

## 2026-10-12 — Expressive frontend Phase 3C (Brief article presentation) implementation decisions

Made within the Phase 3C brief; presentation only, not visual sign-off.
Contract: `docs/engineering/BRIEFS_ARTICLE_PHASE3C_2026-10-12.md`.
Evidence: `docs/evidence/briefs-article-3c-2026-10-12/`.

- **A presentation adapter, not an admission.** `core/article_media.py` only
  says how an opened article shows the image its own resolvers already chose
  (`pw_env` veils, the legacy cover, `brief_collection.brief_photo`). It never
  reads `core/catalogue_media.py` or its admissions, which govern the catalogue
  only, and it creates no photograph admission or source–image association.
- **Kinds are named in text.** "Photograph" (curated, with the manifest's
  credit, licence link where recorded, source link, "Toned, cropped and resized
  by IPR." and "Visual context, not evidence."), "Signal Veil" (the pre-3C
  caption word for word), "Editorial plate" (original IPR artwork, empty alt,
  "Decorative, not evidence."), or no figure.
- **A Signal Veil's stored `credit` is never read.** For a source veil it is a
  collector's note, not an attribution. The caption is built from the source
  id, source page and subject only.
- **Held images stay as they were.** No. 1 (legacy cover; identifiable people,
  filename alt), No. 10 (`jin-class-type-094-ssbn`; authorship and alt text not
  established), No. 12 (`src-2026-08-01`, B5) and No. 15's native photograph
  keep their pre-3C figure markup byte for byte. An unknown veil kind falls back
  to the same preserved branch. Clearing any of them is a separate decision.
- **No. 12.** The stored "Downloaded from PLA Daily / 81.cn" note is never
  rendered as a credit. It was absent before 3C and stays absent; a test
  asserts it.
- **Navigation order.** Native Briefs follow the collection: "Previous Brief"
  is the next older item and "Next Brief" the next newer one, across series.
  Earlier issues keep their date-sorted sidecar targets from
  `rerender_pla_watch.py`; only labels and titles change. The "The PLA Watch: "
  prefix is stripped for display only. No. 14 → No. 15 is not linked, because
  that would make historical pages depend on the native collection; the choice
  is left to the owner.
- **Inline rules on historical pages.** `output/briefs.css` is written only by
  `site/render.py`, so historical pages carry an inline copy of the kind-label
  and nav rules and are styled whichever render is published first. The
  plate art (`assets/geo/region.svg`) arrives only with `site/render.py`, so
  both renders must be published in the same commit.
- **No new JavaScript.** No interaction or accessibility problem required it.
  `scripts/pw_env.py`, `base.html`, `pla-watch-base.html`, `styles.css`,
  and sidecars are unchanged (the manifest change is recorded above).

## 2026-10-12 — Expressive frontend Phase 3B (Briefs catalogue) implementation decisions

Made within the Phase 3B brief; presentation only, not visual sign-off.
Contract: `docs/engineering/BRIEFS_CATALOGUE_PHASE3B_2026-10-12.md`.
Evidence: `docs/evidence/briefs-catalogue-3b-2026-10-12/`.

- **One catalogue-media decision.** `core/catalogue_media.py` decides, per
  card, between a credited photograph and the Editorial plate from
  `site/assets/catalogue/admissions.json` alone. It is distinct from the
  article-image and Signal Veil resolvers and never reads a cover, a photo or
  a veil. A card is a plate unless its record is `admitted` and passes every
  check (file present, SHA-256, licence Public domain or CC BY 4.0 with link,
  credit complete, not No. 12) and the curated source it was reviewed against
  is unchanged: the source file's SHA-256 equals `source_sha256` and the
  manifest entry's licence, licence link, source page and credit still equal
  the record. A swapped or removed curator source falls back to a plate.
- **Admissions (revised after independent review of PR #418, 2026-10-12).**
  No. 8 (Japan MOD / Joint Staff, CC BY 4.0, GJSTU 2.0) and No. 9 (NASA / ISS
  Expedition 45, Public domain) are approved for the catalogue with the
  manifest's verbatim credit, caption and alt. **No. 10 is held** pending
  evidence of original government authorship: Commons' PD-US-Government
  category and a "provided to CRS" attribution do not establish who made the
  photograph, and the drafted alt ("underway on the surface") is not
  established by the source description and must not be reused. Result: 2
  photographs, 15 Editorial plates. Catalogue only; no blanket permission, and
  the opened-article use of No. 10's image is unchanged. Flipping a record to
  `held` returns that card to a plate and changes nothing else.
- **No. 1 is held.** The photograph shows identifiable, named U.S. and PLA
  officers at an unrelated 2012 event, selected by keyword for a Brief about
  two former defence ministers, and its alt text is a filename. It returns to
  the catalogue only with an owner-reviewed alt text and short caption. The
  opened-article use is unchanged and was not assessed.
- **No. 12 and 81.cn.** No. 12 is refused in code (B5) and no 81.cn / PLA
  Daily image is referenced by the catalogue (B2); the verifier asserts zero
  requests for source images and veils. CC BY-SA is not admitted (B6).
- **Labels.** An admitted image is a "Photograph" with visible creator,
  licence and source link, "Toned, cropped and resized by IPR." and "Visual
  context, not evidence." It is not called a Signal Veil (B3/B4). Every other
  card is an "Editorial plate" with "No source photograph. Outlines from
  Natural Earth."
- **B1 reach.** The only elevation is the existing `rl-brief` lift.
  `briefs-catalog.css` names no shadow and no lift token. `relief.css` is now
  linked by the homepage, the Archive and the catalogue; the isolation tests
  allow exactly `rl-brief`, `rl-print` and the `region_plate` macro there.
- **Hero.** The lead Brief's optional photograph renders only through the same
  decision and, through the same `photo_credit` macro as a card, carries the
  caption, creator (with native name), licence link, source link and change
  note. Nothing changes today (the lead has no cover); a native lead with an
  article cover no longer shows it on the catalogue by default. The path is
  covered by a synthetic admitted-lead build test.
- **Publication.** The page publishes `assets/geo/region.svg` and exactly the
  admitted files it shows. Page JavaScript is unchanged.
- **Collection-boundary contract.** `test_the_view_layer_is_not_on_the_
  collection_path` rejected `core/desk_registry.py` listed as a
  `pull_request.paths` trigger in the Korea internal-registry workflow (a file
  filter, not an import). Reconciled with main's #425: only the named
  read-only Korea governance workflow (`korea_internal_registry_contract.yml`)
  may carry the exact `core/desk_registry.py` item, and only under
  `on: pull_request: paths:`. That workflow must be `contents: read`, run only
  `tests.test_korea_internal_registry`, and have no `workflow_dispatch`, push,
  pipeline import or other mention of the registry once the one trigger item is
  removed. Every other workflow, collection path, import, `run:` body, `env:`
  value or `paths` key outside `on.pull_request` still fails. Positive and
  negative tests are kept
  (`test_the_korea_workflow_exemption_is_the_named_read_only_contract`,
  `test_only_a_trigger_path_filter_may_name_the_registry`). Main's Indonesia
  external-link release (`indonesia_official_links_release.yml`) is the second
  and only other workflow that names the registry (a render-only `load_registry`
  check that the public page has no production rows). Its own branch is kept
  exactly as main wrote it (`contents: read`, `python site/render.py`,
  `has_production_records is False`, `ref: main`, no pipeline, shadow
  collector, database, secret or private-source path), now with positive and
  negative tests (`test_the_indonesia_release_exemption_is_the_named_render_only_contract`)
  and a closed list: a third workflow naming the registry fails until it gets
  its own named, read-only contract. The test was not skipped or weakened for
  collectors. Reviewer commit `9b2533dcec` used `re`
  without importing it; the import is added in the merge.

## 2026-10-11 — Expressive frontend Phase 2b (Archive) implementation decisions

Made within the Phase 2b brief; presentation only, not visual sign-off.
Evidence is in `docs/evidence/archive-refinement-2b-2026-10-11/`.

- **B1 reach.** The finder lift on the Archive is the existing `--lift-3`
  finder token reached through `rl-finder`. `archive.css` casts no shadow and
  names no lift. `relief.css` is now linked by `index.html` and `archive.html`
  only; the isolation tests allow exactly that and the finder class.
- **Desk marker eligibility.** A marker is drawn only for desks the geo build
  draws as a country outline (`build_geo_assets.DESKS`: China, Japan,
  Singapore, Vietnam). The US Indo-Pacific desk is drawn as Hawaii (a command
  seat, not a country) and the Philippines desk has no geometry; both show no
  marker rather than an invented one. Adding a desk needs its outline in the
  geo build, a mark file, an allowlist entry and a CSS rule.
- **Asset form.** The marker is a CSS mask over a standalone SVG per desk
  under `site/assets/desk-marks/`, derived byte-for-byte from `emblems.svg`.
  Sprite fragments do not mask in Chromium (probe in the evidence). Files are
  fetched only when a row for that desk is rendered on the page.

## 2026-10-11 — Expressive frontend Phase 2 (Home) implementation decisions

These choices were made within the owner's Phase 2 Home kickoff and lean
execution addendum. They are not visual sign-off, and only the homepage
changes. Evidence is in `docs/evidence/frontend-home-phase2-2026-10-11/`.

- **Publish only what the homepage uses.** The production build copies
  `relief.css`, `assets/geo/emblems.svg` and `assets/geo/strait.svg`
  byte for byte (`RELIEF_PRODUCTION_ASSETS`). Flags, glyphs, `region.svg`,
  `geo.receipt.json` and `gallery-relief.html` stay `--gallery`-only.
- **The Phase 1 isolation test became a page-scoped allowlist**, not a
  deletion. `home.html` may reference `relief.css`, `_relief.html`,
  `rl-finder`, `rl-card` and `rl-analysis`, and the `emblem` and `strait`
  macros; every other production template, both base templates and every
  stylesheet stay out. The B1 six-surface shadow audit is unchanged.
- **Records use a home-only `home_card` macro.** It keeps the `record_row`
  fields and order and adds the source-stated date and desk emblem;
  `record_row` stays the shared list contract.
- **The Strait figure is conditional on the lead Brief's own desks.** It
  appears only when they include Singapore; otherwise the band shows only
  that Brief's desk emblems, which mark the countries the Brief analyses and
  make no collection claim. A fixed relief is never placed beside unrelated
  analysis. The caption says it is decorative, not a navigation or boundary
  chart.
- **`rl-settles` is not applied to the second analysis plane.** Both
  analysis planes stay static: no motion leaves their text dimmed.
- **Review revision (PR #391): both analysis planes are dimensional without a
  shadow.** Each is lighter navy paper on the band with a hairline edge and a
  hard offset under-plate drawn by a `::before` border box. `box-shadow` stays
  confined to the B1 surfaces. Crimson tops only the Brief plane. The
  timeline/Briefs plane gets a neutral edge, so crimson stays reserved for
  analysis.
- **Review revision: desk silhouettes hang from the heading.** The desks
  heading no longer carries emblems. A static hairline spine drops from
  under "The desks behind the record." past the scope link and coverage note.
  Each contributing desk's card (`desks if d.record_count`) hangs from it by
  its top rule and a short drop to the card's own silhouette. The spine is
  made only of borders, with no JS or motion, and it maps to `CanvasText` in
  forced colours. Link targets, counts and caveats are unchanged; the
  silhouettes are `aria-hidden`.
- **Review revision: record geography is a 96 px plate** on desktop, 64 px
  at 600 px and below (375 included), and 52 px only below 360 px. The plate is
  decorative; the record's desk link is the textual source of the
  attribution.
- **The inherited reduced-motion press is fixed on the homepage** by
  `[data-surface] .home-page :is(.btn,button):not(:disabled):active{transform:none}`
  under `prefers-reduced-motion: reduce`. Other pages keep the inherited
  behaviour until their own phase.

## 2026-10-11 — Expressive frontend Phase 1 implementation decisions

These are implementation choices made within the Phase 0 §13 ticket and the
2026-10-10 rulings. They are not visual sign-off, and they change no
production page. Evidence is in
`docs/evidence/frontend-refinement-phase1-2026-10-10/`.

- **Three geo sprites, not one.** `site/assets/geo/` holds `emblems.svg`,
  `strait.svg` and `region.svg`, so a page fetches only the geometry it
  shows. `geo.receipt.json` records input hashes, parameters, output hashes
  and the licence, with no timestamp; rebuilding gives identical bytes. Path
  data and seats match the Phase 0 studies byte for byte.
- **Water lines live inside each emblem symbol**, coloured through
  `--rl-w1`…`--rl-w5` and drawn through `--rl-draw`, instead of a separate
  `water_lines` macro. Custom properties cross into the `<use>` tree; page
  class selectors do not.
- **`flag()` and `emblem()` take a desk slug.** The US Indo-Pacific desk
  maps to the US flag and to a Hawaii emblem, never the sovereign US outline.
- **The relief specimens are on their own unpublished page,
  `gallery-relief.html`.** Inline, they pushed `gallery.html` to 123,320 B of
  HTML + CSS, past the 120,000 B cap for a non-index page. The cap was not
  raised.
- **Press darkens a control and casts no inset shadow.** Production
  `surfaces.css` already sinks `[data-surface]` buttons 2 px on `:active`,
  which outranks a relief rule, so relief adds no transform of its own. That
  inherited press ignores `prefers-reduced-motion`. This pre-existing
  behaviour is outside Phase 1 and is left for a later, separately scoped fix.

## 2026-10-10 — Expressive frontend Phase 0 owner rulings (B1, B9, B3/B4, B2, B5)

The owner approved the five decisions in
`docs/FRONTEND_REFINEMENT_PHASE0_2026-10-10.md` §1. These are design and
presentation rulings. They are not visual sign-off of the Phase 0 study
screenshots, which still need independent examination before any sitewide
redesign advances, and they settle no image right or attribution.

**B1 = controlled shadow levels.** A narrow exception to `DESIGN_SYSTEM.md` §5
("no box-shadows" except the sticky-nav hairline): exactly three restrained,
named elevation tokens, used only on the finder, homepage record cards, the
analysis plane, the Brief card, the desk plate and the desk source-scope panel.
The IPR palette stays. No general-purpose drop shadow may spread to any other
component without a further ruling.

**B9 = full-colour country flags.** Small, accessible 4×3 flags on
country-labelled desk plates, using flag-icons 7.3.2 with its MIT licence and
notice preserved. National flag red is not the crimson analysis signal; desk
status remains a separate textual or graphic marker and is never carried by a
flag.

**B3/B4 = distinct media classifications.** "Signal Veil" names only a
provenance-supported duotone derivative of a photograph in the Brief's own
cited source. An approved photograph is called a photograph and is visibly
credited and licensed. Original maps and drawings are "Editorial plates",
labelled as non-source imagery ("No source photograph"). Illustration is never
presented as documentary evidence.

**B2 = editorial artwork on the Briefs catalogue.** The permission basis for
81.cn / PLA Daily veils (2026-08-12, ruling D2) is not extended to the new
catalogue-card surface. Catalogue cards without an approved photograph use
authored, geographically grounded Editorial plates under the B3/B4 contract.
The existing opened-article treatment is not newly approved or settled by this
ruling; it is preserved unless separately directed, and its rights review
continues.

**B5 = use the existing No. 12 image now.** The owner retains the existing
No. 12 (2026-08-01) image rather than replacing it with a held plate. This does
not resolve attribution or image rights. The Global Times image URL is dated
2026-06-22, before the edition; chronology alone does not prove the image is
unrelated. The source-image metadata note carries mismatched 81.cn boilerplate,
while the public caption is generated from the correct source trail. Do not
render the incorrect note, invent a source association or permission, hand-edit
generated output, or place the image on the catalogue card or any other new
surface without a specific, reviewable rights and attribution assessment. A
narrowly scoped follow-up handles governed metadata correction and
image-to-article confirmation; it does not block Phase 1.

Already owner-directed and unchanged by this entry: Phase 4 replaces the dark
desk map with a light basemap, status-based country treatment and
geographically anchored flag-tab plates, and the US Indo-Pacific desk is never
drawn as a sovereign polygon. Phase 4 records the supersession of the dark map.

Phase 1 is shared design infrastructure only (`relief.css`, relief macros,
deterministic geo assets, licensed flags, original source glyphs, unpublished
gallery specimens, focused tests), built from fresh current `main`. Its gates
compare against that branch's own baseline: no unexplained new validator
warnings, test failures, output drift or budget regressions. The ten warnings
seen in Phase 0 are a reference, not a fixed count. This ruling records
authorization and acceptance criteria only; it does not assert implementation,
publication or deployment.

## 2026-10-09 — One IPR article experience; keep the editorial structure small

The owner confirmed that grouping old issues on the IPR Briefs index while
individual articles still present The PLA Watch / China Mil Watch does not
complete the requested consolidation. All articles should use the current
Indo-Pacific Record masthead, navigation, footer and visual system. Historical
publication identity belongs in an explicit original-publication note and
original citation, not the current site chrome. This supersedes earlier
instructions to reproduce predecessor mastheads and parent navigation.

Preserve original titles, numbers, dates, URLs, sidecars, article text, source
trails and historical citation attribution. Stored author information remains
historical information and must be labelled as such; do not silently update it
or invent a current biography. The reader should browse one Briefs collection.

Keep the public editorial structure to Records and IPR Briefs. The regional
review is internal and informs selection of one defensible thematic Brief;
there are no country quotas. Existing evidence/admission and approval contracts
remain binding. PLA Watch may later become a curated specialist collection
within IPR, but this ruling creates no specialist page, journal, cadence, feed,
new numbering sequence or new publication format. Timelines and dossiers remain
supporting resources with their existing independent approval requirements.

Integrate this correction with the active frontend work rather than replacing
its selected visual direction. This ruling records authorization and acceptance
criteria only; it does not assert template implementation, publication or
deployment. Implementation and verification handoff: editorial doctrine §5a.

## 2026-10-08 UTC — Desktop Vietnam National Defence Journal access proved; publication held

A single bounded GitHub Actions experiment (PR #130, run
[37712715499](https://github.com/VSSpowerlifting/China-Mil-Watch/actions/runs/37712715499),
head `4c150bd1ec2bc8f7390077c55ebbb2b1b7371d0b`) made four GET requests
with the declared IPR shadow collector identity and passed 19 offline tests.
The desktop robots policy returned 200 and permitted the exact English
homepage and sample article URL; the homepage returned 200 with 26 deduplicated
article identities, and sample article 26936 returned 200. Source HTML was
not retained or published. The tested title/body extraction selectors
matched nothing, and the sample showed both a September 30 article date and
an October 8 site clock, so extraction and date provenance remain **unverified**.

The mobile robots endpoint returned HTTP 404 (no rules file at the tested
URL, not an affirmative disallow); the mobile listing and article were not
requested. Do not treat its presentation as a fallback around any refusal.

Decision: keep this source disabled and in research status. No shadow
activation, production admission, original-text retention/republication,
date-bounded completeness claim or 7/14/30 clock follows from this proof.
Next work is page-structure verification and source-rights assessment.
Evidence: `docs/VIETNAM_JOURNAL_ACCESS_FINDINGS_2026-10-08.md`. The disposable
workflow/PR is closed unmerged after result preservation.

## 2026-10-07 — National Defence Journal declared as a disabled Vietnam research source

The owner supplied both `http://tapchiqptd.vn/en/default.html` and
`https://m.tapchiqptd.vn/en` for inclusion on the Vietnam Desk. They
identify one National Defence Journal English-language publication, not two
source institutions. The source is registered under
`shadow/vietnam_journal/manifest.json` with `enabled: false`, military
journal commentary classification, and deterministic desktop/mobile
article-ID canonicalization. The Vietnam research inventory may show the
candidate but must not claim collection, records, completed reviews, or
ministry-issued policy for journal prose.

No compliant remote robots-policy result, date-bounded completeness proof,
validated body extraction, or full-text reuse authority was established.
The site states all rights reserved. Hence no requests, collector schedule,
new state branch, production registration, source bytes or public full-text
preservation are authorized. This independent source inherits none of the
existing Vietnam ministry Day 7/14/30 evidence and does not modify their
cadence. See `shadow/vietnam_journal/README.md`.

## 2026-10-07 — Regional topics are a separate cross-desk classification axis

Indo-Pacific Record will use a versioned regional subject vocabulary rather
than repurposing any desk's existing analytical labels. Version 1 lives at
`taxonomy/regional_topics.v1.json` and defines 19 multi-label topics across
operations, diplomacy, capabilities, regional flashpoints, geoeconomics, and
doctrine.

The China Desk's 14 stored `article_categories` remain legacy desk-scoped
labels. Similar names do not imply equivalence: no automatic China-category
crosswalk is authorized. Document genre in `core/domain.py` also remains a
separate axis.

Regional topic assignments identify records by the stable
`(desk_id, source_slug, canonical_url)` triple so the same contract can live
beside production or isolated shadow SQLite stores without moving records
between them. Every assignment must preserve taxonomy version, method
(`human`, `rule`, or `model`), named provenance, UTC time, and optional
evidence/confidence. Conflicting provenance may not silently overwrite an
existing assignment.

Version 1 deliberately does not register a production migration or modify
`pla_watch.db`. The storage-neutral `ensure_topic_store()` contract may be
used only when a SQLite store explicitly opts in; it creates no assignment row
and refuses a partial schema. Production adoption requires a separate numbered
migration that installs the same contract and is applied to the tracked
database in that same reviewed change.

Version 1 authorizes vocabulary and storage foundation only: no bulk
classification, model prompt, legacy remap, public UI, shadow-state mutation,
entity graph, timeline, or dossier is part of this decision. The next evidence
gate is a small human-reviewed classification pilot spanning multiple desks.
See `docs/REGIONAL_TOPIC_TAXONOMY.md`.

## 2026-10-07 — Japan official HTML routes remain challenge-gated from Actions

A read-only bounded GitHub Actions re-probe tested the official Joint Staff and
service indexes before any adapter change. Temporary draft PR #120 at
`0a697024bbed270246acb2a206891796a39827ea` ran once and was closed
unmerged. Actions run `37678838045` used the repository's exact declared
collector identity, followed no redirects, fetched no linked documents and made
five GET requests maximum.

`https://www.mod.go.jp/robots.txt` returned HTTP 200 and permitted all four
tested index paths. Joint Staff Japanese (`/js/press/`), Joint Staff English
(`/js/press/index-en.html`), JMSDF English
(`/msdf/en/news/2026.html`) and JASDF English (`/asdf/en/news/`) each then
returned HTTP 403 with `Cf-Mitigated: challenge` from the GitHub-hosted
collector. Artifact `japan-official-route-probe-37678838045`, ID
`11508166487`, digest
`sha256:85404a821576205e9103919b2a6ee15167de7aca67f533608542bd638246ad52`
preserves the result for 90 days.

Decision: do not add Joint Staff/JMSDF/JASDF HTML adapters from these indexes,
and do not use a browser identity, challenge solver, cookies, proxy, alternate
host or retry loop to bypass the edge policy. Japan's current two-RSS/PDF
shadow scope and schedule remain unchanged. A future route requires an official
machine-readable or directly reachable first-party path, or a later bounded
re-probe showing direct reachability. See
`docs/JAPAN_OFFICIAL_ROUTE_REPROBE_2026-10-07.md`.

## 2026-10-07 — Pause US DVIDS scheduled shadow collection

Ben authorizes disposition of the US DVIDS incident after direct review of the
GitHub Actions evidence. Manual run `35476931301` succeeded on 2026-09-19 and
published 40 records to `shadow/us-indopacom` at `a36f67aee`. Every scheduled
run from 2026-09-20 through 2026-10-07 then failed before feed discovery because
the first policy request to `https://www.dvidshub.net/robots.txt` returned HTTP
502 or 504: 18 consecutive scheduled failures. The first was run
`35512831659` (504); the latest was run `37646622735` (502). Failed attempts
published no state.

This is recorded as unresolved GitHub-hosted egress/access reliability, not a
DVIDS refusal, because the observed response is an upstream 5xx rather than a
published disallow or 403 and DVIDS continues to expose public pages and
document RSS access. No evidence supports changing the adapter, bypassing
robots, impersonating a browser, using a proxy/alternate host, or adding an
automatic retry loop.

The 08:40 UTC schedule is paused. `us_shadow.yml` remains manual-only and a
manual re-probe requires a separate explicit owner authorization. The existing
state branch and historical evidence remain untouched. The public US
Indo-Pacific desk remains `access_blocked`; the DVIDS reference route never
became public coverage and this decision does not change that status. Evidence
and restart criteria are in `docs/US_DVIDS_EGRESS_PAUSE_2026-10-07.md`.

## 2026-10-07 — Vietnam ministry Day 0 accepted; daily reliability cadence approved

Actions run `37656171920`, attempt 2 is the first durable remote success for
the three approved Vietnam ministry sources. It establishes Day 0 on
2026-10-07 from collector `2c21b0d091ffc288b1a106d5459d758aaaac6ff5`.
Attempt 1 remains failed-attempt evidence only: MOIT robots returned HTTP 502
and no state was published. The successful branch heads are
`9098f48ea1e6d33d5a3600d08337e53f19270490` (MPS foreign affairs),
`e4e97954011fffbe1fe5cb80a4a658cf09c58f8a` (MOIT energy), and
`4da050e41ddddc068ada016d8fcd98b4348400e1` (MOIT foundational industry).

Ben authorizes a separate merge-gated daily reliability cadence for these three
sources only: one serial run at 18:17 UTC, six-day lookback, cap 40 per source,
shared MOIT host gate, success-only publication to the three existing orphan
branches, and 90-day attempt artifacts. Scheduled logical dates must use the
repository schedule-slot resolver. A failed scheduled slot receives no
automatic retry and must not use the Actions re-run button; recovery requires a
fresh manual dispatch naming the explicit logical date. Missing/foreign state,
history mutation, sidecars, budget violations, or source failure remain fatal.

Human formal checkpoints are Day 7 (2026-10-14), Day 14 (2026-10-21), and
Day 30 (2026-11-06), generated only from named reachable state commits after
the relevant collecting run. No packet, signoff, qualification, production
admission, schedule continuation beyond the reliability decision, or promotion
is automatic. Government News remains outside this approval.

## 2026-10-07 — Vietnam ministry first-batch decisions; finalization only

Ben authorizes integrating current main into draft PR #114, incorporating these
owner decisions, testing and pushing only that PR branch for final merge review.
Successful shadow state and original response bytes may be retained on the
existing public repository ministry orphan branches and associated Actions
evidence for the shadow reliability period, narrowly for MPS foreign affairs,
MOIT energy and MOIT foundational industry. This grants no blanket Vietnam or
production retention policy.

Future Vietnam requests must use exactly
`IndoPacificRecord-ShadowCollector/0.1 (+https://indopacificrecord.org; research archive; contact via site)`.
The shared transport identity changes offline; historical probe/ledger identities
are preserved. Government News remains unapproved for remote dispatch and public
capture retention: do not dispatch `vietnam_shadow.yml` or create `shadow/vietnam`.
Its rights-notice retention question remains a separate owner decision.

Exactly one first ministry batch is approved **after a separate owner merge**:
`mps_target=2026-10-05`, `moit_target=2026-09-30`, `lookback=0`, `cap=2`, at most
12 aggregate requests. The exact command is in
`docs/VIETNAM_REMOTE_ACTIVATION_PROPOSAL_2026-10-07.md`. It is documentation only
in this finalization session. No merge, dispatch, remote state creation, retry,
second dispatch, schedule, production admission/write, regeneration, deployment,
new source probe or scope expansion is authorized here. No local rehearsal
clock becomes remote day zero or completed human review.

## 2026-10-07 — Vietnam remote readiness and ministry formal-review preparation

Ben authorizes scoped code/tests/docs commits, push and a tested draft PR from
current main after #107's merge. This phase prepares commit-bound ministry
checkpoint packets and a bounded, dispatch-only, isolated remote state path.
The exact proposed first operation and owner choices are in
`docs/VIETNAM_REMOTE_ACTIVATION_PROPOSAL_2026-10-07.md`.

No main merge, remote dispatch, schedule, production admission, DB/output change,
regeneration or deployment is authorized. Public state-byte retention and
collector identity remain undecided for these hosts. Local rehearsal clocks
remain local evidence, never remote reliability day zero or completed human
review. Defence and Finance are not probed again and scope is not expanded.

## 2026-10-07 — Vietnam ministry engineering continuation; activation unchanged

**Owner direction (Ben, this continuation):** continue the Vietnam Desk work
after the earlier agent's weekly usage limit, retaining the requested Government
portal, National Defence, Public Security, Industry and Trade and Finance sites.
Within the existing engineering/PR authority, the local ministry adapters and
bounded nonproduction rehearsals are completed on draft PR #107. The original
Government News pilot remains. Three Vietnamese families passed local rehearsal;
Defence and Finance remain unreached. Evidence:
`docs/VIETNAM_MINISTRY_EXPANSION_2026-10-07.md`.

This records continuation authority, not new rights, periodic identity, state
visibility, dispatch, scheduling, main merge or deployment approval. No ministry
remote state is published; no local rehearsal clock is adopted as reliability
day zero. The open Vietnam activation decisions below still apply.

## 2026-10-06 — Indonesia and South Korea daily shadow cadence authorized

**Owner direction (Ben, this Codex chat):** "Authorize daily shadow collection
at 17:17 UTC for Indonesia and 17:47 UTC for South Korea, retaining the six-day
lookback and 40-record cap." This authorizes seven-day recurring shadow evaluation
and the dedicated cadence commit, push and draft PR after syncing with main
`ba5885c30e90ff05644a67b86eac01818de4be7d` (PR #112). Merge is the activation
boundary and requires separate owner authorization. Stop this phase at a clean,
mergeable, CI-verified draft PR; no merge or manual workflow dispatch is authorized.

Keep the existing identifiable robots-gated native scopes, twenty-minute timeout,
ninety-day artifacts, isolated public branches `shadow/indonesia-kemhan` and
`shadow/korea-policy-briefing`, immutable originals/ledgers/first-success clocks,
success-only atomic collection and explicit non-force state publication. Scheduled
runs refuse missing branches, databases or clocks; they must not restart day zero.
Cron-aware logical dates and explicit-date recovery preserve honest attempt times.
This supersedes only the earlier scheduling exclusion. No production collection,
DB/output change, deployment, desk promotion or additional desk/task is authorized.
Human checkpoints, reuse review and qualification gates remain open.

## 2026-10-06 — AFP scheduled shadow reliability evaluation authorized

**Owner direction (Ben, scheduling continuation brief):** after reviewing live
Actions rehearsal `37527985057` (1,090 reconciled rows, eleven pages, two successful
body captures, reviewed robots/access state), authorize daily AFP shadow collection
at **06:40 UTC**, isolated durable public state on `shadow/ph-afp`, direct official
AFP infrastructure, evidence preservation and reliability evaluation. No proxy or
access-control workaround. This supersedes the earlier manual-only scheduling
restriction, not the access rules. The scheduling branch/PR may be committed and
pushed; its exact final head needs clean CI and separate merge authorization.
No cron is live until that PR is merged. No Philippines production desk, production
DB integration, rendered publication, deployment, broader sources or historical
body backfill is authorized. Manual rehearsals stay bounded and artifact-only by
default; explicit `publish_state=true` may publish verified rehearsal state without
starting the clock. Scheduled successful normal runs publish verified isolated
state automatically. Partial/failed runs publish no durable state and retain
artifacts; they cannot start or advance successful collection evidence.

Require **seven consecutive terminal-successful scheduled collection days** before
another readiness decision, with reconciled discovery, no unresolved access,
identity/date or truncation failures, append-only state and accessible evidence.
During that window, human review examines every newly inserted record when there
are five or fewer, otherwise at least five representative new records; record
fidelity/date/extraction/URL/identity/capture checks durably. Quiet publication days
may succeed when discovery proves the window. The seven-day decision is an
assessment, not qualification or automatic graduation; the existing qualification
and owner sign-off gates remain. Assess AFP reliability, human reviews, NSC's
supplemental role, source breadth, another first-party source and historical backfill
before any later Philippines production decision. Japan remains outside this task.

## 2026-10-06 — Indonesia and South Korea shadow state authorized

**Owner direction (Ben, this Codex chat):** after reviewing the built candidates,
"Next action: authorized commit/PR, followed by durable shadow collection."
This authorizes committing/pushing the implementation, opening its PR and
publishing fresh successful collection state to the public same-repository orphan
branches `shadow/indonesia-kemhan` and `shadow/korea-policy-briefing`, using the
full `IndoPacificRecord-ShadowCollector/0.1` identity documented in the execution
receipt. Initial collection may run locally from the immutable collector commit;
rehearsal state and clocks are not transferred. Existing ledgers and originals
remain immutable. Indonesia's scope stays Kemhan Berita; South Korea's stays
Policy Briefing's MND-labeled republications and linked HWPX documents. This
direction does not authorize a main merge, schedule, deployment, public desk
declaration or promotion. Source reuse terms and human checkpoints remain open;
public Git state is evaluation evidence, not a claim of republication rights.

## 2026-10-06 — AFP manual shadow evaluation constraints

**Owner direction (Ben, continuation brief, 2026-10-06):** approve public
first-party `api.afp.mil.ph` use for AFP shadow evaluation, direct official
infrastructure only. No proxy, alternate egress, challenge solving, WAF bypass
or access-control workaround. Fresh robots are read every run; relevant API
policy headers and exact requested/final URLs and hashes are preserved. A
material policy change or refusal stops collection for review.

Use an honest Indo-Pacific Record research/archive identity with an existing
project-controlled public contact route. Repository inspection confirms the
canonical `indopacificrecord.org` domain and About page with the editor's
public email. This authorizes the AFP identity change; other collectors are
outside this task. Public same-repository `shadow/ph-afp` state is acceptable
for official public content and collector metadata only, isolated from
production with append-only, non-force history and honest failure evidence.
Never merge that state branch into main.

Prepare manual GitHub-hosted rehearsal plumbing with complete listing
traversal and a very small recent article sample. No recurring cron, production
desk/source activation, production DB/output changes, deployment or merge is
authorized. Review the replacement draft PR, explicitly authorize its merge,
then manually rehearse and inspect evidence before separately considering a
schedule. Sample rehearsal does not establish a reliability day zero.

## 2026-10-05 — Vietnam Desk: bounded shadow pilot authorized; built, not launched

**Owner authorization (Ben, 2026-10-05; the Vietnam Desk engineering
brief).** Engineer a Vietnam Desk, starting with a source-tested,
isolated shadow pilot and an honest desk page and map entry, delivered as a
draft PR. The brief authorizes source research, implementation, bounded
nonproduction rehearsals, committing source, docs and tests, pushing the
feature branch and opening the draft PR, and does so expressly despite the
geographic deferral in `docs/ROADMAP.md`. It does not authorize merging,
production collection, production output regeneration, deployment or launching
a scheduled remote collector. The ordinary promotion requirements are
unchanged.

Set by the brief, and binding on later Vietnam work:

1. **Institutions and tiers.** The Ministry of National Defence is Tier A. The
   People's Army Newspaper is Tier B and distinct from a ministry statement.
   Ordinary Government News reporting is Tier B, an institutional
   public-affairs channel. The three are separate publishing institutions.
   Formal government documents would be a separate source family. The Coast
   Guard, the Navy, the foreign ministry and the state news agency are
   deferred.
2. **Public status.** The desk is declared in `desks/registry.json` with route
   `vietnam.html`, `public: true` and `has_production_records: false`, and shows
   no record count. It is `research` while unlaunched, `access_blocked` only
   after a measured refusal, and `shadow` only once the pilot is actually
   collecting. Hanoi marks the publishing institutions' seat, not coverage.
   The shadow manifest stays outside `desks/`.
3. **Isolation.** State on the orphan branch `shadow/vietnam`, outside every
   checkout. The workflow is dispatch-only; scheduling is a later, separate
   step.

**Selected within that authority, for owner review in the PR.** The brief
asked for one passing publisher/language surface. The pilot uses the English
defense tag of Viet Nam Government News (`vn_vgp_defense_en`, Tier B). The
ministry's English site and the People's Army Newspaper were not reached on
2026-10-06 UTC: one served a script page in place of `robots.txt`, the other a
redirect to the same address. Neither is recorded as a refusal. Evidence:
`docs/VIETNAM_DESK_FEASIBILITY_2026-10-05.md`.

**Not decided; needed before the collector is dispatched:**
- where the state lives and whether it may be public, given the publisher's
  "All rights reserved" notice (the 2026-10-02 ruling covers `shadow/ph-nsc`
  only);
- the collector identity for periodic collection from this host (the
  2026-10-02 approval covers NSC only);
- approval to dispatch, and later to schedule.

No promotion, coverage claim or qualification decision is made. Thirty
consecutive collecting days, the Day 7, 14 and 30 human reviews, the
applicable desk-strength criteria and a recorded owner sign-off remain
required.

## 2026-10-05 — Site typography adopts the opening title's setting

**Owner direction (Ben, 2026-10-05):** implement proposal A — the titling
register — site-wide, preserving the opening title and existing source-title
capitalisation. This is the "possible later change" named in the opening
title ruling below.

1. The title face was already the site's face (Source Serif 4); what changes
   is its setting. Short fixed English names — wordmark, footer name, hub
   page names (`h1.page-name`) — take serif 600 in letter-spaced capitals.
2. Serif display unifies on weight 600 with near-neutral tracking, replacing
   §4's 700 / −0.01 to −0.015em rule.
3. Capitals and tracking never reach record, source or Brief titles, the
   homepage claim, Chinese or Japanese text, or the PLA Watch predecessor
   pages. Page names opt in by class; there is no blanket heading selector.
4. `intro.js` is unchanged and keeps its own styles; its computed type is
   verified identical before and after.

**Release (owner approval, Ben, 2026-10-05):** release #106 completely. The
production render from main also carried #105's topographic backgrounds,
whose entry below left release unauthorized; asked in session, Ben chose to
release both together. Output `d8289a143`; deploy run 37404728604.

## 2026-10-05 — Shared blue topographic backgrounds and gentle motion

**Owner request (Benjamin Yang, Codex chat
`01a10c6d-963d-7f61-8947-2dd75fe16ffe`).** Extend the homepage's blue
geometric/topographic treatment across all subpages, replacing the margin
grids; vary each page's profile subtly through scale, composition and
gradients; animate the backgrounds slightly; add background detail to the
large dark Analysis block. This authorizes the scoped gradient and ambient
background-motion exception in `docs/VISUAL_AND_MOTION_SYSTEM.md`, retaining
static no-JS, reduced-motion and `.no-anim` fallbacks and removing decoration
in print and forced colors. Ben subsequently approved the private preview and
explicitly authorized committing and pushing the source and docs in the same
chat, then requested syncing the branch with main and opening a pull request.
Production regeneration, merge into main and deployment remain unauthorized.

## 2026-10-05 — Homepage opening title approved; scoped exceptions granted

**Owner ruling (Ben, 2026-10-05, PR #103 review).** The opening title's
visual direction is approved as implemented: the teal procedural ocean, the
ship and wake, and the title typography. The title face stays as built;
adapting the broader site typography to it is a possible later change, not
part of this one.

The exceptions documented in V&M §1.1 are approved **for this component
only**, and set no precedent elsewhere: WebGL, generated imagery imitating
photography, the ~2.4s sequence, temporary page coverage while it plays,
and a separate `intro.js` cap of 12,000 bytes on the homepage.

Loading rule: the intro is skipped whenever first contentful paint has
already occurred. An already-visible homepage is never covered; the earlier
400ms fade-in-after-paint window is removed.

## 2026-10-05 — Desks page becomes a map (design change; owner-approved)

**Owner-approved 2026-10-05 after screenshot review at 1440/1100/1024/768/375
(PR #104).** The Desks page's card grid is replaced by a map of the
Indo-Pacific with each declared desk's plate hung from where its publishing
institutions sit. Constraints this sets for later work:

1. **One map base, rights-cleared.** Natural Earth 1:50m country boundaries
   (public domain; world-atlas 2.0.2 TopoJSON), clipped to 60°E–146°W,
   54°N–47°S, generalized, Miller projection. `scripts/desk_map.py` writes
   the committed `site/preview/templates/_desk_map_geo.svg`; the raw TopoJSON
   is never committed and the site build never needs it. Boundaries are
   Natural Earth's de facto lines and the page says no boundary claim is made.
2. **Geography is not editorial.** `desks/geography.json` holds only the
   Natural Earth country ids, the seat, its coordinates and plate placement.
   Names, statuses, counts and scope stay in the registry and corpus.
   `tests/test_desk_map.py` requires every public registry desk to be placed
   and nothing else.
3. **A point is a seat, not coverage.** Beijing, Tokyo, Singapore and Hawaii
   (the US reference desk's command headquarters) mark where institutions are
   based. Collecting desks get a filled point and solid leader; the others a
   hollow point and dashed leader, so status never rests on colour.
4. **No script.** Hover/focus pairing is CSS `:has()` from one generated rule
   per desk; the map is `role="img"`, and its country links are mouse-only
   duplicates of the plate links. The page reads fully without the map.

## 2026-10-05 — First native Brief approved; release and next frontend task authorized

**Owner ruling (Benjamin Yang, 2026-10-05, America/New_York).** The exact
five-source candidate at `4bf960c4614b80289a1e3c1db2814f220d3201f1`,
“Maritime Cooperation 2026: One Exercise, Two Official Accounts,” is approved
with Benjamin Yang as editor. Source: owner message in Codex chat
`01a10816-1238-7b03-89fb-9ef9cb3ccde6`.

Assign the next available collection number (**15**, assigned by the approval
command), retain the approved prose/evidence, render and validate, complete
required checks, merge PR #100, deploy, and verify article/home/Analysis/native
feed/sitemap live. This ruling approves this exact recovered version; it does
not claim recovery of the earlier fourteen-source cloud artifact. Approval is
dated now, not backdated to the September reporting window.

After live verification, proceed to the whole-background topographic frontend
treatment as a separate change. It is not bundled into the Brief release.

## 2026-10-05 — One-time wording-level Humanizer pass authorized for Nos. 1–14

**Owner ruling (Ben, 2026-10-05).** One wording-level Humanizer (v2.8.2) pass
over the authored prose of the 14 existing weekly issues (Nos. 1–14,
2026-05-09 through 2026-08-15) is explicitly authorized. For this pass only,
it supersedes the "punctuation and sentence boundaries only" limit in
condition 3 of the 2026-08-11 ruling. Everything else in that ruling stands:
explicit instruction, authored prose fields only, mechanical verification,
re-render and re-gate, and no change to any claim, number, name, date, unit
or quoted language. Source: owner message to Claude Code, 2026-10-05.

Held fixed: titles, `source_trail`, media, author and publication fields,
and every date, issue number and count. No. 14's 3 October 2026 correction
paragraph stays byte-identical. Attributions, qualifiers and evidentiary
limits ("does not establish", "cannot assess") keep their meaning. The
LinkedIn companion files are outside this pass.

This is not a standing rule and does not make the Humanizer a publishing
gate. Whether it becomes a required step for future issues is a separate
decision.

## 2026-10-03 — No. 14 approved; reviewed corrections authorized for publication

**Owner ruling (Ben, 2026-10-03, America/Chicago).** “approve No. 14 and
publish the corrections.” Approval was received at 20:25:46 CDT
(2026-10-04 01:25:46 UTC), after the completed review and corrected draft.

Retain No. 14, its title, week ending 2026-08-15, retrospective designation,
masthead attribution and existing URL. Publish the bounded migration in
`scripts/correct_no14.py` and the matching companion text, with a visible
correction note dated 3 October 2026. The preparation and source checks are
recorded in `docs/NO14_CORRECTION_PREPARATION_2026-10-03.md`.

The approved corrections remove unsupported vessel classification, exercise
baseline/definition and footage attribution claims; distinguish preserved
titles from defective Global Times bodies; attribute ministry-stated aims;
state China Desk corpus scope; and show all four sources. Historical source
bodies, Chinese titles, URLs and publication dates remain evidence as captured.

This ruling reconciles the mismatch between the earlier draft-only record
and the page served since 2026-09-05. Approval is recorded now, not backdated.
Clear No. 14 from `UNRECONCILED_ISSUES`; 15 becomes the next available number,
assigned only on a subsequent Brief's approval. No new Brief is approved here.
The separate week-ending 2026-08-22 decision remains open.

## 2026-10-02 — NSC public shadow settings; activation requires a separate PR

**Owner ruling (Ben, 2026-10-02).** “Private” was earlier planning wording,
not a confidentiality requirement. Use public `shadow/ph-nsc` state in the
existing `VSSpowerlifting/China-Mil-Watch` repository, excluded from the
published site, production collection and public corpus counts. Do not create
a private remote or new credentials.

Retain the existing full identity unchanged:
`ChinaMilWatch-ShadowCollector/0.1 (+https://chinamilwatch.org; research archive; contact via site)`.
This approves that rehearsed header for periodic NSC shadow collection; it
does not invent contact details or change the wider identity convention.

Prepare, test and publish a separate activation PR removing the literal-false
guard, with the bounded verification procedure in `shadow/ph_nsc/README.md`.
Do not merge that PR or dispatch NSC during preparation. No run or day zero is
claimed. Reliability, Actions egress, reuse/republishing review, historical
completeness before 2026-06-03 and the earlier unresolved anomaly remain open.
There is no promotion, public desk admission or qualification decision.

## 2026-10-01 — Run-level LLM usage telemetry: accounting only, no behavior change

Owner direction after the 2026-10-01 cost audit, which found that token usage
existed only in a DEBUG log line and so production kept nothing: the audit had
to reconstruct volumes from stored text lengths.

1. **What it is.** `Analyzer` counts calls, failures and the four token
   fields the API reports (input, output, cache creation, cache read) per
   `(task, model)`, with explicit task labels `relevance`, `translation`,
   `summary`, `categorization`. After the analysis stage `pipeline.py` logs one
   INFO summary and writes one JSON record for the run to a runtime file
   (`analysis/usage.py`; see 4). No article text, title, URL, prompt or key is
   recorded; there is no per-article breakdown.
2. **It changes nothing the pipeline does.** No model, prompt, threshold,
   routing, queue, cap, retry or schema change, and nothing in `output/`.
   Exception behavior of `_call` and `_call_tool` is preserved, including
   `FatalAPIError`. The summary-versus-categorization merge and Haiku
   categorization are **not** decided here; this exists so that decision can
   rest on measurements.
3. **Estimates, not invoices.** Cost comes from the table in
   `analysis/pricing.py` (Sonnet 4.6 $3/$15, Haiku 4.5 $1/$5 per MTok; 5-minute
   cache write 1.25x and cache read 0.10x of input; verified 2026-10-01 against
   the provider's pricing page). `scripts/spend_guard.py` now imports that table
   instead of keeping its own. Nothing is fetched at run time, so a provider
   price change is invisible until the table is edited. A model with no price
   is listed in `unpriced_models` and the total is then an under-count.
4. **Persistence: runtime file first, tracked file only in its own step.**
   The pipeline never writes the tracked history. If `LLM_USAGE_RECORD_PATH`
   names a file it writes the run's one record there, and the workflow points
   it under `$RUNNER_TEMP`, outside the repository; if it is unset, which is
   every local run, the summary is logged and nothing is written. So a local
   run cannot dirty production state, and no tracked file is dirty while the
   workflow's `git pull --rebase --autostash` steps run. A dedicated step
   ("Commit LLM usage telemetry") runs after deploy and after the success
   marker: it rebases, verifies the database without repairing it, appends the
   validated runtime record as one line to `.github/state/llm_usage.jsonl`
   (`scripts/append_llm_usage.py`), stages only that file and fails if anything
   else is staged. The file is under `.github/state/`, not `output/`, so it is
   never published. The step is `continue-on-error`: a telemetry commit that
   cannot be pushed is a visible warning, never a red run, a rewritten marker
   or a skipped Health gate. It runs on a failed pipeline too, because a run
   that hit the spend limit is the run whose usage is worth keeping.
5. **Failure semantics.** Ledger methods and `record_run_usage()` swallow their
   own errors and log one warning; they never raise into analysis. The cost of
   that choice is that a telemetry bug is a log warning, not a red run, so an
   absent record in `llm_usage.jsonl` is the signal to look. A run that made no
   model call writes no record, and a run that dies on an unhandled exception
   before the analysis stage closes writes none either. Retries inside the
   Anthropic SDK are not visible to the ledger.
6. **Growth.** About 1.5 KB per run (about 0.5 MB a year at one record a day).

## 2026-10-01 — Briefs-band Signal Veil: one decorative gradient exception on the home analysis band

**Approved owner ruling (Ben, 2026-10-01).** The treatment and the exception
below are accepted; the current visual treatment is the approved review
baseline and is not to be strengthened or redesigned without a new direction.
Owner direction: the dark "Latest analysis" band on the home page leaves its
right side empty; give it a restrained, Indo-Pacific-Record atmosphere without
changing layout, content or hierarchy.

1. **What it is.** Two pseudo-elements on `.band[aria-labelledby="analysis"]`
   in `site/preview/styles.css`: layered translucent swells with thin edge
   lines, a dotted mesh and faint contours, painted from the band's own tokens
   (`--accent`, `--focus-band`) with `color-mix`. No image, no `url()`, no
   `<svg>`, no template change, no new token, no crimson, no motion.
2. **Narrow exception to a standing rule.** `docs/DESIGN_SYSTEM.md` §6 says
   the accent budget forbids gradients as decoration anywhere but the mark. This
   veil is a gradient used as decoration, and the owner has approved it as an
   exception scoped **only to the homepage Indo-Pacific Record Briefs band**
   (`.band[aria-labelledby="analysis"]`). It does not repeal the general rule:
   gradients remain forbidden as decoration on every other surface, including
   other bands, the Analysis page and the Briefs pages, and any further use
   needs its own ruling. The Ocean Signal Veil's masked photograph is a
   different, already-sanctioned mechanism.
3. **Constraints it keeps.** Inert (`pointer-events: none`, `z-index: -1` in
   the band's own stacking context), inside the band's box (cannot overflow),
   dropped in print and forced-colours. The full veil runs from 720px, in the
   space the lead's column leaves free; below 720px that space is under 150px,
   so only a quiet corner of fills remains (no lines, no mesh). No geographic
   or radar imagery: every arc is centred off the box, and a coastline or map
   is not attempted in CSS.
4. **Measured, not judged.** Every text run in the band clears AA at the pixels
   its glyphs cover at 375, 390, 430, 719, 720, 768, 900, 1024, 1280 and 1440,
   and a long desk list in the byline and label (they have no measure of their
   own) still clears it at 720, 768, 1024 and 1280. From 720px up the body runs
   measure the same as the unveiled band (6.54:1 for the muted tone; the long
   byline stress 6.04:1 at worst) and "All analysis" 8.67:1 against 8.97:1. The
   weakest figure is the quiet corner on phones: the legacy note at 375 measures
   5.52:1 against 6.54:1 unveiled. `tests/test_home_briefs_band_veil.py` holds
   this, reusing the Ocean Signal Veil's glyph-pixel method.
5. **Reversal.** Withdrawing the exception means deleting the "BRIEFS-BAND SIGNAL
   VEIL" block in `styles.css`, `tests/test_home_briefs_band_veil.py`, and the
   matching lines in `docs/DESIGN_SYSTEM.md` §6 and `PROJECT_STATE.md` §6a;
   nothing else depends on them.

## 2026-09-30 — The PLA Watch is absorbed into Indo-Pacific Record Briefs: one publication, no visible second archive

**Owner direction (Ben, 2026-09-30).** Indo-Pacific Record Briefs is the single
analysis publication. The PLA Watch is not a visibly separate archive or
product: its existing issues are the earlier part of the same catalog, and
their historical identity is provenance metadata, not a second hierarchy.
This implements point 1 of the 2026-09-23 ruling ("a unified collection may
display that provenance and never rewrites it") and reverses the presentation
PR #86 gave it, which set the issues apart in a legacy-archive section and
refused to let one lead.

1. **One list.** The Analysis page and the home band use `collection.rows`:
   native Briefs and earlier issues together, newest first by number, then week,
   then address, each item once (a duplicate number, address or slug fails the
   build). There is no "Historical PLA Watch Archive", "Legacy archive" or other
   separated collection on either surface.
2. **The newest item leads, by publication date.** `collection.lead` is the
   item with the latest week ending, whichever series it began in and whether or
   not it is numbered; issue number then slug only break ties. Today that is
   No. 14. "Briefs in development" appears
   only when the collection holds no item at all, never because there is no
   native Brief. PR #86's rule that a PLA Watch issue may not lead is revoked.
3. **Provenance is secondary metadata.** An earlier issue carries
   "From the former series The PLA Watch · published under China Mil Watch" (or
   "published by Indo-Pacific Record" for No. 14, from its stored publication
   field, with its retrospective label). Stored
   sidecars, titles, issue numbers, bylines, dates, source trails, citation
   targets and URLs are unchanged; nothing is renumbered or rewritten.
4. **Routes.** `/pla-watch.html` still resolves, because it is an established
   address and alone carries each issue's citation. It is a compatibility bridge ("The PLA Watch is now part of Indo-Pacific
   Record Briefs"): it points to Analysis, keeps the preservation notice and a
   collapsed block of citation text under the anchors it always had, and lists
   no issues of its own. No page, navigation or footer links to it. The feeds are unchanged: `briefs/feed.xml` carries native Briefs,
   `the-pla-watch/feed.xml` keeps the earlier issues.
5. **What this does not change.** No. 14's publication status is still
   unreconciled (2026-09-23 point 9), and it now leads the page without a
   recorded approval, which is an editorial exposure the owner should rule on.
   `UNRECONCILED_ISSUES` and every Brief approval gate are untouched. The
   historical pages' rendered output is not regenerated here.

## 2026-09-27 — Three public copy corrections, owner-approved

**Owner ruling (Ben, 2026-09-27):** approve the corrections an independent
review recommended for the three items the overhaul entry below flagged,
and replace the home page's blanket "never reviewed by a human". Each new
statement was checked against the database and the doctrine before it was
written. No record, sidecar, desk status or approval changed.

1. **Home register blurb.** Before: "The most recent records from the desks
   that collect, with original-language titles preserved." After: "The latest
   analyzed records, with original-language titles preserved." The home page
   lists the 6 newest records in the Analyzed state. All 6 are China Desk
   records, because the Singapore Desk holds 60 records and none is analyzed
   (50 awaiting screening, 10 not selected). The list's query now selects by
   the same state derivation every label uses (`STATE_CASE_SQL`) instead of
   `analyzed_at IS NOT NULL`. No record in the database has `analyzed_at` set
   without passing screening, so the rendered page is unchanged.
2. **Outage note on the weeks of 13 and 20 July 2026.** Before: "…Records for
   those dates are absent from this snapshot; they were not collected, and
   their absence is not evidence that nothing was published." After: "This
   week overlaps the recorded collection interruption of 17–24 July 2026.
   Records published on those dates were not collected at the time, and a
   missing record is not evidence that nothing was published. Later
   collection added 9 Singapore Desk records dated 21–23 July 2026 to this
   snapshot." Evidence:
   * No collection run is recorded between run 90 (16 July) and run 91
     (25 July).
   * No China Desk record is dated inside the window.
   * The Singapore Desk holds 9 records dated inside it (5 dated 21 July, 4
     dated 23 July). All 9 were retrieved on 19 August 2026 (UTC) and entered
     the corpus by the governed promotion of 22 September.
   The last sentence is derived at build time from the corpus and the desk
   registry, so it follows the data:
   * It says "Later collection added" only if every record it counts was
     retrieved after 24 July. Otherwise it only states what is held.
   * It names no desk that holds nothing in the window.
   * It never attributes a record whose source has no declared desk.
   The code cites a ruling "2026-08-16 §6a" for the week annotations, but
   this log has never held a 2026-08-16 entry. This entry is the first
   ruling on the note's wording recorded here. The two annotation labels and
   the rule for which weeks carry them are unchanged.
3. **Home analysis explanation.** Before: "Analysis is written by a person,
   cites the records it rests on, and is labeled as interpretation. No model
   writes it and no script derives it from the corpus." After: "Analysis is
   human-controlled, cites the records it rests on, and is labeled as
   interpretation." "Human-controlled" is the doctrine's word
   (PRODUCT_AND_EDITORIAL_DOCTRINE §1). The removed sentence was false for
   the existing issues. `scripts/generate_pla_watch.py` drafted them by
   reading analyzed articles from the database and calling the Claude API,
   under human control. The Methodology page's "a person's analysis", copy
   new to the overhaul, now reads "human-controlled analysis".
4. **Machine output.** Before: "…are produced by software, labeled wherever
   they appear, and never reviewed by a human." After: "…are produced by
   software, and the daily pipeline publishes them without human review.
   They can be wrong." The daily workflow (`.github/workflows/daily_update.yml`)
   runs on a schedule and goes from collection and analysis through render,
   validation, commit and deploy with no human step. "Never" claimed more
   than that, because a person may still read machine text, for example
   inside an issue. "Labeled wherever they appear" is dropped too:
   * list rows show a machine-translated title with no per-row label;
   * a record's screening state carries no machine label.
   "Can be wrong" is the doctrine's own (§4.2). The per-item labels "Not
   reviewed by a human" on record pages are approved copy and unchanged.

Tests pin each new sentence, test that each removed claim is absent, and
check that every home record is in the Analyzed state. They also check that
every page of both outage weeks carries the note, with the count and dates
derived from the database.

## 2026-09-27 — Record-site frontend overhaul: "Almanac, with custody layers"

**Owner direction, 2026-09-27 brief:** overhaul the IPR frontend with a much
higher design ambition, preserving the Ocean Signal Veil (home page) and The
PLA Watch Signal Veil exactly; everything else in the frontend is open to
reconsideration; no commit, merge or deploy under the brief. The design
decisions below were delegated to the agent and are recorded because they
constrain later work. None is an editorial ruling, none changes a record, an
edition, a sidecar, a desk's status or an approval, and none changes a URL.

1. **Direction.** Three directions were prototyped against real records and
   a real issue — A, Almanac (time-first); B, Parallel Text (original
   language first); C, Custody (the trust layers made visible) — and the
   record surfaces take A with C's layers: records are grouped under the
   source-stated publication date, and every surface marks which of three
   layers a reader is looking at — the source record (ink), machine output
   (rust, `--signal`) and human-controlled analysis (crimson). A record page states its
   custody in four stages it can prove from stored fields: published,
   collected, machine reading, analysis.
2. **Navigation.** "Atlas" is relabelled **Records**: the same destination
   (`archive.html`), every address unchanged. The order is Records · Analysis
   · Desks · Sources · Coverage · Methodology · About — the two layers a
   reader comes for, the collection that produces the record, the method.
   The Records page keeps its title, "The record"; "Corpus" stays
   methodological language ("Corpus by week"), not a destination. The PLA
   Watch pages link to `methodology.html#model-flagged` ("How flagging
   works"). The record site's Methodology had no such id, so those links
   opened at the top of the page. The id now sits on the "Model-flagged"
   definition. The footer links the series glossary by its own title, "Terms
   to Know", at the live address, as the site links every issue. The
   Records page keeps the earlier page's anchors, `#guide-link` and
   `#volume-jump`, on the same two links.
3. **No site-wide masthead search.** Tried and withdrawn: it added 58px to
   the measured phone masthead (146.80 → 205.34 at 320), pushed the lead
   record below the first phone viewport, printed a record count on the
   reference desk's page, and did nothing with JavaScript off. Search lives
   on the Records page. The masthead carries no controls.
4. **The Records finder.** The newest 50 records are rendered on the server
   and read with no script. The search index (≈270 KB compressed) loads on a
   reader's first request — a search, a filter, an order, a page, or an
   address that asks for one — never on arrival. It is refused unless it
   proves it is this page's snapshot, and a refused index never draws a row:
   the finder withdraws, the server's rows stay, and the approved failure
   message is shown. Filters live in the address (back and forward restore
   them); a record's own URL never carries parameters; "Back to search
   results" returns through history only when the reader came from this
   site's search or week lists.
5. **Record ↔ analysis.** A record page names the published issues whose
   source trail holds its exact stored URL (no normalisation, no fuzzy
   match), in the words "in the source trail of" — never "cited for". List
   rows say only "In an analysis source trail". Nothing reads or changes an
   issue.
6. **The edition plate replaces the cover photograph** on the home page and
   on Analysis (VISUAL_AND_MOTION §3.2), drawn from the issue's own sidecar.
   A tick is drawn per source-trail entry; a model-flagged entry is drawn in
   the machine layer's rust and at full height, not in crimson as §3.2 first
   specified — the flag is the model's (`is_significant`), and crimson on
   these surfaces means analysis. Crimson marks only the issue's top rule.
   The cover remains the issue's link-preview image.
7. **Crimson on paper** marks the analysis layer — its label, the record
   page's "In analysis" panel and a record row's "In an analysis source
   trail" tag, the custody line's analysis stage, the analysis column of the
   home page's three-layer explainer, an issue's eyebrow — and nothing else:
   never a decorative accent, a data fill, or a machine flag. The editor's
   "Significant" / "Routine" labels on Analysis stay neutral. This extends the 2026-09-26 meaning rule to paper and is
   the visual half of the evidence-versus-inference doctrine.
8. **Typography is unchanged:** Source Serif 4, Inter and IBM Plex Mono, per
   2026-09-26. A trial of IBM Plex Sans for the record site was withdrawn
   because it would have split the publication's sans across its two
   surfaces. The type ladder keeps its six named levels.
9. **Labels on the record surfaces** are set in the interface sans, in
   sentence case, each marked by a short rule in its layer's colour. Mono
   stays for metadata — the masthead kicker, issue numerals, hashes and ids
   (DESIGN_SYSTEM §4). Night Desk keeps its mono caps labels.
10. **Measured contracts hold as measured.** The phone masthead (146.80px at
   320, 148.58px at 375), the lead record inside the first phone viewport,
   the veil's glyph contrast and the approved caveats and messages are kept
   exactly; the design moved around them, not through them.
11. **A desk's week strip is that desk's record.** It begins at the week of
   the desk's first record, so no week before its record began reads "0
   records". It carries the corpus's outage hatch only if the desk was
   collecting when the outage happened (first record retrieved by 24 July
   2026). Each bar still opens the corpus week page, which works without
   JavaScript, and the strip's caption says that page lists every desk.

Not changed, and flagged for the owner. All three are now resolved by the
owner-approved entry above; the flags are kept as written:

- The home page's register is the most recent *analyzed* records, and its
  approved blurb reads "The most recent records from the desks that collect".
  At this snapshot none of Singapore's 60 records is analyzed, so all 60
  register rows are China desk records. The blurb is kept verbatim; whether it
  should say "analyzed", or name the desk, is the owner's call.
  *Resolved (item 1 above). One correction: the home page lists 6 records
  (a lead and 5 register rows), drawn from the 60 newest analyzed records.
  "All 60 register rows" overstated the list.*
- The governed outage note (2026-08-16 §6a) on the week of 20 July 2026 says
  "Records for those dates are absent from this snapshot". Singapore's
  backfill has since stored 9 records dated 21–23 July, and that week's pages
  list them under the note. The note is left as ruled; rewording it is the
  owner's call. The desk strips are handled here (item 11).
  *Resolved (item 2 above). The same note also stood on the week of 13 July.*
- Home's approved copy says analysis "is written by a person". The doctrine's
  term is "human-controlled", and the existing issues were drafted through the
  model (`scripts/generate_pla_watch.py`) under human control. Copy new to
  this overhaul says "human-controlled"; the approved sentence is unchanged
  and is the owner's to revisit.
  *Resolved (items 3 and 4 above).*


## 2026-09-26 — Paper Ledger typography and chart scope

**Owner direction in the frontend continuation:** make the site more visually
designed, including elements, charts, textures, and a possible font change;
the implementation choices were delegated to the agent. The Paper Ledger
record routes use the same three capped font families already used by Night
Desk. The added Atlas processing-state chart counts mutually exclusive states
of records held at the labeled snapshot. Its bars and links must keep the
denominator, definitions and limitations beside them: they measure this
stored corpus, not institutional output or complete coverage. Texture remains
subtle editorial furniture, never a data mark or a claim of precision.

## 2026-09-24 — Clarifications to the 2026-09-23 Briefs ruling

Recorded with PR #71 from repository state verified on 2026-09-24. This is not
an owner ruling and decides nothing that is the owner's to decide.

The 2026-09-23 entry below stands as written. Three of its statements need
scoping; none changes a ruling.

1. **Point 7 (no number while No. 14 is unreconciled) now holds for a number
   written by hand.** It was enforced only inside `core.brief_contract.approve`,
   which no command calls, so `scripts/author_brief.py check` reported an
   approved brief numbered 15 as valid, and one numbered 3 or 14. `check` now
   refuses a brief that carries an issue number while `UNRECONCILED_ISSUES`
   names any issue, and any number an existing issue already holds; it reads the
   existing sidecars under `output/the-pla-watch/posts/`, read only. The scope
   is the same: this decides nothing about No. 14, marks no checklist complete
   and infers no owner approval. An unnumbered draft is unaffected, and
   `approve` is still wired to no command.
2. **Point 4 ("the Singapore records have never been relevance-screened") is
   true of the 57 records promoted on 2026-09-21 and no longer of the desk.**
   Those 57 carry no `scrape_run_id` and no `passed_relevance`. The scheduled
   2026-09-23 daily run collected one more (record 4561, scrape run 147), and
   the pipeline screened it (`passed_relevance` 0, not analyzed). That is a
   record screened and not selected, so a scaffold counts it in coverage and
   leaves it out of the candidate trail unless `--include-not-selected` is
   given. The rule in point 4 stands: screening state is carried per record,
   never filtered on. Figures are from the tracked database on `main` at
   `3cadff12d` (the 2026-09-23 daily update); the desk total is 58, of which 57
   are the promoted batch, and the tests pin that batch, not the total.
3. **Point 9's "Stale" list was accurate when written.** `PROJECT_STATE.md` §4
   and `docs/ROADMAP.md` §1 were corrected in the same change (PR #71) and now
   say No. 14 is publicly served with its approval unreconciled. Its status and
   number are unchanged.

## 2026-09-23 — Briefs collection page and renderer: proposed in a draft PR, not yet ruled

**Owner direction, given in the 2026-09-23 working session:** build a reviewable
collection and brief-page renderer on top of the source-level foundation below,
in a draft PR, with synthetic test data only. The entry below
authorizes no route. Merging this one is the owner's decision. Until it merges,
every point here is a proposal, and each is open to change in review.

1. **Routes.** A brief is published at `briefs/<slug>.html` from a source sidecar
   `briefs/<slug>.json` at the repository root, never under `output/`. There is
   no `briefs/index.html`. The Analysis page is the collection's landing page and
   the navigation item a brief page marks as current. A second index would list
   the same issues twice.
2. **The existing issues stay where they are.** Analysis lists them in their
   existing order, linking their published addresses. Each one states what it
   was published as, derived from its stored identity. No page, sidecar, title,
   number, URL or feed entry changes.
3. **Feeds.** `briefs/feed.xml` carries briefs only. It is written only when at
   least one brief exists and a site origin is set. `the-pla-watch/feed.xml`
   is not read, rewritten or restated, so no entry ID appears in both feeds.
4. **No. 14** is listed as it is stored: published as The PLA Watch, by
   Indo-Pacific Record, retrospective. Nothing claims it was approved, and it is
   not counted as a brief. `UNRECONCILED_ISSUES` is unchanged, and the loader
   refuses to publish any real brief while it is non-empty.
5. **Signal Veil.** A brief's veil requires fetch metadata, a local derivative
   and an exact article-URL match into that brief's own source trail. It
   applies its own rule and neither reads nor depends on the code that renders
   the existing issues' veils (`scripts/pw_env.py`); PR #70 is a separate
   change to those pages. Attribution sits on a solid band scrim. At ≤900 px
   the veil is a strip below the text, so no glyph overlaps the photograph.
6. **Fixtures.** `tests/fixtures/briefs/` is synthetic and labelled on the page.
   The loader refuses it unless told otherwise. `build()` refuses it together
   with a site origin, and no CLI flag or production path reaches it.
7. **Public copy.** With no brief published, Analysis says that *Indo-Pacific
   Record Briefs* is in development and that no brief has been published yet,
   and that the issues published as The PLA Watch remain available as an
   archive; the series page says the same. Analysis keeps its Series table and
   every desk row, and adds a Collections table beside it. Neither page says a
   brief exists, is continuing or is being written, and the About bio is not
   changed here (it still reads as it did on `main`; correcting it is a
   separate change once a brief exists). The wording changes with the first
   published brief, which is the owner's decision. `METHODOLOGY.md` and `style_guide.md` say the series is
   no longer authored, following that entry's point 2.
8. **Not touched, and not dependent on #70.** The existing issue pages and the
   predecessor index, archive and terms pages still carry "A weekly publication
   of Indo-Pacific Record" and similar chrome. Its sources are
   `pla-watch-base.html`, `scripts/pw_env.py` and `pla-watch-index.html`, and
   the pages need an `output/` re-render. This PR changes none of them, reads
   none of them, and needs nothing #70 changes: no file overlaps, and its tests
   pass without #70. A later change to that chrome would touch files #70 also
   touches and would reconcile with it then.

## 2026-09-23 — Indo-Pacific Record Briefs is the continuing collection; The PLA Watch is predecessor attribution

**Owner direction, given in the 2026-09-23 working session.** It sets the
editorial contract below and authorizes the source-level foundation that
implements it: `core/brief_contract.py`, `scripts/author_brief.py`, and
additive changes to `core/edition_identity.py` and `storage/db.py`. It
authorizes no public route, renderer, template change, regenerated output or
deployment, and it changes no existing issue.

1. **One collection.** *Indo-Pacific Record Briefs* is the continuing
   collection of evidence-led analysis. It includes the existing issues and
   every future one. Every existing sidecar, published title, URL, feed entry ID
   and original PLA Watch attribution stays as published; a unified collection
   may display that provenance and never rewrites it. For future issues this
   supersedes 2026-09-03 point 2 ("*The PLA Watch* remains the series name");
   for the existing issues it changes nothing.
2. **No new issue is published as The PLA Watch.** `SERIES_NAME` keeps its name
   and value, because it names what the existing issues were published as. A
   brief records `collection` explicitly; `is_brief()` refuses a brief-shaped
   sidecar that does not, and any issue after No. 14 that names no collection.
   A brief is published by Indo-Pacific Record whatever week it covers: one
   naming another `publication`, China Mil Watch included, is refused, and a
   brief's era is never inferred from its date. Its stored `author_title` may
   not name The PLA Watch or China Mil Watch, and its `author_bio` may name
   either only as history (a past marker such as "previously" before the name
   in the same sentence). The default bio says he writes Indo-Pacific Record
   Briefs; No. 14 stores its own bio and keeps it.
   `scripts/generate_pla_watch.py` now refuses before any database read or API
   call, dry runs included. `generate_pla_watch_draft.yml`, whose only job was
   to dispatch it, is retired rather than left as a button guaranteed to fail.
3. **What a brief is.** The existing article anatomy, beginning with a concrete
   Indo-Pacific development and comparing how the relevant governments or
   institutions officially describe or respond to it. Evidence from at least
   two live desks by default; a single-desk brief needs an explicitly approved
   exception, recorded in the sidecar. No brief has to include every desk.
4. **Desk and language are the record's own.** Candidates are selected by the
   brief's named desks (`storage.db.get_articles_for_desks`). Screening state
   is carried, not filtered on: the Singapore records have never been
   relevance-screened, and the weekly generator's filter would have dropped the
   whole desk. Each trail entry keeps its desk and its source's language tag,
   with the original title in `title_original`; briefs do not write `title_zh`.
5. **Cross-desk claims cite each desk.** Every cross-desk claim cites at least
   one trail entry from each desk it compares. Coordination is never inferred
   from similar timing; a claim of coordination names the cited record that
   states it.
6. **Numbers are stable once approved.** Assigned at approval from the highest
   number already assigned, never from week-ending rank, and never reassigned.
7. **No number is assigned while No. 14 is unreconciled** (point 9).
   `core.brief_contract.UNRECONCILED_ISSUES` holds it; clearing it is an owner
   ruling recorded here.
8. **Regional Assessments** are a separate, longer format under Indo-Pacific
   Record. Their boundary is `docs/PRODUCT_AND_EDITORIAL_DOCTRINE.md` §5c;
   nothing is built for them.
9. **No. 14's status, verified 2026-09-23 and not changed here.** Proven: its
   sidecar entered as a draft for review (`b67a29763`, 2026-09-03); PR #43
   merged it to main (`36138b6ab`, 2026-09-05); an output-only deploy first
   published it (`gh-pages` `57ca945f5`, 2026-09-05T16:27:58Z; redeployed in
   `536ff6849`, 2026-09-08). The live page answers HTTP 200, byte-identical to
   `gh-pages`, with its canonical address, its `Retrospective edition` label
   and no `noindex`; the series index, archive, sitemap and feed link it. Not
   proven: approval. No entry here records it, and no completed
   `EDITORIAL_QA_CHECKLIST.md` record exists. Stale: the 2026-09-04 point 2
   here ("not approved and not published") is contradicted on publication, as
   are `PROJECT_STATE.md` §4 and `docs/ROADMAP.md` §1. Its status and its number
   stay as they are until the owner rules.
10. **Consequence for the cadence ruling.** 2026-09-03 point 1 prepared w/e
    2026-08-22 as a retrospective edition of the predecessor series. It can no
    longer be one. Whether that week becomes a brief (two desks, or an approved
    exception) or a disclosed gap is the owner's decision.

Found while building this, recorded and not fixed: 17 of the 172 `title_zh`
values in existing trails are English — titles from the China Desk's two
English-language sources, rendered under `lang="zh-Hans"`. The sidecars are
not edited. A renderer that shows them should take the language from the
source, not from the key.

## 2026-09-21 — Singapore MINDEF desk promoted: owner sign-off

Owner decision (Benjamin Yang): **promote the Singapore MINDEF desk from
`shadow` to `live`.** This is the desk-level sign-off `DECISION_LOG.md` has
carried as outstanding since 2026-09-02 and restated on 2026-09-03: "Day 30,
30 consecutive collecting days, and an owner sign-off recorded here all remain
outstanding."

What is recorded as true at the time of this decision:

1. **Elapsed days.** Day zero `2026-08-19T23:03:09Z`; today is 2026-09-21 —
   33 elapsed days, past the 30-day threshold. The state chain is unbroken
   across the period (`shadow/singapore_mindef/CORRECTIONS.md` rehearsal:
   32 ledgers, 0 breaks, `clock.json` unchanged).
2. **Day 7 and Day 14 human checkpoint reviews are complete**, both
   `pass_with_findings`, reviewer Benjamin Yang, published to
   `review/singapore-mindef` (`403df921…3c3d89`, `10a28df1…e7b756`).
3. **No separate Day 30 human checkpoint review is on record.** The review
   kit's Day-30 packet is computed and reproduces byte-for-byte
   (`4ad9a838…`, tree `ad97f27d…`, `publishable: yes`), which is a
   computed-readiness signal, not a third completed human review. Owner
   proceeds with sign-off without a distinct Day 30 review being written up.
4. **Record-content promotion already happened, separately approved.**
   `shadow/singapore_mindef/CORRECTIONS.md` records owner approval to apply
   the correction overlay and promote 57 of 58 promotable records into
   `pla_watch.db` (one held for unrepaired charset damage alongside
   `16sep26-speech`, already excluded upstream); `915eb6194` is that commit.
   That was approval of *data*, not of the desk's public status — this entry
   is the second, desk-level decision.

What this sign-off authorizes, and nothing beyond it:

- `desks/singapore/manifest.json` becomes the production-discoverable
  manifest (`core.manifests.load_all_desks()` globs `desks/*/manifest.json`),
  with the `sg_mindef_releases` source `enabled: true`.
- `desks/registry.json` records `singapore` as `status: "live"`,
  `has_production_records: true`.
- The 57 already-promoted records become visible through the standard desk
  loader, corpus, coverage and search surfaces — no new collection behavior,
  no template changes, no change to China's corpus or routes.

Japan and US Indo-Pacific are unaffected by this entry and remain exactly as
governed elsewhere in this document: neither is qualified, and this sign-off
promotes Singapore alone.

## 2026-09-20 — The liveness gate derives its expectations, it does not keep a list

Xinhua Military was rewritten from a stub into a working adapter on 2026-09-16
and delivered four new articles in the admitted daily run of 2026-09-20.
`scripts/check_source_liveness.py` still carried it in a hand-maintained
`KNOWN_INERT` dictionary, with the stub's obituary as the reason. An INERT
source is exempt from every recency threshold, so the one gate that exists to
notice a source dying was structurally blind to this one. No run failed. That
is the defect, not a symptom of it.

1. **The list is deleted, not corrected.** Removing `xinhua_mil` from
   `KNOWN_INERT` would have fixed today and left the mechanism that produced
   today intact. Inertness is now read from the adapter's own offline
   `healthcheck()` — `NOT_IMPLEMENTED` for a class declaring `IS_STUB`,
   `SKIPPED_DISABLED` for one the desk manifest disables. Both facts already
   existed, were already correct about Xinhua, and were already what
   `source_health_report.py` consulted. The liveness gate was the only reader
   keeping a private second copy.

2. **`SILENCE_THRESHOLD_DAYS` goes with it.** Per-source thresholds come from
   `silence_threshold_days` in the desk manifest, which is where
   `core.collection.health.silence_verdict` already reads them. MOD China's 21
   days is unchanged and now has exactly one home.

3. **Superseding 2026-08-09 §5.** Acknowledging a source's silence is no longer
   "add the slug to `KNOWN_INERT` with a reason". It is: declare `IS_STUB` on
   the adapter, or set `enabled: false` in the desk manifest. Both are
   reviewable acts in the place that already governs the source, and neither
   can disagree with what the collector actually does.

4. **An adapter that will not import is UNHEALTHY, never INERT.** The old code
   had no third case: anything not in the list was judged on corpus recency, so
   a source whose adapter had been deleted would have reported HEALTHY for as
   long as its stored articles stayed inside the threshold. A failing
   `healthcheck()` now fails the gate on its own evidence.

5. **A slug no manifest declares is not exempt.** Absence grants nothing.
   Exemption is something configuration states, and a source the manifests have
   forgotten is still expected to produce.

6. **No test freezes a corpus count.** `tests/test_source_liveness_governed.py`
   asserts relationships against the live database — no producing source is
   ever INERT, every live source receives a verdict — and includes a guard that
   parses its own source for integer literals equal to a live total. A test
   that pins today's article count is a test that will be edited into
   agreement with whatever it finds next month.

## 2026-09-05 — The success marker stays at the success boundary

The published `Last full update` was one day stale on every scheduled run. The
render reads that date, the marker it read is written by the LAST step of
`daily_update.yml`, and at render time the marker still holds the previous
successful run. Every `Daily update: N` commit in the log shipped an
`output/index.html` reading `N-1`.

1. **The marker does not move earlier.** It is written after validation, the
   commit and the deploy precisely so a failed pipeline, a failed validator, a
   failed push or a failed deployment records nothing. Writing it before the
   render would make the page correct by making the marker a lie, and would
   also leave a dirty state file for the rebase and push steps to carry.

2. **The scheduling guard is the authority on which day a run is.** It already
   decides that, prints it as `today_ny`, and it is the same value the success
   step will write. The workflow now hands it to the render through
   `PLA_WATCH_DAILY_RUN_DATE`; `site/render.py` is the single seam that turns
   it into an argument, and `core.viewmodel.PublicView.freshness()` uses it in
   place of the marker.

3. **No component derives that date from a clock.** The value is fixed when the
   run is admitted, so an execution delayed by hours — or one that finishes
   past New York midnight — still publishes the slot it was admitted for.

4. **A supplied date that is unusable stops the build.** Falling back to the
   marker would reinstate the stale date while reporting success, which is the
   defect itself. Absent is not unusable: a local or manual render with no run
   context reads the marker exactly as before.

## 2026-09-04 — No. 14 is drafted, not published

The authoring blocker recorded on 2026-09-03 is resolved. PR #44 supplied the
edition-identity contract, the `publication_timing` field and the corrected
cover path, so a retrospective edition can now be authored and rendered without
the model API and without the generator's `output/`-writing publish path.

1. **No. 14 (w/e 2026-08-15) exists as a draft.** Sidecar, page, deterministic
   gradient cover, thumbnail and LinkedIn companion are prepared on
   `editorial/pla-watch-no-14-retrospective`. It is the first edition published
   under Indo-Pacific Record and the first carrying
   `publication_timing: retrospective`.

2. **It is not approved and not published.** No human editorial checklist item
   is complete, and none may be marked on Benjamin's behalf. The draft is
   evidence of preparation, not of review.

3. **The prose was written in-session, not generated.** `generate_pla_watch.py`
   was not run and no model API was called, so the edition carries no
   machine-generated text. Every claim traces to a stored record in the source
   trail.

4. **`edition_type` was chosen independently of timing.** It is `significant`
   because of what the week held, not because the edition is retrospective. The
   two fields answer different questions and neither may be read off the other.

5. **The cover took the deterministic gradient**, with the network fetch and the
   curated fallback proven unreached and `background_image_source` recorded as
   `retrospective_gradient`.

## 2026-09-03 — Editions keep the name they were published under

**Owner ruling.** Preparing the first post-rename edition surfaced that the
authoring pipeline had no concept of *which publication published an edition*.
These rulings constrain future work.

1. **Editions 1–13 retain the China Mil Watch masthead, citation, parent links
   and stored author identity** when displayed or re-rendered. An edition is a
   dated artifact of record; a re-render reproduces the published page rather
   than restating it under the current name.

2. **Editions 14 onward are published by Indo-Pacific Record.** *The PLA Watch*
   remains the series name and is unchanged by the rename.

3. **The boundary is the issue number, not the covered week.** Edition 14 covers
   the week ending 2026-08-15, which precedes the 2026-08-27 rename, yet is
   published now. The parent publication of an edition is the one that publishes
   it. A `week_ending < RENAME_DATE` test would have put No. 14 under the
   retired name, and a retrospective edition is precisely where the two diverge.

4. **Identity is resolved centrally in `core/edition_identity.py`**, not by
   module constants and not by date conditionals in templates. This closes a
   real trap: editions 1 and 2 store no author fields at all and rendered
   historically only because the generator's constants were still stale.
   Correcting those constants would have silently rebranded two published
   editions with no test failing. Correctness by coincidence is not correctness.

5. **`rerender_pla_watch.py` carries no duplicate identity.** Its
   `except ImportError` fallback re-declared the predecessor identity, so an
   import failure would have rebranded every edition it touched. One source of
   truth, stdlib-only, with nothing to guard against.

6. **`publication_timing` is `regular` or `retrospective`, and is independent of
   `edition_type`.** Timing says when the edition was written; `edition_type`
   says what the week held. Overloading either onto the other would destroy a
   distinction the archive needs. Absent means `regular`, so every historical
   sidecar stays valid; an unrecognised value is refused.

7. **A retrospective edition is visibly labelled** on the post page and on its
   index and archive cards, so it cannot read as the current week's brief. The
   label is not applied to editions 1–13, none of which is retrospective.

8. **Retrospective covers use the deterministic gradient.** No source-image
   fetch and no curated stock asset: the edition is written weeks after its
   week, so there is no contemporaneous image, and stock imagery would dress a
   back-dated edition in a look it never had. A human-approved edition-specific
   image still wins.

9. **Source concentration is standing methodology**, stated once, not injected
   as a repeated per-edition disclaimer.
## 2026-09-03 — Cadence recovery: two retrospective editions, one ruled gap

**Owner ruling, Benjamin Yang.** The analytical cadence lapsed after No. 13
(w/e 2026-08-08). Three windows passed unpublished. This entry rules on all
three and constrains future work; it authorizes *preparation and
documentation only, and is not an authorization to publish.*

1. **w/e 2026-08-15 and w/e 2026-08-22 will be prepared as retrospective
   editions**, each subject individually to full human editorial review. No
   draft carries approval from this ruling.

2. **w/e 2026-08-29 is an explicit disclosed gap.** It is not to be
   reconstructed. At audit (2026-09-03, corpus 3,802) 107 of its 244 records
   had never been relevance-screened; re-measured against corpus 3,838 later
   the same day the figure is **89 of 244 (36%)**, because the daily pipeline
   continued screening in the interval. Either way, an edition drawn from the
   screened remainder would rest on an unrepresentative slice, and no analyst
   could honestly say what the unscreened remainder held. The ground is
   **editorial representativeness and evidentiary integrity, not convenience** —
   the week is analytically interesting, which is why publishing it on partial
   screening would be the wrong call rather than a cheap one.

3. **Normal cadence resumes with w/e 2026-09-05.**

4. **No edition may be presented as contemporaneous when it was prepared
   retrospectively.** Each retrospective edition states its retrospective
   status, is written in past tense, and does not imply live watchfulness it
   did not have.

5. **A ruled gap is a disposition, not a defect.** The week ending 2026-07-25
   was ruled and disclosed the same way. The validator's resulting cadence
   warning at `2026-08-22 → 2026-09-05` is the record of this ruling and is
   never suppressed; when it appears, the governed baseline in
   `PROJECT_STATE.md` is updated to explain it, not to hide it.

6. **w/e 2026-08-29 may still be published later** if the owner funds a scoped
   screening pass — as an addition to a restored cadence, never as a
   precondition for it.

7. **This ruling pre-approves neither draft.** Each must clear
   `EDITORIAL_QA_CHECKLIST.md` in full, including the source-to-claim trace and
   the rendered-page review that editions No. 12 and No. 13 skipped.

## 2026-09-03 — A shadow run's date is its scheduled slot, not its execution date

Two completed Singapore checkpoint reviews (Day 7 `403df921…3c3d89`, Day 14
`10a28df1…e7b756`, both `pass_with_findings`, preserved on
`review/singapore-mindef`) each disposed of a missing-day anomaly with the same
root cause. The rulings that follow constrain future work.

1. **`target_date` is the logical collection date.** It names the day a run was
   scheduled to cover. `started_utc` and `finished_utc` name when it actually
   ran. Deriving the first from the second — which both collectors did —
   silently reassigns a run to the wrong day whenever Actions starts it after
   UTC midnight. Observed twice on Singapore: run 33027905549 (created
   2026-08-27T00:45:40Z, nominal 2026-08-26) and run 33455386368 (created
   2026-09-01T00:35:45Z, nominal 2026-08-31). Each left its nominal day with no
   ledger and made the next on-time run the second ledger carrying that date.
   On Japan it is not occasional but universal — see ruling 10.

2. **A scheduled first attempt belongs to its nominal slot**: the most recent
   occurrence of the cron's time-of-day at or before it started, boundary
   inclusive. `core/shadow_schedule.py` is the single implementation, and a
   test holds each workflow's `--cron-utc` equal to its own cron so the two
   copies of that fact cannot drift. Ruling 5 covers re-runs; ruling 7 states
   what this convention does and does not reconstruct.

3. **A manual dispatch may not borrow a slot.** It records the UTC date it
   actually ran on, or an explicit `--target-date`, and the ledger says which
   through `target_date_source`. A hand-started run that could claim a
   scheduled run's date would make the ledger unable to distinguish the two.

4. **A scheduled run with no cron time is refused, not defaulted.** Falling
   back to the execution date is the original defect; a workflow that forgets
   to pass its cron must fail on its first run rather than quietly two months
   later inside a checkpoint review.

5. **A re-run is refused, not re-dated, unless it names its date.**
   `GITHUB_RUN_ATTEMPT` begins at 1 and increments on each re-run; a re-run
   keeps the original run id, ref, commit and triggering event, but not the
   original moment. A scheduled job re-run from the UI a day later therefore
   arrives indistinguishable from a first attempt while the clock names a
   different slot, and a re-run dispatch is simply re-dated. Neither category
   is unambiguous, so both are refused: any attempt above 1 without an explicit
   `--target-date` is fatal, and an attempt number that cannot be read as a
   positive integer is fatal too, because a caller that cannot tell a first run
   from a re-run must not infer a date. Both workflows pass
   `GITHUB_RUN_ATTEMPT` explicitly; a direct local call defaults to 1.

6. **The recovery path is a deliberate dispatch, never a UI re-run.** Both
   shadow workflows take an optional `target_date` dispatch input, passed to
   the collector only when non-empty. A failed scheduled run is recovered by
   dispatching the desk's workflow with the day it was meant to cover; the
   procedure is in `docs/SHADOW_REVIEW.md`. The refusal message names it, so an
   operator meeting this for the first time is not left guessing.

7. **The schedule-slot rule is this repository's convention, not GitHub's.**
   A runner is never told the nominal time its schedule fired; only the event
   name and the moment the job started are available. The rule therefore
   assumes a delay shorter than one cron period, which every observed delay
   here has been, and a longer delay would resolve to the wrong slot
   undetectably. That residual is accepted deliberately and stated in
   `core/shadow_schedule.py` rather than papered over with a claim of
   exactness.

8. **`target_date_source` is optional in the ledger contract, and its value is
   not.** Every historical ledger predates the field, so requiring it would
   make the review kit refuse the corpus it exists to review. A ledger that
   *does* carry it must name one of `explicit`, `schedule-slot` or
   `manual-utc-date`; anything else is refused, because an unreadable
   provenance is worse than an absent one — it looks like an answer. The kit
   re-declares that tuple rather than importing it: its runtime imports are
   pinned to an allowlist by
   `tests/test_shadow_review_kit.py::test_the_kit_imports_nothing_network_capable`,
   and spending a real guard on three strings is the worse trade. An
   equivalence test holds the two copies equal, exactly as `KINDS` and
   `RELEASE_RE` are already held.

9. **Historical ledgers are immutable, and the review tool's missing-day
   detection was not changed.** No ledger is renamed, edited, backfilled or
   squashed: two completed human reviews reason about them and a rewrite would
   invalidate both. The missing-day anomaly stays in `review_shadow_state.py`
   because it is a true statement about the ledgers it reads — suppressing it
   would have removed the signal that found this bug. Ledgers written before
   the fix keep their execution-date stamps, and their anomalies still require
   disposition.

   The review reader is not otherwise frozen, and this change does alter it in
   one backward-compatible respect: the optional `target_date_source`
   validation of ruling 8. That addition refuses a ledger naming a provenance
   this repository cannot explain, and accepts every ledger that omits the
   field — which is all of them to date. No detection, anomaly, disposition or
   report content changes for any existing ledger.

10. **Japan was fixed in the same change, where the defect is total.** Its
    cron sits at 22:40 UTC, eighty minutes from midnight, and Actions has
    started every scheduled Japan run late enough to cross it — observed
    lateness 1h50m to 7h38m. Verified 2026-09-03 against `shadow/jp-mod`
    `35f9b9c3`: **all 9 Japan ledgers are stamped one day after the slot they
    belong to**, most recently run `33700195896`, which started
    2026-09-03T00:36:36Z, stamped 2026-09-03 and belongs to 2026-09-02. Japan's
    mis-attribution is systemic where Singapore's was occasional, so fixing one
    collector and not the other was never an option.

    Two consequences at the changeover, both accepted rather than smoothed. The
    first slot-dated Japan run records 2026-09-03, a date the last
    execution-dated ledger already carries, so one duplicate-date pair appears
    and nominal 2026-09-02 acquires no Japan ledger; no ledger is rewritten to
    hide it, and the review tool will report it truthfully. And the
    qualification clock does not move: `shadow_day` is derived from
    `finished_utc` against day zero, never from `target_date`.

11. **What the evidence supports, stated at its actual strength.** The
    Singapore corpus — the only one either checkpoint review has read — shows a
    coherent state-hash chain across both boundaries, zero recorded fetch,
    extraction and access failures, continued insertions afterwards, and
    overlapping 30-day lookbacks covering both nominal days. That supports one
    claim: *no collection loss is observable in the reviewed Singapore corpus.*

    It does not support *nothing was lost.* Every one of those facts describes
    what the desk observed and stored, and a document the ministry published
    but the desk never discovered would leave no trace in any of them. **No
    document in this repository may assert that a ministry published nothing
    that escaped observation**: that negative is not provable from inside a
    corpus, and asserting it would trade real evidence for a stronger-sounding
    sentence.

    Nor does it extend to Japan, which has had **no checkpoint review at all**.
    Japan's ledgers are healthy on their own counters, and that is the whole of
    what is known; the same claim may not be made for it until a human review
    has read it.

Neither review qualifies or promotes Singapore. Day 30, 30 consecutive
collecting days, and an owner sign-off recorded here all remain outstanding.

## 2026-09-02 — One documentation hierarchy, and PROJECT_STATE is a snapshot

Governance reset. No code, data, output, workflow, shadow state, collection,
publication or deployment changed; this entry records what the documentation is
now required to be, which constrains future sessions.

1. **There is one hierarchy, and each document has one job.** A fact belongs in
   exactly one of these, and the others link to it rather than restating it.

   | Document | Governs |
   |---|---|
   | `README.md` | public and contributor overview |
   | `PROJECT_STATE.md` | current operational snapshot and immediate handoff |
   | `docs/PRODUCT_AND_EDITORIAL_DOCTRINE.md` | identity, editorial standard, provenance, publication principles |
   | `docs/ARCHITECTURE_AND_PUBLISHING.md` | technical layer map, commands, publishing and deployment |
   | `docs/AGENT_WORKFLOWS.md` | agent operating constraints and model routing |
   | `docs/ROADMAP.md` | current priority order |
   | `DECISION_LOG.md` | durable decisions that constrain future work |
   | Git history | superseded state and incident history |

2. **`PROJECT_STATE.md` is a snapshot, not a diary.** It had grown to 740 lines
   spanning six weeks of incident narrative, and the top of the file disagreed
   with the middle about the corpus, the renderer and the warning baseline. It
   is now rewritten in place at each update and kept under roughly 250 lines.
   Nothing was preserved by copying it into another file: Git already holds
   every prior version, and duplicating superseded state is what produced the
   contradictions in the first place.

3. **Detailed history goes to Git, not to a second document.** An incident
   worth remembering earns a `DECISION_LOG` entry stating what it constrains.
   The narrative of how it was found belongs in the commit that fixed it.

4. **Current-state assertions carry their verification date.** A figure copied
   out of the database, a ledger or the Actions API is stale the next day.
   Either date it, or name the authoritative source and do not restate the
   number — the pattern `desks/registry.json` already uses for shadow-day
   counts.

5. **Stale assertions corrected in this pass, and now prohibited as current
   claims:** `site/generator.py` presented as the production renderer (it is
   the `legacy` rollback path; `site/render.py` is production and its
   `DEFAULT_SITE_MODE` is `indo-pacific-record`); a nine-warning validator
   baseline (it is **ten**, verified 2026-09-02); `chinamilwatch.org` as the
   deploy CNAME (both deploy workflows name `indopacificrecord.org`); China Mil
   Watch as the current public identity (it is the retired predecessor name;
   *The PLA Watch* is current and is not a legacy term); one shadow desk (there
   are two, Singapore and Japan, neither qualified); licensing undecided
   (`LICENSE` is MIT and `CONTENT_AND_DATA_RIGHTS.md` covers the rest); and the
   retired `declared-record` mode string.

6. **Nothing in this reset relaxes a gate.** Both shadow desks remain
   unqualified and unpromoted, human checkpoint reviews remain required, no
   access challenge may be bypassed, and no desk is promoted without 30
   consecutive collecting days, completed reviews and an owner sign-off
   recorded here.

## 2026-08-28 — The declared snapshot is a release pin, not the daily corpus identity

Owner decision: **do not advance `DECLARED_SNAPSHOT`.** It stays at the accepted
launch values — 2026-08-26, 3,574 records, `d5b897cd…` — permanently.

The launch made `indo-pacific-record` the default mode, and `render_site()`
defaulted its snapshot to `DECLARED_SNAPSHOT`. Under `legacy` that could not
matter, because the legacy renderer has no snapshot guard. Under the new
default it meant the daily build asserted a frozen corpus identity against a
corpus that grows every morning. The first collection after launch took the
corpus to 3,611 and every subsequent render aborted with `SnapshotMismatch`.

The second-order failure is the one that made this P0. `daily_update.yml` runs
`Run offline test suite` **before** `Run pipeline`, with no `continue-on-error`.
Three of the tests that failed were assertions about the snapshot matching the
corpus, so the red suite would have stopped the run before it collected
anything. A rendering contract defect had become a collection outage.

What is now true, and constrains future work:

1. **Omitted snapshot means "describe what you are rendering".** `render_site()`
   selects the database first, derives the identity once with
   `snapshot_from_corpus(selected_db)`, and passes it explicitly. The check is
   `is not None`, not truthiness: an empty declaration is a caller naming a
   corpus, and answering it with the launch pin would render a different
   identity than the one asked for.
2. **Explicit snapshot still means "this corpus or nothing".** Date, count and
   logical fingerprint are all still enforced, still before any write. A
   matching count with a different fingerprint is still refused.
3. **Derivation and build read the database twice on purpose.** The identity is
   taken once and handed to the builder, which re-reads the corpus and checks
   what it loaded against what it was given. A corpus that changes in between
   aborts rather than producing a tree that describes neither state.
4. **The frozen-count guard tests context, not equality.** It compared every
   integer literal in the suite against every moving corpus figure, and when
   `global_times_mil` reached exactly 100 records it began failing on
   percentages, byte slices, day counts, fixture ids, a cap argument, an
   authority tier score and a `<h[123]>` regex character class — nine files,
   nine false positives, zero real ones. It now matches the two shapes a frozen
   total actually takes: comma-grouped numerals, and bare integers in a
   statement that names a corpus metric. `FLOOR` is unchanged and nothing is
   exempted by value — 100, 123 and 365 are still caught when they *are* corpus
   totals.
5. **The truth guarantee is now made positively as well.**
   `tests/test_daily_corpus_advance.py` renders against a temporary corpus that
   differs from the tracked one and asserts the public metric surfaces state
   that corpus and not the launch pin. A literal frozen into a template cannot
   survive it.

## 2026-08-27 — Indo-Pacific Record is the published identity, and chinamilwatch.org keeps resolving

Owner sign-off given 2026-08-27, closing gate 5 of
`docs/LAUNCH_AND_REDIRECT_READINESS.md`. The launch is one commit against
`origin/main` `ecfb828`, and the parts of it that constrain future work are
these.

1. **The switch is still one constant, and rollback is still changing it back.**
   `DEFAULT_SITE_MODE` in `site/render.py`. What moved is that `config.py` now
   carries `SITE_ORIGIN`, and a rollback has to change **both** — the mode back
   to `LEGACY` and the origin back to `https://chinamilwatch.org`. Two
   constants, and they move together. `site/generator.py` deliberately does not
   read `SITE_ORIGIN`: it still writes the predecessor's own addresses, so a
   rollback re-renders exactly the site that was there before rather than a
   hybrid of the two.

2. **Publishing is an exchange, not an overwrite.** `generate_preview.build()`
   still refuses to write inside `output/` — that guard was not removed, and a
   test holds it. `render_site()` builds into a scratch tree and swaps it in,
   lifting `the-pla-watch/`, `assets/`, `data/`, the predecessor marks and
   `CNAME` out first and putting them back after. The renderer is forbidden
   from the predecessor namespace, so a straight replacement of `output/` would
   have deleted thirteen editions, their sidecar records, their covers, their
   media and the feed. Anything added to the published tree that the renderer
   does not itself emit must be added to `CARRIED_FORWARD` or it will be
   deleted by the next daily run.

3. **`/article/<id>.html` covers what was public, not what is stored.** One
   stub per *analyzed* record — the rule the legacy renderer used — so the
   compatibility namespace neither loses a cited address nor invents one. The
   earlier behaviour, a stub per record, minted 2,239 addresses that had never
   existed and made the deploy gate report thousands of rendered pages with no
   analyzed article behind them.

4. **The carried pages are put back into the sitemap by the publish step.** The
   renderer cannot list pages it is forbidden to see. Without that step the
   launch would silently have dropped sixteen indexable pages — the weekly
   index, its archive, its glossary and the thirteen editions — from the map
   crawlers read, while leaving them resolving so that nothing reported it.

5. **The predecessor's route list is frozen, not derived.**
   `site/predecessor_routes.txt`, taken from `gh-pages` `099b7b41`. `output/`
   was the right source for "what did China Mil Watch serve" only while it held
   China Mil Watch. `production_routes()` still exists and still reads a tree;
   `predecessor_routes()` answers the historical question.

6. **A deploy workflow that names the predecessor domain would undo the
   redirects.** `chinamilwatch.org` is served by a separate redirect-only Pages
   site, and a domain can be held by one Pages site at a time. Both workflows
   now publish `cname: indopacificrecord.org`; a revert of either would reclaim
   the old domain on the next scheduled run and turn every preserved legacy
   address back into the predecessor's site. Pinned by test.

7. **Editions keep their masthead and their paths.** The thirteen issues are
   still labelled as published under China Mil Watch, still carry their issue
   numbers, titles, deks, bylines and dates, and still live at
   `/the-pla-watch/posts/<date>.html`. Their canonicals were re-rendered onto
   the new origin because the alternative — carrying them across with
   canonicals pointing at a domain that redirects back — would have left the
   new site's own archive declaring itself elsewhere. The sidecar JSON was not
   touched: it records what was published, including a `cover_image_url` on the
   predecessor's domain, and the renderer rewrites that at render time rather
   than editing the record.

8. **Snapshot accepted: 2026-08-26, 3,574 records, `d5b897cd…`.** Derived from
   the tracked corpus in one operation. Immediately after an advance the stored
   record count equals the declared count, so `moving_figures()` drops it from
   the frozen-count guard for as long as the corpus sits where the snapshot
   froze it. That is the documented behaviour, not a hole.

## 2026-08-17 — MOD China: canonical choice is an authority judgement, and discovery needs a window

MOD China stored nothing between 2026-07-10 and 2026-08-17 — 38 days against its
21-day threshold — while publishing on cadence throughout. The adapter was never
broken. Two defects, both ours.

1. **Cross-source dedup silently reassigned MOD China's copy to PLA Daily.**
   `dedup_articles()` chose the survivor of a same-title group using
   `source_priority(url)`, a map of 81.cn *section* names keyed off the first
   path segment. A MOD URL (`/gfbw/…`) parsed as section `gfbw`, missed the map
   and scored 70 — below PLA Daily's 要闻 at 100. The Tier A ministry therefore
   lost every head-to-head to a Tier B newspaper reprinting the same
   spokesperson text, and the surviving row was stored under an 81.cn URL
   against `pla_daily`. A representative run recorded `mod_china` as 7
   discovered, 7 fetched, 7 extracted, **7 duplicates, 0 new**, and reported
   success.

2. **Canonical selection is a five-part total ordering.** Governed authority
   tier → source identity → 81.cn section priority → shorter URL → the URL
   itself. **Only the first is an editorial judgement.** Identity and URL are
   lexical comparisons — determinism devices, not claims that one source or one
   URL is better. A three-part key without them tied at the top on 16 of the 17
   duplicate groups then present in the corpus, which meant input order decided
   the winner of a function that both stores documents and drives deletion.
   Where a real ranking between equal-tier sources is wanted, it belongs in the
   manifest as an authority distinction, not in a tie-break.

3. **Section priority cannot cross a source boundary.** Section is the third
   component and identity the second, so two candidates from different sources
   are always separated before section is consulted. That is a property of the
   key's shape, not a convention.

4. **The tier table is a constant in `processing/dedup.py`, not a manifest
   read.** `dedup_articles()` is a pure batch transform in the pipeline's hot
   path; giving it manifest or database I/O would invert the layering. The drift
   this risks is covered by a test that compares the constant against every
   `desks/*/manifest.json` and fails the moment they disagree, and by a
   structural test asserting the module performs no configuration I/O.

5. **Title normalization is unchanged, deliberately.** Stripping `【双语】` is
   what makes MOD's bilingual release group with PLA Daily's Chinese reprint,
   which is the grouping we want. No fixture showed it merging two genuinely
   different releases, so it was not touched.

6. **Discovery is a seven-calendar-date window ending on `target_date`.**
   Discovery kept a listing link only when the run date appeared verbatim in its
   text, so an item was collectable on exactly one day and never again. MOD
   routinely posts an item days after the date it stamps on it, and every such
   item was invisible when stamped and ignored afterwards.

7. **The window covers ordinary backdating, not outages.** A run gap wider than
   the window cannot be recovered by widening it; that needs an explicit bounded
   backfill, decided and run once. Widening the daily window to insure against
   arbitrary outages would refetch the whole listing every day to solve a
   problem that should be handled on purpose, when it happens.

8. **The publication date is a terminal metadata stamp, not any date in the
   text.** Each listing link carries its stamp in its own
   `<small class="time hidden-xs">` element, reading `YYYY-MM-DD HH:MM`. That
   element is read directly; only when it is absent does the scraper fall back
   to requiring the same form at the very end of the flattened link text. In a
   flattened link the headline and the stamp are one string, so any rule that
   hunts for a date *somewhere* can be answered by the headline instead of the
   metadata — `回顾2026-08-14演习纪要` carries no stamp at all yet satisfies such
   a rule. A malformed terminal stamp returns nothing and is never repaired from
   an earlier candidate.

   Contract verified across 71 archived listing documents and 2,850 article
   anchors: 1,980 carry the stamp element and all 1,980 read `YYYY-MM-DD HH:MM`;
   no date-only stamp occurs; no anchor has non-whitespace content after its
   stamp; the remaining 870 anchors carry no stamp and were already dropped. Old
   and new rules agree on all 2,850, so nothing MOD published is dropped.
   **A date-only stamp is deliberately unsupported** — it does not occur, and
   accepting it is what let a bare headline date pass as metadata. If MOD ever
   emits one, those items stop being discovered and the liveness gate fires,
   which is the direction to fail in; widen the pattern on evidence, not in
   anticipation.

9. **The destructive cleanup shares the pipeline's ranking and fails closed.**
   `scripts/cleanup_duplicates.py` ranked by `source_priority(url)` alone, so
   under the new policy it would have deleted exactly the Tier A copy the
   pipeline keeps. Both now rank through `processing.dedup.canonical_sort_key`;
   the ordering is not permitted to exist in two files. The script resolves
   source identity through an `articles → sources` join rather than the URL,
   which matters because China Military Online is declared as
   `english.chinamil.com.cn` but serves its stored articles from
   `eng.chinamil.com.cn`.

10. **Deletion refuses on unresolvable identity.** Any duplicate group
    containing a row whose source identity cannot be resolved is reported and
    skipped outright — an empty identity is the absence of an answer, never
    evidence that two rows share a source. A group in which every row carries
    the same explicit slug stays rankable even when that source is not yet in
    the tier table; a group whose identities differ and include an ungoverned
    one stays refused.

11. **`--dry-run` cannot write to its input.** It opened the database with a
    plain `sqlite3.connect()`, which writes to a WAL database merely by opening
    it, so it could check-point the tracked database or leave `-wal`/`-shm`
    beside it while reporting that it changed nothing. It now reads through
    `scripts.reconcile_db.read_only()`, which copies the database and its
    sidecars and reads the copy. `--apply` still opens directly, because it is
    meant to write.

12. **The 21-day alarm stands unchanged, and MOD China is not exempt.** The
    gate measures `MAX(published_date)` per source; it
    fired correctly and was the only signal that caught this. A source that
    publishes on cadence is not inert because our canonical selection discarded
    it.

13. **Measured 2026-08-17.** Of 52 MOD items published after 2026-07-10 and
    still on page 1 of the six configured sections: **0** stored under
    `mod_china`, **40** stored under `pla_daily` at 81.cn URLs, **12** absent
    from the corpus altogether. Ten of the twelve fall inside a contiguous
    2026-07-17 → 07-24 window in which no run executed at all — wider than the
    seven-date window — and two are backdating losses the window now catches.
    This is a dated measurement, not a standing fact: all three numbers move as
    runs continue. Record any later count separately, with its own date.

14. **Historical re-attribution is deferred and is a separate decision.**
    Rewriting the provenance of the 40 rows already stored under `pla_daily`
    touches published rows and is not a defect fix. Going forward the fix is
    self-limiting: where a PLA Daily copy is already stored, MOD's copy now wins
    the title group but is then dropped by the cumulative content-hash check, so
    no duplicate is created and no history is rewritten.

15. **No backfill has been performed.** The 12 absent articles remain absent. A
    later bounded backfill should take every item actually missing, not an
    editorial selection.

16. **Canonical selection still discards the losing copies' URLs.** The survivor
    is now the most authoritative copy rather than an arbitrary one, but the
    fact that two institutions both carried a release — and at which URLs — is
    recorded nowhere. Representing one release as a document with several
    source-attributed locations is a provenance-model question (capture storage
    / document versioning), not something a title-dedup filter should invent.
    **Unresolved.**

## 2026-08-17 — Correction: `mode=ro` on a WAL database is platform-dependent, not impossible

The 2026-08-14 entry below states that a `mode=ro` URI "cannot open" a WAL
database without a `-shm`. That wording is too absolute, and the entry is left
standing as written — this is a correction to it, not a rewrite.

1. **The claim was disproved by a hosted run.** The first pull-request run of
   the offline-checks workflow (run 32037681525) failed on
   `test_mode_ro_cannot_open_it_without_a_shm` with "OperationalError not
   raised". The Ubuntu runner opened the sidecar-less fixture through `mode=ro`
   perfectly well. The same call raises `OperationalError` on the macOS
   environment where the original conclusion was drawn.

2. **SQLite's actual rule.** Since 3.22.0, a read-only WAL database can be
   opened when the `-wal` and `-shm` files already exist, when those files *can
   be created*, or when the database is immutable
   (https://www.sqlite.org/wal.html#read_only_databases). The outcome therefore
   depends on the SQLite build, the VFS and whether the containing directory is
   writable — not on anything this project controls. Where the runner's
   directory was writable, SQLite satisfied the WAL-state requirement and the
   open succeeded.

3. **The scratch-copy decision stands, and for a better-stated reason.** The
   2026-08-14 ruling to read the tracked database through
   `reconcile_db.read_only` is unchanged and remains binding. Its justification
   is not "the direct form cannot work" but that the direct form guarantees
   nothing: on one machine it fails outright, on another it succeeds *by
   creating sidecars next to the tracked file*. Both outcomes are unacceptable
   for a read of a tracked artifact. Copying the database and its sidecars to a
   scratch directory gives what is actually required — a read that is reliable
   on every platform, cannot mutate the input, and leaves no residue in its
   directory. A hot `-wal` is still copied, so committed rows are never hidden
   from validation.

4. **Tests now pin project-controlled behaviour, not a platform's error.** The
   two tests that asserted the `OperationalError` and its disappearance once a
   sidecar existed are removed; asserting either outcome asserts a property of
   one machine, and a test written to accept both would assert nothing. In
   their place, two structural tests parse `validate_output.py` and
   `check_source_liveness.py` with `ast` and require that each imports and
   calls `read_only`, and that neither opens the database directly — through
   `sqlite3.connect`, an aliased module, or `from sqlite3 import connect`. That
   holds identically everywhere. All functional coverage of the helper is
   retained: WAL header, sidecar-less access, `str` and `Path` inputs, input
   byte identity, no sidecars beside the input, hot-WAL recovery, propagated
   errors, the historical alias, liveness execution, check 8 running rather
   than degrading to a warning, an unreadable database becoming an error, and
   analyzed-but-unrendered gating.

Standing rule, restated: **no consumer reads the tracked database directly.**
The reason is portability and isolation, not impossibility.

## 2026-08-14 — Salvage requires proof of collection; a read of the tracked database is not a read

Stabilization of the defect production run 475 exposed on the first scheduled
run after the neutral-foundation release. Local branch
`fix/run475-persistence-gate`; nothing pushed or deployed.

**What happened.** Run 475 passed the guard, migrations, verification, the
221-test offline suite and the reconciliation contract, then failed the
pre-pipeline tracked-database cleanliness gate — correctly, because the suite
had modified `pla_watch.db`. The pipeline was therefore skipped. The
persistence-on-failure step ran anyway and pushed the rejected residue as
`483d154`, captioned *"Persist collection: 2026-08-14 (analysis incomplete)"*,
although no collection had occurred. The residue proved logically neutral (an
identical `sqlite3 .dump`; 39 bytes on one page), and run 476 then succeeded, so
the release stood. The control-flow defect did not.

1. **Job-scoped `failure()` is not evidence that anything was collected.** It is
   equally true for all five pre-pipeline gates. Persistence now additionally
   requires positive proof the pipeline executed —
   `steps.pipeline.outcome == 'success' || steps.pipeline.outcome == 'failure'`
   — which is why `Run pipeline` carries `id: pipeline`. Positive, not a
   negation of `'skipped'`: an id that never ran reports the empty string, and
   `!= 'skipped'` would wave that through.

2. **Ruling on case 7 — pipeline succeeded, a later publication step failed:
   salvage stays eligible.** The day's articles are stored and analyzed; the
   normal commit carries implicit `success()` and is skipped, so without salvage
   the runner is destroyed with the whole day inside — the 2026-07-17→24 loss
   mode. Salvage remains database-only, so an unvalidated render still cannot
   reach production. A test asserts `output/` never enters that commit even when
   it is dirty.

3. **The persistence commit message must state what actually happened.**
   "analysis incomplete" is a claim about the pipeline and is false in case 7.
   The message is now derived from `steps.pipeline.outcome`. A commit that
   announces work nobody did is worse than a terse one.

4. **A plain `sqlite3.connect()` on the tracked database is a write.** The file
   is WAL-mode (header write/read version 2), so opening it read-write creates
   `-wal`/`-shm` and can checkpoint pages back into it. That is what
   `test_production_database_has_only_china_sources` was doing, and it is the
   whole of run 475's residue. **A `mode=ro` URI is not the fix**: SQLite must
   write the WAL index to read a WAL database, so on a fresh clone with no
   `-shm` the connection fails to open outright. Tests read a scratch copy via
   the existing `reconcile_db._read_only`, which already documents this exact
   hazard. Standing rule: **no test may open the tracked database read-write.**
   A test enforces it by scanning `tests/` rather than by convention.

   **That scan must be structural, not textual.** The first version of this
   guard matched the literal string `sqlite3.connect(` — and the line that
   actually caused run 475 was `import sqlite3 as _sq` … `_sq.connect(str(prod))`,
   which it silently missed. A guard aimed at a defect that cannot detect that
   defect is worse than none, because it is believed. It now parses each test
   module with `ast`, resolves whichever local names reach `sqlite3.connect`
   (module alias, `from sqlite3 import connect`, or an aliased import), and
   resolves the connection target through local assignment back to
   `REPO_ROOT / "pla_watch.db"`. The detector carries its own fixtures for
   every import style it claims to cover, and for the safe cases — temporary
   databases, fixtures, `_read_only`, and bare mentions of the filename — it
   must not flag. It is scoped to this one hazard and is not a static analyser.

   Consequence to watch: `validate_output.py` and `check_source_liveness.py` use
   the `mode=ro` idiom against the tracked database and work in CI only because
   an earlier read-write step has left `-shm` beside it. Fragile but currently
   true, and out of scope here — recorded so it is not rediscovered as a mystery.

5. **The collection-health table is printed after attribution, not before.**
   Printed after collection it read `dup=0 new=0` with an unrefined status for
   every source: production run 112 logged `mod_china ok dup=0 new=0` while
   storing `ok_all_duplicates dup=7 new=0`. The stored rows were always right;
   the log was not, and an operator reading it could not tell an all-duplicate
   day from a silent one. Dry runs still print the table, with the counts a dry
   run can honestly know.

6. **Workflow-contract parsing now strips trailing comments, quote-aware.** The
   suite decides whether a step pushes, rebases or verifies by looking for
   command text in its body; a trailing `# git push` put that vocabulary into a
   surviving line. Quote-aware because `echo "### ..."` is data.

Not done, deliberately: MOD China's threshold untouched, Xinhua still
`not_implemented`, no schema migration, no change to `reconcile_db.py`'s merge
algorithm, no new desk made collectible.

## 2026-08-13 — Country-neutral core: configuration over central imports, and migrations that survive the reconciler

Phases 1–2 of the Defense Discourse foundation, implemented on branch
`refactor/defense-discourse-foundation`. Internal architecture only: no public
rename, no route change, no new desk, no deployment. Full rationale in
`docs/ADR_NEUTRAL_CORE.md`.

1. **Sources are configuration, not imports.** `pipeline.py` no longer names a
   scraper class. `desks/china/manifest.json` declares all five sources
   including the dotted adapter path, and `core/registry.py` resolves it at call
   time. A test asserts `pipeline.py` contains none of the five class names and
   that `core/` imports nothing from `scraper.*`. `SCRAPERS` survives as a
   documented dict-like shim for the CLI and scripts; removing it is a later
   approved cleanup.

2. **The existing scrapers were wrapped, not rewritten.** `adapters/legacy.py`
   calls the same methods in the same order as `BaseScraper.scrape()`, and
   `ExtractedDocument.raw` carries the parser's dict verbatim so downstream
   normalization, dedup and the keyword filter receive byte-identical input —
   *including which keys are absent*, which is not the same as
   present-and-`None`. Months of selector and encoding corrections were not put
   at risk to gain reporting.

3. **Standing rule: an empty result must name which empty it is.** The 2026-08-09
   §6 rule now has a vocabulary. `ok_no_publications` (healthy silence) is a
   different value from `listing_failure`, `fetch_failure`,
   `extraction_failure`, and `not_implemented`, each declaring whether it is a
   failure. **One collectible source failing degrades the whole run**, even when
   every other source succeeded — the condition that reported success for four
   weeks while MOD China was dead. Verified by driving the real `pipeline.run()`
   with offline adapters: a simulated MOD listing failure produced
   `aggregate: DEGRADED` while PLA Daily collected normally.

4. **`not_implemented` and `skipped_disabled` are deliberately not failures.**
   Both are acknowledged configuration states. Treating them as failures would
   mark every run degraded for as long as Xinhua remains a stub, and an alarm
   that is always on is not an alarm. They are always *visible* — Xinhua now
   reports `not_implemented` in every run and in the health report instead of
   passing as a source that published nothing.

5. **Migrations run on the write path, because the reconciler reverts schema.**
   `scripts/reconcile_db.py` copies the published side's *file*, so a rebase onto
   an older origin silently restores the older schema — this happened to the
   `'degraded'` constraint on 2026-08-09 and again by the time of the 2026-08-13
   audit. Idempotent migrations now run inside `storage.db.init_db()`, which
   `pipeline.py` calls before any collection, so the schema self-heals instead of
   depending on the standing re-apply rule being remembered.
   `tests/test_migrations.py::TestReconcileReversion` reproduces the exact
   sequence and asserts full recovery.

   **The limit of that protection, stated plainly:** everything migrations create
   is DDL or reconstructible from tracked manifests, so schema and desk config
   recover completely. **Observed data does not.** `source_run_results` rows
   written locally between a reconcile and the next push are lost with the
   reverted file. Ordering the reconcile against CI is a Phase 3 decision and is
   not solved here.

6. **Nothing was dropped.** `sources.language` and `sources.is_active` are still
   present and still written; `language_tag` and `enabled` were added beside
   them with fallback accessors in `storage/db.py`. Config sync touches **only**
   the columns migration 0003 added — it can never rename a live source or
   re-point its `base_url`, which is asserted by test.

7. **Blocker recorded, not worked around: a non-Chinese/English desk cannot be
   synced yet.** `sources.language` carries `CHECK (language IN ('zh','en'))`.
   `core.registry._legacy_language()` raises rather than coercing, because
   silently mapping `ru` to `en` would corrupt the corpus in a way nothing
   downstream could detect. **Relaxing that CHECK is a prerequisite migration for
   the Russia desk.**

8. **Desk taxonomies stay desk-scoped.** The 14 existing China categories are
   recorded verbatim as China-desk configuration and are *not* promoted into the
   universal cross-desk vocabulary. "Taiwan" and "South China Sea" have no
   meaning on another desk; forcing them into a shared taxonomy would distort
   both. The universal layer is genre (`directive_law`, `speech_transcript`, …),
   which means the same thing everywhere.

9. **Authority tier is proximity to an authorized position, not credibility.**
   A Tier A document is not more likely to be true than a Tier D one; it is more
   likely to represent what the institution has formally decided to say. China
   desk assignments: MOD China A, PLA Daily and China Military Online B, Xinhua
   Military C, Global Times D. China Military Online is marked `mirror` and
   Xinhua `syndicated` so their republications cannot inflate institution-level
   message volume once clustering exists.

10. **The GitHub repository rename is hosting-only.** `PLA-Watch` →
    `China-Mil-Watch`; the local `origin` remote was repointed and the single
    stale runs-API example in PROJECT_STATE corrected. No public site name,
    domain, canonical URL, or branding changed, and none may without a separate
    Phase 5 decision.

## 2026-08-12 — Veil images must be provably the cited article's own

Auditing the automatic veils against their sources found four editions whose
image id did not match the article id. Cause: `fetch_article_image.py` takes
the first body image ≥800×400, and 81.cn article pages carry a recommended-
video rail (`jskt_208724`) of `<li><a><img>` thumbnails that pass every size
and path filter. Verified in page HTML: the 06-20 image sat inside a link to
article 16467895, an unrelated 77th Group Army story. Editions 06-20 and
06-27 had resolved to the *same* thumbnail.

1. **Provenance is now enforced at fetch time.** 81.cn embeds the owning
   article's id in every attachment filename; a candidate whose id differs
   from the article's is rejected as another article's asset. URLs carrying
   no id (other CMSes) are not judged by a convention they do not use, and
   fall through to the existing filters. Recorded per image as
   `provenance: og:image | article-id-match | unverifiable-cms`.
2. **An edition with no provable image ships text-led.** 2026-05-30's own
   photograph is 779×1072, below the size floor, and nothing else in its
   trail qualifies — so it carries no veil rather than a borrowed one. Its
   auto `media_items` entry was removed; that is a correction of
   machine-written data, not an editorial sidecar edit.
3. **Corrected: 06-20, 06-27, 07-18 re-fetched** to their real article
   images; all eleven remaining source images now match. The defect predates
   the veil work — these images have been cover-PNG backgrounds since each
   edition shipped — but rendering them on-page with a credit line naming
   the article is what made a wrong image into a false claim.
4. **The cover generator's cross-edition fallback is retired.** Regenerating
   the corrected covers exposed the same defect one layer down: priority 4
   borrowed "prior-week images already in the media dir", which put edition
   1's photograph on No. 4's link preview. Curated assets (priority 3) are
   generic by design and stay; an edition-specific news photo is not, and on
   another week's cover it implies a story that edition never covered. An
   edition with no image of its own now falls through to the abstract
   gradient — 2026-05-30 is the only one affected and now renders it. Its
   stale `background_image_path` was cleared, or priority 1 would have read
   the borrowed photograph straight back out of the sidecar.
5. **Standing rule: a veil is evidence-adjacent and must be traceable.**
   Any future image path — new outlet, new CMS, manual addition — states how
   the image was tied to the article, or the edition renders text-led. The
   2026-07-12 exact-URL rule governs which *story* an image attaches to; this
   governs whether the file is that story's at all.

## 2026-08-12 — Automatic veils render at full curated strength

The damped `--source` treatment introduced with the automatic veil is
withdrawn at analyst direction: the veil is the edition's identity and should
read as photography, not as a watermark. `.card-veil` / `.nd-veil` now apply
identically to curated and automatic images.

The legibility concern that motivated the damping is real but was
misdiagnosed as a treatment problem. It is an image-selection problem: a
dark, low-contrast frame (No. 10's submarine) leaves the dek clean at full
opacity where a bright, signage-heavy briefing frame does not. **Image
choice, not opacity, is the lever.** Where a frame is too busy, route a
curated manifest entry for that edition — it still wins over the automatic
path — rather than reintroducing a per-class opacity rule.

## 2026-08-11 — Signal Veil falls back to the edition's own source photograph

Editions Nos. 11–13 shipped with no in-page imagery at all. Cause: the
2026-07-11 ruling demoted cover PNGs to og:image duty in favour of Edition
Plates (ROADMAP T2), commit `36510bb` executed the removal, T2 was never
built, and curated veil coverage stopped after No. 10 — leaving the identity
slot empty for nine of thirteen editions.

1. **The Signal Veil now resolves in two tiers**, via a single
   `veil_for_edition()` in `scripts/pw_env.py` shared by the generate and
   rerender paths: curated manifest entry first, then the photograph
   `scripts/fetch_article_image.py` already pulled from the edition's own
   cited article, then the text-led fallback. Nine editions gain imagery;
   Nos. 8–10 keep their curated images unchanged.
2. **This is the V&M §2 "source photographs" class, not the curated
   library.** The PD/CC0/CC BY allowlist in `fetch_editorial_image.py`
   governs the curated library and is untouched. Source photographs are
   permitted by policy as in-edition context, verbatim from the cited
   article, and carry the mandatory credit + "context, not evidence" line
   already rendered by the templates.
3. **Association stays exact-URL, never topical.** The image comes from an
   article in the edition's own source trail, matched back to it by
   normalized URL for its credit. The 2026-07-12 prohibition on
   category/thread matching is unaffected — no search, no inference, so an
   image still cannot drift onto the wrong story. A miss at any step
   (no metadata, no derivative, no `article_url`) yields None, not a guess.
4. **Automatic veils render quieter than curated ones**
   (`.card-veil--source`, `.nd-veil--source`). A curated image is chosen for
   composition; an auto-fetched briefing frame carries its own signage and
   captions, which must never compete with the edition's prose. Damped
   opacity and a tighter right-anchored mask are the standing treatment, and
   `mask_focus` stays centre-weighted — per-image focus tuning on uncurated
   photography is how the V&M §2 misleading-crop rule gets broken.
5. **The validator gained a source-veil provenance check** rather than an
   exemption: a `src-*` id must resolve to real fetch metadata, an existing
   derivative, and an `article_url` linked on the page. "Manifest-only" as a
   validation rule is replaced by "provenance-verified", which is stricter
   for this class.
6. **T2 (Edition Plate) is not superseded.** It remains the deterministic
   identity for editions with no usable photograph, and is specified in
   `docs/T2_EDITION_PLATE_SPEC.md`. Open question D2 there — whether the
   plate or the veil owns the index card when both exist — is now answered
   for the veil-present case: the veil wins.

## 2026-08-11 — Sidecar prose may be edited for style, never for substance

Analyst directed an em-dash cleanup and a humanizer pass on No. 13 before
publication. That required editing `output/the-pla-watch/posts/2026-08-08.json`
directly, against the standing "no casual edits, ever" rule for sidecars. The
rule stands; this is the narrow exception and its conditions:

1. **Only on explicit analyst instruction.** Never as cleanup an agent decides
   to do on its own initiative.
2. **Authored prose fields only** — `dek`, `signal`, `opening_note`,
   `what_stood_out`, `why_it_matters`, `what_was_routine`,
   `term_to_know_explanation`, `what_im_watching_next`. **`source_trail` is
   off-limits.** Its em dashes sit inside outlet names and article titles,
   including Chinese, which are source-derived text under the no-invention
   rule. The 08-08 pass left all 8 trail entries byte-identical, deliberately.
3. **Punctuation and sentence boundaries only.** No claim, number, name, date,
   unit, or quoted official language may change. The 08-08 pass preserved
   `"null and void"`, `"Model of the Era"`, `"Most Beautiful Soldiers"` and the
   Junsheng attribution verbatim.
4. **Mechanically verified, not eyeballed.** Every replacement asserts its
   target matches exactly once and aborts otherwise; a sentence-level diff
   against a pre-edit copy confirms only intended fields moved. A partial
   string match silently corrupting the canonical record is the failure mode
   being defended against.
5. **Re-render, then re-run the gate.** The sidecar is the record; the HTML is
   derived and must be regenerated from it.

Method note: fixing em dashes *first* and running the humanizer *second*
introduced a defect the second pass then caught — an em-dash replacement
created the staccato fragment "That caveat matters.", which is itself a
flagged pattern (§31). Run the style passes together, or expect the second to
clean up after the first.

## 2026-08-09 — A run that keeps publishing must still be able to raise an alarm

1. **The 2026-08-07 credit exhaustion published as a clean day.** Run 105 hit
   `invalid_request_error: credit balance is too low` after analyzing 24 of 36
   articles. Because some work landed, `account_block_total_failure` was False,
   the pipeline exited 0, the site deployed, and step 8 committed *"State: mark
   daily run 2026-08-07"*. Nothing in the repo said otherwise until run 106 the
   next day analyzed zero articles and tripped the total-failure path. The
   outage was two days old when found.

2. **Three independent mechanisms each did the right thing and the day still
   went unnoticed.** `pipeline.py` wrote the billing marker (it fires on any
   account block, partial or not). The workflow's marker-commit step was gated
   on `failure()`, so it never ran. Step 6 stages only `pla_watch.db output/`,
   so the marker died with the runner. Each piece was locally correct; the seam
   between them leaked.

3. **Standing rule: partial degradation must be recorded in a place that
   survives the runner, and must be loud.** Publishing through a partial
   failure is correct and stays. But "kept publishing" is not "was fine," and
   the audit trail has to distinguish them. Concretely: `scrape_runs.status`
   gains `'degraded'` and `complete_scrape_run()` is always passed an explicit
   status; the marker-commit step runs on `always()`, guarded by a working-tree
   diff so it is a no-op on clean days.

4. **The alarm runs last, and only notifies.** A new Health gate step sits
   after deploy and after the success marker, so it can never block a publish
   that was otherwise fine. Its sole purpose is to fail the run so GitHub's
   notification reaches a human. Anything that wants to stop a deploy belongs
   in `validate_output.py`, not here.

5. **Corollary: a green run is evidence of nothing unless something is checking
   liveness.** MOD China last produced on 2026-07-10 and was silent for four
   weeks without a single failed run, because PLA Daily supplies ~87% of
   articles and the totals never moved. `scripts/check_source_liveness.py` now
   fails the gate on any active, non-inert source silent past a threshold.
   Acknowledging silence means adding the slug to `KNOWN_INERT` **with a
   reason** — a deliberate, reviewable act, not a config toggle.
   *(Superseded 2026-09-20: `KNOWN_INERT` is gone. Inertness is declared by
   `IS_STUB` on the adapter or `enabled: false` in the desk manifest, and the
   gate derives it.)*

6. **An empty scrape had two meanings and recorded neither.** `get_article_urls()`
   catches listing-page fetch failures per section, logs a warning and
   continues, so "published nothing today" and "could not reach the site"
   both produced `[]`. `BaseScraper.failed_fetches` now records URLs whose
   retries were exhausted and the pipeline appends them to
   `scrape_runs.errors`. **Standing rule: when a stage can return empty for
   both a normal and a defective reason, it must record which.**

7. **The DB reconciler merges rows, not schema — a migration does not survive
   a merge from origin.** Found the hard way while landing this work: after
   `scripts/migrate_status_degraded.py` relaxed the `scrape_runs.status` CHECK
   and the change was committed, rebasing onto `origin/main` reverted it. The
   driver reconciles article and run *rows* and takes the published side's
   file, so origin's older schema came back wholesale with no conflict, no
   warning, and a correct-looking row count. Had it gone unnoticed, CI's first
   `'degraded'` write would have thrown `IntegrityError`.

   **Standing rule: a schema migration must be re-applied and re-verified
   AFTER the final rebase, immediately before pushing — never only before.**
   The check is one line:
   `sqlite3 pla_watch.db "SELECT sql FROM sqlite_master WHERE name='<table>';"`
   Migration scripts must be idempotent so this is always safe to repeat.

8. **Liveness thresholds are per-source, and set from the source's own
   publishing rate.** A flat 7-day rule marks a source that genuinely
   publishes twice a month as dead every other week, and an alarm that cries
   wolf is worse than no alarm. `SILENCE_THRESHOLD_DAYS` overrides the
   default per slug; MOD China sits at 21d, measured from 28 distinct publish
   dates across three months on its own listings — deliberately measured from
   the *source*, never from our collection, which is the thing under test.

## 2026-08-04 — A screening decision is data, and the reconciler must carry it

1. **The DB reconciler silently discarded 46 relevance decisions.** Its
   analysis backfill fired only on `l.analyzed_at IS NOT NULL`, but a relevance
   *rejection* writes `passed_relevance` and leaves `analyzed_at` NULL — as do
   translation and summary failures. Merging `origin/main` into a branch that
   had just screened the No. 12 window returned 43 rejections and 3 failures to
   the unscored pool. Caught only because the window was measured immediately
   after the merge and read 46 unscreened where it should have read 0.

2. **Every gate passed while it happened.** The merge kept every article, every
   URL and every id — the existing gates check exactly those. A reverted row is
   byte-indistinguishable from one that was never screened, so nothing could
   see it. **Standing rule: a decision that cost a paid call is data, and the
   reconciler must be gated on decisions, not just on rows and ids.**

3. **Two costs, both silent.** The scores and reasonings are the audit record
   the project preserves verbatim (see `backfill_translations.py`), and the
   articles return to the queue to be screened and paid for a second time, with
   no guarantee the second answer matches the first.

4. **Corollary: verify the domain invariant after any DB merge**, not just that
   the merge exited clean. `passed_relevance IS NULL` counts before and after
   are the cheap check.

## 2026-08-03 — The deploy gate compares the DB to output/, not output/ alone

1. **A site missing a sixth of its analyzed corpus passed the gate four times.**
   The 07-30 translation backfill wrote 117 analyzed articles to
   `pla_watch.db`; the reconcile merge driver carried them onto `main`; nothing
   re-rendered. `validate_output.py` checks 1–7 all read `output/` in
   isolation, so the shortfall was invisible to it and to CI, and 117 articles
   stayed unpublished through every deploy from 07-30 to 08-03. Measured
   2026-08-03: 672 analyzed in the DB, 555 rendered pages, gap constant at 117
   across `a1fff19`, `778d597`, `0f963fa` and `ffb5bf1`.

2. **The gap is structural, not a one-off.** Any path that writes the DB
   without re-rendering reproduces it: the two backfill scripts, a reconcile
   merge, or a hand-merge of two DB lineages. The daily pipeline is not the
   guard — it renders correctly from whatever DB its own runner holds (verified
   in sync at `db71841`: 555 analyzed, 555 pages), so rows arriving by any
   other route are simply never drawn.

3. **Standing rule: a validator that reads only generated output cannot
   certify that output is complete.** `validate_output.py` check 8 now compares
   analyzed articles in the DB against rendered pages. Analyzed-but-unrendered
   is **fatal** (it is always a defect, and `site/generator.py` fixes it in one
   command); rendered-but-not-in-DB is a warning (the generator prunes stale
   pages itself). The check skips when the DB is absent or a non-default output
   dir is passed, so validating a copied or deployed tree still works.

4. **Corollary for backfills: re-render before calling one done.** A backfill
   that only writes the DB has published nothing. Run `site/generator.py` and
   the gate afterwards, in that order.

## 2026-08-02 — The backlog is drained live-window-first, not FIFO

1. **Plain FIFO buries exactly the articles an edition still needs.** Both
   backlog queries in `storage/db.py` ordered by `id`, so a deferred article
   joined the back of a ~1,180-deep queue draining ~18/run. Measured on the
   reconciled database: the recovered 07-30/07-31 articles sat at queue
   position 1,178 — **66 runs**, roughly two months — so they could not be
   screened in time for edition No. 12, the edition covering their own week.
   Meanwhile the whole 30% backlog reserve was spent on May and June material
   that no unwritten edition can use. **Standing rule: recency-critical
   material is screened before archive material.**

2. **`LIVE_BACKLOG_DAYS` (default 14) splits the unscored queue.** Articles
   scraped within the window go first, oldest-first among themselves so a week
   fills chronologically; everything older keeps FIFO behind them. Same
   measurement after the change: position 168, **10 runs**. The archive is
   deferred, never starved — once the live tier drains, FIFO resumes as before.
   14 days covers the current edition window plus a week of slack for a late
   draft.

3. **`pending` (passed relevance, analysis unfinished) keeps absolute
   priority.** It is small — 74 rows — and those articles have already paid for
   a relevance call, so finishing them is the cheapest analytical output
   available. The live/archive split applies only to `unscored`.

4. **The ordering fix does not rescue edition No. 12 by itself.** Ten runs is
   still ten days. 156 articles in the No. 12 window remain unscreened; a
   one-off catch-up run costs ~$2.82 (screen all 156 at Haiku ~$0.30, analyze
   the ~68 expected to pass at Sonnet ~$2.52). **Structural fixes prevent the
   next occurrence; they do not repair the current one.**

## 2026-08-02 — git cannot merge `pla_watch.db`; reconcile by url, with origin authoritative for identity

1. **A diverged `pla_watch.db` must never be resolved by git.** CI writes the
   database to `main` on a schedule while humans work on local branches, so
   both sides routinely advance from one base. Git sees a binary file and can
   only offer "take mine or take theirs" — and either choice silently destroys
   a day of collection. On 07-30→31 both sides had independently allocated
   article ids from 2727, so origin's article 2731 and the branch's 2731 were
   **different articles**; nothing in `git status` shows that, and either
   resolution loses 40 or 80 articles. **Standing rule: reconcile by `url`
   (the table's UNIQUE key), never by id, and never with a merge driver.**
   `scripts/reconcile_db.py --from-git` does this and re-derives its inputs
   from refs, so it stays correct after CI advances `origin/main` again.

2. **Origin is authoritative for identity; local rows are the ones that move.**
   Origin's ids are already published as `output/article/<id>.html` and
   referenced by the sitemap and feed, so renumbering them breaks live URLs.
   Local capture rows have never been rendered — `--no-analysis` does not
   generate the site (07-31 ruling 1) — so they are the safe side to
   renumber. The merge is therefore deliberately asymmetric, and the
   no-id-drift gate enforces it.

3. **A reconciliation is not landed until its gates pass.** The script exits
   non-zero unless foreign keys, integrity, duplicate urls, id drift, and url
   loss *from both sides* all check out. A merged database that loses a row
   from either parent is a failed merge, not a compromise.

4. **The 07-31 coverage disclosure overstated edition completeness.**
   `methodology.html` told readers editions No. 1–11 drew on "about
   three-fifths" of the relevant material. By the method the passage itself
   states — applying the historical relevance-pass rate to what was never
   screened — the figure is 534 analyzed against ~1,184 estimated relevant
   (697 known + 43.5% of 1,119 unscreened), i.e. **a little under half**.
   Three-fifths would require the unscreened backlog to pass relevance at
   ~17% against 43.5% observed. Corrected, and the method is now stated
   explicitly rather than gestured at. **Standing rule: a published
   completeness figure carries its derivation.**

5. **This is the fourth divergence of this shape**, after the 07-12→16
   uncommitted passes, the 07-17 reconcile, and local `main` drifting 10 CI
   commits behind on 07-30. The recurrence is structural, not careless: a
   mutable binary committed to git and written by two authors cannot be
   made safe by discipline alone. **Resolved by ruling 6 rather than by
   asking people to remember.**

6. **The reconciliation runs as a git merge driver.** `.gitattributes` maps
   `pla_watch.db merge=reconcile-db`, and `reconcile_db.py --merge-driver`
   implements it, so `git merge` performs the row-level reconciliation instead
   of raising a binary conflict. Verified by replaying the 07-30→31 merge: the
   driver resolved it unaided, 0 conflicts, and produced digest `b80e813b` —
   identical to the hand-resolved result.

7. **The published side is identified by content, never by ours/theirs.** The
   merge is asymmetric, but git's ours/theirs says nothing about which side is
   published: merging `origin/main` into a branch makes origin *theirs*, and
   merging a branch into `main` makes it *ours*. Reading identity off position
   would, half the time, renumber the published side and silently repoint every
   `output/article/<id>.html`. The driver hashes both candidates against the
   blob at `origin/main` instead — which is also correct under rebase, where
   ours/theirs invert again. **If neither side matches, the driver refuses and
   leaves a normal conflict.** Guessing at identity is worse than conflicting.

8. **`.gitattributes` names a driver but cannot define one**, so every clone and
   every CI runner must run `--install-driver` once or the mapping silently
   degrades to a binary conflict. The daily workflow registers it after Python
   setup (the script imports only the standard library, so it needs no
   dependencies). The interpreter comes from `sys.executable`, not a hardcoded
   `.venv/bin/python` — CI has no `.venv`, and a fixed path would leave the
   unattended case, where a conflict is most expensive, unprotected.

## 2026-07-31 — An uncommitted template is not a publish guard; account-level API failure is not an article-level one

Four rulings from hardening the pipeline after the 07-30 spend incident.

1. **Leaving a template uncommitted does NOT prevent it from publishing.**
   The 07-30 session left the methodology coverage disclosure as an
   uncommitted working-tree diff, reasoning that an uncommitted file cannot
   reach production. That reasoning is wrong. `site/generator.py` renders
   from the **working tree**, and CI commits `output/`. A scrape-only
   capture run on 07-31 rendered the unreviewed draft straight into
   `output/methodology.html`; had that run been CI, the draft would have
   published. **Standing rule: the only thing that keeps unreviewed copy
   off the site is not rendering it.** `--no-analysis` now skips site
   generation entirely, for this reason and because regenerating from a
   knowingly-incomplete DB rewrites the public record from a partial view.

2. **`DAILY_ANALYSIS_CAP` 40 → 55 (analyst-approved).** The sizing rule is
   now explicit: fresh scrapes get `(1 - BACKLOG_RESERVE_FRACTION) × cap`
   slots, so break-even against a scrape rate S requires
   `cap ≥ S / (1 - reserve)`. Measured intake is 32–40/day (avg ~37) over
   07-26→07-31, so at a 0.3 reserve break-even is 37 / 0.7 ≈ 53. **40 was
   still below it** — the 07-30 run deferred 9 fresh articles. At 55 the
   deferral warning goes silent at typical intake and ~18 slots/run drain
   the backlog (~63 days for the current 1,130).

3. **An account-level API failure must abort the run, not iterate.** When
   the spend limit hit on 07-30, nothing distinguished "this article
   failed" from "the account is blocked", so the pipeline made 40 further
   doomed calls and the translation backfill made 60. `FatalAPIError` now
   marks account-level failures (401/402/403, or a message naming a usage
   limit, credit balance, billing, or quota) and every caller aborts the
   batch on it. **429 is deliberately NOT fatal** — rate limits are
   transient, and aborting on them would be a regression. The billing
   marker now keys off this definitive signal rather than inferring
   credit exhaustion from "everything failed".

4. **Never write a record that satisfies the writer but violates the gate.**
   The 07-30 session fixed the blank-summary bug in the backfill scripts
   only; `pipeline.py` still wrote `analyzed_at` on any article with a
   translation, regardless of summary. That is the same defect that
   produced 14 damaged rows. The pipeline now requires a non-empty summary
   before marking an article analyzed; without one it stays pending and
   retries.

**Spend pre-flight (`scripts/spend_guard.py`).** Both backfills now
estimate cost from token arithmetic and current published prices, probe
API access with one cheap call before spawning workers, and require
`--confirm-spend` above $5. **The honest limit: the API exposes no
remaining-balance endpoint, so this checks cost, never headroom.** Only
the Console can answer "can I afford this?" — the guard's job is to make
the number visible and acknowledged instead of felt. Verified live against
the active block: the probe caught it and aborted at zero article calls.
Remaining work is estimated at **~$25** (60 translations ≈ $1.88;
1,130 screenings ≈ $23.47), against the ~$50 that was guessed on 07-30.

## 2026-07-30 — No edition for week ending 2026-07-25; the collection gap is recorded, not filled

**Ruling (analyst-approved 2026-07-30): no edition is published for the week
ending 2026-07-25.** The next edition is **No. 12, week ending 2026-08-01**,
on a full seven-day window. Issue numbering stays sequential; the cadence
breaks, and the break is the honest record.

1. **The window has one observed day of seven.** `scrape_runs` jumps from
   run 90 (2026-07-16) straight to run 91 (2026-07-25) — there are no run
   rows at all for 2026-07-17→07-24. The No. 12 window (07-19→07-25) holds
   only 2026-07-25: 29 articles, 8 relevant, 0 model-flagged.
2. **Correction to the 2026-07-25 entry below.** That entry describes the
   outage as scheduled runs failing at "Commit updated database and site
   output." True as far as it goes, but the consequence was understated:
   the runs' DB writes were never persisted either, so the articles for
   those eight days were never captured. The loss is permanent, not merely
   uncommitted.
3. **Backfill was tested and rejected as unsound.** `pipeline.py --date
   <d> --dry-run` retro-scrapes only what the listing pages still surface,
   and recall decays with age. Control: 2026-07-16 was captured live at
   **33 articles**; retro-scraped on 2026-07-30 it yields **3**. Gap dates
   yield 7 (07-20) and 11 (07-24) against a ~35/day live baseline.
   Recovering a recency-biased 10–30% of each day and presenting it as the
   week's observed record would misstate coverage. Standing rule: the
   scraper is listing-bound and **retro-scrape output is never a
   substitute for live collection** in an edition's evidence base.
4. **The cadence-gap warning from `validate_output.py` is expected and
   correct.** Do not suppress it. It is the artifact that records the
   outage; a future reader must be able to see that the week was
   unobserved rather than uneventful.

## 2026-07-30 — API spend limit reached mid-backfill; collection must survive analysis failure

The backfills exhausted the account's configured API usage limit (access
returns 2026-08-01 00:00 UTC). 131 articles were recovered before it hit;
60 translations and 1,057 screenings remain. Three durable lessons, two of
them fixes.

1. **Cause, recorded plainly.** The backfill was authorized on a ~$50
   estimate that was never checked against the account's *remaining*
   headroom on its monthly cap, and the two backfills were run
   concurrently rather than in sequence, doubling the draw. Estimate the
   spend *and* verify headroom before starting a bulk run; run bulk jobs
   one at a time.
2. **CI discarded collection on any pipeline failure — now fixed.**
   `pipeline.py` stores scraped articles before its first LLM call, then
   `sys.exit(2)` on total analysis failure. The "Commit updated database
   and site output" step carries an `if:` with no status function, so
   GitHub implicitly requires `success()` and skipped it — destroying the
   runner with that day's articles still inside. **This is the same
   mechanism that lost 2026-07-17→24**, reached from a different trigger:
   the earlier fix addressed the rebase and derivative churn, not the
   underlying "analysis failure forfeits collection" behavior. New step
   `Persist scraped articles (if pipeline failed)` commits `pla_watch.db`
   **only** — `output/` is deliberately excluded so this cannot become a
   route around the validator gate that keeps a broken render out of
   production. Unanalyzed articles keep `passed_relevance` NULL and drain
   as backlog.
   **Standing rule: collection and analysis are separate stages, and a
   failure in the second must never forfeit the first.**
3. **`pipeline.py --no-analysis`** scrapes and stores without any LLM call,
   for use during an outage or spend block. Note `ANTHROPIC_API_KEY=""`
   does *not* achieve this — `config.py` pops an empty value and falls
   back to `.env`, so the run attempts analysis anyway. 2026-07-30 was
   captured (40 articles) before this flag existed, via a run that failed
   every analysis call.
4. **A blank summary must block the write, not the deploy.** The first
   backfill run kept translations when `summarize()` failed, on the theory
   that a translation is the expensive part. That produced 14 records that
   read as complete but tripped `validate_output.py` rule 6 ("no analyzed
   article has a blank summary") and **failed the deploy gate**. Both
   backfill scripts now treat a missing summary as a reason not to write
   at all, leaving `analyzed_at` NULL for a clean retry. The 14 were
   repaired by clearing `analyzed_at` (translations preserved), which
   removed them from generated output and re-queued them; validator back
   to green at the 9 historical warnings. Rule: never write a record that
   satisfies a script's notion of "good enough" but violates the deploy
   gate's — the gate is the contract.

## 2026-07-30 — The analysis cap sat below the scrape rate; 41% of the corpus was never screened

**The largest of the three 2026-07-30 findings.** 1,119 of 2,720 articles
(41%) had `passed_relevance IS NULL` — never evaluated for relevance at all,
so invisible to every edition and to every count of what the corpus contains.

1. **Mechanism: a starved queue, not a slow one.** `pipeline.py` built
   `queue = new_queue + pending + unscored` and truncated it to
   `DAILY_ANALYSIS_CAP` (15). Every run inserts ~28–35 fresh articles, so
   `new_queue` alone always overflowed the cap and **the slice never reached
   the backlog** — it received exactly zero slots per run, permanently. The
   comment above that code claimed the backlog "drains every run to fill
   capacity… can't stay invisible forever." That claim was false for the
   entire life of the project, and its presence is why the behavior went
   unexamined. Corrected in place.
2. **Two compounding consequences.** (a) The 163 translation failures were
   never retried even once — `pending` was starved by the same slice, which
   is why article id 3 sat unretried for 83 days despite a retry path that
   looked correct on inspection. (b) The unscored pile grew by
   `inserted − cap` ≈ 17–18/day: 1,119 over 66 days, matching the arithmetic
   almost exactly.
3. **Scale of the editorial gap.** At the historical relevance pass rate of
   **44%** (697 of 1,601 scored), the unscreened 1,119 contain an estimated
   **~487 relevant articles** — against 697 relevant articles known. Taken
   with the translation losses, editions No. 1–11 drew on roughly 60% of the
   relevant material actually scraped. No published claim about weekly
   coverage completeness survives this unqualified.
4. **Fixes (analyst-approved 2026-07-30).**
   - `BACKLOG_RESERVE_FRACTION` (0.3): the backlog now gets a guaranteed
     share of the cap instead of zero, and unused new-article slots spill
     to it. This makes the "can't stay invisible forever" claim true.
   - `DAILY_ANALYSIS_CAP` **15 → 40**, above the ~30/day scrape rate. A cap
     below the scrape rate guarantees unbounded backlog growth regardless of
     any reservation — the reservation controls *who* is starved, not
     *whether*.
   - New warning when the cap defers freshly scraped articles. Sustained
     firing means the cap has fallen below the scrape rate again; treat it
     as a capacity alarm, not noise.
   - `scripts/backfill_unscored.py` clears the 1,119. Unlike
     `backfill_translations.py` it **does** run relevance scoring, since
     these articles have no prior score to preserve.
5. **Standing rule: `DAILY_ANALYSIS_CAP` must exceed the daily scrape rate.**
   It is a cost ceiling, and setting a cost ceiling below the intake rate
   silently converts it into a permanent data-loss mechanism. If cost
   requires a lower cap, reduce intake (narrow sources or the keyword
   filter) rather than letting unprocessed articles accumulate unbounded.

## 2026-07-30 — Translation fix: two independent failures, not one

Correction to the diagnosis entry below, which named only the token cap.
Clearing the backlog surfaced a **second, unrelated** failure; both are now
fixed and the entry below stands as the record of the first.

1. **Unescaped inner quotes (genuine formatting drift).** The translation
   prompt instructs the model to preserve quoted rhetorical language
   ("决不", 「」), and a literal `"` inside a JSON string value terminates
   the string early. Example (article 2624): `the border soldier's "pure
   love."` — parse failed at position 1455 of a **complete, untruncated**
   31,132-character response. This is a different bug from the token cap
   and would have persisted after fixing it alone.
2. **Fix: forced tool use for translation.** `Analyzer.translate()` now
   calls `_call_tool()` with an `emit_translation` tool
   (`title_en` / `body_en`) and `tool_choice` pinned to it. Tool inputs are
   serialized and escaped by the API and arrive pre-parsed, so the entire
   class of escaping failure is gone. The translation prompt no longer
   asks for raw JSON. `_parse_json` now serves only the three short-output
   tasks (relevance, summary, categories), whose outputs rarely carry
   embedded quotes.
3. **The pre-existing `_parse_json` TODO was half right, and credit is
   due.** It correctly identified drift on long translations and correctly
   prescribed tool use. What it got wrong: it treated drift as the *whole*
   problem (truncation caused roughly two-thirds of the losses and is
   deterministic, not intermittent), and its alternative suggestion —
   `output_config.format` structured outputs — is not available on
   `claude-sonnet-4-6` and would have required a model change.
4. **Ruling: the translation contract is the tool schema, not prose.** Do
   not reintroduce "return raw JSON" instructions to the translation
   prompt, and do not loosen `_parse_json` to accommodate translation
   output. If a future task emits long free prose, give it a tool.
5. **`stop_reason` is checked before parsing** in both `_call` and
   `_call_tool`. Truncation now raises a message naming the ceiling
   instead of surfacing as a generic parse error — the misdirection that
   hid the token cap for 83 days.

## 2026-07-30 — Translation token cap has silently excluded every long article since launch

**Diagnosis only; no fix applied.** 163 of 697 relevant articles (23%)
passed the relevance gate but were never translated, and so were invisible
to all 11 published editions.

1. **Root cause: `Analyzer.translate()` calls with `max_tokens=4000`**
   (`analysis/analyzer.py:173`) and asks for both `title_en` and `body_en`
   in one JSON object. A long Chinese body cannot render into English
   inside that ceiling, the response truncates mid-JSON, `_parse_json`
   raises, and `analyze()` returns without `title_english`, so
   `pipeline.py:256` skips the write.
2. **The failure is length-determined**, not random. Failure rate by
   Chinese body length: <1000 chars 7% · 1000–2000 17% · 2000–3000 37% ·
   3000–3800 32% · **3800–5000 95% · 5000+ 100%**. No successfully
   translated article anywhere in the DB exceeds 3807 characters.
3. **The retry path is a no-op for these articles.** `analyzed_at` stays
   NULL, so they re-enter the queue via `get_articles_pending_analysis()`
   every run and fail identically with unchanged parameters. Article id 3
   (scraped 2026-05-08) has been retried on every run since launch. The
   comment at `pipeline.py:277` ("a later run retries it") is true but
   misleading — retry without changed parameters cannot succeed.
4. **Editorial consequence, which is the part that matters.** The excluded
   set is not random noise: it is the *longest* PLA Daily pieces — the
   军营观察 features and long-form policy essays that carry the most
   analytical content. Every edition to date has drawn on a corpus
   systematically truncated against its most substantial material. Any
   claim about weekly coverage completeness made before this is fixed
   should be read with that in mind.

## 2026-07-25 — No. 11 (2026-07-18) editorial corrections before publish

Pre-publish QA (editorial-integrity role) failed the edition; corrected
verbatim-from-source and shipped (analyst-approved). Three findings:

1. **Date: "April 2025" → "April 2026" (CRITICAL).** The Y-20B's first
   international flight is dated by the source (PLA Daily, 81.cn/16473227,
   published 2026-07-12) as "今年4月" — this year, April — i.e. 2026, not
   2025. Corrected across dek/signal/opening_note/what_stood_out/
   what_im_watching_next in the sidecar and the four mirrored spots in the
   LinkedIn file. Standing rule reaffirmed: relative time expressions
   ("今年") resolve against the source's publication date, never guessed.
2. **Engine "WS-20": source-"confirmed" → "widely identified as the WS-20"
   (MAJOR).** The source says only "新型国产发动机" (a new domestically
   produced engine) and never names it. The WS-20 identification is
   analyst/open-source attribution and must be framed as such, not
   attributed to the PLA Daily article.
3. **Routine-Baseline named units now traceable (MAJOR).** The frugality
   essay, 80th GA party-branch compliance piece, and Rocket Force
   governance article named in `what_was_routine` were added to
   `source_trail` (16473917 / 16473559 / 16473317, verbatim DB titles,
   is_significant=false). Rule: any named unit/article in edition prose
   must have a source_trail entry, not merely an untraced DB row.

## 2026-07-25 — Committed editorial derivatives are authoritative; no mtime-based regeneration

1. **`site/assets/editorial/derivatives/*` committed files are the build
   truth.** `generate_editorial_derivatives.py` writes a derivative only
   when the file is missing; intentional regeneration requires `--force`.
   Rationale: mtime staleness is meaningless in fresh git checkouts (git
   does not preserve mtimes), and platform-dependent JPEG encoding meant
   CI rewrites never byte-matched the committed files — which dirtied the
   tracked tree and broke every scheduled daily run 2026-07-18→07-24 at
   the `git pull --rebase` in "Commit updated database and site output."
2. **Workflow rebases use `--autostash`** (`daily_update.yml`, all three
   `git pull --rebase` calls) so a stray tracked-file modification degrades
   to a stash round-trip instead of killing the run.
3. If a source image changes, regenerate its derivatives locally with
   `--force` and commit the new bytes in the same change.

## 2026-07-17 — No. 10 final text: revised package adopted, edition badge ruling

1. **The revised draft package (`pla-watch-draft-2026-07-11-revised.zip`,
   Jul 12) is the final approved text of No. 10**, superseding the earlier
   package published first. All seven prose fields (dek, signal, opening
   note, what stood out, why it matters, routine baseline, term explanation,
   watching next) replaced verbatim via the established extraction path;
   round-trip verified against the package. Title, dates, window,
   issue_number, byline, term name, source trail (13/13), media, and covers
   unchanged. No public correction banner: same facts and sources,
   editorial revision only.
2. **The revised package's `edition_label: "Model-flagged"` is rejected.**
   "Model-flagged" is an article-level mechanical triage state;
   the edition classification ("Significant") is the analyst's human
   editorial judgment and stays. The visible model-flagged article count
   remains a separate surface.
3. **The earlier LinkedIn file (article body pasted in error) is replaced**
   by the revised package's 15-line post. Local file only; never posted
   externally by an agent.

## 2026-07-17 — Session recovery, reconciliation onto origin/main, and No. 10 publication

1. **Recovery mechanics.** The 2026-07-12/13/16 uncommitted passes were
   snapshotted onto local-only branch `rescue/unfinished-pla-watch-2026-07-16`
   (three separated WIP commits; `.claude-flow` excluded) and re-applied onto
   `origin/main` in a clean worktree (branch
   `reconcile/unfinished-pla-watch-2026-07-16`). Local `1f0917c` was verified
   by identical patch-id to be the same change as remote `5e92dc4`
   (cherry-picked); it was not merged. Local `main` was left untouched.
   Output was regenerated fresh from the latest remote DB, never carried
   over from the stale snapshot. Rescue WIP commits are safety history only.
2. **No. 10 (week ending 2026-07-11) integrated from the approved draft
   package** (`pla-watch-draft-29148303565.zip`) via
   `backfill_sidecar_bodies.py`: body fields extracted verbatim from the
   analyst-approved HTML (round-trip verified), issue_number 10 assigned,
   author fields normalized from the package's stale
   "Founder & Principal Analyst" to the ruled public identity, trail
   `title_zh` filled by exact URL match (13/13). No prose was composed.
   The edition ships without `executive_readout` / `recurring_threads`
   by analyst instruction, superseding for this edition the earlier
   adopt-from-No. 10 plan.
3. **No. 10 Night Desk veil = `jin-class-type-094-ssbn`**, routed to
   `pw-post` for edition 2026-07-11 only. Grounded: the manifest entry was
   fetched 2026-07-11 and already tied by exact URL to this edition's lead
   SLBM article (81.cn/16472265); PD (U.S. gov via CRS RL33153); duo-navy
   derivative generated deterministically. Its existing home/article
   routes are unchanged; the J-20 homepage atmosphere is unaffected.
4. **`edition_label: "Significant"` kept for No. 10** as the
   analyst-approved edition classification carried by the approved package,
   consistent with Nos. 5, 6, 8, 9. Reader-facing automated counts remain
   "model-flagged" everywhere.

## 2026-07-16 — Homepage atmospheric image decoupled from the model-flagged story

1. **The homepage veil is an atmospheric publication visual, selected only
   by the explicit manifest field `"placement": "homepage-atmosphere"`** —
   never by the daily model, article matching, or flag status. This
   supersedes the veil half of the 2026-07-12 §3 ruling: the model-flagged
   signal card in the hero's right rail still ties to the most recent
   flagged item by exact URL (`_select_home_editorial`, unchanged), but
   the image behind the hero no longer illustrates that story. The two are
   separate layers; the card carries no image, and the image credit never
   carries flag language. Missing/invalid atmospheric entry or derivative
   → text-led hero, card unaffected (`_select_home_atmosphere`).
2. **The homepage atmospheric image is the Chengdu J-20 photograph by
   emperornie** (Flickr photo 44040541250 via Wikimedia Commons, CC BY-SA
   2.0; manifest id `chengdu-j20`), replacing the Jin-class SSBN in that
   role. The Jin-class entry keeps its `home`+`article` routes for the
   signal-card selection and the article-page figure. The duo-paper veil
   derivative is a modified adaptation and remains subject to CC BY-SA
   2.0 including ShareAlike, recorded in the manifest note.
3. **Homepage-only crop mechanics:** `.home-hero .pl-veil` upscales the
   atmospheric image one step past cover (118%) so the manifest
   `mask_focus` (10% 8%) can seat the airframe in the lower-right field;
   mobile (≤900px) resets to cover with its own position (62% 42%,
   `!important` over the inline style). The signal card gains the same
   paper-whisper backing the ledger already had, so its text never sits
   directly on the image. No new motion: the shared veil-in settle is the
   only animation, and reduced-motion/no-JS receive the settled state.

## 2026-07-12 — Production-completion pass: first paint, editorial imagery, prompt hardening

1. **Above-the-fold content never starts at opacity 0.** The reveal system
   keeps `[data-reveal]` for below-fold sections, adds a `data-reveal="art"`
   variant (container always visible; only inner draw-path/ink-node/rule
   primitives animate), and above-fold identity blocks (homepage hero +
   ledger, PW post hero + cover figure, PW index latest-edition module,
   signals header/dashboard, terms head, first archive entries) render
   statically. The observer JS is wrapped in try/catch (failure → `.no-anim`)
   with a post-load in-viewport sweep so no content can stay hidden on
   short pages. Every new component must follow this rule.
2. **Editorial imagery is manifest-only and exact-URL matched.** All
   editorial images come from `site/assets/editorial/manifest.json`
   (curated via `scripts/fetch_editorial_image.py`, which enforces the
   PD/CC0/CC BY/CC BY-SA allowlist from fetch_pla_watch_media). Association
   to stories is by exact article URL or edition date; the manifest's
   category/thread fields are curation context and are deliberately not
   used for automatic matching, so an image can never drift onto the wrong
   story. No match → text-led layout (the designed fallback). Sidecars stay
   canonical: weekly editorial images merge at render time only.
   Every placement carries credit + license + "visual context, not
   evidence" language.
3. **Homepage figure ties only to a model-flagged item** within 7 days of
   the brief date, labeled with the standing "Model-flagged" kicker; the
   ranking language in the Analyst Readout states its mechanical basis
   ("by category priority and relevance; not model-flagged") so automated
   triage is never dressed as editorial judgment.
4. **Byline correction.** Earlier in this 2026-07-12 pass the fallback
   author title in both renderers was changed to "Founder & Principal
   Analyst, China Mil Watch." That change was not analyst-approved and has
   been reverted in `scripts/generate_pla_watch.py` and
   `scripts/rerender_pla_watch.py` before any edition published with it.
   The 2026-07-09 ruling stands: the byline is "Benjamin Yang — Principal
   Analyst, China Mil Watch." The two editions whose sidecars carry no
   `author_title` (2026-05-09, 2026-05-16) render the approved title via
   the fallback constant; no historical sidecar was touched.
5. **Weekly prose mechanics are enforced at draft time, not by rewriting
   history.** PROSE MECHANICS/SYNTHESIS rules added to STYLE_EXTRACT and
   the tool schema; `prose_warnings()` prints non-blocking findings (em
   dashes, banned transitions, stacked "not X but Y") for the human
   reviewer. Editions 1–6 contain 32 such violations and stay as published.
6. **Homepage brief-date demoted to h2** (one h1 per page). The daily
   Analyst Readout now names the record's top-ranked item on no-flag days,
   makes single-source coverage limits explicit, and draws its watch line
   from a fixed per-category table of falsifiable indicators.

## 2026-07-12 — Production visual system: Source-Derived Signal Graphics

Concept A ("Signal Veil") is adopted as the production imagery system on
both surfaces: a duotone crop of the manifest photograph, keyed to the
ground it sits on (paper duotone on Paper Ledger, navy duotone on Night
Desk), shaped by a soft radial mask union so no hard rectangle ever reads
as a conventional photo card. Concept C's Floyd–Steinberg dither is kept as
a secondary "Paper Ledger" fallback, selected per image via the new
optional manifest field `treatment` (`"veil"` default, or `"dither"`).
Concept C's bracketed analyst-mark provenance is used on desktop
(`.src-bracket` / `.nd-src-bracket`); Concept A's compact inline credit
line covers mobile and dense cards. Concept B's tick row (one tick per
Source Trail record, red = model-flagged, with a textual explanation and a
small-screen numeric-only fallback) is retained, but only on Night Desk
surfaces (weekly post hero, index latest-edition module) — Concept B's
photographic strips and ghost edition numeral are rejected as too
decorative for either surface. No conventional photo figure or captioned
image card renders on the homepage hero, article header, weekly hero, or
index module; all four are replaced by the veil/dither system with a
text-led fallback when an image, manifest entry, or derivative is missing.
Derivatives (`{id}-duo-paper.jpg`, `{id}-duo-navy.jpg`, `{id}-dither-ink.png`)
are generated deterministically at build time from the manifest's source
images (Pillow: grayscale + autocontrast, duotone colorize or Floyd–Steinberg
dither; same input produces identical output bytes) via
`scripts/generate_editorial_derivatives.py`, committed to
`site/assets/editorial/derivatives/` and copied to the output tree
alongside the source images. The manifest remains the sole source of
editorial-image metadata; sidecars are untouched. A missing image,
manifest entry, or derivative always falls back to the existing text-led
layout, never a broken reference.

## 2026-07-11 — Analyst decisions: metadata fields, labeling, commit sequence

1. **`executive_readout` adopted** beginning with Edition No. 10: optional
   sidecar field, 2–4 bullets, manually authored by the analyst at publish
   time. It must never be synthesized automatically — not from the week's
   records, not from prior editions. Render-if-present; historical editions
   stay unchanged. (Implements ROADMAP T5.)
2. **`recurring_threads` adopted** for Continuity Strip Phase 2: optional
   sidecar field carrying slugs from the controlled vocabulary in
   docs/VISUAL_AND_MOTION_SYSTEM.md §4. Assign a slug only when the edition
   *materially analyzes* the thread (a standing section engages it) — never
   for passing mentions; typical count 0–3 per edition, and editions with
   none stay empty. New slugs require a DECISION_LOG entry. Historical
   backfill only by re-reading published edition text, never from memory.
3. **"Model-flagged" ratified as the only reader-facing label for automated
   classifications**, with the standing concise explainer ("a triage cue
   produced by software, not an editorial judgment"). Verified 2026-07-11:
   every automated surface already renders "Model-flagged" (daily article
   kicker, archive badge/filter, signals dashboard, weekly counts). The
   analyst-assigned *edition* badge (Significant / Routine / Pilot) is
   editorial, not automated, and is exempt — it keeps its name. Internal
   identifiers (`is_significant`, `n_significant`, CSS class names) are not
   reader-facing and stay unchanged.
4. **Commit sequence approved** for the current working tree: (a) docs +
   Claude operating system → (b) frontend source/templates/scripts →
   (c) regenerated output → (d) validation/cleanup fixes where needed.
   Nothing committed until the analyst reviews the staged plan.

## 2026-07-11 — Project operating system established

Durable doctrine now lives in six docs (product/editorial, design system,
visual & motion, architecture & publishing, agent workflows, roadmap);
CLAUDE.md is a compact pointer file; PROJECT_STATE.md is state-only.
Constraining rulings made in this pass: the dual-surface identity (Paper
Ledger / Night Desk) is confirmed doctrine, with per-surface crimson values
kept deliberately distinct; crimson is reserved for analytical signal;
IBM Plex Mono is capped at one-line metadata; photo-overlay cover PNGs are
demoted to og:image duty in favor of generated SVG Edition Plates (ROADMAP
T2); docs/ROADMAP.md supersedes DESIGN_BACKLOG.md; the skillui-extracted
design skills were retired in place as inaccurate (docs/DESIGN_SYSTEM.md is
authoritative); README/METHODOLOGY/style_guide OSINT phrasing was aligned
with the 2026-07-10 identity decision. New sidecar fields may only be
optional and render-if-present (executive_readout, recurring_threads —
pending analyst adoption).

## 2026-07-10 — Public identity language: Mandarin-source monitoring, not OSINT

The daily site's title, meta descriptions, masthead kicker, footer, and
methodology intro described the project as an "open-source intelligence
tool/pipeline." Replaced everywhere with the project's identity statement:
"independent Mandarin-source monitoring and analysis project tracking Chinese
military and security reporting from official and authoritative PRC sources."
Rationale: matches the stated identity, avoids intelligence cosplay, and drops
the "tool" framing. The "Signal Posture: Elevated/Routine" homepage chip
(driven solely by model flags) was replaced with the literal flag count for
the same reason. Reversal requires an explicit decision, not copyediting.

## 2026-07-10 — "Model-flagged" label extended to the daily site

The 2026-07-10 weekly-page rename ("significant" → "model-flagged") left the
daily surface inconsistent ("Significant" stat, "Analytical signal" kickers,
"Significant only" filter, signals-page labels, readout strings). All
user-visible daily labels now say "model-flagged"; underlying DB fields,
sidecar counts, and stats are untouched. Explainer copy added at each surface
("a triage cue, not an editorial judgment") linking to
methodology.html#model-flagged, which now documents a five-layer ladder:
scraped record → model processing → model flag → analyst judgment → weekly
brief. The methodology explicitly states the homepage daily readout is
assembled automatically (pipeline output, not analyst prose).

## 2026-07-10 — Homepage carries a real latest-edition module

`site/generator.py` now reads the newest weekly sidecar
(`_load_latest_pw_edition`) so the homepage sidebar shows issue number,
week-ending date, title, and dek instead of a generic CTA. Display-only: the
leading "The PLA Watch: " title prefix is stripped for the module; nothing
missing from a sidecar is invented. PLA Watch archive entries anchor on the
issue number and show a distinct-source count derived from the trail;
month grouping deferred at 9 editions.

## 2026-07-10 — n_significant means model-flagged, and is now labeled so

Traced: `n_significant` is computed by `generate_pla_watch.py::compute_stats`
as the count of `is_significant` articles among the week's relevance-passing
DB articles at generation time; `is_significant` itself is set per article by
the LLM categorization step (`analysis/analyzer.py::categorize`, conservative
~1-in-20 rubric). It is a model flag over the monitored week, not editorial
judgment and not a property of the curated source trail. Verified: edition 2's
published count (3) exactly matches the DB's model flags for 2026-05-10→16;
edition 1's count (1) matches the flags analyzed before the pilot was
generated (the 2026-05-07 Wei Fenghe verdict article; three 2026-05-09
articles were flagged at ~14:13 that day, after generation). Ruling applied:
counts are technically valid and stay unchanged in sidecars; the public label
"N significant" was misleading and is renamed to "N model-flagged" in
`pla-watch-post.html` (hero meta, snapshot stat, snapshot bar + legend,
sidebar row), `pla-watch-index.html`, and `pla-watch-archive.html`; weekly
pages rerendered from unchanged sidecars. This coexists with the 2026-07-10
ruling that editions 1–2 had no editorially significant articles: the trail
carries editorial selection, the count reports the pipeline flag. Daily-site
per-article "Significant" badges (backed by displayed model reasoning) were
left as is — separate surface, analyst's call if they should follow.

## 2026-07-10 — Analyst rulings on historical gaps

- `the-pla-watch/linkedin/2026-05-10.txt` is most likely the pilot edition's
  LinkedIn post under its publish date. Left unrenamed.
- Editions 1–2 trails carry no `is_significant` flags because no significant
  articles arose those weeks. The n_significant counts (1, 3) in early
  sidecars are pipeline auto-counts; reconciling them is the analyst's call.
- 2026-06-20's missing "Why It Matters" section stays as published.

## 2026-07-10 — Original Chinese headlines in the source trail

Trail entries carry `title_zh`, sourced only from the daily-monitoring DB's
`title_original` by exact URL match (100% coverage, all 9 editions).
`generate_pla_watch.py` includes it for new editions; the backfill tool fills
history. Chinese text is never composed, retranslated, or fuzzily matched.

## 2026-07-09 — Sidecar JSON is the canonical edition record

Sidecars now store full body text alongside metadata and the source trail.
Rationale: 7 of 9 sidecars had no body fields, so the "safe" re-render script
would have silently replaced published prose with empty pages. Body text was
backfilled by extraction from the published HTML (verified verbatim — a
round-trip check confirmed every paragraph identical) and
`generate_pla_watch.py` writes body fields at publish time.
`rerender_pla_watch.py` refuses empty-body sidecars without
`--allow-empty-body`.

## 2026-07-09 — Both weekly renderers share one Jinja environment

`scripts/pw_env.py` with autoescape ON (the generator previously rendered
unescaped model output) plus `format_date` and `inline_markup` filters.
`inline_markup` whitelists bare `<strong>`/`<em>` because the 2026-05-16
sidecar carries literal emphasis tags; everything else is escaped.

## 2026-07-09 — Date display convention

Reader-facing week-ending labels use "4 July 2026"; ISO `YYYY-MM-DD` is kept
in tabular/meta contexts (covers range, snapshot sub-labels, JSON). Do not
mix within one label.

## 2026-07-09 — Historical data gaps are warnings, never fixed by invention

Missing per-item trail dates (editions 1–3), missing LinkedIn files
(editions 1–3), missing `is_significant` flags (editions 1–2), the pilot's
2-day window, and the 2026-06-20 missing "Why It Matters" section stay as
recorded facts + validator warnings. Only two normalizations were allowed:
`label`→`title` key rename (same string) and pilot trail `source` filled from
its single-entry `sources_seen` (what the published page already displayed).

## 2026-07-09 — Public role title

"Principal Analyst, China Mil Watch" everywhere (scripts, sidecars, pages).
Bio phrase: "principal analyst at China Mil Watch".

## 2026-07-09 — Issue numbering

Chronological No. 1–9 assigned from week-ending order, stored in sidecars,
displayed as "Vol. I · No. N", validated unique + chronological. New editions:
1 + count of earlier sidecars.
