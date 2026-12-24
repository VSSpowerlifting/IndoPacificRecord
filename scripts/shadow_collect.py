#!/usr/bin/env python3
"""
Singapore MINDEF shadow collection run.

Reads `shadow/singapore_mindef/manifest.json`, collects into a shadow SQLite
database inside a state directory, and appends one ledger entry per run.

Isolation is the point. This script:

  * never opens `pla_watch.db` and never writes `output/`
  * writes only inside `--state-dir`, which the workflow checks out from the
    `shadow/singapore-mindef` branch and pushes back
  * refuses to run if `--state-dir` is inside the repository working tree,
    because a state file committed to `main` would be exactly the leak the
    isolation exists to prevent

The day counter is derived from the ledger, never hard-coded: day 0 is the
first run whose result is terminal-successful, recorded once in `clock.json`
and never rewritten.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.collection import status as st                      # noqa: E402
from core.shadow_schedule import (                            # noqa: E402
    SOURCE_EXPLICIT, ScheduleError, resolve_target_date)
from core.collection.contract import CollectionWindow          # noqa: E402
from scraper.sources.sg_mindef import SGMindefAdapter, release_slug  # noqa: E402

MANIFEST = REPO_ROOT / "shadow" / "singapore_mindef" / "manifest.json"
# Deliberately no constant for the production database or output directory.
# This module has no reason to name either, and a path it never spells is a
# path it cannot accidentally open.

#: First release date this custody answers for. Releases to 29 October 2026 are
#: in the closed public corpus and the archived shadow branch; collecting one
#: again would publish a second Record for it.
CUSTODY_START = date(2026, 10, 30)

#: Runs that may ask for a page the ministry refuses (HTTP 403) once it is older
#: than the lookback. After that it is held by name and not requested again.
REFUSALS = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS shadow_records (
    url              TEXT PRIMARY KEY,
    source_identity  TEXT NOT NULL,
    source_slug      TEXT NOT NULL,
    title_original   TEXT NOT NULL,
    text_original    TEXT NOT NULL,
    published_date   TEXT NOT NULL,
    language_tag     TEXT NOT NULL,
    publication_kind TEXT NOT NULL,
    content_sha256   TEXT NOT NULL,
    capture_sha256   TEXT,
    retrieved_at     TEXT,
    first_seen_run   TEXT,
    metadata_json    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_shadow_published ON shadow_records(published_date);
CREATE UNIQUE INDEX IF NOT EXISTS idx_shadow_identity ON shadow_records(source_identity);
"""

# The shared private Daily lane (processing.daily_intake.verified_source) keys
# custody rows by ``source_identity`` and reads ``metadata_json``. Earlier
# Singapore custody (the immutable ``archive/singapore-production-*`` refs and
# the shadow branch) predates both columns. They are evidence: this collector
# never migrates, rewrites or appends to them, and refuses to run against one.
REQUIRED_COLUMNS = ("source_identity", "metadata_json")


def assert_current_schema(db_path: Path) -> None:
    """Refuse an existing custody database that predates the shared Daily lane."""
    if not db_path.exists():
        return
    con = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(shadow_records)")}
    finally:
        con.close()
    if cols and not set(REQUIRED_COLUMNS) <= cols:
        raise SystemExit(
            "refusing to write to a legacy Singapore custody database without "
            "%s: it is preserved evidence and is never migrated in place. "
            "Collect into a new custody ref (archive/singapore-mindef-daily)."
            % "/".join(REQUIRED_COLUMNS))


class ShadowSource:
    """Minimal source object; the adapter only needs slug and enabled."""

    def __init__(self, cfg):
        self.slug = cfg["slug"]
        self.enabled = cfg.get("enabled", False)
        self.base_url = cfg.get("base_url")
        self.language_tag = cfg.get("language_tag", "en")


def load_source():
    cfg = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return ShadowSource(cfg["sources"][0])


def assert_isolated(state_dir: Path) -> None:
    state_dir = state_dir.resolve()
    if REPO_ROOT in state_dir.parents or state_dir == REPO_ROOT:
        raise SystemExit(
            "refusing to write shadow state inside the repository working "
            "tree: %s\nShadow state belongs on the shadow/singapore-mindef "
            "branch, checked out elsewhere." % state_dir)


def file_sha256(path: Path):
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def history(state_dir: Path):
    """What earlier ledgers say: failures per release, refusals per release, and
    every release once outstanding with its date. A ledger that cannot be read
    counts as no history; it must not stop collection."""
    failed, refused, outstanding = Counter(), Counter(), {}
    for path in (state_dir / "ledger").glob("*.json"):
        try:
            past = json.loads(path.read_text(encoding="utf-8"))
            log = [(f["url"], f["status"]) for f in past.get("failure_log") or ()]
            left = dict(past.get("outstanding_releases") or {})
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        failed.update(u for u, _ in log)
        refused.update(u for u, status in log if status == st.AUTH_FAILURE)
        outstanding.update(left)
    return failed, refused, outstanding


def changed_original(doc, row):
    """Receipt for a held release the ministry has since edited, or None.

    Hashes and field names, never text. The page hash alone is not a change:
    it moves with every script or style the site serves.
    """
    title, text, day, identity, first_run, content, capture = row
    fields = [name for name, stored, observed in (
        ("title_original", title, doc.title_original),
        ("text_original", text, doc.text_original),
        ("published_date", day, doc.published_date)) if stored != observed]
    if not fields:
        return None
    return {"source_identity": identity, "url": doc.url, "changed_fields": fields,
            "stored_first_seen_run": first_run, "stored_content_sha256": content,
            "stored_capture_sha256": capture,
            "observed_content_sha256": doc.extra["content_sha256"],
            "observed_capture_sha256": doc.extra.get("capture_sha256")}


def run(state_dir: Path, target: date, lookback: int, cap: int,
        run_id: str, commit: str, adapter=None,
        target_source: str = SOURCE_EXPLICIT,
        custody_start: date = CUSTODY_START) -> dict:
    assert_isolated(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "ledger").mkdir(exist_ok=True)
    db_path = state_dir / "shadow.db"
    assert_current_schema(db_path)

    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    before_hash = file_sha256(db_path)

    entry = {
        "run_id": run_id,
        "collector_commit": commit,
        "started_utc": started,
        "target_date": target.isoformat(),
        "target_date_source": target_source,
        "lookback_days": lookback,
        "cap": cap,
        "robots_status": None,
        "listing_status": None,
        "discovered": 0, "selected": 0, "retrieved": 0,
        "inserted": 0, "duplicates": 0, "filtered": 0,
        # Releases already held whose page now says something else. The first
        # capture stays the record; each is also counted as a duplicate.
        "changed_original_holds": 0, "changed_original_items": [],
        "fetch_failures": 0, "extraction_failures": 0,
        "access_failures": 0,
        # Bounded source URL + stage diagnostics, never response content.
        # The actual selected source count remains the authoritative total.
        "failure_log": [],
        # Releases the ministry has listed, now or on an earlier run, that
        # custody does not hold: {url: date}. A green result does not mean
        # there are none.
        "outstanding": None,
        "oldest_outstanding": None,
        "outstanding_releases": None,
        # Outstanding releases the ministry no longer lists, and those it has
        # refused too often to ask for again. Both are part of the count.
        "outstanding_delisted": [],
        "outstanding_refused": [],
        "text_unavailable": 0,
        # Official canonical URLs only, never image bytes or copied bodies.
        "media_only_urls": [],
        "content_hashes": [],
        "state_sha256_before": before_hash,
        "state_sha256_after": None,
        "result": None,
        "health": None,
        "error_detail": None,
    }

    src = load_source()
    # The listing is read whole, back to the start of custody: what is listed
    # and not held is what is still to be collected, whatever missed it (an
    # outage, the cap, or a late listing). The cap bounds the pages requested
    # below, never what this comparison can see.
    adapter = adapter or SGMindefAdapter(src, cap=None)
    window = CollectionWindow(
        target_date=target,
        lookback_days=max(lookback, (target - CUSTODY_START).days))

    discovery = adapter.discover(window)
    entry["listing_status"] = discovery.status
    entry["robots_status"] = ("disallowed" if discovery.status == st.AUTH_FAILURE
                              else "allowed" if discovery.ok
                              or discovery.status == st.OK_NO_PUBLICATIONS
                              else "unknown")
    entry["discovered"] = len(discovery.references)

    if discovery.status == st.AUTH_FAILURE:
        entry.update(result=st.AUTH_FAILURE, health="fail",
                     error_detail=discovery.error_detail)
        return _finish(entry, state_dir, db_path)
    if not discovery.ok and discovery.status != st.OK_NO_PUBLICATIONS:
        entry.update(result=discovery.status, health="fail",
                     error_detail=discovery.error_detail)
        return _finish(entry, state_dir, db_path)
    conn = sqlite3.connect(str(db_path))
    conn.executescript(SCHEMA)
    held = {r[0] for r in conn.execute("SELECT url FROM shadow_records")}
    recent = (target - timedelta(days=lookback)).isoformat()
    references = [r for r in discovery.references
                  if r.hint_published_date >= custody_start.isoformat()]
    listed = {r.url for r in references}
    if held and not held & listed:
        # The sitemap keeps every release since 2012. One that lists nothing
        # already held is a broken listing, not a quiet ministry.
        conn.close()
        entry.update(result=st.LISTING_FAILURE, health="fail",
                     error_detail="the listing has none of the releases in custody")
        return _finish(entry, state_dir, db_path)

    # A failure inside the lookback fails the run. A red run also stops link
    # signing and processing for every release, so an older page that will not
    # load is tried last and stays counted as outstanding, but is not red.
    failed, refused, outstanding = history(state_dir)
    missing = [r for r in references if r.url not in held]
    askable = [r for r in missing if r.hint_published_date >= recent
               or refused[r.url] < REFUSALS]
    selected = (sorted(askable, key=lambda r: (r.hint_published_date < recent,
                                               failed[r.url]))
                + [r for r in references
                   if r.url in held and r.hint_published_date >= recent])[:cap]
    entry["selected"] = len(selected)
    inserted = set()
    red = 0

    for ref in selected:
        capture = adapter.fetch(ref)
        if capture.status == st.AUTH_FAILURE:
            entry["access_failures"] += 1
            if len(entry["failure_log"]) < 10:
                entry["failure_log"].append({
                    "url": ref.url, "stage": "fetch", "status": st.AUTH_FAILURE})
            refused[ref.url] += 1
            red += ref.hint_published_date >= recent
            continue
        if not capture.ok:
            # A document that could not be retrieved is not a document that
            # failed to parse. Conflating them would hide a source going dark
            # behind a number that reads like a parser bug.
            entry["fetch_failures"] += 1
            if len(entry["failure_log"]) < 10:
                entry["failure_log"].append({
                    "url": ref.url, "stage": "fetch", "status": capture.status})
            red += ref.hint_published_date >= recent
            continue
        entry["retrieved"] += 1
        result = adapter.extract_shadow_structural(capture)
        if result.status != st.OK or not result.documents:
            entry["extraction_failures"] += 1
            if len(entry["failure_log"]) < 10:
                entry["failure_log"].append({
                    "url": ref.url, "stage": "extract",
                    "status": result.status if result.status != st.OK
                              else st.EXTRACTION_FAILURE})
            red += ref.hint_published_date >= recent
            continue
        for doc in result.documents:
            if doc.extra.get("content_verdict") == "media_only":
                # This isn't ministry silence or a textual representation of
                # the image. Preserve the original identity and empty text.
                if doc.text_original or doc.extra["content_sha256"] != hashlib.sha256(b"").hexdigest():
                    raise ValueError("media-only release carried unexpected text")
                entry["text_unavailable"] += 1
                entry["media_only_urls"].append(doc.url)
            row = conn.execute(
                "SELECT title_original, text_original, published_date, source_identity,"
                " first_seen_run, content_sha256, capture_sha256"
                " FROM shadow_records WHERE url = ?", (doc.url,)).fetchone()
            if row:
                entry["duplicates"] += 1
                changed = changed_original(doc, row)
                if changed:
                    entry["changed_original_holds"] += 1
                    entry["changed_original_items"].append(changed)
                continue
            identity = release_slug(doc.url)
            if not identity:
                raise ValueError("release has no path identity: %s" % doc.url)
            metadata = {"publication_kind": doc.extra["publication_kind"]}
            if doc.extra.get("content_verdict"):
                metadata["content_verdict"] = doc.extra["content_verdict"]
            conn.execute(
                "INSERT INTO shadow_records (url, source_identity, source_slug,"
                " title_original, text_original, published_date, language_tag,"
                " publication_kind, content_sha256, capture_sha256,"
                " retrieved_at, first_seen_run, metadata_json)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (doc.url, identity, doc.source_slug, doc.title_original,
                 doc.text_original, doc.published_date, doc.language_tag,
                 doc.extra["publication_kind"], doc.extra["content_sha256"],
                 doc.extra.get("capture_sha256"), doc.extra.get("retrieved_at"),
                 run_id, json.dumps(metadata, sort_keys=True)))
            entry["inserted"] += 1
            inserted.add(doc.url)
            entry["content_hashes"].append(doc.extra["content_sha256"])
    conn.commit()
    entry["stored_total"] = conn.execute(
        "SELECT COUNT(*) FROM shadow_records").fetchone()[0]
    rng = conn.execute("SELECT MIN(published_date), MAX(published_date) "
                       "FROM shadow_records").fetchone()
    entry["corpus_range"] = list(rng) if rng else [None, None]
    conn.close()
    outstanding.update((r.url, r.hint_published_date) for r in missing)
    left = {u: d for u, d in sorted(outstanding.items(), key=lambda x: (x[1], x[0]))
            if u not in held and u not in inserted}
    entry.update(outstanding=len(left), outstanding_releases=left,
                 oldest_outstanding=min(left.values(), default=None),
                 outstanding_delisted=[u for u in left if u not in listed],
                 outstanding_refused=[u for u in left if u in listed
                                      and left[u] < recent and refused[u] >= REFUSALS])

    # Result taxonomy — honest distinctions, not one "success".
    if red and entry["access_failures"]:
        entry.update(result=st.AUTH_FAILURE, health="fail",
                     error_detail="%d item(s) returned HTTP 403"
                                  % entry["access_failures"])
    elif red and entry["fetch_failures"]:
        # A successful duplicate or insertion must not conceal another
        # selected document's fetch failure. Do not qualify an incomplete
        # scheduled slot as healthy; the ledger still preserves both counts.
        entry.update(result=st.FETCH_FAILURE, health="fail",
                     error_detail="%d of %d selected item(s) could not be retrieved"
                                  % (entry["fetch_failures"], entry["selected"]))
    elif red:
        # E.g. 2026-10-13: 33 duplicate originals plus one unparsed release
        # were incorrectly classified OK_ALL_DUPLICATES, health=ok. Partial
        # extraction is neither a complete duplicate day nor source silence.
        entry.update(result=st.EXTRACTION_FAILURE, health="fail",
                     error_detail="%d of %d retrieved item(s) failed extraction"
                                  % (entry["extraction_failures"], entry["retrieved"]))
    elif entry["inserted"]:
        entry.update(result=st.OK, health="ok")
    elif entry["duplicates"]:
        entry.update(result=st.OK_ALL_DUPLICATES, health="ok")
    else:
        entry.update(result=st.OK_NO_PUBLICATIONS, health="ok")
    if entry["health"] == "ok" and entry["failure_log"]:
        entry.update(health="partial",
                     error_detail="%d release(s) older than the lookback could not be collected"
                                  % len(entry["failure_log"]))
    return _finish(entry, state_dir, db_path)


def _finish(entry, state_dir: Path, db_path: Path) -> dict:
    entry["finished_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    entry["state_sha256_after"] = file_sha256(db_path)

    # Day 0 is the first terminal-successful run, written once.
    clock_path = state_dir / "clock.json"
    terminal_ok = entry["result"] in (st.OK, st.OK_NO_PUBLICATIONS,
                                      st.OK_ALL_DUPLICATES, st.OK_ALL_FILTERED)
    if terminal_ok:
        if clock_path.exists():
            clock = json.loads(clock_path.read_text(encoding="utf-8"))
        else:
            clock = {"day_zero_utc": entry["finished_utc"],
                     "day_zero_run_id": entry["run_id"]}
            clock_path.write_text(json.dumps(clock, indent=1) + "\n",
                                  encoding="utf-8")
        entry["day_zero_utc"] = clock["day_zero_utc"]
        d0 = datetime.fromisoformat(clock["day_zero_utc"])
        entry["shadow_day"] = (datetime.fromisoformat(entry["finished_utc"])
                               - d0).days
    else:
        # A failed run neither starts nor advances the clock.
        if clock_path.exists():
            clock = json.loads(clock_path.read_text(encoding="utf-8"))
            entry["day_zero_utc"] = clock["day_zero_utc"]
        entry["shadow_day"] = None

    name = "%s-%s.json" % (entry["finished_utc"].replace(":", "").replace("-", ""),
                           entry["run_id"])
    (state_dir / "ledger" / name).write_text(
        json.dumps(entry, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return entry


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--target-date", default=None)
    ap.add_argument("--lookback-days", type=int, default=30)
    ap.add_argument("--cap", type=int, default=40)
    ap.add_argument("--run-id", default=os.environ.get("GITHUB_RUN_ID", "local"))
    ap.add_argument("--commit", default=os.environ.get("GITHUB_SHA", "local"))
    ap.add_argument("--event-name",
                    default=os.environ.get("GITHUB_EVENT_NAME"),
                    help="the GitHub event that started this run. 'schedule' "
                         "resolves the logical date from --cron-utc; anything "
                         "else records the UTC date it actually ran on.")
    ap.add_argument("--cron-utc", default=None,
                    help="the workflow's cron time-of-day in UTC (HH:MM). "
                         "Required for a scheduled run: a job started after "
                         "midnight belongs to the previous day's slot.")
    ap.add_argument("--run-attempt",
                    default=os.environ.get("GITHUB_RUN_ATTEMPT") or "1",
                    help="GITHUB_RUN_ATTEMPT: 1 on a first attempt, higher on "
                         "a re-run. A re-run without --target-date is refused "
                         "rather than re-dated. Local calls default to 1.")
    args = ap.parse_args(argv)

    # The logical collection date, not the execution date. See
    # core/shadow_schedule.py for why those are not the same thing.
    try:
        target, target_source = resolve_target_date(
            datetime.now(timezone.utc), args.event_name, args.cron_utc,
            args.target_date, args.run_attempt)
    except ScheduleError as exc:
        print("collection refused: %s" % exc, file=sys.stderr)
        return 2
    entry = run(Path(args.state_dir), target, args.lookback_days, args.cap,
                args.run_id, args.commit, target_source=target_source)

    print(json.dumps({k: v for k, v in entry.items()
                      if k != "content_hashes"}, indent=1, sort_keys=True))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("## Singapore shadow run\n\n")
            fh.write("| field | value |\n|---|---|\n")
            for k in ("result", "health", "shadow_day", "discovered",
                      "selected", "retrieved", "inserted", "duplicates",
                      "changed_original_holds", "text_unavailable", "fetch_failures", "extraction_failures",
                      "access_failures",
                      "outstanding", "stored_total", "robots_status"):
                fh.write("| %s | %s |\n" % (k, entry.get(k)))
    # A failing run must fail the job.
    return 0 if entry["health"] in ("ok", "partial") else 1


if __name__ == "__main__":
    raise SystemExit(main())
