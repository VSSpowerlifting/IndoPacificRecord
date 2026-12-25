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
import sqlite3
import subprocess
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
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
LINKS_PER_DESK = 3
KINDS = (("archive_record", "record", "records"),
         ("preserved_original", "original text", "original texts"),
         ("machine_explanation", "machine explanation", "machine explanations"),
         ("official_link", "official link", "official links"))

ENGINEERING = "Engineering"
OWNER = "The owner"

# (state, failure class) -> what it means, what still works, what to do, what to avoid.
SOURCE_TEXT = {
    ("UNHEALTHY", "collection"): (
        "could not be collected", "Everything already on the site stays available.",
        "Find out why collection fails.", "Do not work around a publisher's block."),
    ("UNHEALTHY", "processing"): (
        "is collected, but some of its releases or explanations are stopped in processing",
        "Collection and everything already on the site.",
        "Find out which are held on purpose and which are stuck.",
        "Do not release a held item to clear this message, and do not ask for the whole "
        "update to be run again."),
    ("UNHEALTHY", "publication"): (
        "is collected, but some of its releases are still waiting to reach readers",
        "Collection and everything already on the site.",
        "Find out whether releases are held correctly or stuck.",
        "Do not release a held item to clear this message."),
    ("UNHEALTHY", "partial_listing"): (
        "is only partly readable: some of its listing pages did not load",
        "The releases that did load.", "Check the listing pages that failed.",
        "Do not assume that the publisher was quiet."),
    ("UNHEALTHY", None): (
        "has added nothing new for longer than expected",
        "Everything already on the site stays available.",
        "Find out whether the publisher is quiet or new releases are waiting.",
        "Do not describe this as a quiet week."),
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
    return names[0] if len(names) == 1 else "%s and %s" % (", ".join(names[:-1]), names[-1])


def update_status(marker, now):
    """(sentence, needs action). Only the marker says that an update finished."""
    today = now.astimezone(NEW_YORK).date()
    if marker is None or marker > today:
        return "**Unknown.** The record of the last finished update could not be read.", True
    if marker == today:
        return "**Yes.** Today's update finished.", False
    last = "The last finished update was for %s." % day(marker)
    if marker == today - timedelta(days=1) and now.astimezone(NEW_YORK).hour < OVERDUE_HOUR:
        return ("**Not finished when checked.** This is normal before 8 p.m. New York time. "
                + last), False
    return "**No.** An update was missed or is badly late. " + last, True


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
        return ("**Partly.** The latest attempt to publish reported a problem. One desk or the "
                "whole site may still show its last good version, from %s or earlier." % stamp), True
    return "**Yes.** The public site matches the latest release, made %s." % stamp, False


def actions(facts):
    """One entry per cause: (what, still works, do, avoid, who)."""
    found = []
    if update_status(facts["marker"], facts["now"])[1]:
        found.append(("The daily update did not finish, or its record cannot be read.",
                      "The public site keeps its last good version.",
                      "Check today's \"Daily PLA Watch Update\" run.",
                      "Do not start several updates at once.", ENGINEERING))
    if site_status(facts)[1]:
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
            groups.setdefault((entry["state"], entry["failure_class"]), []).append(entry)
    for key, entries in groups.items():
        meaning, works, do, avoid = SOURCE_TEXT.get(key, SOURCE_TEXT[("UNHEALTHY", None)])
        since = {entry["last_seen"] for entry in entries}
        tail = " (last new item: %s)" % day(date.fromisoformat(since.pop())) \
            if len(since) == 1 and None not in since else ""
        verb = meaning if len(entries) == 1 else "have the same problem: each " + meaning
        found.append(("%s %s%s." % (source_names(entries, desks), verb, tail),
                      works, do, avoid, ENGINEERING))
    return found


def key_of(row):
    """An explanation that replaces a link keeps the official URL it is about."""
    return row.get("source_url") or row.get("ipr_url") or row["id"]


def newly_listed(before, after):
    known = {key_of(row) for row in before}
    return [row for row in after if key_of(row) not in known]


def desk_lines(facts):
    fresh = None
    if facts["index"] is not None and facts["index_before"] is not None:
        fresh = newly_listed(facts["index_before"], facts["index"])
    today = facts["now"].astimezone(NEW_YORK).date().isoformat()
    lines = ["| Desk | New on the site in the last 24 hours | Newest item is dated |",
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
            title = " ".join((row["title"] or row["original_title"] or "Untitled").split())
            for mark in "\\[]|<>`*_@#":
                title = title.replace(mark, "\\" + mark if mark in "\\[]|" else " ")
            links.append("- %s: [%s](%s)" % (name, title[:140],
                                             row["ipr_url"] or row["source_url"]))
    return lines, links


def render(facts):
    now, found = facts["now"], actions(facts)
    local = now.astimezone(NEW_YORK)
    known = [entry for entry in facts["gaps"] or () if entry["state"] in KNOWN_TEXT]
    out = ["Checked %s at %s New York time. **If this is not today's date, treat everything "
           "below as unknown.**" % (day(local), local.strftime("%-I:%M %p")), "",
           "## Does anyone need to do something today?", ""]
    if not found:
        out += ["**No.** The update, the public site, and the sources need no one today."]
    for number, (what, works, do, avoid, who) in enumerate(found, 1):
        out += ["%d. **%s**" % (number, what), "   - Still working: %s" % works,
                "   - %s should act: %s" % (who, do), "   - Avoid: %s" % avoid,
                "   - Look again: on the next page, after the next daily update."]
    if found:
        out += ["", "**What the editor does:** send the numbered line above to the person it "
                "names. Nothing on this page asks the editor to change a setting or a file."]
    if known:
        out += ["", "Already known, with nothing to do today:", ""]
        desks = {slug: name for slug, name, _ in facts["desks"]}
        out += ["- %s. %s" % (source_names([entry], desks), KNOWN_TEXT[entry["state"]])
                for entry in known]
    out += ["", "## Did it run, and can readers see it?", "",
            "- Daily update: %s" % update_status(facts["marker"], now)[0],
            "- Public site: %s" % site_status(facts)[0]]
    if facts["last_run"]:
        out += ["- Latest collection: finished %s and saved %s." % (
            facts["last_run"][0].astimezone(NEW_YORK).strftime("%-d %B at %-I:%M %p New York time"),
            plural(facts["last_run"][1], "new record", "new records"))]
    out += ["- Next collection: due every day from 7:23 a.m. New York time in winter and "
            "8:23 a.m. in summer. It often starts hours late and still finishes the same day.",
            "", "## What reached readers", ""]
    table, links = desk_lines(facts)
    out += table
    if links:
        out += ["", "Examples of what is new:", ""] + links
    out += ["", "## What this page cannot tell you", "",
            "- A desk with no warning is being collected. It is not proof that every release is "
            "on the site: the publication checks hold some, and some fall outside the site's "
            "scope.",
            "- It does not judge whether a summary or a Brief is right.",
            "- If GitHub is down, this page is not refreshed. The date at the top is the only "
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
                    if run["conclusion"] != "skipped") == "success"

    gaps = attempt(liveness)
    run = attempt(last_run)
    return {
        "now": now, "gaps": gaps,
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
