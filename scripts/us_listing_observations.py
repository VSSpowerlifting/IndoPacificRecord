"""Preserve and order the U.S. press-listing observations (USCC, Treasury, BIS).

A day's first observation is observations/<day>.json and is never rewritten. A
later capture that differs is kept beside it as
observations/<day>T<HHMMSS>Z-<first 16 hex of its SHA-256>.json, so name order
is capture order. Captures preserved after midnight share 235959 and sort by hash. Standard library only: the shadow workflows run this file by
path from inside the state checkout.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

MAX_BYTES = 120000
NAME = re.compile(r"(20[0-9]{2}-[0-9]{2}-[0-9]{2})(?:T[0-9]{6}Z-([0-9a-f]{16}))?\.json")


def observed_day(name, raw):
    """The day a preserved file names, or None if the name or bytes do not agree."""
    match = NAME.fullmatch(name)
    if match is None or not 0 < len(raw) <= MAX_BYTES:
        return None
    if match[2] and hashlib.sha256(raw).hexdigest()[:16] != match[2]:
        return None
    return match[1]


def preserve(packet, directory, *, now):
    """Keep one capture; return its new path, or None if it is already held."""
    raw = Path(packet).read_bytes()
    day = json.loads(raw)["observed_on_utc"]
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError("observed_on_utc is not a plain UTC day")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / (day + ".json")
    if target.exists():
        if any(path.read_bytes() == raw for path in directory.glob(day + "*.json")):
            return None
        # A capture preserved after midnight still belongs to its observed day.
        stamp = now.strftime("%H%M%S") if now.date().isoformat() == day else "235959"
        target = directory / ("%sT%sZ-%s.json" % (day, stamp, hashlib.sha256(raw).hexdigest()[:16]))
    if observed_day(target.name, raw) != day:
        raise ValueError("observation is empty, oversized or misnamed")
    with target.open("xb") as out:
        out.write(raw)
    target.chmod(0o644)
    return target


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--packet", required=True)
    parser.add_argument("--directory", required=True)
    args = parser.parse_args(argv)
    kept = preserve(args.packet, args.directory, now=datetime.now(timezone.utc))
    if kept is not None:
        print(kept)


if __name__ == "__main__":
    main()
