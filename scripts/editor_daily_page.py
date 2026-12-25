"""The editor's daily page: what ran, what reached readers, what needs someone.

One Markdown page of fixed wording, counts, and public links, written for a
reader who does not use Git, SQL, or Actions. It never enters this repository
or ``output/``: the private daily copy job posts it where the owner can read it.

It decides nothing itself. Source health comes from
``scripts.check_source_liveness`` through ``weekend_source_liveness.compute``,
the completed update from the run marker, and what readers have from the
published archive index. Evidence that is missing or unreadable is "unknown"
and is never reported as a problem-free day.

    python3 scripts/editor_daily_page.py --out page.md
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

SITE = "https://indopacificrecord.org/"
INDEX = "archive-research-index.json"
PUBLISH_RUNS = ("https://api.github.com/repos/VSSpowerlifting/IndoPacificRecord/actions/"
                "workflows/publish_site.yml/runs?branch=main&status=completed&per_page=10")
MARKER = ".github/state/last_daily_run_date.txt"
NEW_YORK = ZoneInfo("America/New_York")
# The latest of the last 14 updates finished at 4:48 p.m. New York time.
OVERDUE_HOUR = 20
# The first scheduled slot is 7:23 a.m. New York time (8:23 in summer). A page
# built before this hour, such as one GitHub started hours late, judges the day before.
FIRST_DUE_HOUR = 8
# A run can start this long after its guard read the date, so near midnight a
# stored run counts for both days and neither is called missed.
RUN_START_DELAY = timedelta(minutes=15)
# The private job that posts this page is scheduled for 01:17 UTC every day.
# GitHub can start it hours late, so the next page counts as missing at 8 a.m.
PAGE_SCHEDULE = time(1, 17)
LINKS_PER_DESK = 3
KINDS = (("archive_record", "record", "records"),
         ("preserved_original", "original text", "original texts"),
         ("machine_explanation", "machine explanation", "machine explanations"),
         ("official_link", "official link", "official links"))

ENGINEERING = "The site's engineer"
OWNER = "The owner"
# A stored label that stands in for a title and tells a reader nothing.
NO_TITLE = re.compile(r"([A-Z]{2,10}) official press release [0-9]+")
KOREA_MND = "kr_policy_mnd_releases"

# Collected and safe, but not published yet: a repair to schedule, not a task for today.
REPAIR_QUEUE = {"processing", "publication", "korea_originals"}

# (state, failure class) -> what it means, what still works, what to do, what to avoid.
SOURCE_TEXT = {
    ("UNHEALTHY", "collection"): (
        "could not be collected", "Everything already on the site stays available.",
        "Find out why collection fails.", "Do not work around a publisher's block."),
    ("UNHEALTHY", "processing"): (
        "new items arrive, but some have no published explanation yet",
        "Collection and everything already on the site.",
        "Find out which are held on purpose and which are stuck.",
        "Do not release a held item to clear this message, and do not ask for the whole "
        "update to be run again."),
    ("UNHEALTHY", "publication"): (
        "some collected releases are still waiting to reach readers",
        "Collection and everything already on the site.",
        "Find out whether releases are held correctly or stuck.",
        "Do not release a held item to clear this message."),
    ("UNHEALTHY", "korea_originals"): (
        "official links are appearing, but some full original texts are not published yet",
        "Official links and everything already on the site.",
        "Find out whether releases are held correctly or stuck.",
        "Do not release a held item to clear this message."),
    ("UNHEALTHY", "partial_listing"): (
        "some listing pages did not load, so only part of the source was read",
        "The releases that did load.", "Check the listing pages that failed.",
        "Do not assume that the publisher was quiet."),
    # No class does not say why, so it makes no claim about the publisher.
    ("UNHEALTHY", None): (
        "has a collection problem that needs checking",
        "Everything already on the site stays available.",
        "Find out what is wrong with collection.",
        "Do not assume that the publisher was quiet."),
}
KNOWN_TEXT = {
    "ACCEPTED_ACCESS_GAP": "The publisher's site refuses automated reading. The owner has "
                           "accepted this gap. Do not work around the block.",
    "PAUSED": "Collection is paused on purpose.",
    "QUIET_VERIFIED": "The publisher's own listing shows nothing new.",
    "INERT": "This source has not started publishing here yet.",
    "LATEST_RUN_FAILED": "The latest collection failed once. The next update tries again.",
}


def plural(count, one, many):
    return "%d %s" % (count, one if count == 1 else many)


def day(value):
    return "%d %s" % (value.day, value.strftime("%B %Y"))


def source_names(entries, desks):
    """Each source under its desk, because a reader knows the desks."""
    names = ["%s (%s)" % (entry["name"], desks[entry["desk"]]) if entry["desk"] in desks
             else entry["name"] for entry in entries]
    if len(names) < 3:
        return " and ".join(names)
    return "%s, and %s" % (", ".join(names[:-1]), names[-1])


def judged_day(marker, now):
    """The newest New York date whose update should be complete, or is."""
    local = now.astimezone(NEW_YORK)
    today = local.date()
    if marker == today or local.hour >= FIRST_DUE_HOUR:
        return today
    return today - timedelta(days=1)


def expires(now):
    """8 a.m. in New York after the next scheduled page: by then it has replaced this one."""
    due = datetime.combine(now.astimezone(timezone.utc).date(), PAGE_SCHEDULE, timezone.utc)
    if due <= now:
        due += timedelta(days=1)
    local = due.astimezone(NEW_YORK)
    end = local.replace(hour=FIRST_DUE_HOUR, minute=0)
    return end if end > local else end + timedelta(days=1)


def update_status(marker, now, run_days=None):
    """(sentence, needs action). Only the marker says that an update finished.

    `run_days` holds the New York dates with a stored collection run. It can
    only show that the day before the judged one did not run.
    """
    local = now.astimezone(NEW_YORK)
    today, due = local.date(), judged_day(marker, now)
    if marker is None or marker > today:
        return "**Unknown.** The record of the last finished update could not be read.", True
    if marker >= due:
        text = ("**Yes.** Today's update finished." if due == today
                else "**Yes.** The update for %s finished." % day(due))
        before = due - timedelta(days=1)
        if run_days and min(run_days) < before and before not in run_days:
            text += " The update for %s did not run." % day(before)
        return text, False
    last = "The last finished update was for %s." % day(marker)
    if due == today and marker == today - timedelta(days=1) and local.hour < OVERDUE_HOUR:
        return ("**Not finished.** Today's update had not finished when this page was made. "
                "Check tomorrow's page. " + last), False
    return ("**No.** The update for %s was missed or is badly late. %s"
            % (day(due), last)), True


def update_missed(facts):
    return update_status(facts["marker"], facts["now"])[1]


def site_status(facts):
    """(sentence, needs action) for the copy of the site that readers receive."""
    if facts["published_at"] is None or facts["live_matches"] is None:
        return "**Unknown.** The public site could not be compared with the last release.", True
    if facts["published_cleanly"] is None:
        return "**Unknown.** The result of the latest attempt to publish could not be read.", True
    when = facts["published_at"].astimezone(NEW_YORK)
    stamp = "%s, %s New York time" % (day(when), when.strftime("%-I:%M %p"))
    if not facts["live_matches"]:
        return ("**No.** The public site is serving an older copy than the release of %s."
                % stamp), True
    if not facts["published_cleanly"]:
        # The publisher's run also fails when a daily update is missing, with the site current.
        cause_known = "The missed update can cause that by itself. " if update_missed(facts) else ""
        return ("**Partly.** The latest attempt to publish reported a problem. %sOne desk or the "
                "whole site may still show its last good version, from %s or earlier."
                % (cause_known, stamp)), True
    return "**Yes.** The public site matches the latest release, made %s." % stamp, False


def cause(entry, facts):
    """The wording key: the verdict, narrowed only where its claim would be unproven."""
    state, cls = entry["state"], entry["failure_class"]
    # A failed latest run shows neither that new items are arriving nor that delivery works.
    if cls in ("processing", "publication") and entry.get("latest_failed_run"):
        return state, None
    seen = entry["last_seen"]
    if (cls == "publication" and entry["slug"] == KOREA_MND and facts["originals"]
            and facts["originals"][0] and seen
            and (facts["now"].astimezone(NEW_YORK).date() - date.fromisoformat(seen)).days <= 7):
        return state, "korea_originals"
    return state, cls


def actions(facts):
    """(for today, for repair): one entry per cause, (what, still works, do, avoid, who)."""
    found, queued = [], []
    if update_missed(facts):
        due = day(judged_day(facts["marker"], facts["now"]))
        found.append(("The update for %s did not finish, or its record cannot be read." % due,
                      "The public site keeps its last good version.",
                      "Check the \"Daily PLA Watch Update\" run for %s." % due,
                      "Do not start several updates at once.", ENGINEERING))
    if update_missed(facts) and facts["live_matches"] and facts["published_cleanly"] is False:
        found.append(("The latest publishing run also reported a problem. The missed update may "
                      "be the only cause.",
                      "The public site shows its latest release.",
                      "Repair the update first. If the next \"Publish site\" run still fails, "
                      "check whether a desk is held at older pages.",
                      "Do not edit the site's files by hand.", ENGINEERING))
    elif site_status(facts)[1]:
        found.append(("Readers may be seeing an older copy of the site.",
                      "New material is saved and is not lost.",
                      "Check the latest \"Publish site\" run.",
                      "Do not edit the site's files by hand.", ENGINEERING))
    if facts["analysis_blocked"] is None:
        found.append(("It is not known whether the last update wrote its summaries.",
                      "The public site.", "Check the last update's own report.",
                      "Do not assume that every new record has a summary.", ENGINEERING))
    elif facts["analysis_blocked"]:
        found.append(("New records were saved without machine summaries because the AI "
                      "service refused the request.",
                      "Collection, records, and links.",
                      "Check the spending limit and billing on the AI account.",
                      "Do not ask for repeated updates; each one can cost money.", OWNER))
    if facts["gaps"] is None:
        found.append(("The health of the sources could not be checked.", "The public site.",
                      "Run the source health check and repair it.",
                      "Do not treat any desk as complete today.", ENGINEERING))
    groups, desks = {}, {slug: name for slug, name, _ in facts["desks"]}
    for entry in facts["gaps"] or ():
        if entry["state"] not in KNOWN_TEXT:
            groups.setdefault(cause(entry, facts), []).append(entry)
    for key, entries in groups.items():
        meaning, works, do, avoid = SOURCE_TEXT.get(key, SOURCE_TEXT[("UNHEALTHY", None)])
        since = {entry["last_seen"] for entry in entries}
        tail = " (last new item: %s)" % day(date.fromisoformat(since.pop())) \
            if len(since) == 1 and None not in since else ""
        names = source_names(entries, desks)
        if not meaning.startswith("has "):
            what = "%s: %s" % (names, meaning)
        elif len(entries) == 1:
            what = "%s %s" % (names, meaning)
        else:
            what = "%s each have %s" % (names, meaning[4:])
        (queued if key[1] in REPAIR_QUEUE else found).append(
            ("%s%s." % (what, tail), works, do, avoid, ENGINEERING))
    return found, queued


def key_of(row):
    """An explanation that replaces a link keeps the official URL it is about."""
    return row.get("source_url") or row.get("ipr_url") or row["id"]


def newly_listed(before, after):
    known = {key_of(row) for row in before}
    return [row for row in after if key_of(row) not in known]


def title_of(row):
    """A publisher title as inert text: cut first, then escaped, so no cut can
    remove an escape. Bare web addresses and mentions cannot become links."""
    title = " ".join((row["title"] or row["original_title"] or "Untitled").split())
    placeholder = NO_TITLE.fullmatch(title)
    if placeholder and "korea" in row["desks"]:
        title = " ".join((row["original_title"] or "").split()) or (
            "Korea %s press release (no title available)" % placeholder.group(1))
    title = re.sub(r"(?i)\b(https?|ftp):/*", r"\1 ", title)
    title = re.sub(r"(?i)\bwww\.", "www ", title)[:140]
    for mark in "\\[]|<>`*_@#~":
        title = title.replace(mark, "\\" + mark if mark in "\\[]|" else " ")
    return title


def link_to(url):
    """The URL safe inside a Markdown link, or None when it is not a clean web URL."""
    if not url or not re.fullmatch(r"(?i)https?://[^\s\x00-\x1f\x7f]+", url):
        return None
    return urllib.parse.quote(url, safe=":/?#&=%+,;.-_~!*$@'")


def confirmed(facts):
    """Whether readers are known to have the release the table is read from."""
    return facts["live_matches"] is True and facts["published_cleanly"] is True


def originals_line(originals):
    label = "- Korea Ministry of National Defense original texts waiting to be published: "
    if originals is None:
        return label + "Unknown."
    count, oldest = originals
    if not count:
        return label + "none."
    since = ("the oldest waiting since %s" % day(date.fromisoformat(oldest)) if oldest
             else "with no date recorded for the oldest")
    return label + "%d, %s." % (count, since)


def desk_lines(facts):
    fresh = None
    if facts["index"] is not None and facts["index_before"] is not None:
        fresh = newly_listed(facts["index_before"], facts["index"])
    today = facts["now"].astimezone(NEW_YORK).date().isoformat()
    column = ("New on the site in the last 24 hours" if confirmed(facts)
              else "Collected, not yet confirmed on the site")
    lines = ["| Desk | %s | Newest item is dated |" % column,
             "|---|---|---|"]
    links = []
    for slug, name, route in facts["desks"]:
        if facts["index"] is None:
            lines.append("| [%s](%s%s) | Unknown | Unknown |" % (name, SITE, route))
            continue
        dates = [row["date"] for row in facts["index"]
                 if slug in row["desks"] and row["date"] and row["date"][:10] <= today]
        newest = day(date.fromisoformat(max(dates)[:10])) if dates else "Unknown"
        if fresh is None:
            lines.append("| [%s](%s%s) | Unknown | %s |" % (name, SITE, route, newest))
            continue
        mine = [row for row in fresh if slug in row["desks"]]
        counts = [plural(n, one, many) for kind, one, many in KINDS
                  if (n := sum(row["record_type"] == kind for row in mine))]
        other = len(mine) - sum(row["record_type"] in {k[0] for k in KINDS} for row in mine)
        if other:
            counts.append(plural(other, "other item", "other items"))
        lines.append("| [%s](%s%s) | %s | %s |"
                     % (name, SITE, route, ", ".join(counts) or "Nothing new", newest))
        for row in mine[:LINKS_PER_DESK]:
            url = link_to(row["ipr_url"] or row["source_url"])
            title = title_of(row)
            links.append("- %s: %s" % (name, "[%s](%s)" % (title, url) if url else title))
    return lines, links


def listed(entries, again):
    lines = []
    for number, (what, works, do, avoid, who) in enumerate(entries, 1):
        lines += ["%d. **%s**" % (number, what), "   - Still working: %s" % works,
                  "   - %s should act: %s" % (who, do), "   - Avoid: %s" % avoid,
                  "   - Look again: %s" % again]
    return lines


def render(facts):
    now, (found, queued) = facts["now"], actions(facts)
    local, end = now.astimezone(NEW_YORK), expires(now)
    known = [entry for entry in facts["gaps"] or () if entry["state"] in KNOWN_TEXT]
    out = ["Checked %s at %s New York time. A new page replaces this one every night. **If it is "
           "now past 8 a.m. New York time on %s, %s, this page is out of date. Treat everything "
           "below as unknown, and tell the site's engineer.**"
           % (day(local), local.strftime("%-I:%M %p"), end.strftime("%A"), day(end)), "",
           "## Does anyone need to do something today?", ""]
    if not found:
        out += ["**No.** %s" % (
            "The update and the public site need no one today. The repairs listed below can wait "
            "for the engineer's next working session." if queued else
            "The update, the public site, and the sources need no one today.")]
    out += listed(found, "on the next page, after the next daily update.")
    if found:
        out += ["", "**What the editor does:** send each numbered item above to the person it "
                "names, the site's engineer or the owner. Nothing on this page asks the editor "
                "to change a setting or a file."]
    if queued:
        out += ["", "## Waiting for repair", "",
                "Nothing here is lost, and nothing here is urgent. Send an item to the engineer "
                "the first time it appears. It stays on this page until it is repaired.", ""]
        out += listed(queued, "once a week. If it is still here after a week, ask the "
                              "engineer for a date.")
    if known:
        out += ["", "Already known, with nothing to do today:", ""]
        desks = {slug: name for slug, name, _ in facts["desks"]}
        out += ["- %s. %s" % (source_names([entry], desks), KNOWN_TEXT[entry["state"]])
                for entry in known]
    out += ["", "## Did it run, and can readers see it?", "",
            "- Daily update: %s" % update_status(facts["marker"], now, facts["run_days"])[0],
            "- Public site: %s" % site_status(facts)[0],
            originals_line(facts["originals"])]
    if facts["last_run"]:
        out += ["- Latest collection: finished %s and saved %s." % (
            facts["last_run"][0].astimezone(NEW_YORK).strftime("%-d %B at %-I:%M %p New York time"),
            plural(facts["last_run"][1], "new record", "new records"))]
    out += ["- Next collection: due every day from 7:23 a.m. New York time in winter and "
            "8:23 a.m. in summer. It often starts hours late and still finishes the same day.",
            "", "## What reached readers" if confirmed(facts) else "## What is new", ""]
    table, links = desk_lines(facts)
    out += table
    if links:
        out += ["", "Examples of what is new:", ""] + links
    out += ["", "## What this page cannot tell you", "",
            "- A desk with no warning is being collected. It is not proof that every release is "
            "on the site: the publication checks hold some, and some fall outside the site's "
            "scope.",
            "- It does not judge whether a summary or a Brief is right.",
            "- If GitHub is down, this page is not refreshed. The first line is the only "
            "sign of that. The public site may still be working."]
    return "\n".join(out) + "\n"


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True,
                          capture_output=True).stdout


def attempt(read):
    """The value, or None: unreadable evidence is unknown, and the page says so."""
    try:
        return read()
    except Exception as error:  # every failure has the same meaning for the reader
        print("unknown: %s" % type(error).__name__, file=sys.stderr)
        return None


def utc(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def gather(db_path, now, pages="origin/gh-pages"):
    import weekend_source_liveness
    from core.corpus_store import ensure
    from core.desk_registry import get_desk_registry

    def liveness():
        ensure(db_path)
        found = weekend_source_liveness.compute(
            db_path, now.astimezone(NEW_YORK).date())
        return None if found["acceptance_problem"] else found["gaps"]

    def last_run():
        with sqlite3.connect("file:%s?mode=ro" % db_path, uri=True) as conn:
            return conn.execute("SELECT completed_at, articles_new, errors FROM scrape_runs "
                                "WHERE completed_at IS NOT NULL ORDER BY id DESC").fetchone()

    def run_days():
        with sqlite3.connect("file:%s?mode=ro" % db_path, uri=True) as conn:
            starts = [utc(text) for (text,) in conn.execute(
                "SELECT started_at FROM scrape_runs WHERE completed_at IS NOT NULL")]
        return {(at - delay).astimezone(NEW_YORK).date()
                for at in starts for delay in (timedelta(0), RUN_START_DELAY)}

    def originals():
        """(count, oldest day or None), counted by the Daily's own rule."""
        import check_source_liveness
        import pipeline
        with sqlite3.connect("file:%s?mode=ro" % db_path, uri=True) as conn:
            detail = pipeline._korea_originals_waiting(conn)
        if detail is None:
            return 0, None
        found = check_source_liveness._originals_waiting(detail)
        if found is None:
            raise ValueError("unreadable originals count")
        return found

    def index(revision):
        return json.loads(git("show", "%s:%s" % (revision, INDEX)))["records"]

    def before():
        revision = git("rev-list", "-1", "--before=%s" % (now - timedelta(days=1)).isoformat(),
                       pages).decode().strip()
        return index(revision) if revision else None

    def live_matches():
        request = urllib.request.Request(SITE + INDEX, headers={"Cache-Control": "no-cache"})
        with urllib.request.urlopen(request, timeout=60) as reply:
            return reply.read() == git("show", "%s:%s" % (pages, INDEX))

    def published_cleanly():
        """The publisher's run fails when it holds a desk at its last good pages."""
        token = os.environ.get("GITHUB_TOKEN")
        request = urllib.request.Request(
            PUBLISH_RUNS, headers={"Authorization": "Bearer " + token} if token else {})
        with urllib.request.urlopen(request, timeout=60) as reply:
            runs = json.load(reply)["workflow_runs"]
        return next(run["conclusion"] for run in runs
                    if run["conclusion"] not in ("skipped", "cancelled")) == "success"

    gaps = attempt(liveness)
    run = attempt(last_run)
    return {
        "now": now, "gaps": gaps,
        "run_days": attempt(run_days), "originals": attempt(originals),
        "marker": attempt(lambda: date.fromisoformat((ROOT / MARKER).read_text().strip())),
        "last_run": (utc(run[0]), run[1]) if run else None,
        "analysis_blocked": "Analysis aborted" in (run[2] or "") if run else None,
        "published_at": attempt(lambda: datetime.fromisoformat(
            git("log", "-1", "--format=%cI", pages).decode().strip())),
        "live_matches": attempt(live_matches),
        "published_cleanly": attempt(published_cleanly),
        "index": attempt(lambda: index(pages)), "index_before": attempt(before),
        "desks": [(desk.slug, desk.name, desk.route)
                  for desk in get_desk_registry().public_entries],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", default=str(ROOT / "pla_watch.db"))
    parser.add_argument("--out", type=Path, help="write here instead of to the screen")
    args = parser.parse_args(argv)
    page = render(gather(args.db, datetime.now(timezone.utc)))
    if args.out:
        args.out.write_text(page, encoding="utf-8")
    else:
        print(page, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
