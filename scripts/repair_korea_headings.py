#!/usr/bin/env python3
"""Give admitted Korea Records the full official headline. Default is read-only.

The bridge used to store only the first line of a headline the ministry printed
over several lines. This replaces it from what the database already holds: the
headline comes from the released Korean text, and the digest of the official
listing title shows which lines it covers. A machine English heading is
replaced only by the stored machine English of those same lines. No request to
the publisher, no model call, nothing newly translated.

A record keeps its id, URL, dates, text, summary, QA state and attempts. One
whose listing words the title differently is left as it is and listed.
Running the command again changes nothing.

`corpus_accept` in the output names each changed original title. Committing the
repaired database needs every one of them twice: `corpus_commit.py pack --allow
KEY`, and a `Corpus-Accept: KEY` line in the pull request's last commit message
(docs/RECONCILIATION_AND_CI.md).
"""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import DB_PATH
from core.korea_corpus_bridge import (
    _now, _sha, heading_lines, headline_runs, listed_run, source_lines,
)
from migrations.runner import connect
from processing.korea_shared_queue import pin_hold
from processing.korea_translation_qa import english_heading
from scripts.reconcile_db import read_only

ROWS = """
SELECT k.source_identity, k.original_text_sha256, k.document_heading_sha256,
       a.id, a.title_original, a.title_english, a.text_original, a.text_english,
       a.content_hash, s.original_title_sha256
FROM korea_corpus_admissions k
JOIN articles a ON a.id = k.article_id
LEFT JOIN korea_official_source_records s ON s.source_identity = k.source_identity
WHERE k.state = 'admitted' ORDER BY a.id"""


def decide(row):
    """(outcome, headline, English heading) for one admitted record."""
    if pin_hold(row):
        return "stored_record_does_not_match_its_pin", None, None
    runs = headline_runs(row["text_original"])
    run = listed_run(runs, row["original_title_sha256"])
    if run is None:
        return ("listing_words_the_title_differently" if len(runs) > 1
                else "one_line_headline"), None, None
    at, lines = run
    headline = " ".join(lines)
    if headline == row["title_original"]:
        return "already_complete", None, None
    english = row["title_english"]
    if english is not None:
        stored = (row["text_english"] or "").split("\n")
        now = heading_lines(row["text_original"], row["title_original"])
        full = english_heading(stored, at)
        if (len(stored) != len(source_lines(row["text_original"]))
                or english != english_heading(stored, now) or not full):
            return "english_heading_not_from_its_text", None, None
        english = full
    return "repair", headline, english


def plan(conn):
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute(ROWS)]
    return [(row, *decide(row)) for row in rows]


def report(decisions):
    ids = {}
    for row, outcome, _, _ in decisions:
        ids.setdefault(outcome, []).append(row["id"])
    fixed = [(row, english) for row, outcome, _, english in decisions
             if outcome == "repair"]
    return {
        "admitted": len(decisions),
        "counts": {outcome: len(found) for outcome, found in sorted(ids.items())},
        "repair": ids.get("repair", []),
        "repair_english_heading": [r["id"] for r, english in fixed
                                   if english is not None],
        "left_as_is": {outcome: found for outcome, found in sorted(ids.items())
                       if outcome not in ("repair", "already_complete",
                                          "one_line_headline")},
        "corpus_accept": ["original:%d" % r["id"] for r, _ in fixed],
    }


def execute(conn):
    """Repair in one transaction; any surprise rolls all of it back."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        decisions, now = plan(conn), _now()
        for row, outcome, headline, english in decisions:
            if outcome != "repair":
                continue
            changed = conn.execute(
                "UPDATE articles SET title_original = ?, title_english = ? "
                "WHERE id = ?", (headline, english, row["id"])).rowcount
            changed += conn.execute(
                "UPDATE korea_corpus_admissions SET document_heading_sha256 = ?, "
                "updated_at_utc = ? WHERE source_identity = ?",
                (_sha(headline), now, row["source_identity"])).rowcount
            if changed != 2:
                raise RuntimeError("article %d: unexpected row count" % row["id"])
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return decisions


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=DB_PATH)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true",
                      help="Default; print the counts and write nothing")
    mode.add_argument("--execute", action="store_true",
                      help="Write the repair in one transaction")
    args = ap.parse_args(argv)
    if args.execute:
        conn = connect(args.db)
        try:
            decisions = execute(conn)
        finally:
            conn.close()
    else:
        with read_only(str(args.db)) as conn:
            decisions = plan(conn)
    print(json.dumps({"written": args.execute, **report(decisions)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
