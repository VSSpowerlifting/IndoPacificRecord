"""Admit preserved Treasury first-party metadata into isolated live SQLite tables.

Requires an explicit standing-approval flag; publishing is a separate workflow.
Do not ingest publisher headlines, source bodies, attachments or models.
"""
from __future__ import annotations
import argparse
import json
import re
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from core.us_treasury_official_metadata import admit, TreasuryAdmissionHold
from scripts.us_listing_observations import observed_day

def run(source_checkout, production_db):
    source_checkout = Path(source_checkout).resolve(strict=True)
    production_db = Path(production_db).resolve(strict=True)
    sha = subprocess.check_output(
        ["git", "-C", str(source_checkout), "rev-parse", "HEAD"], text=True).strip()
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise TreasuryAdmissionHold("unverifiable_source_commit")
    observation_dir = source_checkout / "observations"
    paths = sorted(observation_dir.glob("*.json"))
    if not paths or len(paths) > 5000:
        raise TreasuryAdmissionHold("missing_or_excessive_source_history")
    # Daily calls this inside pipeline.py, where other connections to the
    # same WAL database may still be open. The database keeps its own journal
    # mode (switching WAL to DELETE fails at once while any other connection
    # is open), and the connection is closed on exit rather than left for
    # garbage collection. The busy timeout covers a competing writer only.
    with closing(sqlite3.connect(str(production_db), timeout=30)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        newly, held = 0, set()
        for path in paths:
            raw = b"" if path.is_symlink() else path.read_bytes()
            day = observed_day(path.name, raw)
            if day is None:
                raise TreasuryAdmissionHold("invalid_observation_file")
            newly += admit(con, json.loads(raw), receipt_day=day, source_sha=sha,
                           observation=path.stem, held=held)
        if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise TreasuryAdmissionHold("database_integrity_hold")
    return {"source_commit_sha":sha, "observations":len(paths),
            "new_official_metadata_records":newly,
            "held_identities":sorted(held),
            "source_bodies_copied":False, "publisher_titles_copied":False}

def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-checkout",required=True)
    parser.add_argument("--production-db",required=True)
    parser.add_argument("--standing-official-links-approval",action="store_true")
    args = parser.parse_args(argv)
    if not args.standing_official_links_approval:
        raise SystemExit("HOLD: missing standing metadata-only owner approval")
    try:
        print(json.dumps(run(args.source_checkout,args.production_db),sort_keys=True))
    except (TreasuryAdmissionHold, ValueError, OSError, sqlite3.Error,
            subprocess.CalledProcessError) as exc:
        raise SystemExit("HOLD: Treasury source admission failed: " + str(exc))

if __name__ == "__main__":
    main()
