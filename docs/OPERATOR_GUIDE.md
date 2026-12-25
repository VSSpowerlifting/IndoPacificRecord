# Operator guide for the editorial lead

This guide covers an ordinary week. It needs a web browser, Word, and a way to reach the owner and the site's engineer. Agree on that way with both of them before the first week. The owner alone approves Briefs, corrects issued articles, decides source rights, authorizes spending, and changes access or permissions ([AGENTS.md](../AGENTS.md)).

## Start here
Open the [daily page](https://github.com/VSSpowerlifting/ipr-source-evidence-private/issues/81). It is the open issue titled **Daily page** in the private evidence repository, and it is rewritten every night. GitHub may start that job several hours late.

- **Access:** reading it needs a GitHub account with access to that private repository. Whether the editor gets that access is an owner decision that has not been made. Until then, ask the owner or the engineer to send you the page. Keep its text private.
- **Read the first line first.** It gives the time after which the page is out of date. After that time, or if no such issue exists, treat everything as unknown and tell the engineer.
- **Then read** "Does anyone need to do something today?" and send each numbered item to the person it names.
- The page sends no alert. It does not report backups or expiring keys, and it does not judge whether a summary or a Brief is right.
- Anyone can read the public site: <https://indopacificrecord.org>.

## Ordinary week
- **You see:** "No." under the first question on most days, a table of what is new on each desk, and sometimes "Waiting for repair".
- **Still works:** collection, machine summaries, and publication run without you.
- **Do:** read the page each weekday. Open a few of the new items and check that each one reads sensibly and links to the official source. Send a new "Waiting for repair" item to the engineer once.
- **Leave alone:** held items. A held item is one the publication checks have stopped.
- **Who acts:** you read and report; the engineer repairs.
- **When to look again:** the next page. If a repair item is still listed after a week, ask the engineer for a date.

## Late publication
- **You see:** "Daily update: Not finished" or "No", or "Public site: Partly", "No", or "Unknown".
- **Still works:** the site keeps its last good version, and saved material is kept.
- **Do:** for "Not finished", read the next page. For "No", "Partly", or "Unknown", send that line to the engineer.
- **Leave alone:** do not ask for several updates to be started. Each one can cost money.
- **Who acts:** the engineer.
- **When to look again:** the next page. The site is also scheduled to be republished every three hours, but GitHub has recently started only about three of those runs a day.

## Wrong content on the site
There is no takedown button. A published record can be hidden from the site, but only by an engineer, after the owner decides.

- **You see:** a wrong fact, name, date, translation, link, picture, or credit on a public page.
- **Still works:** the rest of the site.
- **Do:** tell the owner. Give the page address, quote the wrong words, and add the address of the official source. Send the same three to the engineer.
- **Leave alone:** do not promise a reader a removal or a correction, and do not edit anything.
- **Who acts:** the owner decides whether to correct, withdraw, or leave the page. For a withdrawal, the owner also approves the public notice of one or two short sentences. The engineer carries it out ([steps](#withdrawing-one-record)). Some corrections need new engineering first.
- **What a withdrawal does:** the record leaves the lists, desk pages, and search. Its old address shows the date and the notice. Nothing is deleted, so the owner can reverse it.
- **What it does not do:** it does not erase anything. The text and the source address stay in the public repository and its history, and copies made by others stay too. A Brief that quotes or cites the record keeps its own words and its outside link, and only the owner can change a Brief.
- **When to look again:** ask the engineer when to reload the page, then reload it and check it.

## Failed source
- **You see:** a numbered item or a "Waiting for repair" item naming a source, for example "could not be collected".
- **Still works:** everything already published, and the other sources.
- **Do:** send the item to the engineer.
- **Leave alone:** do not write that the publisher was quiet, and do not treat that desk as complete.
- **Who acts:** the engineer.
- **When to look again:** the next page.

## Blocked source (the publisher refuses access)
- **You see:** "refuses automated reading" or a message about a publisher's block.
- **Still works:** earlier items and every other source.
- **Do:** leave the hold in place. Mention the gap in any work that relies on that desk. You may read the publisher's page yourself as an ordinary visitor.
- **Leave alone:** never work around the block, and never ask anyone to.
- **Who acts:** only the owner can decide what happens to the source.
- **When to look again:** when the owner raises it.

## Expired permission or key
A key is a password that one of the site's automatic jobs uses. A permission is the legal basis for using a publisher's material.

- **You see:** often nothing on the daily page until new items stop arriving. A daily check covers four GitHub access keys. It fails from 14 days before one of them expires, and GitHub emails the account holder. It does not cover other keys, such as the ones for the AI service or a publisher's data.
- **Still works:** everything already published. Some new material may stop until the key is replaced.
- **Do:** if you learn of an expiry, or of a publisher's new terms or complaint, tell the owner the same day.
- **Leave alone:** never ask for a key or send one in a message.
- **Who acts:** the owner renews keys and decides permissions; the engineer confirms that the job works again.
- **When to look again:** the next page after the owner says it is renewed.

## Failed backup
- **You see:** nothing on the daily page. GitHub's failure email is the alarm.
- **Still works:** the site, and the earlier backup copies.
- **Do:** if you see or are forwarded a failure email, send it to the engineer.
- **Leave alone:** do not ask for an older copy to be restored. Restoring needs the owner's decision.
- **Who acts:** the engineer. The backup is current only if the `backup` job itself passed within about 30 hours. A green run alone does not show that, because some runs skip that job.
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

1. **You, unaided:** write and revise in Word. Check claims against the official sources and keep their web addresses as ordinary links. In your own manuscript, leave section headings out of the file. Send them in your email and say which paragraph each one goes before. If you are editing the emailed Word draft, keep its headings and styles.
2. **Before sending:** accept or reject every tracked change and delete every comment. Remove footnotes, endnotes, tables, pictures, text boxes, citation-manager fields, cross-references, equations, special symbols, raised or lowered characters, hidden text, and struck-through text. The import stops on these.
3. **Send** the `.docx` to the engineer or the owner. This project's public repository is not a private place for a draft.
4. **Engineer:** imports the file, builds a private preview, and sends it to you and the owner.
5. **You:** read the preview against your document. Report every difference and open question. Claim only the checks you made yourself.
6. **Owner:** receives one request that names the exact version, on the model of [this earlier request](evidence/brief-ph-vn-logistics-review-2026-12-14/REVIEW_REQUEST.md), and replies once. Any later change to the text, sources, credits, or cover needs a new preview and a new reply.

- **Leave alone:** approval, issue numbers, bylines, rights rulings, and corrections to issued articles belong to the owner.
- **When to look again:** when the preview arrives, and again when the engineer sends the live address.

## Urgent escalation
- **Urgent means:** the site is down or shows private material or personal information, a public page attributes something false to a person or government, a key may have been exposed, or a publisher or lawyer has complained.
- **Do:** contact the owner directly, then the engineer. Give the page address, what you saw, and the time. Keep a screenshot.
- **Leave alone:** do not reply to the complainant, post about it, or change anything.
- **Who acts:** the owner decides; the engineer acts.
- **When to look again:** as soon as possible. If neither has answered, try again by another route.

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

Not executed when this guide was written, with the reason:

- `python scripts/validate_output.py` and `python site/render.py --review-brief briefs/<slug>.json --out "$S/preview"` need the full database opened in the checkout and more free disk than was available.
- `gh run list --repo VSSpowerlifting/ipr-source-evidence-private --workflow public_corpus_backup.yml --limit 5`, then `gh run view <run-id> --repo VSSpowerlifting/ipr-source-evidence-private --json jobs` to see whether `backup` ran, need network access.
- Restoring an earlier database changes data and needs the owner: see [Going back to an earlier database](RECONCILIATION_AND_CI.md#going-back-to-an-earlier-database).

Brief steps: [publish-edition](../.claude/commands/publish-edition.md) and the [editorial checklist](../EDITORIAL_QA_CHECKLIST.md). Failure classes: [collection health](COLLECTION_HEALTH.md).

### Withdrawing one record
1. Get the owner's decision and notice. Record the decision under its own heading in [`DECISION_LOG.md`](../DECISION_LOG.md).
2. Add one entry to `withdrawals` in [`config/record_corrections.json`](../config/record_corrections.json) with exactly these four fields. `source_url` is the exact official address. `decision` is `DECISION_LOG.md: ` followed by that heading.

   ```json
   {"source_url": "https://...", "withdrawn_on": "YYYY-MM-DD",
    "decision": "DECISION_LOG.md: ...", "notice": "..."}
   ```

3. The same official document can have a second address, for example on another government site. Each address needs its own entry.
4. Run `python -m unittest tests.test_record_withdrawals`, then open a pull request. The test fails if the address matches no record, if the heading is missing, or if an approved Dossier or timeline cites the record. In the last case the editor must revise that work first.
5. Merge when the checks pass. A merge alone does not publish: run the **Publish site** workflow.
6. Open the old address, the desk page, and the search page on the live site and check them.

To reverse it, remove the entry, merge, and run **Publish site** again.

Other mechanisms, each narrow:

- [`config/record_corrections.json`](../config/record_corrections.json) replaces one machine summary, under an owner decision: the explanation of a released shared-Daily Record, or the stored summary of a China article named by `article_id`. A pin mismatch withholds that text and leaves the page.
- [`config/daily_public_originals.json`](../config/daily_public_originals.json) pins the AFP original texts that may be shown.
- `retired_article_urls` is a database ledger that blocks re-ingestion of a retired address ([code](../core/retired_article_urls.py)). No command adds a single entry, and removing records is destructive.
- Do not use `excluded_source_identities` in [the daily policy](../config/philippines_daily_policy.json) as a takedown. It changes the policy hash that released Records of that source are bound to, and loading them then fails.
