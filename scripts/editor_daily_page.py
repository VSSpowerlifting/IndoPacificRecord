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
from itertools import takewhile
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

SITE = "https://indopacificrecord.org/"
INDEX = "archive-research-index.json"
PUBLISH_RUNS = ("https://api.github.com/repos/VSSpowerlifting/IndoPacificRecord/actions/"
                "workflows/publish_site.yml/runs?branch=main&status=completed&per_page=10")
KOREA_ORIGINAL_RUNS = PUBLISH_RUNS.replace("publish_site.yml",
                                           "korea_standing_original_text_production.yml")
KEY_RUNS = PUBLISH_RUNS.replace("publish_site.yml", "credential_expiry.yml")
# The key check is daily and GitHub starts it hours late. Older than this is no evidence.
KEY_CHECK_AGE = timedelta(hours=36)
ANNOTATIONS = ("https://api.github.com/repos/VSSpowerlifting/IndoPacificRecord/"
               "check-runs/%d/annotations")
# The warning scripts/admit_korea_standing_original_texts.py leaves on a failed run.
LICENCE_HOLD = re.compile(r"Korea original text: (?:the licence page on [a-z0-9.-]+|an official "
                          r"licence page) (could not be read|changed)")
LICENCE_TEXT = {
    "could not be read": (
        "The latest attempt to publish them stopped because an official licence page could "
        "not be read. The site tries again every day. Leave the hold in place."),
    "changed": (
        "The latest attempt to publish them stopped because an official licence page changed. "
        "The owner must read the page and decide. Leave the hold in place."),
    "": ("The latest attempt to publish them failed. This page has no record of the reason. "
         "The site tries again every day."),
    None: ("The latest attempt to publish them failed, and the reason could not be read. "
           "The site tries again every day."),
}
# Why two or more failed attempts in a row wait for repair: (the reason as said, who, do).
# A changed licence page is not here: it is a task for today after one attempt.
REPEATED_FAILURE = {
    "could not be read": (
        "and the latest one could not read an official licence page", "owner",
        "Open the licence page in a browser and see whether it loads. The site's engineer can "
        "say which page it is. Tell the engineer whether it loaded. Leave the hold in place. "
        "The site tries again every day."),
    "": ("and this page has no record of the reason", "engineer",
         "Find out why the attempts fail."),
    None: ("and the reason could not be read", "engineer", "Find out why the attempts fail."),
}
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
# The private job that posts this page is scheduled for 01:27 UTC every day.
# GitHub can start it hours late, so the next page counts as missing at 8 a.m.
PAGE_SCHEDULE = time(1, 27)
LINKS_PER_DESK = 2
KINDS = (("archive_record", "record", "records"),
         ("preserved_original", "original text", "original texts"),
         ("machine_explanation", "machine explanation", "machine explanations"),
         ("official_link", "official link", "official links"))

ENGINEERING = "The site's engineer"
OWNER = "The owner"
EXPLANATIONS = ("machine_explanation", "reviewed_analysis", "reviewed_translation")
# The index names one publisher in several ways. An unlisted name is shown as it is.
PUBLISHERS = {
    "Kementerian Pertahanan Republik Indonesia": "Indonesia Ministry of Defense",
    "Republic of Korea Defense Acquisition Program Administration":
        "Korea Defense Acquisition Program Administration",
    "Defense Acquisition Program Administration, Republic of Korea":
        "Korea Defense Acquisition Program Administration",
    "Republic of Korea Ministry of National Defense": "Korea Ministry of National Defense",
    "Ministry of Defence, Singapore": "Singapore Ministry of Defence",
    "U.S. Department of Commerce · Bureau of Industry and Security":
        "U.S. Bureau of Industry and Security",
    "Government Office of Vietnam": "Vietnam Government Office",
}
# A stored label that stands in for a title and tells a reader nothing.
NO_TITLE = re.compile(r"Source metadata — .*|[A-Z]{2,10} official press release [0-9]+")
KOREA_MND = "kr_policy_mnd_releases"
# Source and label names carry these; a reader may not know them.
AGENCIES = {
    "AFP": "Armed Forces of the Philippines", "BIS": "Bureau of Industry and Security",
    "DAPA": "Defense Acquisition Program Administration",
    "MINDEF": "Ministry of Defence", "MND": "Ministry of National Defense",
    "MOD China": "China Ministry of National Defense", "NSC": "National Security Council",
    "USCC": "U.S.-China Economic and Security Review Commission",
}
AGENCY = re.compile(r"\b(%s)\b" % "|".join(AGENCIES))

# Collected and safe, but not published yet: a repair to schedule, not a task for today.
REPAIR_QUEUE = {"processing", "publication", "korea_originals"}

# (state, failure class) -> what it means, what still works, what to do, what to avoid.
SOURCE_TEXT = {
    ("UNHEALTHY", "collection"): (
        "new material is not coming in", "Everything already on the site stays available.",
        "Find out why new material is not coming in.", "Do not work around a publisher's block."),
    ("UNHEALTHY", "processing"): (
        "some items have no published explanation yet",
        "The latest collection worked, and everything already on the site stays available.",
        "Use the private processing records to tell stopped items from stuck ones.",
        "Do not publish a stopped item to clear this message, and do not ask for the whole "
        "update to be run again."),
    ("UNHEALTHY", "publication"): (
        "some saved releases are still waiting to reach readers",
        "The latest collection worked, and everything already on the site stays available.",
        "Use the private processing records to tell stopped items from stuck ones.",
        "Do not publish a stopped item to clear this message."),
    ("UNHEALTHY", "korea_originals"): (
        "official links are appearing, but some full original texts are not published yet",
        "Official links and everything already on the site.",
        "Use the private processing records to tell stopped items from stuck ones.",
        "Do not publish a stopped item to clear this message."),
    ("UNHEALTHY", "partial_listing"): (
        "some listing pages did not load, so only part of the source was read",
        "The items that did load.", "Check the listing pages that failed.",
        "Do not assume that the publisher was quiet."),
    # Turned away, and no recorded owner decision accepts it.
    ("REFUSED", None): (
        "the publisher's website refused IPR's collector at the latest check",
        "Everything already on the site stays available.",
        "Tell the owner, who has not accepted this gap.",
        "Do not work around a publisher's block."),
    # A second fault of a refused source. Its latest collection did not work.
    ("REFUSED", "processing"): (
        "some items also have no published explanation yet",
        "Everything already on the site stays available.",
        "Use the private processing records to tell stopped items from stuck ones.",
        "Do not publish a stopped item to clear this message."),
    ("REFUSED", "publication"): (
        "some saved releases are also still waiting to reach readers",
        "Everything already on the site stays available.",
        "Use the private processing records to tell stopped items from stuck ones.",
        "Do not publish a stopped item to clear this message."),
    ("REFUSED", "partial_listing"): (
        "some listing pages also did not load",
        "Everything already on the site stays available.",
        "Check the listing pages that failed.",
        "Do not work around a publisher's block."),
    # No class does not say why, so it makes no claim about the publisher.
    ("UNHEALTHY", None): (
        "has a problem getting new material that needs checking",
        "Everything already on the site stays available.",
        "Find out what is wrong.",
        "Do not assume that the publisher was quiet."),
}
KNOWN_TEXT = {
    "ACCEPTED_ACCESS_GAP": "The publisher's site blocks computer programs from reading it. The "
                           "owner has accepted this gap. Do not work around the block.",
    "PAUSED": "The site has stopped checking this source on purpose.",
    "QUIET_VERIFIED": "The publisher's own listing shows nothing new.",
    "INERT": "Daily has no current collection result for this source.",
    "LATEST_RUN_FAILED": "The latest check of this source failed. The next update tries again.",
}


def plural(count, one, many):
    return "%d %s" % (count, one if count == 1 else many)


def spelled_out(text):
    return AGENCY.sub(lambda found: AGENCIES[found.group(1)], text)


def day(value):
    return "%d %s" % (value.day, value.strftime("%B %Y"))


def last_item(entry):
    """`last_seen` is the day IPR's public database gained something, not the date
    printed on the item, and not the day something was collected."""
    # BIS is judged by the newest reading of its list, which can bring nothing new.
    what = ("the newest reading of its list in IPR's records is from"
            if entry["slug"] == "us_bis_official_links"
            else "IPR's records last gained something new from it on")
    return "%s %s" % (what, day(date.fromisoformat(entry["last_seen"])))


def source_names(entries, desks, dated=False):
    """Each source under its desk, because a reader knows the desks."""
    names = []
    for entry in entries:
        notes = [desks[entry["desk"]]] if entry["desk"] in desks else []
        if dated and entry["last_seen"]:
            notes.append(last_item(entry))
        names.append(spelled_out(entry["name"])
                     + (" (%s)" % "; ".join(notes) if notes else ""))
    return joined(names)


def joined(names):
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
        return ("**Unknown.** The public site could not be compared with the newest version "
                "of the site."), True
    if facts["published_cleanly"] is None:
        return "**Unknown.** The result of the latest attempt to publish could not be read.", True
    when = facts["published_at"].astimezone(NEW_YORK)
    stamp = "%s, %s New York time" % (day(when), when.strftime("%-I:%M %p"))
    if not facts["live_matches"]:
        return ("**No.** The public site is serving an older copy than the version made %s."
                % stamp), True
    if not facts["published_cleanly"]:
        # The publisher's run also fails when a daily update is missing, with the site current.
        cause_known = "The missed update can cause that by itself. " if update_missed(facts) else ""
        return ("**Partly.** The latest attempt to publish reported a problem. %sOne desk or the "
                "whole site may still show its last good version, from %s or earlier."
                % (cause_known, stamp)), True
    return "**Yes.** The public site matches the newest version, made %s." % stamp, False


def mark_refusals(gaps, acceptances, faults=None):
    """A refusal is a task unless the acceptance covers it, by the health check's
    own rule: the same status, and a gap already open when it was accepted.
    `faults` names, by source, what else the health check found wrong with it."""
    from core.desk_availability import REFUSAL_RESULTS

    out = []
    for entry in gaps:
        status, good = entry["latest_failed_status"], entry["last_good_run"]
        accepted = acceptances.get(entry["slug"])
        if (entry["state"] in ("LATEST_RUN_FAILED", "INERT", "UNHEALTHY")
                and status in REFUSAL_RESULTS
                and not (accepted and status in accepted.statuses and good
                         and good < accepted.accepted_on)):
            out.append({**entry, "state": "REFUSED", "failure_class": None})
            if entry["state"] == "UNHEALTHY":
                out += [{**entry, "state": "REFUSED", "failure_class": cls,
                         "latest_failed_run": None, "latest_failed_status": None}
                        for cls in (faults or {}).get(entry["slug"], ())]
        else:
            out.append(entry)
    return out


def cause(entry, facts):
    """The wording key: the verdict, narrowed only where its claim would be unproven."""
    state, cls = entry["state"], entry["failure_class"]
    # A failed latest run shows neither that new items are arriving nor that delivery works.
    if cls in ("processing", "publication") and entry.get("latest_failed_run"):
        return state, None
    seen = entry["last_seen"]
    if (state == "UNHEALTHY" and cls == "publication" and entry["slug"] == KOREA_MND and facts["originals"]
            and facts["originals"][0] and seen
            and (facts["now"].astimezone(NEW_YORK).date() - date.fromisoformat(seen)).days <= 7):
        return state, "korea_originals"
    return state, cls


def unread(facts):
    """The evidence with no item of its own that could not be read."""
    missing = []
    if facts["originals"] is None:
        missing.append("the count of Korea Ministry of National Defense original texts waiting "
                       "to be published")
    if facts["korea_run"] is None:
        missing.append("the result of the latest attempt to publish those original texts")
    elif facts["korea_run"][1] is None and originals_waiting(facts):
        missing.append("why the latest attempt to publish those original texts failed")
    if facts["index"] is None or facts["index_before"] is None:
        missing.append("the list of what is on the site")
    if facts["run_days"] is None:
        missing.append("the dates of past updates")
    if facts["key_check"] is None:
        missing.append("a recent result of the daily check of access keys")
    return missing


def originals_waiting(facts):
    """True also when the count is unknown."""
    return facts["originals"] is None or bool(facts["originals"][0])


def waiting_since(originals):
    if originals and originals[1]:
        return "oldest waiting since %s" % day(date.fromisoformat(originals[1]))
    return None


def korea_actions(facts):
    """(for today, for repair) from the attempts to publish the Korea originals."""
    failed, why = facts["korea_run"] or (0, "")
    if not originals_waiting(facts) or not failed:
        return [], []
    name = "Korea Ministry of National Defense original texts are not being published"
    works = "The ministry's official links remain available."
    avoid = "Do not publish by hand or use a substitute page."
    if why == "changed":
        return [("An official licence page changed, so Korea Ministry of National Defense "
                 "original texts are not being published.", works,
                 "Read the changed page and decide. The site's engineer can say which "
                 "page it is.", "Leave the hold in place. " + avoid, OWNER)], []
    if failed < 2:
        return [], []
    said, who, do = REPEATED_FAILURE[why]
    since = waiting_since(facts["originals"])
    return [], [("%s: the latest attempts failed, %s%s." % (
        name, said, " (%s)" % since if since else ""),
        works, do, avoid, OWNER if who == "owner" else ENGINEERING)]


def actions(facts):
    """(for today, for repair): one entry per cause, (what, still works, do, avoid, who)."""
    found, queued = korea_actions(facts)
    korea_listed = bool(found or queued)
    if update_missed(facts):
        due = day(judged_day(facts["marker"], facts["now"]))
        found.append(("The update for %s did not finish, or its record cannot be read." % due,
                      "The public site keeps its last good version.",
                      "Check the \"Daily PLA Watch Update\" run for %s." % due,
                      "Do not start several updates at once.", ENGINEERING))
    if update_missed(facts) and facts["live_matches"] and facts["published_cleanly"] is False:
        found.append(("The latest attempt to publish the site also reported a problem. The missed "
                      "update may be the only cause.",
                      "The public site shows its newest version.",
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
                      "New items, records, and links keep arriving.",
                      "Check the spending limit and billing on the AI account.",
                      "Do not ask for repeated updates; each one can cost money.", OWNER))
    if facts["key_check"] and not facts["key_check"][0]:
        _, when, url = facts["key_check"]
        found.append(("The daily check of three access keys failed on %s." % day(when),
                      "Everything already on the site.",
                      "Open the failed \"GitHub token expiry check\" run%s. It names each key "
                      "with a problem and says what to do. Create a new key only if the run says "
                      "to. If it names no key, tell the site's engineer."
                      % (" at %s" % url if url else ""),
                      "Never ask for a key or send one in a message.", OWNER))
    if facts["gaps"] is None:
        found.append(("The health of the sources could not be checked.", "The public site.",
                      "Run the source health check and repair it.",
                      "Do not treat any desk as complete today.", ENGINEERING))
    missing = unread(facts)
    if missing:
        found.append(("Part of what this page checks could not be read: %s." % joined(missing),
                      "The public site.", "Find out why the page could not read it.",
                      "Do not take an unknown to mean that there is no problem.", ENGINEERING))
    groups, desks = {}, {slug: name for slug, name, _ in facts["desks"]}
    for entry in facts["gaps"] or ():
        if entry["state"] not in KNOWN_TEXT:
            key = cause(entry, facts)
            if not (key[1] == "korea_originals" and korea_listed):
                groups.setdefault(key, []).append(entry)
    for key, entries in groups.items():
        meaning, works, do, avoid = SOURCE_TEXT.get(key, SOURCE_TEXT[("UNHEALTHY", None)])
        since = {entry["last_seen"] for entry in entries}
        # How long it has lasted. It moves when a new item arrives, so it does not
        # show whether the item was already sent.
        if key[1] == "korea_originals":
            note, dated = waiting_since(facts["originals"]), False
        else:
            dated = len(since) > 1
            note = None if dated or None in since else last_item(entries[0])
        names = source_names(entries, desks, dated)
        if not meaning.startswith("has "):
            what = "%s: %s" % (names, meaning)
        elif len(entries) == 1:
            what = "%s %s" % (names, meaning)
        else:
            what = "%s each have %s" % (names, meaning[4:])
        (queued if key[1] in REPAIR_QUEUE else found).append(
            ("%s%s." % (what, " (%s)" % note if note else ""), works, do, avoid, ENGINEERING))
    return found, queued


def key_of(row):
    """An explanation that replaces a link keeps the official URL it is about."""
    return row.get("source_url") or row.get("ipr_url") or row["id"]


def newly_listed(before, after):
    known = {key_of(row) for row in before}
    return [row for row in after if key_of(row) not in known]


TAIWAN_MENTION = re.compile(
    r"\b(?:Taiwan(?:ese)?|Taipei|Kinmen|Matsu|cross[- ]strait)\b|[台臺][湾灣海北]|金[门門]|馬祖|马祖",
    re.IGNORECASE)


def taiwan_leads(facts):
    """A rolling, deduplicated reading list. Keep each account on its source desk."""
    if "taiwan" not in {d[0] for d in facts["desks"]}:
        return []
    lines = ["", "## Taiwan leads for the weekly discussion", "",
             "[Check the other side’s account](%staiwan.html#source-guide). "
             "These are title matches from other desks, not statements by Taiwan." % SITE, ""]
    if facts.get("taiwan_receipt"):
        observed, checked, held = facts["taiwan_receipt"]
        lines.append("Last completed ministry check on %s UTC. %d index entries agreed with the "
                     "feeds and %d were held. These counts include previously listed items." %
                     (observed, checked, held))
    if not facts["index"] or not confirmed(facts):
        return lines + ["The public index could not be confirmed. No reading list today."]
    today = facts["now"].astimezone(NEW_YORK).date()
    since = (today - timedelta(days=6)).isoformat()
    desks = {slug: name for slug, name, _ in facts["desks"] if slug != "taiwan"}
    matches = {}
    for row in facts["index"]:
        stamp = (row.get("date") or "")[:10]
        if not since <= stamp <= today.isoformat() or row["record_type"] == "human_analysis":
            continue
        names = [desks[s] for s in row["desks"] if s in desks]
        if not names or "taiwan" in row["desks"]:
            continue
        if not any(TAIWAN_MENTION.search(row.get(k) or "") for k in ("title", "original_title")):
            continue
        url = link_to(row.get("ipr_url") or row.get("source_url"))
        if url:
            matches.setdefault(key_of(row), (stamp, ", ".join(names), title_of(row), url))
    ordered = sorted(matches.values(), reverse=True)
    lines.append("Dated %s through %s. %d matching items, showing up to five." %
                 (since, today, len(ordered)))
    for stamp, names, title, url in ordered[:5]:
        lines.append("- %s · %s · [%s](%s)" % (stamp, names, title, url))
    return lines


def title_of(row):
    """A publisher title as inert text: cut first, then escaped, so no cut can
    remove an escape. Bare web addresses and mentions cannot become links.

    The published index holds a publisher's title only where the site may show
    it, so an item with no such title is described, never retitled."""
    title = " ".join((row["title"] or row["original_title"] or "").split())
    if not title or NO_TITLE.fullmatch(title):
        issuer = row.get("issuer")
        title = " ".join((row["original_title"] or "").split()) or "%s release %s %s" % (
            spelled_out(PUBLISHERS.get(issuer, issuer or "Official")),
            "dated " + day(date.fromisoformat(row["date"][:10])) if row["date"]
            else "with no date recorded", "(no title available)")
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


def originals_line(originals, korea_run, itemized=False):
    """A reason is given only when the latest attempt's own warning names one,
    and not again when a numbered item above already gives it."""
    label = "- Korea Ministry of National Defense original texts waiting to be published: "
    if originals is None:
        return label + "Unknown."
    count, oldest = originals
    if not count:
        return label + "none."
    since = ("the " + waiting_since(originals) if oldest
             else "with no date recorded for the oldest")
    line = label + "%d, %s." % (count, since)
    if korea_run is None:
        line += " Whether the latest attempt to publish them worked could not be read."
    elif korea_run[0] and not itemized:
        line += (" %s The ministry's official links remain available."
                 % LICENCE_TEXT[korea_run[1]])
    return line


def keys_line(check):
    guide = ' For other keys, see "Expired permission or key" in the operator guide.'
    if check is None:
        return "- Access keys: **Unknown.** No recent check could be read." + guide
    passed, when, _ = check
    said = ("three of the four GitHub access keys passed their check on %s." if passed else
            "the check of three of the four GitHub access keys **failed** on %s, so at least "
            "one of them, or the check itself, needs attention.") % day(when)
    return "- Access keys: %s The fourth is not on this page.%s" % (said, guide)


def unexplained_line(index):
    """The sources, from the published index alone. It holds no reason."""
    label = "- Links or original texts with no explanation come from: "
    if not index:  # an empty list shows nothing about any source
        return label + "Unknown."
    explained = {row["source_url"] for row in index
                 if row["record_type"] in EXPLANATIONS and row["source_url"]}
    names = set()
    for row in index:
        # A link cited by a Brief or a dossier belongs to no desk.
        if (row["record_type"] not in ("official_link", "preserved_original")
                or not row["desks"] or row["source_url"] in explained):
            continue
        issuer, source = row.get("issuer"), row.get("source") or "an unnamed source"
        if source.startswith("Kemhan"):  # some rows name no issuer
            issuer = "Kementerian Pertahanan Republik Indonesia"
        names.add(spelled_out(PUBLISHERS.get(issuer, issuer or source)))
    if not names:
        return label + "none."
    return (label + joined(sorted(names)) + ". This page cannot see whether each is waiting, "
            "stopped on purpose, stuck, or never planned.")


def desk_lines(facts):
    fresh = None
    if facts["index"] is not None and facts["index_before"] is not None:
        fresh = newly_listed(facts["index_before"], facts["index"])
    today = facts["now"].astimezone(NEW_YORK).date().isoformat()
    column = ("New on the site in the last 24 hours" if confirmed(facts)
              else "Saved in the last 24 hours, not yet confirmed on the site")
    lines = ["| Desk | %s | Newest item is dated |" % column,
             "|---|---|---|"]
    links = []
    for slug, name, route in facts["desks"]:
        if slug in facts.get("research_desks", ()):
            lines.append("| [%s](%s%s#source-guide) | Manual research | No scheduled collection |"
                         % (name, SITE, route))
            continue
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


def listed(entries):
    lines = []
    for number, (what, works, do, avoid, who) in enumerate(entries, 1):
        lines += ["%d. **%s**" % (number, what), "   - Still working: %s" % works,
                  "   - %s should act: %s" % (who, do), "   - Avoid: %s" % avoid]
    return lines


def render(facts):
    # An empty list of the site shows nothing, so it is as unread as a missing one.
    facts = {**facts, "index": facts["index"] or None,
             "index_before": facts["index_before"] or None}
    now, (found, queued) = facts["now"], actions(facts)
    local, end = now.astimezone(NEW_YORK), expires(now)
    known = [entry for entry in facts["gaps"] or () if entry["state"] in KNOWN_TEXT]
    out = ["Checked %s at %s New York time. A new page replaces this one every night. **If it is "
           "now past 8 a.m. New York time on %s, %s, this page is out of date. Treat everything "
           "below as unknown, and tell the site's engineer.**"
           % (day(local), local.strftime("%-I:%M %p"), end.strftime("%A"), day(end)), "",
           "## Does anyone need to do something today?", ""]
    if not found and queued:
        send = ('Send the site\'s engineer any item under "Waiting for repair" that you have '
                'not sent before.')
        if any(entry[4] == OWNER for entry in queued):
            send = ('Send any item under "Waiting for repair" that you have not sent before to '
                    'the person it names, the site\'s engineer or the owner.')
        out += ["**No repair is urgent.** " + send]
    elif not found:
        out += ["**No.** You have nothing to send today."]
    out += listed(found)
    if found:
        also = (' Also send any unsent item under "Waiting for repair".' if queued else "")
        out += ["", "**What the editor does:** send each numbered item to the person it names, "
                "then read the next page.%s" % also]
    if queued:
        out += ["", "## Waiting for repair", "",
                "Nothing here is lost or urgent. Send each item once, and again if the "
                "sources, problem, or person it names change. After a week, ask that "
                "person for a date.", ""]
        out += listed(queued)
    if known:
        out += ["", "Already known, with nothing to do today:", ""]
        desks = {slug: name for slug, name, _ in facts["desks"]}
        for entry in known:
            # A verified initial release can precede the first Daily collection.
            # A stored item proves neither a successful run nor live delivery.
            message = KNOWN_TEXT[entry["state"]]
            if (entry["state"] == "INERT" and entry.get("last_seen")
                    and not entry.get("last_good_run") and not entry.get("latest_failed_run")):
                message = ("IPR added material on %s. Its first Daily check is pending."
                           % day(date.fromisoformat(entry["last_seen"])))
            out.append("- %s. %s" % (source_names([entry], desks), message))
    out += ["", "## Did it run, and can readers see it?", "",
            "- Daily update: %s" % update_status(facts["marker"], now, facts["run_days"])[0],
            "- Public site: %s" % site_status(facts)[0],
            originals_line(facts["originals"], facts["korea_run"],
                           any(korea_actions(facts)))]
    out += [keys_line(facts["key_check"]),
            '- Private backup: not covered here. See "Failed backup" in the operator guide.',
            "", "## What reached readers" if confirmed(facts) else "## What is new", ""]
    table, links = desk_lines(facts)
    out += table
    if links:
        out += ["", "Examples of what is new:", ""] + links
    out += taiwan_leads(facts)
    if facts.get("taiwan_access"):
        out += ["", "### Publisher access checks", "",
                "These check crawler rules only. They do not collect publications.", ""]
        out += facts["taiwan_access"]
    out += ["", "## What this page cannot tell you", ""]
    if facts["gaps"] is not None:  # no warning means nothing if health was not read
        out.append("- Scheduled sources are checked for new material. Manual research is "
                   "outside those checks, as is U.S. Pacific Command. That does not prove "
                   "that every release is on the site: some are held or out of scope.")
    out += [unexplained_line(facts["index"]),
            "- It does not judge whether a summary or a Brief is right.",
            "- If GitHub is down, this page is not refreshed, and only the first line shows "
            "it. The public site may still work."]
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


def moment(text):
    """GitHub and Git write UTC as Z, which Python 3.9 does not read."""
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def utc(text):
    return moment(text).replace(tzinfo=timezone.utc)


def gather(db_path, now, pages="origin/gh-pages"):
    import weekend_source_liveness
    from check_source_liveness import evaluate, load_acceptances, other_faults
    from core.corpus_store import ensure
    from core.desk_registry import get_desk_registry

    def liveness():
        ensure(db_path)
        today, faults = now.astimezone(NEW_YORK).date(), {}

        def judged(*args):
            findings, problem = evaluate(*args)
            faults.update({f.slug: other_faults(f, today) for f in findings})
            return findings, problem

        found = weekend_source_liveness.compute(db_path, today, evaluate=judged)
        if found["acceptance_problem"]:
            return None
        return mark_refusals(found["gaps"], load_acceptances()[0], faults)

    def last_run():
        with sqlite3.connect("file:%s?mode=ro" % db_path, uri=True) as conn:
            return conn.execute("SELECT errors FROM scrape_runs "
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

    def github(url):
        token = os.environ.get("GITHUB_TOKEN")
        request = urllib.request.Request(
            url, headers={"Authorization": "Bearer " + token} if token else {})
        with urllib.request.urlopen(request, timeout=60) as reply:
            return json.load(reply)

    def published_cleanly():
        """The publisher's run fails when it holds a desk at its last good pages."""
        latest = next(run for run in github(PUBLISH_RUNS)["workflow_runs"]
                      if run["conclusion"] not in ("skipped", "cancelled"))
        return latest["conclusion"] == "success"

    def why(run):
        """The licence reason the failed run's own warning names, or "" for none."""
        for job in github(run["jobs_url"])["jobs"]:
            if job["conclusion"] == "failure":
                for note in github(ANNOTATIONS % job["id"]):
                    found = LICENCE_HOLD.match(note["message"])
                    if found:
                        return found.group(1)
        return ""

    def korea_run():
        """(failed attempts in a row, newest first; why the latest failed, None if unread)."""
        # A pull request from a branch also named main matches the branch filter.
        runs = [run for run in github(KOREA_ORIGINAL_RUNS)["workflow_runs"]
                if run["conclusion"] not in ("skipped", "cancelled")
                and run.get("event") != "pull_request"]
        if not runs:
            raise ValueError("no completed run")
        failed = len(list(takewhile(lambda run: run["conclusion"] != "success", runs)))
        return failed, attempt(lambda: why(runs[0])) if failed else ""

    def key_check():
        """(passed, New York day, run address) of the latest recent check of the keys."""
        latest = next(run for run in github(KEY_RUNS)["workflow_runs"]
                      if run["conclusion"] not in ("skipped", "cancelled")
                      and run.get("event") != "pull_request")
        at = moment(latest["created_at"])
        if now - at > KEY_CHECK_AGE:
            raise ValueError("no recent check")
        return (latest["conclusion"] == "success", at.astimezone(NEW_YORK).date(),
                link_to(latest.get("html_url")))

    def taiwan_receipt():
        from core.tw_mofa_links import FAMILY, checked_report
        from scripts.reconcile_db import read_only
        with read_only(str(db_path)) as conn:
            row = conn.execute("SELECT observed_utc,report_json FROM official_document_collection_runs "
                               "WHERE source_family=? ORDER BY observed_utc DESC LIMIT 1", (FAMILY,)).fetchone()
            if row:
                report = checked_report(json.loads(row[1]))
                return (moment(row[0]).date(), sum(v["matched"] for v in report.values()),
                        sum(v["held"] for v in report.values()))

    gaps = attempt(liveness)
    run = attempt(last_run)
    desks = get_desk_registry().public_entries
    return {
        "now": now, "gaps": gaps, "korea_run": attempt(korea_run),
        "key_check": attempt(key_check),
        "run_days": attempt(run_days), "originals": attempt(originals),
        "marker": attempt(lambda: date.fromisoformat((ROOT / MARKER).read_text().strip())),
        "analysis_blocked": "Analysis aborted" in (run[0] or "") if run else None,
        "published_at": attempt(lambda: moment(
            git("log", "-1", "--format=%cI", pages).decode().strip())),
        "live_matches": attempt(live_matches),
        "published_cleanly": attempt(published_cleanly),
        "index": attempt(lambda: index(pages)), "index_before": attempt(before),
        "taiwan_receipt": attempt(taiwan_receipt),
        "desks": [(desk.slug, desk.name, desk.route) for desk in desks],
        "research_desks": [d.slug for d in desks if d.status == "research"],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", default=str(ROOT / "pla_watch.db"))
    parser.add_argument("--out", type=Path, help="write here instead of to the screen")
    args = parser.parse_args(argv)
    facts = gather(args.db, datetime.now(timezone.utc))
    if "taiwan" in {d[0] for d in facts["desks"]}:
        from scraper.sources.tw_access import editor_checks
        facts["taiwan_access"] = attempt(editor_checks)
        if facts["taiwan_access"] is None:
            facts["taiwan_access"] = ["- Access checks unavailable. No coverage can be inferred."]
    page = render(facts)
    if args.out:
        args.out.write_text(page, encoding="utf-8")
    else:
        print(page, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
