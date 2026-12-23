#!/usr/bin/env python3
"""Put a Daily's database on main without losing a run or undoing another's work.

  check    refuse a database that would remove or reset what main already holds
  save     keep the finished run's database and the commit it started from
  persist  publish the saved database when the ordinary commit step did not

`persist` never touches the working tree or the index. It merges the saved
database with whatever main holds now, checks the result, and writes the commit
directly, so a half-finished rebase cannot stop it. If the merge or a check
refuses, the run's database goes to `salvage/<run>` and the step fails: the paid
work is kept, and main is not changed.

Exit status: 0 done or nothing to do; 1 refused.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.retired_article_urls import has_retired_table, is_retired  # noqa: E402

DB = "pla_watch.db"
ATTEMPTS = 3
# Rows a rule elsewhere may remove: a category correction, and an original
# component whose pin was withdrawn (core/daily_record_originals.prune).
REMOVABLE = {"article_categories", "daily_record_originals"}
ORIGINALS = ("title_original", "text_original", "content_hash")


def git(*args, cwd=None, env=None, text=True, check=True, stdin=None):
    return subprocess.run(["git", *args], cwd=cwd, env=env, text=text, check=check,
                          stdout=subprocess.PIPE, stderr=None if check else subprocess.PIPE,
                          input=stdin)


@contextlib.contextmanager
def _pair(published, candidate):
    """Both databases, copied, as `pub` and `main` on one connection."""
    with tempfile.TemporaryDirectory(prefix="corpus-check-") as tmp:
        for name, source in (("pub", published), ("new", candidate)):
            for suffix in ("", "-wal"):
                if os.path.exists(str(source) + suffix):
                    shutil.copyfile(str(source) + suffix, f"{tmp}/{name}{suffix}")
        con = sqlite3.connect(f"{tmp}/new")
        try:
            con.execute("ATTACH ? AS pub", (f"{tmp}/pub",))
            yield con
        finally:
            con.close()


def _tables(con, schema):
    return {r[0] for r in con.execute(
        f"SELECT name FROM {schema}.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}


def _info(con, schema, table):
    return con.execute(f"PRAGMA {schema}.table_info({table})").fetchall()


def regressions(published, candidate, allow=()):
    """What `candidate` would take away from `published`.

    Every table is covered by its own primary key, so a table added later is
    covered without being listed here. `allow` names accepted losses, each as
    `kind:key`; a retirement needs `retired:<count>`.
    """
    allow, found = set(allow), []

    def lost(kind, keys, what):
        keys = [str(k) for k in keys if f"{kind}:{k}" not in allow]
        if keys:
            found.append(f"{len(keys)} {what}: {', '.join(keys[:5])}")

    with _pair(published, candidate) as con:
        ours, theirs = _tables(con, "main"), _tables(con, "pub")
        lost("table", sorted(theirs - ours), "table(s) missing")
        for table in sorted(theirs & ours - REMOVABLE - {"articles"}):
            key = [r[1] for r in sorted(_info(con, "pub", table), key=lambda r: r[5]) if r[5]]
            missing = {r[1] for r in _info(con, "pub", table)} - {r[1] for r in _info(con, "main", table)}
            lost("column", sorted(f"{table}.{c}" for c in missing), "column(s) missing")
            if not key:
                found.append(f"{table} has no primary key, so its rows cannot be checked")
                continue
            if set(key) & missing:
                continue
            lost("row", [table + "/" + "/".join(map(str, r)) for r in con.execute(
                f"SELECT {','.join('p.' + c for c in key)} FROM pub.{table} p WHERE NOT EXISTS "
                f"(SELECT 1 FROM main.{table} m WHERE "
                + " AND ".join(f"m.{c} IS p.{c}" for c in key) + ")")], "row(s) missing")
        if not {"articles", "sources"} <= ours & theirs:
            return found or ["articles or sources table missing"]

        gone = [r for r in con.execute(
            "SELECT p.id, p.url FROM pub.articles p LEFT JOIN main.articles m "
            "ON m.id=p.id AND m.url=p.url WHERE m.id IS NULL")]
        lost("article", [i for i, url in gone if not is_retired(con, url)],
             "article(s) missing or renumbered")
        if has_retired_table(con) and "retired_article_urls" in theirs:
            added = con.execute(
                "SELECT COUNT(*) FROM main.retired_article_urls WHERE url_sha256 NOT IN "
                "(SELECT url_sha256 FROM pub.retired_article_urls)").fetchone()[0]
            if added:
                lost("retired", [added], "new retirement batch(es), of this size")

        both = "FROM pub.articles p JOIN main.articles m ON m.id=p.id AND m.url=p.url "
        cols = {r[1] for r in _info(con, "pub", "articles")} & {
            r[1] for r in _info(con, "main", "articles")}
        absent = {r[1] for r in _info(con, "pub", "articles")} - cols
        lost("column", sorted(f"articles.{c}" for c in absent), "column(s) missing")

        def articles(kind, where, what):
            lost(kind, [r[0] for r in con.execute(f"SELECT p.id {both} WHERE {where}")], what)
        for col in ("passed_relevance", "analyzed_at"):
            if col in cols:
                articles("decision", f"p.{col} IS NOT NULL AND m.{col} IS NULL",
                         f"article(s) lost {col}")
        if {"processing_attempts", "analyzed_at"} <= cols:
            # A successful analysis clears the count; nothing else may.
            articles("attempts", "COALESCE(m.processing_attempts,0) < COALESCE(p.processing_attempts,0) "
                     "AND (m.analyzed_at IS NULL OR m.analyzed_at IS p.analyzed_at)",
                     "article(s) with fewer recorded attempts")
        if {"title_translation_attempts", "title_translation_attempt_source"} <= cols:
            articles("attempts", "COALESCE(m.title_translation_attempts,0) < "
                     "COALESCE(p.title_translation_attempts,0) AND "
                     "m.title_translation_attempt_source IS p.title_translation_attempt_source",
                     "article(s) with fewer recorded headline attempts")
        articles("attribution",
                 "(SELECT slug FROM pub.sources WHERE id=p.source_id) IS NOT "
                 "(SELECT slug FROM main.sources WHERE id=m.source_id)",
                 "article(s) moved to another source")
        for col in ORIGINALS:
            articles("original", f"p.{col} IS NOT NULL AND m.{col} IS NOT p.{col}",
                     f"article(s) with a changed {col}")
    return found


def blob_to(ref, path, cwd=None):
    """The database tracked at `ref`, written to `path`; its blob id."""
    blob = git("rev-parse", f"{ref}:{DB}", cwd=cwd).stdout.strip()
    with open(path, "wb") as out:
        subprocess.run(["git", "cat-file", "blob", blob], cwd=cwd, check=True, stdout=out)
    return blob


def snapshot(source, target):
    """A complete copy, including rows still in a write-ahead log."""
    with tempfile.TemporaryDirectory(prefix="corpus-copy-") as tmp:
        for suffix in ("", "-wal"):
            if os.path.exists(str(source) + suffix):
                shutil.copyfile(str(source) + suffix, f"{tmp}/db{suffix}")
        con = sqlite3.connect(f"{tmp}/db")
        try:
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            con.execute("PRAGMA journal_mode=DELETE")
        finally:
            con.close()
        shutil.move(f"{tmp}/db", target)


def save(directory, db=DB, cwd=None):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    base = git("rev-parse", "HEAD", cwd=cwd).stdout.strip()
    snapshot(Path(cwd or ".") / db, directory / "run.db")
    (directory / "run.json").write_text(json.dumps({"base": base}))
    return base


def commit_tree(parent, db, message, cwd=None):
    """A commit on `parent` that changes only the database."""
    blob = git("hash-object", "-w", str(db), cwd=cwd).stdout.strip()
    with tempfile.TemporaryDirectory(prefix="corpus-index-") as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": f"{tmp}/index"}
        git("read-tree", parent, cwd=cwd, env=env)
        git("update-index", "--cacheinfo", f"100644,{blob},{DB}", cwd=cwd, env=env)
        tree = git("write-tree", cwd=cwd, env=env).stdout.strip()
    return git("commit-tree", tree, "-p", parent, "-F", "-", cwd=cwd, stdin=message).stdout.strip()


def merged(base, published, local, out):
    """`local` brought onto `published`, or SystemExit with the reasons."""
    from scripts.reconcile_db import gates, reconcile
    if Path(base).read_bytes() == Path(published).read_bytes():
        shutil.copyfile(local, out)
    else:
        con, _ = reconcile(str(base), str(published), str(local), str(out))
        problems = gates(con, str(published), str(local), str(out))
        con.close()
        if problems:
            raise SystemExit("; ".join(problems))
    from migrations.runner import connect
    from scripts.verify_db_current import check
    with contextlib.closing(connect(Path(out))) as con:
        problems = check(con)
        con.execute("PRAGMA journal_mode=DELETE")
    problems += regressions(published, out)
    if problems:
        raise SystemExit("; ".join(problems))


def persist(directory, run, subject, remote="origin", cwd=None):
    directory = Path(directory)
    base = json.loads((directory / "run.json").read_text())["base"]
    local, trailer = directory / "run.db", f"Daily-Run: {run}"
    message = f"{subject}\n\n{trailer}\n"
    with tempfile.TemporaryDirectory(prefix="corpus-persist-") as tmp:
        base_db, published, out = (Path(tmp) / n for n in ("base.db", "published.db", "out.db"))
        blob_to(base, base_db, cwd)
        if local.read_bytes() == base_db.read_bytes() or _same_rows(base_db, local):
            print("No newly collected records to persist.")
            return 0
        reason = "main kept advancing"
        for _ in range(ATTEMPTS):
            git("fetch", "--quiet", remote, "main", cwd=cwd)
            tip = git("rev-parse", "FETCH_HEAD", cwd=cwd).stdout.strip()
            # A push can succeed although its reply was lost.
            if git("log", "--format=%H", "--fixed-strings", f"--grep={trailer}",
                   f"{base}..{tip}", cwd=cwd).stdout.strip():
                print("This run's database is already on main.")
                return 0
            blob_to(tip, published, cwd)
            try:
                merged(base_db, published, local, out)
            except (Exception, SystemExit) as exc:  # noqa: BLE001 - every refusal is salvaged
                reason = f"{type(exc).__name__}: {exc}"
                break
            commit = commit_tree(tip, out, message, cwd)
            if git("push", remote, f"{commit}:refs/heads/main", cwd=cwd, check=False).returncode == 0:
                print(f"::warning title=Run persisted::{subject} ({commit[:10]})")
                return 0
        branch = f"salvage/{run}"
        commit = commit_tree(base, local, message, cwd)
        kept = git("push", remote, f"{commit}:refs/heads/{branch}", cwd=cwd, check=False)
        where = f"kept on {branch}" if kept.returncode == 0 else "NOT kept: " + kept.stderr.strip()
        print(f"::error title=Run not on main::{' '.join(reason.split())[:600]} | database {where}")
        return 1


def _same_rows(a, b):
    """True when both files hold the same schema and the same rows."""
    with _pair(a, b) as con:
        listing = "SELECT type,name,sql FROM {}.sqlite_master ORDER BY 1,2"
        if con.execute(listing.format("main")).fetchall() != con.execute(
                listing.format("pub")).fetchall():
            return False
        return not any(con.execute(
            f"SELECT 1 FROM (SELECT rowid,* FROM {x}.{t} EXCEPT SELECT rowid,* FROM {y}.{t}) LIMIT 1"
        ).fetchone() for t in _tables(con, "main") for x, y in (("main", "pub"), ("pub", "main")))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)
    c = sub.add_parser("check")
    c.add_argument("--published-ref", default="origin/main")
    c.add_argument("--db", default=DB)
    c.add_argument("--allow", action="append", default=[], metavar="KIND:KEY")
    s = sub.add_parser("save")
    s.add_argument("--dir", required=True)
    r = sub.add_parser("persist")
    r.add_argument("--dir", required=True)
    r.add_argument("--run", required=True)
    r.add_argument("--subject", required=True)
    a = p.parse_args(argv)
    if a.command == "save":
        print("Saved this run's database; it started from", save(a.dir)[:10])
        return 0
    if a.command == "persist":
        return persist(a.dir, a.run, a.subject)
    with tempfile.TemporaryDirectory(prefix="corpus-published-") as tmp:
        blob_to(a.published_ref, f"{tmp}/published.db")
        problems = regressions(f"{tmp}/published.db", a.db, a.allow)
    for problem in problems:
        print(f"::error title=Database regression::{problem}")
    if not problems:
        print("OK: nothing on main is removed or reset.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
