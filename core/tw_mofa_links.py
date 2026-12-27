"""Approved Taiwan bibliographic records in the shared 0018 document ledger."""
from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from scraper.sources.tw_mofa import CHANNELS, FAMILY, ISSUER, LINK, TAIPEI, Hold, digest, validate

REPO = "VSSpowerlifting/IndoPacificRecord"
WORKFLOW = REPO + "/.github/workflows/daily_update.yml@refs/heads/main"
OGDL = "https://data.gov.tw/license"
# Separate from desk visibility and the source-use decision. Pausing never deletes evidence.
DAILY_ENABLED = True


def inactive_reason():
    if not DAILY_ENABLED:
        return "Taiwan metadata collection paused"
    if (os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("GITHUB_REPOSITORY") != REPO
            or os.getenv("GITHUB_REF") != "refs/heads/main"
            or os.getenv("GITHUB_WORKFLOW_REF") != WORKFLOW
            or os.getenv("GITHUB_EVENT_NAME") not in ("schedule", "workflow_dispatch")):
        return "Taiwan metadata runs only in Daily on main"
    return None


def daily_identity():
    run, attempt = os.getenv("GITHUB_RUN_ID", ""), os.getenv("GITHUB_RUN_ATTEMPT", "")
    if inactive_reason() or not all(re.fullmatch("[1-9][0-9]*", n) for n in (run, attempt)):
        raise Hold("unverified_daily_run")
    # Daily explicitly checks out main at job start. The triggering SHA may be older.
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[1],
                                  text=True).strip()
    return "daily-" + run + "-" + attempt, sha


def canonical(row):
    return json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def checked_report(report):
    if set(report) != set(CHANNELS):
        raise Hold("channel_missing")
    for values in report.values():
        if (set(values) != {"listed", "matched", "held", "feed_sha256", "index_sha256"}
                or not all(re.fullmatch("[a-f0-9]{64}", values[key])
                           for key in ("feed_sha256", "index_sha256"))
                or not all(type(values[key]) is int for key in ("listed", "matched", "held"))
                or not 1 <= values["matched"] <= values["listed"] <= 50
                or values["matched"] + values["held"] != values["listed"]):
            raise Hold("invalid_channel_receipt")
    return report


def admit(conn, batch, run, sha):
    """One atomic transaction owned by the caller. Record repeats without extra versions."""
    rows, report = batch
    checked_report(report)
    if not re.fullmatch("[0-9a-f]{40}", sha) or not re.fullmatch(
            r"(?:daily-[1-9]\d*-[1-9]\d*|initial-[0-9]{8}T[0-9]{6}Z)", run):
        raise Hold("invalid_provenance")
    now = datetime.now(timezone.utc)
    observed, today = now.isoformat(), now.astimezone(TAIPEI).date().isoformat()
    counts = dict.fromkeys(CHANNELS, 0)
    seen, inserts = set(), []
    for row in rows:
        identity = validate(row, today)
        if identity in seen:
            raise Hold("duplicate_identity")
        seen.add(identity)
        key = LINK.fullmatch(row["url"])[1]
        counts[key] += 1
        data = canonical(row)
        hashed = digest(data.encode())
        prior = [r[0] for r in conn.execute(
            "SELECT metadata_sha256 FROM official_document_versions WHERE source_family=? "
            "AND source_identity=? ORDER BY first_observed_utc DESC", (FAMILY, identity))]
        if hashed in prior:
            if prior[0] != hashed:
                raise Hold("reverted_metadata")
            continue
        inserts.append((FAMILY, identity, hashed, data, report[key]["feed_sha256"], observed, run, sha))
    if any(counts[key] != report[key]["matched"] for key in counts):
        raise Hold("match_count_changed")
    held = sum(v["held"] for v in report.values())
    conn.execute("INSERT INTO official_document_collection_runs VALUES (?,?,?,?,?,?)",
                 (FAMILY, run, observed, sha, "partial" if held else "ok", canonical(report)))
    conn.executemany("INSERT INTO official_document_versions VALUES (?,?,?,?,?,?,?,?)", inserts)
    return len(inserts), len(rows) - len(inserts), held


def public_links(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND "
                        "name='official_document_versions'").fetchone():
        return []
    newest = {}
    for identity, hashed, data, capture, observed, sha, receipt in conn.execute(
            "SELECT v.source_identity,v.metadata_sha256,v.metadata_json,v.capture_sha256,"
            "v.first_observed_utc,v.collector_commit,r.report_json FROM official_document_versions v "
            "LEFT JOIN official_document_collection_runs r ON v.source_family=r.source_family "
            "AND v.source_run=r.source_run AND v.collector_commit=r.collector_commit "
            "AND v.first_observed_utc=r.observed_utc AND r.status IN ('ok','partial') "
            "WHERE v.source_family=? ORDER BY v.first_observed_utc DESC", (FAMILY,)):
        row = json.loads(data)
        today = datetime.fromisoformat(observed).astimezone(TAIPEI).date().isoformat()
        if (not receipt or identity != validate(row, today) or canonical(row) != data
                or not re.fullmatch("[0-9a-f]{40}", sha) or digest(data.encode()) != hashed):
            raise Hold("unverified_metadata")
        key = LINK.fullmatch(row["url"])[1]
        if checked_report(json.loads(receipt))[key]["feed_sha256"] != capture:
            raise Hold("capture_mismatch")
        newest.setdefault(identity, {
            "source_identity": identity, "source_url": row["url"], "published_date": row["date"],
            "title_original": row["title"], "source_name": ISSUER + " · " + CHANNELS[key][0],
            "processing_note": f"{ISSUER}, {row['date'][:4]}. OGDL-Taiwan 1.0 ({OGDL}). "
                               "Title, date, and link checked against the ministry’s feed and index."
        })
    return sorted(newest.values(), key=lambda r: (r["published_date"], r["source_identity"]),
                  reverse=True)


def load_public_links(db_path):
    from scripts.reconcile_db import read_only
    with read_only(str(db_path)) as conn:
        return public_links(conn)
