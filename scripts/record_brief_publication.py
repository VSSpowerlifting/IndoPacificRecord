#!/usr/bin/env python3
"""
Record when published Briefs first went live.

The record `research/brief_publication_dates.json` is what the All Briefs
catalogue calls a publication date (founder decision, 14 December 2026). The
date is the America/New_York calendar date of the gh-pages commit that first
added the Brief's page. The commit and its UTC time are kept as evidence.

Run after a release is deployed and verified live (docs/ARCHITECTURE_AND_
PUBLISHING.md §7, step 7):

    git fetch origin gh-pages
    .venv/bin/python scripts/record_brief_publication.py

It adds every approved Brief that is on gh-pages and not yet recorded, and
leaves recorded entries untouched. `--check` reports without writing.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.brief_collection import (                           # noqa: E402
    PUBLICATION_DATES, PUBLICATION_SCHEMA, PUBLICATION_RULE, publication_day)

BRIEFS = REPO_ROOT / "briefs"


def first_deploy(slug: str, ref: str):
    """
    The (commit, UTC stamp) that first added briefs/<slug>.html to `ref`, or
    None when the page is not on the public site now. A Brief withheld after
    an earlier deployment (Nos. 15-17) is therefore not recorded.
    """
    page = "%s:briefs/%s.html" % (ref, slug)
    if subprocess.run(["git", "cat-file", "-e", page], cwd=REPO_ROOT,
                      capture_output=True).returncode:
        return None
    log = subprocess.run(
        ["git", "log", ref, "--diff-filter=A", "--format=%H %ct", "--",
         "briefs/%s.html" % slug],
        cwd=REPO_ROOT, check=True, capture_output=True, text=True).stdout.split()
    if not log:
        return None
    commit, seconds = log[-2], int(log[-1])
    stamp = datetime.fromtimestamp(seconds, timezone.utc)
    return commit, stamp.strftime("%Y-%m-%dT%H:%M:%SZ")


def approved_briefs():
    for path in sorted(BRIEFS.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("editorial_status") == "approved" and data.get("issue_number") is not None:
            yield data["issue_number"], path.stem


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--ref", default="origin/gh-pages")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)

    if PUBLICATION_DATES.exists():
        record = json.loads(PUBLICATION_DATES.read_text(encoding="utf-8"))
    else:
        record = {"schema": PUBLICATION_SCHEMA, "published": []}
    record = {"schema": PUBLICATION_SCHEMA, "rule": PUBLICATION_RULE,
              "published": record.get("published") or []}
    known = {row["slug"] for row in record["published"]}
    added = []
    for number, slug in approved_briefs():
        if slug in known:
            continue
        found = first_deploy(slug, args.ref)
        if not found:
            print("not on %s: No. %s %s" % (args.ref, number, slug))
            continue
        commit, stamp = found
        row = {"issue": number, "slug": slug, "first_deploy_commit": commit,
               "first_deploy_utc": stamp, "published_on": publication_day(stamp)}
        record["published"].append(row)
        added.append(row)
        print("recorded: No. %s %s published %s (first deployed %s)"
              % (number, slug, row["published_on"], stamp))
    record["published"].sort(key=lambda r: r["issue"])
    if added and not args.check:
        PUBLICATION_DATES.write_text(
            json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if not added:
        print("nothing to record")
    return 0


if __name__ == "__main__":
    sys.exit(main())
