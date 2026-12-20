#!/usr/bin/env python3
"""Collect the Indonesia or Korea candidate into isolated, explicitly named state."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.collection import status as st
from core.collection.contract import CollectionWindow, DiscoveryResult, ExtractionResult
from core.manifests import load_manifest
from core.shadow_schedule import resolve_target_date, ScheduleError, SOURCE_EXPLICIT, SOURCE_SCHEDULE
from scraper.sources.desk_shadow_http import DOCUMENT_TYPES, USER_AGENT
from scraper.sources.id_kemhan import KemhanAdapter
from scraper.sources.kr_policy_briefing import (KoreaPolicyAdapter, MULTIPLE_HWPX_ATTACHMENTS,
                                                NO_HWPX_ATTACHMENT, PDF_DOCUMENT_TYPES,
                                                PDF_ORIGINAL_TEXT_HELD,
                                                RECOGNISED_NON_HWPX_FORMATS, label_format)
from scraper.sources.kr_dapa_policy_briefing import KoreaDapaPolicyAdapter
from scraper.sources.jp_jcg_en import JCGEnglishAdapter

# Source-side transport failures of the JCG listing that, together with a failed
# terms capture, are a transient whole-source outage rather than a defect.
JCG_OUTAGE_STATUSES = frozenset((st.FETCH_FAILURE, st.TIMEOUT, st.AUTH_FAILURE,
                                 st.ACCESS_CHALLENGED))

# Korea MND only, matched by exact desk name. korea_dapa shares the adapter
# class but not these holds: its manual day stays all-or-nothing. Its schedule,
# Indonesia and JCG take each release on its own instead
# (RELEASE_BY_RELEASE_DESKS below). Three hold classes only, each after the
# release page was captured and agreed with the listing: (1) this client's own byte cap
# refusing the release's single HWPX attachment; (2) the release
# publishing more than one valid HWPX attachment, recorded by the adapter
# itself. Which variant is the body is an owner decision, so nothing is
# selected or downloaded; (3) the release publishing valid download links but
# no HWPX attachment at all (observed: PDF/ZIP only), recorded by the adapter
# itself. Other formats are unmeasured, so nothing is requested or read,
# EXCEPT (founder decision 2, 7 December 2026) a release with no HWPX and
# exactly one PDF labelled [국방부 보도자료]: that PDF is requested and kept
# privately; (4) when its text fails the whole-document Korean extraction
# rule, the release is held with the archived PDF hash and no body stored.
# A refused (oversized) PDF is held under class (1) as a pdf_attachment.
# Every other failure of a release in the window that custody lacks still fails
# the whole batch.
ATTACHMENT_HOLD_DESKS = frozenset(("korea",))
ATTACHMENT_HOLD_STATUSES = frozenset((st.OVERSIZED_RESPONSE,))
ATTACHMENT_HOLD_REASONS = frozenset((MULTIPLE_HWPX_ATTACHMENTS, NO_HWPX_ATTACHMENT,
                                     PDF_ORIGINAL_TEXT_HELD))

# A publisher may edit a release that is already in custody. On these desks the
# stored row is never altered and the edit is held for human disposition on its
# own: both captures and their hashes are kept, and the rest of the run is
# stored. DAPA is left out: its schedule never asks for a stored release again,
# and its bridge requires every selected release to be inserted or an exact
# duplicate, so a manual day with an edit still fails and the schedule finishes it.
CHANGED_ORIGINAL_HOLD_DESKS = frozenset(("indonesia", "japan_jcg", "korea"))

# On these desks one release that cannot be fetched or read never costs the
# others. Whatever the publisher has listed and custody does not hold is named
# in the ledger (outstanding_releases) and asked for again on later runs: on
# every run while the window lists it and for RELEASE_TRIES failures after
# that, then once every RETRY_DAYS. It is never given up, because the fault may
# be this parser's or a refusal of this client, and either can end later.
# After missed runs the window widens, at most to the lookback given here, so
# that every missed day gets what a daily run would have given it. Kemhan lists
# ten releases a page and the walk stops at ten pages; JCG lists one page.
# Days that stay out of reach are named in the ledger (unlisted_days).
# Scheduled DAPA does the same when the workflow asks for carry-over. Its window
# is one day, so it lists earlier unfinished days again (list_unfinished_days).
# The portal adds some DAPA releases to a past day late, so a day is finished
# only by a listing read LATE_DAYS after it ended. One ranged listing covers the
# unfinished days: the portal gives 20 releases a page, and RANGE_DAYS hold at
# most about 120 at the fastest rate seen, which is 6 of the 10 pages the walk
# allows.
# Korea MND names, retries and catches up in the same way, but its batch stays
# all or nothing for the window, because its private workflow commits rows only
# from a run whose health is "ok". Two kinds of release cannot fail that batch:
# one that has left the window (late_releases) and one already stored. Their
# failures are listed under ``nonblocking_failures``. A refusal always fails it,
# so one refused late release holds back every late release for RETRY_DAYS, and
# late releases are then asked for one a run while a refused one is still owed.
CATCH_UP_LOOKBACK = {"indonesia": 13, "japan_jcg": 30, "korea": 30}
RELEASE_BY_RELEASE_DESKS = frozenset(("indonesia", "japan_jcg"))
RELEASE_TRIES = 3
RETRY_DAYS = 7
ACCESS_STATUSES = frozenset((st.AUTH_FAILURE, st.ACCESS_CHALLENGED))
CARRY_OVER_DAYS = 7
LATE_DAYS = 30
RANGE_DAYS = 92

DESKS = {
    "indonesia": ("id_kemhan", KemhanAdapter, "shadow/indonesia-kemhan"),
    "korea": ("kr_policy_briefing", KoreaPolicyAdapter, "shadow/korea-policy-briefing"),
    "korea_dapa": ("kr_dapa_policy_briefing", KoreaDapaPolicyAdapter, "private/korea-dapa-policy-briefing"),
    "japan_jcg": ("jp_jcg", JCGEnglishAdapter, "shadow/japan-jcg"),
}
# Explicit publisher identities for the one-time, Oct8-bound source import.
# This is not a new general historical crawler or production source registry.
JCG_BACKFILL_EXPECTED = {
    "https://www.kaiho.mlit.go.jp/e/topics_archive/article9455.html": "2026-10-06",
    "https://www.kaiho.mlit.go.jp/e/topics_archive/article9453.html": "2026-10-06",
    "https://www.kaiho.mlit.go.jp/e/topics_archive/article9436.html": "2026-09-29",
    "https://www.kaiho.mlit.go.jp/e/topics_archive/article9424.html": "2026-09-18",
    "https://www.kaiho.mlit.go.jp/e/topics_archive/article9399.html": "2026-09-07",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS shadow_meta (desk TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS shadow_records (
 source_identity TEXT PRIMARY KEY, url TEXT NOT NULL UNIQUE,
 source_slug TEXT NOT NULL, title_original TEXT NOT NULL,
 text_original TEXT NOT NULL, published_date TEXT NOT NULL,
 language_tag TEXT NOT NULL, metadata_json TEXT NOT NULL,
 content_sha256 TEXT NOT NULL, capture_sha256 TEXT NOT NULL,
 first_seen_run TEXT NOT NULL
);
"""


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def assert_isolated(state_dir):
    resolved = state_dir.resolve()
    roots = [REPO_ROOT]
    marker = REPO_ROOT / ".git"
    if marker.is_file():
        common = marker.read_text().strip().removeprefix("gitdir: ")
        if "/.git/" in common:
            roots.append(Path(common.split("/.git/", 1)[0]))
    try:
        topology = subprocess.check_output(
            ["git", "-C", str(REPO_ROOT), "worktree", "list", "--porcelain"],
            text=True, stderr=subprocess.PIPE)
    except (OSError, subprocess.CalledProcessError):
        raise ValueError("cannot verify collector worktree topology; state refused")
    roots.extend(Path(line[len("worktree "):]).resolve()
                 for line in topology.splitlines() if line.startswith("worktree "))
    if any(resolved == root or root in resolved.parents for root in roots):
        raise ValueError("state must be outside the collector and primary checkouts")
    if state_dir.is_symlink() or (state_dir.exists() and any(p.is_symlink() for p in state_dir.rglob("*"))):
        raise ValueError("state must not contain symlinks")


def check_existing(state_dir, desk):
    assert_isolated(state_dir)
    clock = state_dir / "clock.json"
    if clock.exists() and json.loads(clock.read_text()).get("desk") != desk:
        raise ValueError("clock belongs to another desk")
    path = state_dir / "shadow.db"
    if has_rows(path):
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as conn:
            if conn.execute("SELECT desk FROM shadow_meta").fetchall() != [(desk,)]:
                raise ValueError("database belongs to another desk")


def has_rows(db_path):
    """False for no database, and for the empty file a run cut off at once leaves."""
    return db_path.exists() and db_path.stat().st_size > 0


def in_custody(db_path, url):
    """Read-only: is this release already a stored record? Never creates state."""
    if not has_rows(db_path):
        return False
    conn = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    try:
        return conn.execute("SELECT 1 FROM shadow_records WHERE url=?",
                            (url,)).fetchone() is not None
    finally:
        conn.close()


def attachment_hold(desk, adapter, db_path, ref, capture, run_id=None):
    """Return a ledger hold item, or None when this refusal fails the batch.

    A hold leaves one release out of custody and says so; it stores no record
    for that release. Its release-page capture and request row are kept as
    attempt evidence, like any other attempt's. A release already in custody is never held: failing to
    re-verify a stored record stays a batch failure, as before.
    """
    if desk not in ATTACHMENT_HOLD_DESKS:
        return None
    if capture.status == st.EXTRACTION_FAILURE:
        return ambiguity_hold(adapter, db_path, ref, capture, run_id)
    if capture.status not in ATTACHMENT_HOLD_STATUSES:
        return None
    refusal = getattr(adapter, "attachment_refusals", {}).get(ref.url)
    component = (refusal or {}).get("component", "hwpx_attachment")
    types = PDF_DOCUMENT_TYPES if component == "pdf_attachment" else DOCUMENT_TYPES
    if (not refusal or refusal.get("status") != capture.status
            or component not in ("hwpx_attachment", "pdf_attachment")
            # Only an ordinary document response that was simply too large. An
            # oversized error, redirect or non-document body is not this case.
            or refusal.get("http_status") != 200
            or not (refusal.get("content_type") or "").lower().startswith(types)
            or not capture.payload_sha256 or in_custody(db_path, ref.url)):
        return None
    return {"url": ref.url, "component": component,
            "status": capture.status, "detail": capture.error_detail,
            "published_date": ref.hint_published_date,
            "article_capture_sha256": capture.payload_sha256,
            # The refused response is discarded unread: no capture, no request
            # row. These are header facts only, not proof of a valid document.
            "refused_response_recorded": False,
            "refused_http_status": refusal.get("http_status"),
            "refused_content_type": refusal.get("content_type"),
            "refused_declared_content_length": refusal.get("declared_content_length")}


def ambiguity_hold(adapter, db_path, ref, capture, run_id=None):
    """Hold a release with several or no HWPX attachments, or return None.

    Only the adapter's own record for exactly this release counts; the error
    text alone never does. No attachment was requested and no variant chosen:
    the item lists every published link for owner review.
    """
    record = getattr(adapter, "attachment_ambiguities", {}).get(ref.url)
    if (not record or record.get("reason") not in ATTACHMENT_HOLD_REASONS
            or record.get("detail") != capture.error_detail):
        return None
    if record["reason"] == NO_HWPX_ATTACHMENT:
        return no_hwpx_hold(record, db_path, ref, capture, run_id)
    if record["reason"] == PDF_ORIGINAL_TEXT_HELD:
        return pdf_text_hold(record, db_path, ref, capture, run_id)
    if (len(record.get("attachment_urls") or ()) < 2
            or len(record["attachment_urls"]) != len(set(record["attachment_urls"]))
            or len(record.get("attachment_labels") or ()) != len(record["attachment_urls"])
            or not capture.payload_sha256 or in_custody(db_path, ref.url)):
        return None
    news_ids = re.findall(r"[?&]newsId=([0-9]+)\Z", ref.url)
    if len(news_ids) != 1:
        return None
    return {"url": ref.url, "component": "hwpx_attachment",
            "status": capture.status, "hold_reason": record["reason"],
            "detail": capture.error_detail,
            "source_identity": "korea-policy:" + news_ids[0],
            "published_date": ref.hint_published_date,
            "article_capture_sha256": capture.payload_sha256,
            "attachment_urls": list(record["attachment_urls"]),
            "attachment_labels": list(record["attachment_labels"]),
            "attachments_requested": False, "variant_selected": None}


def no_hwpx_hold(record, db_path, ref, capture, run_id):
    """Hold a release whose published download links include no HWPX file.

    The item records what the page published (links, labels, formats named by
    the labels); none of it was requested, stored or read as a body.
    """
    urls = record.get("observed_download_urls") or ()
    labels = record.get("observed_download_labels") or ()
    formats = record.get("observed_download_formats") or ()
    if (not urls or len(urls) != len(set(urls))
            or len(labels) != len(urls) or len(formats) != len(urls)
            or any(type(label) is not str or not label.strip()
                   or label.lower().endswith(".hwpx") for label in labels)
            # Each format must be the one its own label names and a recognised
            # non-HWPX format: an empty label or unnamed format is unproven.
            or any(type(fmt) is not str or not fmt or fmt != label_format(label)
                   or fmt not in RECOGNISED_NON_HWPX_FORMATS
                   for label, fmt in zip(labels, formats))
            or not capture.payload_sha256 or in_custody(db_path, ref.url)):
        return None
    news_ids = re.findall(r"[?&]newsId=([0-9]+)\Z", ref.url)
    if len(news_ids) != 1:
        return None
    return {"url": ref.url, "component": "hwpx_attachment",
            "status": capture.status, "hold_reason": record["reason"],
            "detail": capture.error_detail,
            "source_identity": "korea-policy:" + news_ids[0],
            "published_date": ref.hint_published_date,
            "article_capture_sha256": capture.payload_sha256,
            "run_id": run_id,
            "observed_download_urls": list(urls),
            "observed_download_labels": list(labels),
            "observed_download_formats": list(formats),
            "attachments_requested": False, "body_stored": False}


def pdf_text_hold(record, db_path, ref, capture, run_id):
    """Hold an MND PDF-only release whose PDF text failed extraction.

    The PDF was requested and its bytes are kept privately under their
    SHA-256 like any capture; no text, partial or whole, is stored.
    """
    sha = record.get("document_capture_sha256")
    if (type(sha) is not str or not re.fullmatch(r"[0-9a-f]{64}", sha)
            or type(record.get("extraction_status")) is not str
            or type(record.get("document_url")) is not str
            or not capture.payload_sha256 or in_custody(db_path, ref.url)):
        return None
    news_ids = re.findall(r"[?&]newsId=([0-9]+)\Z", ref.url)
    if len(news_ids) != 1:
        return None
    return {"url": ref.url, "component": "pdf_attachment",
            "status": capture.status, "hold_reason": record["reason"],
            "detail": capture.error_detail,
            "source_identity": "korea-policy:" + news_ids[0],
            "published_date": ref.hint_published_date,
            "article_capture_sha256": capture.payload_sha256,
            "run_id": run_id,
            "document_url": record["document_url"],
            "document_label": record.get("document_label"),
            "document_capture_sha256": sha,
            "extraction_status": record["extraction_status"],
            "extraction_detail": record.get("extraction_detail"),
            "extraction_rule": record.get("extraction_rule"),
            "observed_download_urls": list(record.get("observed_download_urls") or ()),
            "observed_download_labels": list(record.get("observed_download_labels") or ()),
            "attachments_requested": True, "body_stored": False}


def changed_original(conn, doc, changed_fields):
    """Ledger record of an edited release: hashes and field names, never text."""
    content, capture, first_run = conn.execute(
        "SELECT content_sha256, capture_sha256, first_seen_run FROM shadow_records"
        " WHERE source_identity=?", (doc.extra["source_identity"],)).fetchone()
    return {"source_identity": doc.extra["source_identity"], "url": doc.url,
            "changed_fields": changed_fields,
            "stored_first_seen_run": first_run, "stored_content_sha256": content,
            "stored_capture_sha256": capture,
            "observed_content_sha256": doc.extra["content_sha256"],
            "observed_capture_sha256": doc.extra["capture_sha256"]}


def custody_urls(db_path):
    """Read-only: every release URL already stored. Never creates state."""
    if not has_rows(db_path):
        return set()
    conn = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    try:
        return {url for url, in conn.execute("SELECT url FROM shadow_records")}
    finally:
        conn.close()


def ledgers(state_dir):
    """Every preserved ledger, oldest run first. One that cannot be parsed is
    skipped: it must not end collection."""
    for path in sorted((state_dir / "ledger").glob("*.json")):
        try:
            yield json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue


def days(first, last):
    """Every ISO day from first to last, both included."""
    start = date.fromisoformat(first)
    return [(start + timedelta(days=n)).isoformat()
            for n in range((date.fromisoformat(last) - start).days + 1)]


def retry_due(failures, last, target):
    """RELEASE_TRIES failures in a row, then once every RETRY_DAYS."""
    return failures < RELEASE_TRIES or (target - date.fromisoformat(last)).days >= RETRY_DAYS


class ReleaseHistory:
    """What the preserved ledgers say about releases custody lacks.

    Recounted from every ledger on each run, so no run can reset it.

    ``named_only``: a ledger written before ``outstanding_releases`` existed may
    have left a release behind without naming it, so it proves no day.
    """

    def __init__(self, state_dir, named_only=False):
        self.owed = {}           # every release ever left outstanding, by URL
        self.failed = Counter()  # failures, by URL
        self.late = Counter()    # those after the release had left the window
        self.last_late = {}      # logical day of the latest of those
        self.refused = set()     # every release the publisher has refused, by URL
        self.late_refusal = None  # logical day a Korea MND late release was last refused
        self.listed = set()      # every day inside a window whose listing was read
        self.first = None        # start of the first such window
        self.unproven = False    # a listing was read, but its ledger proves no day
        for past in ledgers(state_dir):
            left, day = past.get("outstanding_releases") or {}, past["target_date"]
            self.owed.update(left)
            if st.is_success(past.get("listing_status")):
                if named_only and "outstanding_releases" not in past:
                    self.unproven = True
                else:
                    self.listed.update(days(past["window_start"], day))
                    self.first = self.first or past["window_start"]
            aside = past.get("nonblocking_failures") or []
            for failure in (past.get("failures") or []) + aside + (past.get("attachment_hold_items") or []):
                url = failure["url"]
                self.failed[url] += 1
                if failure.get("status") in ACCESS_STATUSES:
                    self.refused.add(url)
                if failure.get("late"):
                    self.late_refusal = max(day, self.late_refusal or day)
                if url in left and (failure in aside or left[url]["date"] < past["window_start"]):
                    self.late[url] += 1
                    self.last_late[url] = max(day, self.last_late.get(url, day))

    def paused(self, target):
        """Are late releases still waiting because the publisher refused one?"""
        return (self.late_refusal is not None
                and (target - date.fromisoformat(self.late_refusal)).days < RETRY_DAYS)

    def due(self, url, target):
        """Should a release outside the window be asked for on this logical day?"""
        return not self.paused(target) and retry_due(self.late[url], self.last_late.get(url), target)

    def lookback(self, target, lookback, limit):
        """Widen the window as far as the first missed run's would have reached.

        Not only to the last day listed: a publisher may list a release days
        after its date, and a missed run would still have found it.
        """
        if not self.listed:
            return limit if self.unproven else lookback
        missed = (target - date.fromisoformat(max(self.listed))).days - 1
        return max(lookback, min(lookback + missed, limit))

    def unlisted(self, window_start):
        """Days before this window that no run covered, from the desk's first run on.

        Not from the earliest day: one mistyped manual target would add months.
        """
        return [day for day in days(self.first or window_start, window_start)[:-1]
                if day not in self.listed]


def listed_after(past, day, late=0):
    """Was this ledger's listing read ``late`` days or more after ``day`` ended in Korea (15:00 UTC)?"""
    try:
        return datetime.fromisoformat(past["started_utc"]) >= datetime.fromisoformat(
            day + "T15:00:00+00:00") + timedelta(days=late)
    except (KeyError, TypeError, ValueError):  # no usable time proves nothing
        return False


def list_unfinished_days(adapter, state_dir, db_path, target, cap, entry, history):
    """List the scheduled day and earlier unfinished days before fetching anything.

    The publisher adds some releases to a past day late. So a day is finished
    only when a listing that covers it was read LATE_DAYS after it ended. Days
    start at the first preserved ledger. After its own day a run makes one
    ranged listing, from the earliest unfinished day to the day before its own,
    at most RANGE_DAYS long.

    Then days the range did not cover are listed one by one, at most
    CARRY_OVER_DAYS of them, and no more once there are ``cap`` releases to
    fetch. Those are: days that no run has listed after they ended, days with a
    release that custody lacks and that is due (ReleaseHistory.due), and days
    that are due their last, late listing. The last kind comes after the others.
    Within each, the days listed least often come first, then the oldest, so one
    stubborn day cannot hold back the others; for the last kind only listings
    read that late are counted, so that newer days do not pass it over. After a
    range that could not be read, this finds what the range would have, only
    later. A day that cannot be read on its own either is left out of the next
    range, which starts after it.

    A refused range, or an earlier day whose listing is refused, follows the
    same rule as a release that fails: daily, then weekly. Once a catch-up has
    been refused, runs list one earlier day each until none is left, because the
    publisher may allow fewer requests than a full catch-up makes. Days still
    waiting to be listed for the first time are named in the ledger
    (``unlisted_days``).

    Returns (discovery, releases of the target day, history of the listed days).
    Every listed release custody lacks is added to ``history``, so that the
    ledger names it. A refused listing is returned as the discovery and stops
    the run. The ledger's ``days`` records every day a listing proves, and
    ``range_listing`` the range; the signed bridge accepts a record only for a
    day listed in the same run.
    """
    owed, held = history.owed, custody_urls(db_path)

    def wanted():
        """The day of every release still to be asked for in this run."""
        return [item["date"] for url, item in owed.items()
                if url not in held and history.due(url, target)]

    first, listed, listed_late = target.isoformat(), Counter(), Counter()
    read, finished = set(), set()
    refused, range_refused, unreadable = {}, [], set()
    room = CARRY_OVER_DAYS
    for past in ledgers(state_dir):
        day = past["target_date"]
        first = min(first, day)
        listings, ranged = past.get("days") or (), past.get("range_listing") or {}
        covered = set()
        if st.is_success(ranged.get("listing_status")):
            covered, range_refused = set(days(ranged["start"], ranged["end"])), []
        elif ranged.get("listing_status") in ACCESS_STATUSES:
            range_refused.append(day)
        if (len(listings) > 1 or ranged) and (past.get("access_failures") or any(
                item["listing_status"] in ACCESS_STATUSES for item in listings)):
            room = 1
        elif {item["date"] for item in listings} <= covered | {day}:  # nothing else was left to list
            room = CARRY_OVER_DAYS
        # A run without ``days`` answers for its own whole day or for nothing.
        for item in past.get("days") or [{"date": day, "listing_status":
                                          st.OK if past["health"] == "ok" else st.LISTING_FAILURE}]:
            when, success = item["date"], st.is_success(item["listing_status"])
            listed[when] += 1
            # An earlier listing says nothing about what was posted afterwards.
            if success and listed_after(past, when):
                read.add(when)
            elif when != day and item["listing_status"] in ACCESS_STATUSES:
                refused.setdefault(when, []).append(day)
            if listed_after(past, when, LATE_DAYS):
                listed_late[when] += 1
                if success:
                    finished.add(when)
            if when != day:
                (unreadable.discard if success else unreadable.add)(when)
    earlier = days(first, target.isoformat())[:-1]
    pending = set(wanted())
    entry["days"] = []
    evidence, seen, rules, own, outcome, proven = [], {}, None, [], None, set()

    def walk(start, end, ranged=False):
        """List ``start`` to ``end`` with one search. False: the run may not go on."""
        nonlocal outcome, rules
        last = date.fromisoformat(end)
        try:
            discovery = adapter.discover(CollectionWindow(last, (last - date.fromisoformat(start)).days))
        except Exception as error:  # a page that crashes the parser fails its own listing only
            discovery = DiscoveryResult(adapter.slug, st.LISTING_FAILURE,
                                        error_detail=type(error).__name__ + ": " + str(error))
        # discover() starts its evidence and listing again on every call.
        evidence.extend(adapter.evidence)
        if ranged:
            entry["range_listing"] = {"start": start, "end": end, "listing_status": discovery.status,
                                      "listed": len(discovery.references),
                                      "pages": adapter.listing_report.get("pages_walked")}
        if discovery.ok or start == end:  # a range that failed says nothing about any one day
            posted = Counter(ref.hint_published_date for ref in discovery.references)
            entry["days"] += [{"date": day, "listed": posted[day], "listing_status":
                               discovery.status if not discovery.ok else
                               st.OK if posted[day] else st.OK_NO_PUBLICATIONS}
                              for day in days(start, end)]
        if outcome is None or discovery.status in ACCESS_STATUSES:
            entry.update(robots_status=adapter.robots_status, listing_report=adapter.listing_report)
            outcome = discovery
        if discovery.ok:
            proven.update(days(start, end))
            rules = adapter.rules, adapter.delay
            seen.update(adapter.listed)
            owed.update({url: item for url, item in adapter.listed.items() if url not in held})
            if end == target.isoformat():
                own.extend(ref for ref in discovery.references if ref.url not in held)
        return discovery.ok or outcome is not discovery

    going = walk(target.isoformat(), target.isoformat())
    span = [day for day in earlier if day > max(unreadable, default="")]
    span = span[next((n for n, day in enumerate(span) if day not in finished), len(span)):]
    if going and span and retry_due(len(range_refused), max(range_refused, default=None), target):
        going = walk(span[0], span[:RANGE_DAYS][-1], ranged=True)
    tried = {item["date"] for item in entry["days"]}
    late = (target - timedelta(days=LATE_DAYS)).isoformat()
    first_look = {day for day in earlier if day not in read or day in pending}
    alone = sorted((day for day in earlier if day not in tried and
                    (day in first_look or (day not in finished and day <= late)) and
                    retry_due(len(refused.get(day, ())), max(refused.get(day, [None])), target)),
                   key=lambda day: ((0, listed[day], day) if day in first_look else
                                    (1, listed_late[day], day)))
    for day in alone[:room]:
        if not going or sum(when in proven for when in wanted()) >= cap:
            break
        going = walk(day, day)
    tried = {item["date"] for item in entry["days"]}
    entry["unlisted_days"] = [day for day in earlier if day not in read and day not in tried]
    adapter.evidence, adapter.listed = evidence, seen
    adapter.references = {ref.url: seen[ref.url] for ref in own}
    if rules and adapter.rules is None:  # a later robots timeout leaves none behind
        adapter.rules, adapter.delay = rules
    askable = copy.copy(history)
    askable.owed = {url: item for url, item in owed.items() if item["date"] in proven}
    return outcome, own, askable


def attempt(step, item):
    """Fetch or extract one release. A crash is that release's own failure.

    Left to end the run it would be counted nowhere, so the same release would
    be tried first, and would end the run, every day.
    """
    try:
        return step(item)
    except Exception as error:
        return ExtractionResult("", st.EXTRACTION_FAILURE,
                                error_detail=type(error).__name__ + ": " + str(error))


def late_releases(adapter, history, stored, references, window_start, target, room):
    """Korea MND: releases owed from outside the ordinary window, at most ``room``.

    Those an earlier ledger named, and those a widened listing found. One that
    never failed since its window comes first, then the one that failed longest
    ago, so that none can hold back the others. While a refused release is
    owed, a run asks for one only: a refusal drops whatever the run has read.
    """
    history.owed.update({url: item for url, item in adapter.listed.items()
                         if item["date"] < window_start and url not in stored})
    selected = {ref.url for ref in references}
    late = [adapter.readmit(url, adapter.listed.get(url, item)) for url, item in history.owed.items()
            if url not in stored and url not in selected and history.due(url, target)]
    if history.refused & (set(history.owed) - stored):
        room = min(room, 1)
    return sorted(late, key=lambda ref: (history.last_late.get(ref.url, ""), history.failed[ref.url],
                                         ref.hint_published_date, ref.url))[:room]


def collect_releases(adapter, db_path, references, history, target, cap, entry):
    """Fetch at most ``cap`` releases and return the documents that were read.

    ``references`` is what this run's listing selected. Releases custody lacks
    come first: never-failed before failed, then oldest first, then rechecks of
    stored releases for publisher edits in whatever room is left. Failures go
    to the ledger and the rest continues, except that a refusal (401, 403, a
    challenge or robots) ends the fetching.
    """
    failed, held = history.failed, custody_urls(db_path)
    missing = [ref for ref in references if ref.url not in held]
    selected = {ref.url for ref in references}
    missing += [adapter.readmit(url, adapter.listed.get(url, item)) for url, item in history.owed.items()
                if url not in held and url not in selected and history.due(url, target)]
    asked = sorted(missing, key=lambda ref: (failed[ref.url], ref.hint_published_date, ref.url))[:cap]
    asked += sorted((ref for ref in references if ref.url in held),
                    key=lambda ref: (ref.hint_published_date, ref.url))[:cap - len(asked)]
    # A release that failed before is asked for last, so that a page which is
    # always refused cannot end the run before the others were fetched.
    asked.sort(key=lambda ref: ref.url not in held and failed[ref.url])
    documents = []
    for ref in asked:
        entry["selected"] += 1
        result, stage = attempt(adapter.fetch, ref), "fetch"
        if result.status == st.OK:
            entry["retrieved"] += 1
            result, stage = attempt(adapter.extract, result), "extract"
            if result.status == st.OK and len(result.documents) == 1:
                documents.extend(result.documents)
                continue
        status = st.EXTRACTION_FAILURE if result.status == st.OK else result.status
        entry["failures"].append({"url": ref.url, "stage": stage, "status": status,
                                  "detail": result.error_detail})
        entry["access_failures" if status in ACCESS_STATUSES else
              "extraction_failures" if stage == "extract" or status == st.EXTRACTION_FAILURE
              else "fetch_failures"] += 1
        if status in ACCESS_STATUSES:
            break
    return documents


def name_outstanding(entry, adapter, references, history, target, db_path):
    """Record every listed release custody lacks, now or from an earlier run.

    Derived from the ledgers, this listing and custody, so a failed run or a
    publisher that delists a release cannot drop one.
    """
    walked = {day["date"] for day in entry.get("days", ()) if st.is_success(day["listing_status"])}
    listed, selected = getattr(adapter, "listed", {}), {ref.url for ref in references}
    known = {**history.owed, **{ref.url: {"date": ref.hint_published_date, "title": None}
                        for ref in references}}
    known.update({url: listed[url] for url in known if url in listed})
    held = custody_urls(db_path)
    now = {failure["url"]: failure for failure in entry["failures"]
           + entry.get("nonblocking_failures", []) + entry.get("attachment_hold_items", [])}
    asked = {request["requested_url"] for request in entry["requests"]}
    entry["outstanding_releases"] = {
        url: {"date": item["date"], "title": item["title"],
              # False only where this run's listing walk proves the absence.
              "listed": True if url in listed else
                        False if st.is_success(entry["listing_status"])
                        and (item["date"] >= entry["window_start"] or item["date"] in walked) else None,
              "failures": history.failed[url] + (url in now),
              "reason": now[url]["status"] if url in now else
                        "not_stored" if url in asked else  # the run failed after reading it
                        "waiting_after_refusal" if url not in selected and history.paused(target) else
                        "weekly_retry" if url not in selected and not history.due(url, target)
                        else "not_requested"}
        for url, item in sorted(known.items(), key=lambda pair: (pair[1]["date"], pair[0]))
        if url not in held}


def store_documents(conn, desk, documents, entry, run_id):
    """Insert new releases, count known ones, hold changed ones. The caller commits the rows."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='shadow_meta'").fetchone():
        # One transaction: a first run cut off here must not leave a database
        # that names no desk, which check_existing refuses on every later run.
        conn.executescript("BEGIN;" + SCHEMA + "INSERT INTO shadow_meta VALUES ('" + desk + "'); COMMIT;")
    for doc in documents:
        extra = doc.extra
        previous = conn.execute("SELECT source_identity, url, title_original, text_original, published_date"
                                " FROM shadow_records WHERE source_identity=? OR url=?",
                                (extra["source_identity"], doc.url)).fetchall()
        identity = (extra["source_identity"], doc.url, doc.title_original, doc.text_original, doc.published_date)
        if previous:
            if previous == [identity]:
                entry["duplicates"] += 1
            elif (desk in CHANGED_ORIGINAL_HOLD_DESKS and len(previous) == 1
                  and previous[0][:2] == identity[:2]):
                entry["changed_original_holds"] += 1
                entry["changed_original_items"].append(changed_original(conn, doc, [
                    name for name, stored, observed in zip(
                        ("title_original", "text_original", "published_date"),
                        previous[0][2:], identity[2:]) if stored != observed]))
            else:
                raise ValueError("stored identity or original record changed; human disposition required")
        else:
            conn.execute("INSERT INTO shadow_records VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
                extra["source_identity"], doc.url, doc.source_slug, doc.title_original,
                doc.text_original, doc.published_date, doc.language_tag,
                json.dumps(extra, ensure_ascii=False, sort_keys=True), extra["content_sha256"],
                extra["capture_sha256"], run_id))
            entry["inserted"] += 1


def keep_evidence(adapter, state_dir, entry):
    """Write each response not yet kept and list its request in the ledger."""
    for evidence in getattr(adapter, "evidence", [])[len(entry["requests"]):]:
        payload = evidence["payload"]
        digest = hashlib.sha256(payload).hexdigest()
        if digest != evidence["capture_sha256"]:
            raise ValueError("transport evidence hash mismatch")
        path = state_dir / "captures" / (digest + ".bin")
        if path.exists():
            if sha(path) != digest:
                raise ValueError("preserved capture was modified")
        else:
            with path.open("xb") as fh:
                fh.write(payload)
        request = {k: v for k, v in evidence.items() if k not in ("payload", "headers")}
        request["content_type"] = evidence["headers"].get("content-type")
        request["payload_bytes"] = len(payload)
        entry["requests"].append(request)


def warnings(entry):
    """GitHub warnings for what a green run would hide.

    Public URLs, dates, field names and statuses only; never a title, text or
    error detail, which can quote the publisher.
    """
    lines = ["publisher changed a stored release, stored version kept: %s %s (%s)" % (
        item["source_identity"], item["url"], ", ".join(item["changed_fields"]))
             for item in entry.get("changed_original_items", ())]
    if "outstanding_releases" in entry:
        outstanding = entry["outstanding_releases"]
        lines += ["stored release could not be checked again: %s (%s)" % (item["url"], item["status"])
                  for item in entry["failures"] + entry.get("nonblocking_failures", [])
                  if item["url"] not in outstanding]
        lines += ["earlier day could not be listed: %s (%s)" % (day["date"], day["listing_status"])
                  for day in entry.get("days", ())[1:] if not st.is_success(day["listing_status"])]
        ranged = entry.get("range_listing")
        if ranged and ranged["start"] != ranged["end"] and not st.is_success(ranged["listing_status"]):
            lines.append("earlier days could not be listed together: %s to %s (%s)"
                         % (ranged["start"], ranged["end"], ranged["listing_status"]))
        if outstanding:
            lines.append("%d listed release(s) not in custody: " % len(outstanding) + "; ".join(
                "%s (%s%s)" % (url, item["reason"],
                               ", no longer listed" if item["listed"] is False else "")
                for url, item in outstanding.items()))
    unlisted = entry.get("unlisted_days")
    if unlisted and "days" in entry:
        lines.append("%d earlier day(s) not listed yet, first %s, last %s; later runs list them"
                     % (len(unlisted), unlisted[0], unlisted[-1]))
    elif unlisted:
        lines.append("%d day(s) whose listing was never read, first %s, last %s; "
                     "run the collector by hand for them" % (len(unlisted), unlisted[0], unlisted[-1]))
    return ["::warning::" + entry["desk"] + ": " + line for line in lines]


def finish(entry, state_dir):
    entry["finished_utc"] = datetime.now(timezone.utc).isoformat()
    entry["state_sha256_after"] = sha(state_dir / "shadow.db")
    clock_path = state_dir / "clock.json"
    clock = json.loads(clock_path.read_text()) if clock_path.exists() else None
    if clock is None and st.is_success(entry["result"]):
        clock = {"desk": entry["desk"], "day_zero_utc": entry["finished_utc"],
                 "day_zero_run_id": entry["run_id"]}
        with clock_path.open("x", encoding="utf-8") as fh:
            fh.write(json.dumps(clock, indent=2) + "\n")
    entry["day_zero_utc"] = clock["day_zero_utc"] if clock else None
    entry["shadow_day"] = ((datetime.fromisoformat(entry["finished_utc"]) -
                            datetime.fromisoformat(clock["day_zero_utc"])).days
                           if clock and st.is_success(entry["result"]) and entry["health"] != "partial" and
                           entry.get("counts_as_qualifying_shadow_day") is not False else None)
    stamp = entry["finished_utc"].replace(":", "").replace("-", "")
    with (state_dir / "ledger" / (stamp + "-" + entry["run_id"] + ".json")).open("x", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, indent=2, ensure_ascii=False) + "\n")
    return entry


def run(desk, state_dir, target, lookback=6, cap=40, run_id="local", commit="unknown",
        adapter=None, target_source=SOURCE_EXPLICIT, historical_backfill=False,
        dapa_original_access_authorized=False, dapa_recurring_access_authorized=False,
        carry_over=False):
    if desk == "korea_dapa" and not (dapa_original_access_authorized or dapa_recurring_access_authorized):
        raise ValueError("DAPA article/HWPX collection requires separate one-time owner authorization")
    if desk == "korea_dapa" and not (
            (dapa_original_access_authorized and not dapa_recurring_access_authorized
             and target_source == SOURCE_EXPLICIT)
            or (dapa_recurring_access_authorized and not dapa_original_access_authorized
                and target_source == SOURCE_SCHEDULE)):
        raise ValueError("DAPA access must be separately authorized for exactly one manual day or scheduled slot")
    if carry_over and not (desk == "korea_dapa" and dapa_recurring_access_authorized):
        raise ValueError("carry-over belongs to the authorized DAPA schedule only")
    # Defense in depth: a direct CLI or Python import cannot bypass the
    # private workflow's one-date, five-article source-access ceiling.
    if desk == "korea_dapa" and (
            not 1 <= cap <= 5 or lookback != 0 or
            target_source not in (SOURCE_EXPLICIT, SOURCE_SCHEDULE) or historical_backfill):
        raise ValueError(
            "DAPA source access requires one explicit UTC day, zero lookback, "
            "and a bounded cap of 1–5 originals")
    if desk not in DESKS or not 1 <= cap <= 40:
        raise ValueError("known desk and 1–40 cap required")
    if historical_backfill:
        # One narrowly bounded historical *content* import. This is NOT a
        # backdated shadow collecting day and does not relax other desks.
        if (desk != "japan_jcg" or target != date(2026, 10, 8) or
                lookback != 38 or cap != 5 or target_source != SOURCE_EXPLICIT):
            raise ValueError("JCG historical backfill requires exact Oct 8 cutoff, 38-day window and cap 5")
        root = state_dir.resolve()
        clock = root / "clock.json"
        db = root / "shadow.db"
        if not clock.is_file() or not db.is_file():
            raise ValueError("historical backfill cannot bootstrap shadow state")
        saved = json.loads(clock.read_text())
        if (saved.get("desk") != "japan_jcg" or
                saved.get("day_zero_run_id") != "37828199188-1"):
            raise ValueError("JCG historical backfill requires verified original Day 0 clock")
        ledgers = list((root / "ledger").glob("*.json"))
        if not any(json.loads(p.read_text()).get("run_id") == "37828199188-1"
                   for p in ledgers):
            raise ValueError("pinned original JCG Day 0 ledger is missing")
        if any(json.loads(p.read_text()).get("operation") == "jcg_2026_09_historical_backfill"
               for p in ledgers):
            raise ValueError("one-time JCG historical backfill already recorded")
    elif not 0 <= lookback <= 30:
        raise ValueError("ordinary shadow collections allow 0–30 lookback days")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", run_id):
        raise ValueError("unsafe run identifier")
    state_dir = state_dir.absolute()
    check_existing(state_dir, desk)
    state_dir.mkdir(parents=True, exist_ok=True)
    for directory in ("ledger", "captures"):
        (state_dir / directory).mkdir(exist_ok=True)
    db_path = state_dir / "shadow.db"
    name, cls, _ = DESKS[desk]
    config = load_manifest(REPO_ROOT / "shadow" / name / "manifest.json")
    source = config.sources[0]
    release_by_release = carry_over or (desk in RELEASE_BY_RELEASE_DESKS and not historical_backfill)
    # Korea MND keeps its all-or-nothing batch, but names and retries like the others.
    history = (ReleaseHistory(state_dir, named_only=desk in ATTACHMENT_HOLD_DESKS)
               if carry_over or (desk in CATCH_UP_LOOKBACK and not historical_backfill) else None)
    ordinary = lookback
    if history and not carry_over:  # DAPA lists single days: list_unfinished_days
        lookback = history.lookback(target, lookback, CATCH_UP_LOOKBACK[desk])
    entry = {"desk": desk, "run_id": run_id, "collector_commit": commit,
             "collector_identity": USER_AGENT, "started_utc": datetime.now(timezone.utc).isoformat(),
             "target_date": target.isoformat(), "target_date_source": target_source,
             "window_start": (target - timedelta(days=lookback)).isoformat(),
             "lookback_days": lookback, "cap": cap, "robots_status": None,
             "listing_status": None, "listing_report": {}, "requests": [],
             "discovered": 0, "selected": 0, "retrieved": 0, "extracted": 0,
             "inserted": 0, "updated": 0, "duplicates": 0, "fetch_failures": 0,
             "extraction_failures": 0, "access_failures": 0, "failures": [],
             "state_sha256_before": sha(db_path), "result": None, "health": "fail"}
    if desk in ATTACHMENT_HOLD_DESKS:
        entry["attachment_holds"], entry["attachment_hold_items"] = 0, []
        entry["nonblocking_failures"] = []
    if desk in CHANGED_ORIGINAL_HOLD_DESKS:
        entry["changed_original_holds"], entry["changed_original_items"] = 0, []
    references, askable = [], history
    if historical_backfill:
        entry["operation"] = "jcg_2026_09_historical_backfill"
        entry["counts_as_qualifying_shadow_day"] = False
        entry["backfill_anchor_day_zero_run_id"] = "37828199188-1"
    conn = None
    try:
        if not source.enabled:
            entry.update(result=st.SKIPPED_DISABLED, health="skipped")
        else:
            adapter = adapter or cls(source)
            if carry_over:
                discovery, references, askable = list_unfinished_days(
                    adapter, state_dir, db_path, target, cap, entry, history)
                entry.update(listing_status=discovery.status,
                             discovered=sum(day["listed"] for day in entry["days"]))
            else:
                if historical_backfill:
                    adapter.PUBLISHER_UTC_OFFSET = None  # exactly the authorized dates
                if history:
                    adapter.required_lookback = ordinary
                discovery = adapter.discover(CollectionWindow(target, lookback))
                if history and discovery.ok and "window_start" in adapter.listing_report:
                    entry["window_start"] = adapter.listing_report["window_start"]
                    entry["lookback_days"] = (target - date.fromisoformat(entry["window_start"])).days
                entry.update(robots_status=adapter.robots_status, listing_status=discovery.status,
                             listing_report=adapter.listing_report, discovered=len(discovery.references))
                references = discovery.references
                if history and not release_by_release:
                    # Older days of a widened window belong to late_releases().
                    window_start = (target - timedelta(days=ordinary)).isoformat()
                    references = [ref for ref in references if ref.hint_published_date >= window_start]
            if not discovery.ok:
                entry.update(result=discovery.status, error_detail=discovery.error_detail)
                entry["access_failures"] += discovery.status in (st.AUTH_FAILURE, st.ACCESS_CHALLENGED)
                terms = entry["listing_report"].get("site_terms")
                if (desk == "japan_jcg" and not historical_backfill
                        and discovery.status in JCG_OUTAGE_STATUSES
                        and terms is not None and terms != st.OK):
                    # Terms and listing both unreachable. The run stays a
                    # failure (result, health, no shadow day), but it exits 0
                    # so the private workflow re-signs from this ledger: the
                    # failed terms evidence then holds every queued output
                    # (resumable) instead of leaving the last envelope live.
                    entry["jcg_source_outage_hold"] = True
            elif historical_backfill and (
                    len(discovery.references) != len(JCG_BACKFILL_EXPECTED) or
                    {r.url: r.hint_published_date for r in discovery.references} != JCG_BACKFILL_EXPECTED):
                entry.update(result=st.LISTING_FAILURE,
                             error_detail="publisher index differs from exactly five authorized JCG September source URLs/dates; no bodies fetched")
            elif release_by_release:
                documents = collect_releases(adapter, db_path, references, askable, target, cap, entry)
                entry["extracted"] = len(documents)
                window = {ref.url for ref in references
                          if ref.hint_published_date <= target.isoformat()}
                # A release outside the run's window that will not load does
                # not fail a quiet day. A refusal, or a window whose releases
                # yielded nothing, does.
                problem = next((item["status"] for item in entry["failures"]
                                if item["url"] in window or item["status"] in ACCESS_STATUSES), None)
                if problem and not documents:
                    entry.update(result=problem, error_detail="incomplete batch; no corpus write")
                else:
                    # Captures first: a run cut off here leaves evidence without
                    # a row, never a row without its evidence.
                    keep_evidence(adapter, state_dir, entry)
                    conn = sqlite3.connect(str(db_path))
                    store_documents(conn, desk, documents, entry, run_id)
                    conn.commit()
                    entry["stored_total"] = conn.execute("SELECT COUNT(*) FROM shadow_records").fetchone()[0]
                    # What was stored must reach the next step, so the result is
                    # a success; "partial" says that something was left behind.
                    # "All duplicates" would say that nothing was.
                    entry.update(result=st.OK_NO_PUBLICATIONS if not documents else
                                 st.OK if entry["inserted"] or entry["failures"] else
                                 st.OK_ALL_DUPLICATES,
                                 health="partial" if entry["failures"] else "ok")
                    if entry["failures"]:
                        entry["error_detail"] = "%d release(s) could not be collected" % len(entry["failures"])
            elif len(references) > cap:
                entry.update(result=st.LISTING_FAILURE, error_detail="window exceeds cap; no bodies fetched",
                             deferred_urls=[r.url for r in references])
            else:
                documents, stored, late = [], set(), []
                if history:
                    stored = custody_urls(db_path)
                    late = late_releases(adapter, history, stored, references, window_start,
                                         target, cap - len(references))
                # These cost only themselves. A crash counts as a failure, too.
                aside = stored | {ref.url for ref in late}
                entry["selected"] = len(references) + len(late)
                for ref in list(references) + late:
                    capture = attempt(adapter.fetch, ref) if ref.url in aside else adapter.fetch(ref)
                    if capture.status != st.OK and ref.url in aside and capture.status not in ACCESS_STATUSES:
                        # With the facts a hold would record (declared size, labels).
                        facts = attachment_hold(desk, adapter, db_path, ref, capture, run_id) or {}
                        entry["nonblocking_failures"].append(dict(
                            facts, url=ref.url, stage="fetch", status=capture.status,
                            detail=capture.error_detail))
                        continue
                    if capture.status != st.OK:
                        hold_item = attachment_hold(desk, adapter, db_path, ref, capture, run_id)
                        if hold_item:
                            # Neither retrieved nor a failure: on a run with no
                            # failures, selected == retrieved + attachment_holds.
                            entry["attachment_holds"] += 1
                            entry["attachment_hold_items"].append(hold_item)
                            continue
                        key = ("access_failures" if capture.status in (st.AUTH_FAILURE, st.ACCESS_CHALLENGED)
                               else "extraction_failures" if capture.status == st.EXTRACTION_FAILURE
                               else "fetch_failures")
                        entry[key] += 1
                        entry["failures"].append({"url": ref.url, "stage": "fetch",
                                                  "status": capture.status, "detail": capture.error_detail})
                        if key == "access_failures":
                            if ref in late:
                                entry["failures"][-1]["late"] = True
                            break  # the institution refused this client; stop the run
                        continue
                    entry["retrieved"] += 1
                    result = attempt(adapter.extract, capture) if ref.url in aside else adapter.extract(capture)
                    if result.status != st.OK or len(result.documents) != 1:
                        failure = {"url": ref.url, "stage": "extract",
                                   "status": result.status, "detail": result.error_detail}
                        if ref.url in aside:
                            entry["nonblocking_failures"].append(failure)
                        else:
                            entry["extraction_failures"] += 1
                            entry["failures"].append(failure)
                    else:
                        documents.extend(result.documents)
                entry["extracted"] = len(documents)
                held = entry.get("attachment_holds", 0)
                # Size-only holds keep their original wording; any other hold
                # reason is named neutrally (its reason is on each item).
                held_kind = ("size-held" if all("hold_reason" not in item for item in
                                                entry.get("attachment_hold_items", ()))
                             else "held")
                if entry["failures"]:
                    entry.update(result=entry["failures"][0]["status"],
                                 error_detail="incomplete batch; no corpus write")
                elif held and not documents:
                    # Decided before the corpus is opened: nothing is created.
                    entry.update(result=entry["attachment_hold_items"][0]["status"],
                                 error_detail="only " + held_kind + " releases remained; no corpus write")
                elif references and not documents:
                    # Every listed release is stored and none could be read again.
                    entry.update(result=entry["nonblocking_failures"][0]["status"],
                                 error_detail="no listed release could be read; no corpus write")
                else:
                    conn = sqlite3.connect(str(db_path))
                    store_documents(conn, desk, documents, entry, run_id)
                    if held and not entry["inserted"]:
                        # A hold never rides on "all duplicates": that result
                        # means everything discovered is stored. With nothing
                        # new to preserve the run stays failed, unwritten.
                        conn.rollback()
                        entry.update(result=entry["attachment_hold_items"][0]["status"],
                                     error_detail=held_kind + " releases and no new release; no corpus write")
                    else:
                        conn.commit()
                        entry["stored_total"] = conn.execute("SELECT COUNT(*) FROM shadow_records").fetchone()[0]
                        # A changed original is in custody in its stored version, so
                        # a run that found nothing else is still all duplicates.
                        entry.update(result=st.OK if entry["inserted"] else st.OK_ALL_DUPLICATES
                                     if entry["duplicates"] or entry.get("changed_original_holds")
                                     else st.OK_NO_PUBLICATIONS, health="ok")
    except Exception as exc:
        if conn:
            conn.rollback()
        entry.update(result=st.ADAPTER_ERROR, inserted=0, error_detail=type(exc).__name__ + ": " + str(exc))
    finally:
        if conn:
            conn.close()
        keep_evidence(adapter, state_dir, entry)
    if history and not carry_over:
        entry["unlisted_days"] = history.unlisted(entry["window_start"])
    if history and adapter:
        name_outstanding(entry, adapter, references, history, target, db_path)
    return finish(entry, state_dir)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--desk", required=True, choices=DESKS)
    parser.add_argument("--state-dir", required=True, type=Path)
    parser.add_argument("--target-date")
    parser.add_argument("--lookback-days", type=int, default=6)
    parser.add_argument("--cap", type=int, default=40)
    parser.add_argument("--run-id", default="local")
    parser.add_argument("--commit", default="unknown")
    parser.add_argument("--event-name", default=os.environ.get("GITHUB_EVENT_NAME"))
    parser.add_argument("--cron-utc")
    parser.add_argument("--run-attempt", default=os.environ.get("GITHUB_RUN_ATTEMPT", "1"))
    parser.add_argument("--approve-one-time-dapa-original-access", action="store_true",
                        help="Explicitly authorize this separate DAPA portal article/HWPX operation")
    parser.add_argument("--approve-recurring-dapa-original-access", action="store_true",
                        help="Private scheduled DAPA collection, only under separately enabled owner approval")
    parser.add_argument("--carry-over-unfinished-days", action="store_true",
                        help="scheduled DAPA only: also finish earlier failed, missed or over-cap days, within --cap")
    parser.add_argument("--jcg-september-backfill", action="store_true",
                        help="one-time owner-approved JCG historical content backfill only")
    args = parser.parse_args(argv)
    try:
        target, provenance = resolve_target_date(datetime.now(timezone.utc), args.event_name,
                                                args.cron_utc, args.target_date, args.run_attempt)
        # The ledgers decide what is due next, and a ledger is never edited: one
        # mistyped future day would stop retries and catch-up until it passed.
        if args.desk in CATCH_UP_LOOKBACK and target > datetime.now(timezone.utc).date():
            raise ValueError("the target day has not begun in UTC")
        if args.desk == "korea_dapa":
            manual_ok = (args.event_name == "workflow_dispatch"
                         and args.approve_one_time_dapa_original_access
                         and not args.approve_recurring_dapa_original_access)
            scheduled_ok = (
                args.event_name == "schedule"
                and args.cron_utc == "22:17"
                and not args.target_date
                and str(args.run_attempt) == "1"
                and args.approve_recurring_dapa_original_access
                and not args.approve_one_time_dapa_original_access
                and os.environ.get("GITHUB_REPOSITORY")
                    == "VSSpowerlifting/ipr-source-evidence-private"
            )
            if not (manual_ok or scheduled_ok):
                raise ValueError("DAPA originals require an approved manual dispatch or the separately gated private 22:17 UTC schedule")
        if args.jcg_september_backfill and args.event_name != "workflow_dispatch":
            raise ValueError("JCG historical backfill requires explicit owner manual dispatch")
        entry = run(args.desk, args.state_dir, target, args.lookback_days, args.cap,
                    args.run_id, args.commit, target_source=provenance,
                    historical_backfill=args.jcg_september_backfill,
                    dapa_original_access_authorized=args.approve_one_time_dapa_original_access,
                    dapa_recurring_access_authorized=args.approve_recurring_dapa_original_access,
                    carry_over=args.carry_over_unfinished_days)
    except (ValueError, ScheduleError, sqlite3.Error) as exc:
        print("collection refused: " + str(exc), file=sys.stderr)
        return 2
    print(json.dumps(entry, ensure_ascii=False, indent=2))
    for line in warnings(entry):
        print(line)
    if entry.get("jcg_source_outage_hold") is True and args.desk == "japan_jcg":
        return 0
    return 0 if entry["health"] in ("ok", "partial", "skipped") else 1


if __name__ == "__main__":
    raise SystemExit(main())
