# Operator guide for the editorial lead

This guide covers an ordinary week. It needs a web browser, Word, and a way to reach the owner and the site's engineer. Agree on that way with both of them before the first week. Telephone numbers and addresses are kept out of this public file; the owner must give them to you privately. Who stands in when the owner or the engineer cannot be reached is not yet decided. The owner alone approves Briefs, corrects issued articles, decides source rights, authorizes spending, and changes access or permissions ([AGENTS.md](../AGENTS.md)).

## Start here
Open the [daily page](https://github.com/VSSpowerlifting/ipr-source-evidence-private/issues/81). It is the open issue (a message page on GitHub) titled **Daily page** in the private evidence repository (a project folder on GitHub), and it is rewritten every night. GitHub may start that job several hours late.

- **Access:** reading it needs a GitHub account with access to that private repository. Whether the editor gets that access is an owner decision that has not been made. Until then, ask the owner or the engineer to send you the page. Keep its text private.
- **Read the first line first.** It gives the time after which the page is out of date. After that time, or if no such issue exists, treat everything as unknown and tell the engineer.
- **Then read** "Does anyone need to do something today?" and do what it says. A numbered item under that question goes to the person it names. Also send any item under "Waiting for repair" that you have not sent before, to the person it names.
- **If the page does not open,** treat everything as unknown and tell the engineer. Check the public site yourself, and use "Urgent escalation" below if it is down.
- **If the page and another place disagree** (the public site, an email, or a message), tell the engineer both statements and act on neither.
- The page sends no alert. It does not cover the private backup. It reports the daily check of three of the four GitHub access keys, not the fourth or any other key. It does not judge whether a summary or a Brief is right.
- Anyone can read the public site: <https://indopacificrecord.org>.

## Urgent escalation
- **Urgent means:** the site is down or shows private material or personal information, a public page attributes something false to a person or government, a key may have been exposed, or a publisher or lawyer has complained.
- **Do:** contact the owner directly, then the engineer. Give the page address, what you saw, and the time. Keep a screenshot.
- **Leave alone:** do not reply to the complainant, post about it, or change anything.
- **Who acts:** the owner decides; the engineer acts.
- **When to look again:** as soon as possible. If neither has answered, try again by another route.

## Ordinary week
- **You see:** "No. You have nothing to send today." or "No repair is urgent." under the first question on most days, a table of what is new on each desk, and sometimes "Waiting for repair".
- **Still works:** the site gathers new material, writes machine summaries, and publishes without you.
- **Do:** read the page each weekday. Open a few of the new items and check that each one reads sensibly and links to the official source. Send any item under "Waiting for repair" that you have not sent before. It goes to the person it names, the engineer or the owner. The page does not mark which items are new. To recognize one that you already sent, compare the sources it names, the problem, and the person it names. Send it again if any of these changed. In "IPR's records last gained something new from it on (date)", the date is the day something from that source was last added to IPR's public records. It is not the date printed on an item, and it does not show what has not been released. It changes whenever something new is added, so a new date alone is not a new problem. For the Bureau of Industry and Security, the page instead dates the newest reading of its list in those records.
- **Leave alone:** items that the site's publication checks have stopped. The page calls them stopped items.
- **Who acts:** you read and report; the engineer repairs.
- **When to look again:** the next page. If a repair item is still listed after a week, ask the person it names for a date.
- **Korea original texts:** the page counts those waiting to be published and sometimes says why. Leave the hold in place; the ministry's official links remain available. While originals are waiting, the page lists a numbered item for the owner if an official licence page changed, and one for the engineer if it could not read why the latest attempt failed. If the latest two or more attempts failed, the page lists one item under "Waiting for repair". It names the owner when the latest attempt could not read a licence page, and the engineer otherwise. After any other single failed attempt there is nothing to send: the site tries again every day.

### Taiwan in the weekly Brief discussion

Use the [Taiwan Desk source guide](https://indopacificrecord.org/taiwan.html#source-guide)
when reviewing a Taiwan lead. The daily page labels this desk **Manual research**.
Nobody has scheduled a collector. A blank week cannot establish that the
authorities issued no statement.

1. The editor handling the lead opens Coast Guard news for a reported encounter
   and the Maritime and Port Bureau notices for restrictions on shipping.
   Record who issued each account, its original URL, the publication date,
   and the time and place of the event. Check whether a later notice supersedes it.
2. Compare Taipei’s account with the other party’s account of the same episode.
   Keep each party’s vessel counts, reporting window, and jurisdictional claims
   attributed. For a procurement story, check the ministry’s milestone against
   the Legislative Yuan’s budget review. Distinguish payment from delivery.
3. Bring the strongest supported finding and any discrepancy to the existing
   Brief discussion. Use the [manuscript workflow](#draft-revision-word-manuscript-to-published-brief)
   for a selected story. Leave Chinese publications on the China Desk. After
   release the maintainer can add the published Brief slug to the Taiwan
   reading list in [the registry](../desks/registry.json) without editing the issue.

## Late publication
- **You see:** "Daily update: Not finished" or "No", or "Public site: Partly", "No", or "Unknown".
- **Still works:** the site keeps its last good version, and saved material is kept.
- **Do:** for "Not finished", read the next page. For "No", "Partly", or "Unknown", send that line to the engineer.
- **Leave alone:** do not ask for several updates to be started. Each one can cost money.
- **Who acts:** the engineer.
- **When to look again:** the next page. The site is also scheduled to be republished every three hours, but GitHub has recently started only about three of those runs a day.

## The GitHub run list
An ordinary day does not need it. It is the **Actions** tab (the list of automatic jobs and their results) of this project's [public repository](https://github.com/VSSpowerlifting/IndoPacificRecord/actions). Without signing in, you can see the list, each run's job names, and its notes under "Annotations". To open a step, sign in with a free GitHub account, then click the run, the job, and the step. In the list, a run on a proposed change says "Pull request".

Green means that a run did not fail, not that it published something. Red does not mean that nothing was published: a run can save or publish material and then fail. For a red run that is not on a pull request, read the next daily page and do what it says. If it does not explain the failure, send the engineer the run's name and date.

| Name in the list | What it is |
|---|---|
| Daily PLA Watch Update | Gathers new material and publishes it. It has five start times a day. A run whose step "Scheduling guard" says `should_run=false` did nothing. After `should_run=true`, a green run put the newest version online, except a desk held at its old pages (the next Publish site run reports it). So did a red run whose only failed job is "Source health alert (site published)"; follow its alert up like any red run. |
| Publish site | Puts the newest version online. |
| pages build and deployment | GitHub's own step that serves what Publish site sent. |
| Names with "Verified", "release", or "Original Text" | Release prepared material to the site. |
| Names with "Shadow" or "attestation" | Collect or check material from one source. "Vietnam Ministry Shadow Collection" can also release it to the site. |
| GitHub token expiry check | Checks three of the access keys. |
| Names with "handoff" | Prepare drafts and send them by email. |
| PR offline checks, and any run on a pull request (a proposed change) | Tests of a change. A run on a pull request publishes nothing, so if it fails, nothing reached readers and you have nothing to do. If PR offline checks fails on a change already merged (added to `main`, the live version of the project; not a pull request), tell the engineer. |

A green **Publish site** run has read the live site back, so its changes were being served when it finished, or a newer publication had replaced them. GitHub usually builds the pages in about a minute after the run sends them. To see whether it changed anything, open the step "Render, check, publish and read back the newest main": `"published": false` means that this run had nothing new to send. `"published": true` means that it sent changes.

## Wrong content on the site
There is no takedown button. A published record can be hidden from the site, but only by an engineer, after the owner decides.

- **You see:** a wrong fact, name, date, translation, link, picture, or credit on a public page.
- **Still works:** the rest of the site.
- **Do:** tell the owner. Give the page address, quote the wrong words, and add the address of the official source. Send the same three to the engineer.
- **Leave alone:** do not promise a reader a removal or a correction, and do not edit anything.
- **Who acts:** the owner decides whether to correct, withdraw, or leave the page. For a withdrawal, the owner also approves the public notice of one or two short sentences. The engineer carries it out ([steps](#withdrawing-one-record)). Some corrections need new engineering first.
- **What a withdrawal does:** the record leaves the lists, desk pages, and search. Its old address shows the date and the notice. Nothing is deleted, so the owner can reverse it.
- **What it does not do:** it does not erase anything. The text and the source address stay in the public repository and its history, and copies made by others stay too. A Brief that quotes or cites the record keeps its own words and its outside link, and only the owner can change a Brief.
- **If the engineer says that a withdrawal is held:** it has not taken effect, so treat the record as still on the site. Tell the owner, ask the engineer what has to change, and do not promise a date.
- **Correcting a published Brief:** only the owner decides. The engineer changes the text, and the owner confirms the new version in a new reply. Step-by-step instructions are not yet written; [one credit correction](LAOS_NO18_CREDIT_AMENDMENT_2026-10-13.md) is a worked example.
- **When to look again:** ask the engineer when to reload the page, then reload it and check it.

## Failed source
- **You see:** a numbered item or a "Waiting for repair" item naming a source, for example "new material is not coming in".
- **Still works:** everything already published, and the other sources.
- **Do:** send a numbered item under the first question to the engineer. Send a "Waiting for repair" item when you have not sent it before.
- **Leave alone:** do not write that the publisher was quiet, and do not treat that desk as complete.
- **Who acts:** the engineer.
- **When to look again:** the next page.

## Blocked source (the publisher refuses access)
- **You see:** "blocks computer programs from reading it" or a message about a publisher's block. A refusal that the owner has not accepted is a numbered item that says the publisher's website refused IPR's collector. Send it to the engineer, who tells the owner.
- **Still works:** earlier items and every other source.
- **Do:** leave the hold in place. Mention the gap in any work that relies on that desk. You may read the publisher's page yourself as an ordinary visitor.
- **Leave alone:** never work around the block, and never ask anyone to.
- **Who acts:** only the owner can decide what happens to the source.
- **When to look again:** when the owner raises it.

## Expired permission or key
A key is a password that one of the site's automatic jobs uses. A permission is the legal basis for using a publisher's material.

- **You see:** a numbered item for the owner when the daily check of three access keys fails, or "Access keys: **Unknown.**" when no recent check can be read. The item gives the address of the failed run. The run names each key with a problem and says what to do; it can also fail for a reason that is not a key. The page does not show the fourth GitHub access key, which is checked elsewhere. Each check fails from 14 days before a key expires, and GitHub emails the account holder. No check covers other keys, such as the ones for the AI service, so you may see nothing until new items stop arriving.
- **Still works:** everything already published. Some new material may stop until the key is replaced.
- **Do:** if you learn of an expiry, or of a publisher's new terms or complaint, tell the owner the same day.
- **Leave alone:** never ask for a key or send one in a message.
- **Who acts:** the owner opens the failed run, renews a key only if the run says to, and decides permissions; the engineer confirms that the job works again.
- **When to look again:** the next page after the owner says it is renewed.

## Failed backup
- **You see:** only "Private backup: not covered here." on the daily page. GitHub's failure email is the alarm.
- **Still works:** the site, and the earlier backup copies.
- **Do:** if you see or are forwarded a failure email, send it to the engineer.
- **Leave alone:** do not ask for an older copy to be restored. Restoring needs the owner's decision.
- **Who acts:** the engineer. GitHub runs the backup as a task made of several jobs. The backup is current only if the job named `backup` passed within about 30 hours. A passing mark on the whole task does not show that, because some runs skip that job.
- **When to look again:** ask the engineer the next day.

## Missed schedule
- **You see:** "The update for (date) was missed or is badly late", or a page past the time on its first line.
- **Still works:** the public site keeps its last good version.
- **Do:** tell the engineer which date is missing.
- **Leave alone:** do not start runs. A missed day is disclosed, and it is never filled with invented material.
- **Who acts:** the engineer.
- **When to look again:** the next page.

## Draft revision (Word manuscript to published Brief)
Do not wait for an automatic draft. If you start from a machine-written draft that arrived by email, say so when you send your file.

1. **You or the writer, without an AI draft:** write and revise in Word. Check claims against the official sources. In your own manuscript, keep their web addresses as ordinary links. Also put the title on the first line and the subtitle on the second, with no links in either, and leave section headings out of the file. Send them in your email and say which paragraph each one goes before. If you are editing the emailed Word draft, keep its headings and styles.
2. **Before sending:** there are two imports, one for your own manuscript and one for an edited emailed draft. Both stop on content they cannot carry. They name each problem, say where it is, and say what to do.
   - Accept or reject every tracked change. Reject any change you do not want, then choose Review > Accept All, and turn off Track Changes.
   - Delete every comment. Put flags and questions in your reply email, not in comments, highlighting, or tracked changes.
   - Remove footnotes, endnotes, tables, pictures, text boxes, citation-manager fields, cross-references, equations, symbols inserted from a symbol font such as Wingdings (typed accented letters and dashes are fine), raised or lowered characters, hidden text, and struck-through text.
   - In your own manuscript, before you delete a note that holds a source, link the words it supports to that source. Words outside the title, subtitle, and article, such as a page footer, do not stop that import and are listed as not imported. A table or form box directly before or after the article does stop it. A picture in a page header or footer is dropped without being listed. Tracked insertions, deletions, and moves stop the import wherever they are in the body of the document, and so do comments.
   - In the emailed draft, do not put a new link on words or change where a link goes. The import refuses it. Put the web address in your email, or type it as plain text.
   - In the emailed draft, keep the heading above the source list. Do not add words above the title or under the source list. Do not add words or page numbers to the page header or footer.
   - In the emailed draft, highlighting, list numbering or bullets, and all-capitals formatting do not stop the import. They are only listed as not carried. Bold, italic, and underlining are dropped without being listed. Type any list numbers that the text relies on.
   - If you cannot find or remove something, send the file anyway and say so.
3. **Send** the `.docx` to the engineer. This project's public repository is not a private place for a draft.
4. **Engineer:** imports the file, adds a cover photograph with checked rights (every Brief needs one), builds a private preview, and sends it to you and the owner.
5. **You:** read the preview against your document. Send the engineer every difference and open question. Say which of these you checked yourself: authorship, chronology (dates and order of events), claim support, limited source use (quoting no more than needed), fidelity to the manuscript, original language, and the rendered page. If the Brief has its own page layout, also say whether you checked its headings, excerpts, and pictures. Claim only checks you made yourself.
6. **Owner:** receives one request, prepared by the engineer, and replies once. It names the exact version of the text, the page layout if the Brief has its own, and the cover. It lists each source and layout check and who made it, anything left unchecked, and each decision needed, including credits, rights, and whether approval also covers publishing. [This earlier request](evidence/brief-ph-vn-logistics-review-2026-12-14/REVIEW_REQUEST.md) is a model, but it does not ask for all of these. Any later change to the text, sources, credits, page layout, or cover needs a new preview and a new reply.

- **Leave alone:** approval, issue numbers, bylines, rights rulings, and corrections to issued articles belong to the owner.
- **When to look again:** when the preview arrives, and again when the engineer sends the live address.

## For the maintainer
The maintainer is whoever looks after the project's keys, settings, and code.

Keys (secrets) and switches (variables) are under **Settings, Secrets and variables, Actions**. The owner changes keys and decides switches.

| Key | If it fails | What to do |
|---|---|---|
| The four GitHub access keys, listed with their permissions in [the expiry script](../scripts/check_credential_expiry.py) | New material from some sources stops. | Owner: open the failed check run. If it says to, create the key again and save it under the same name. |
| `ANTHROPIC_API_KEY` (AI service) | New summaries and machine drafts stop. | Owner: check the key and billing in the AI service console. |
| `IPR_SMTP_USER` and `IPR_SMTP_APP_PASSWORD` (email) | Draft emails stop. | Owner: create a new app password and save it. |
| Signing keys (names end in `_KEY`, but not `_API_KEY`) | New items that depend on them are held. | Engineer: find the cause before anyone replaces one. Some also seal stored owner decisions. |

- Only the four GitHub access keys are checked for expiry. No read can test whether a key may start a workflow, so only a real run shows that.
- A variable ending in `_ENABLED` turns a step on only when it is `true`. One exception: turning `IPR_WEEKEND_EDITORIAL_ENABLED` off brings back the older Sunday job, which can send email.
- Leave `IPR_CHINA_SOURCE_USE_HOLD` to the owner. Only the exact value `true` holds the three China publishers it covers. Keep the private repository's copy set to `true` or `false`. Without one of those values, Global Times collection stops.
- The actual AI bill is only in the AI service console. [`spend_aggregates.json`](../config/spend_aggregates.json) allows $25 once and $25 a month above the earlier baseline; it is not a limit on the whole bill. A Daily run started by hand skips the once-a-day guard, so it can spend again.
- Renew `indopacificrecord.org` before it is due. Nothing in this repository watches it.
- Some run outputs expire after 7 days. Download any that must be kept.
- If an alert names the database size, the engineer follows "Size" in [reconciliation and CI](RECONCILIATION_AND_CI.md).

## For the engineer
Run from the root of a clean checkout with Python 3.13 and `requirements.txt` installed. `$S` is a new folder outside the checkout.

```bash
git log --format='%h %ci %s' -- corpus pla_watch.db
python scripts/corpus_commit.py export HEAD "$S/pla_watch.db"
python scripts/check_source_liveness.py --db "$S/pla_watch.db"   # exit 1: sources need attention
python scripts/author_brief.py check briefs/<slug>.json
python scripts/import_brief_manuscript.py <file.docx> --expected-sha256 <hash> \
  --title-index <n> --subtitle-index <n> --body-start <n> --body-stop <n> \
  --independent --out "$S/manuscript.json"   # --saturday-packet <file> for a weekend draft
python -m scripts.import_sunday_editor_docx --original <sent.txt> \
  --edited-word <return.docx> --out "$S/candidate.txt"   # returned emailed draft
```

Other commands:

- `python scripts/validate_output.py` and `python site/render.py --review-brief briefs/<slug>.json --out "$S/preview"` need the database opened in the checkout. The second works only on a Brief that has not been approved.
- `gh run list --repo VSSpowerlifting/ipr-source-evidence-private --workflow public_corpus_backup.yml --event schedule --limit 5`, then `gh run view <run-id> --repo VSSpowerlifting/ipr-source-evidence-private --json jobs`, show whether `backup` ran.
- Restoring an earlier database changes data and needs the owner: see [Going back to an earlier database](RECONCILIATION_AND_CI.md#going-back-to-an-earlier-database).

Brief steps: [publish-edition](../.claude/commands/publish-edition.md) and the [editorial checklist](../EDITORIAL_QA_CHECKLIST.md). Failure classes: [collection health](COLLECTION_HEALTH.md).

### Withdrawing one record
1. Get the owner's decision and notice. The notice must not repeat the withdrawn title, because no check looks for that. Record the decision under its own heading in [`DECISION_LOG.md`](../DECISION_LOG.md).
2. Add one entry to `withdrawals` in [`config/record_corrections.json`](../config/record_corrections.json) with exactly these four fields. `source_url` is the exact official address. `decision` is `DECISION_LOG.md: ` followed by that heading.

   ```json
   {"source_url": "https://...", "withdrawn_on": "YYYY-MM-DD",
    "decision": "DECISION_LOG.md: ...", "notice": "..."}
   ```

3. Run `python -m unittest tests.test_record_withdrawals`, then open a pull request. The check fails, and says why, if an entry is mistyped, if the address matches no record, if the heading is missing, or if an approved Dossier or timeline cites the record. In the last case the editor must revise that work first. When the list has an entry, the check also builds the site as the publisher would, which adds about a minute. If the check says `held:`, the site cannot be published with this entry. Do not merge, and ask an engineer.

   The check also fails if the address is typed by hand into a page source, and names the file and line. Delete that item in the same pull request. If the line is a comment about a note, delete or reword the words it describes, then delete the comment. Correct any count in the sentences around it. If a test or script expects the item or the count, updating it needs an engineer. Nothing changes on the live site until the pull request merges. An address that belongs to no record then needs no list entry.

   The check finds only addresses. It cannot find a note that describes a record without giving its address. If you write a desk note, name the record's address in a comment beside it, or the check cannot find the note.
4. Read the warnings in the check's output. They name each weekly edition, Brief, Dossier, or timeline that still gives the address. Changing those is the owner's decision. They also name other addresses with the same original title and date. If one is the same document, give it its own entry. The warnings cannot find a copy whose title or date differs, or words about the record that do not give its address, so search the site as well. A warning about a fixed link list means a count written on the desk page will be wrong until an engineer rewords it, so get that done first.
5. Merge when the checks pass. Merging publishes it: **Publish site** runs on a schedule several times a day and applies the list. To publish at once, run that workflow by hand.
6. Open the old address, the desk page, and the search page on the live site and check them.

To reverse it, remove the entry, put back anything you deleted by hand, and merge. The next **Publish site** run restores the page.

Weekend Brief drafting also skips a withdrawn record. For the site's pages, only the publisher applies the list. The copy of the site kept in the repository still holds the record, and so does a preview built on your computer, except for an item you deleted by hand. The record, its source address, and the entry itself stay in the public repository and its history.

Other mechanisms, each narrow:

- [`config/record_corrections.json`](../config/record_corrections.json) replaces one machine summary, under an owner decision: the explanation of a released shared-Daily Record, or the stored summary of a China article named by `article_id`. A record with a configured correction also publishes without the second machine note about that article; the stored note is kept. A pin mismatch withholds the machine text and the note, and leaves the page.
- [`config/daily_public_originals.json`](../config/daily_public_originals.json) pins the Armed Forces of the Philippines original texts that may be shown.
- `retired_article_urls` is a database ledger that blocks re-ingestion of a retired address ([code](../core/retired_article_urls.py)). No command adds a single entry, and removing records is destructive.
- Do not use `excluded_source_identities` in [the daily policy](../config/philippines_daily_policy.json) as a takedown. It changes the policy hash that released Records of that source are bound to, and loading them then fails.
