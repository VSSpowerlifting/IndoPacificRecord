#!/usr/bin/env python3
"""The one way the database reaches Git, and the one way it comes back.

  open      make pla_watch.db from this checkout's corpus/ (automatic for most tools)
  pack      write changed rows into corpus/, ready for `git add corpus`
  unchanged fail if pla_watch.db holds anything corpus/ does not
  verify    prove corpus/ is whole and sound
  check     refuse commits that would remove or reset what a base ref holds
  diff      count the rows added, changed and removed between two refs
  export    write the database of any commit to a file, whichever form it used
  resolve   settle a rebase or merge that stopped on corpus/
  restore   go back to an earlier generation, keeping what was added since

A Daily also uses:

  save      keep the finished run's database and the commit it started from
  land      move this checkout to main and put the run's rows on top
  persist   publish the saved database when the ordinary commit did not

core/corpus_store.py describes the stored form. `persist` never touches the
working tree or index, so a half-finished step cannot stop it. If main cannot
accept the run, its database goes to `salvage/<run>` and the step fails.

Exit status: 0 done or nothing to do; 1 refused; 10 `land` found the run on main.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import corpus_store as store  # noqa: E402
from core.corpus_store import CorpusError  # noqa: E402
from core.retired_article_urls import has_retired_table, is_retired  # noqa: E402
from processing.metadata import compute_content_hash, compute_held_content_hash  # noqa: E402

DB = store.DB
ATTEMPTS = 3
LANDED = 10
# Rows a rule elsewhere may remove: a category correction, and an original
# component whose pin was withdrawn (core/daily_record_originals.prune).
REMOVABLE = {"article_categories", "daily_record_originals"}
ORIGINALS = ("title_original", "text_original", "content_hash")
ACCEPT = "Corpus-Accept"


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
    `kind:key`; a retirement needs `retired:<count>`, and `restore` accepts all.
    """
    allow, found = set(allow), []
    if "restore" in allow:
        return []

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


def read_blobs(ref, names, cwd=None):
    """{name: bytes} at a commit, in one Git process."""
    out = git("cat-file", "--batch", cwd=cwd, text=False,
              stdin="".join(f"{ref}:{n}\n" for n in names).encode()).stdout
    found, at = {}, 0
    for name in names:
        end = out.index(b"\n", at)
        header = out[at:end].split()
        if len(header) != 3 or header[1] != b"blob":
            raise CorpusError(f"{name} is missing at {ref}")
        size = int(header[2])
        found[name] = out[end + 1:end + 1 + size]
        at = end + 2 + size
    return found


def stored_names(ref, cwd=None):
    out = git("ls-tree", "-r", "--name-only", "-z", ref, "--", store.FOLDER + "/", cwd=cwd).stdout
    return [n for n in out.split("\0") if n]


def tracked(ref, cwd=None):
    """The database at any commit: the parts, or the single file before them."""
    names = stored_names(ref, cwd)
    if not names:
        return read_blobs(ref, [DB], cwd)[DB]
    blobs = read_blobs(ref, names, cwd)
    if store.MANIFEST not in blobs:
        raise CorpusError(f"{store.MANIFEST} is missing at {ref}")
    manifest = blobs.pop(store.MANIFEST)
    return store.join(manifest, blobs, blobs.__getitem__)


def export(ref, path, cwd=None):
    Path(path).write_bytes(tracked(ref, cwd))


def generation_at(ref, cwd=None):
    """The generation at a commit, or None before the corpus was paged."""
    if not stored_names(ref, cwd):
        return None
    return store.parse(read_blobs(ref, [store.MANIFEST], cwd)[store.MANIFEST])[0]["generation"]


def files_for(db, parent, run, stage="collected"):
    """What a commit stores for `db`; refuses a corpus over the measured limit."""
    warning = store.size_warning(os.path.getsize(db))
    if warning:
        print(f"::warning title=Corpus size::{warning}")
    return store.split(db, run_id=run, stage=stage, parent=parent)


def pack(root=ROOT, run="local", stage="collected", allow=()):
    """Write the working file's changes into corpus/. True when anything changed."""
    root = Path(root)
    paged = (root / store.MANIFEST).exists()
    current = store.generation(root) if paged else None
    if paged and store.state(root).get("generation") != current:
        raise CorpusError(f"{DB} was not made from this checkout's corpus; nothing was packed")
    with tempfile.TemporaryDirectory(prefix="corpus-pack-") as tmp:
        new, old = f"{tmp}/new.db", f"{tmp}/old.db"
        store.snapshot(root / DB, new)
        Path(old).write_bytes(store.stored(root) if paged else tracked("HEAD", root))
        if paged and _same_rows(old, new):
            print("No row changed; corpus/ is as it was.")
            return False
        refuse(regressions(old, new, allow))
        files = files_for(new, current, run, stage)
        print(summary(old, new))
    # The manifest is written last. Stopped before that, corpus/ does not match
    # its manifest, every reader refuses it, and `git checkout corpus` undoes it.
    (root / store.FOLDER / "pages").mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        path = root / name
        if name == store.MANIFEST:
            for stale in (root / store.FOLDER / "pages").glob("*"):
                if stale.relative_to(root).as_posix() not in files:
                    stale.unlink()
        if not path.exists() or path.read_bytes() != content:
            store.write(path, content, beside=root)
    # The working file becomes exactly what was stored, with no write-ahead log.
    store.open_corpus(root, discard=True)
    return True


def altered_bodies(db):
    """Articles whose text is not the text their own hash was taken from.

    Part and manifest digests prove storage; this proves the source text. Korean
    originals are hashed as received, every other desk's with its title. Rows
    with no public text hash evidence that is held elsewhere.
    """
    with contextlib.closing(sqlite3.connect(db)) as con:
        return [i for i, url, known, title, text in con.execute(
            "SELECT id, url, content_hash, title_original, text_original FROM articles "
            "WHERE COALESCE(text_original,'')<>'' ORDER BY id")
            if known not in (compute_content_hash(title, text), compute_held_content_hash(title, url),
                             hashlib.sha256(text.encode()).hexdigest())]


def refuse(problems):
    if problems:
        raise CorpusError("; ".join(problems))


def differences(old, new):
    """{table: (added, changed, removed)}, matched by primary key."""
    found = {}
    with _pair(old, new) as con:
        ours, theirs = _tables(con, "main"), _tables(con, "pub")
        for table in sorted(ours | theirs):
            if table not in ours or table not in theirs:
                schema = "main" if table in ours else "pub"
                count = con.execute(f"SELECT COUNT(*) FROM {schema}.{table}").fetchone()[0]
                found[table] = (count, 0, 0) if table in ours else (0, 0, count)
                continue
            info = _info(con, "main", table)
            shared = [r[1] for r in info if r[1] in {c[1] for c in _info(con, "pub", table)}]
            key = [r[1] for r in info if r[5]] or shared
            match = " AND ".join(f"a.{c} IS b.{c}" for c in key)
            only = "SELECT COUNT(*) FROM {}.%s a WHERE NOT EXISTS (SELECT 1 FROM {}.%s b WHERE %s)" % (
                table, table, match)
            changed = " OR ".join(f"a.{c} IS NOT b.{c}" for c in shared)
            row = (con.execute(only.format("main", "pub")).fetchone()[0],
                   con.execute(f"SELECT COUNT(*) FROM main.{table} a JOIN pub.{table} b ON {match} "
                               f"WHERE {changed}").fetchone()[0],
                   con.execute(only.format("pub", "main")).fetchone()[0])
            if any(row):
                found[table] = row
    return found


def summary(old, new):
    rows = [f"{table} +{a} ~{c} -{r}" for table, (a, c, r) in differences(old, new).items()]
    return "Rows: " + ("; ".join(rows) or "none changed")


def commit_tree(parent, files, message, cwd=None):
    """A commit on `parent` that changes only the stored corpus."""
    entries = [f"0 {'0' * 40}\t{n}\n" for n in [DB, *stored_names(parent, cwd)]]
    for name, content in files.items():
        blob = git("hash-object", "-w", "--stdin", cwd=cwd, text=False, stdin=content).stdout
        entries.append(f"100644 {blob.decode().strip()}\t{name}\n")
    with tempfile.TemporaryDirectory(prefix="corpus-index-") as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": f"{tmp}/index"}
        git("read-tree", parent, cwd=cwd, env=env)
        git("update-index", "--index-info", cwd=cwd, env=env, stdin="".join(entries))
        tree = git("write-tree", cwd=cwd, env=env).stdout.strip()
    return git("commit-tree", tree, "-p", parent, "-F", "-", cwd=cwd, stdin=message).stdout.strip()


def merged(base, published, local, out):
    """`local`'s changes since `base`, brought onto `published`."""
    from scripts.reconcile_db import gates, reconcile
    if Path(base).read_bytes() == Path(published).read_bytes():
        shutil.copyfile(local, out)
    else:
        # Rows this run started from are gone from main: it was restored, or
        # damaged. Merging would quietly bring them back.
        gone = regressions(base, published, _retired_since(base, published))
        if gone:
            raise CorpusError("main no longer holds what this run started from: " + "; ".join(gone))
        con, _ = reconcile(str(base), str(published), str(local), str(out))
        problems = gates(con, str(published), str(local), str(out))
        con.close()
        refuse(problems)
    from migrations.runner import connect
    from scripts.verify_db_current import check
    with contextlib.closing(connect(Path(out))) as con:
        problems = check(con)
        con.execute("PRAGMA journal_mode=DELETE")
    refuse(problems + regressions(published, out))


def _retired_since(old, new):
    """The allowance for retirements main itself published in between."""
    counts = []
    for path in (old, new):
        with contextlib.closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro&immutable=1",
                                                uri=True)) as con:
            counts.append(con.execute("SELECT COUNT(*) FROM retired_article_urls").fetchone()[0]
                          if has_retired_table(con) else 0)
    return [f"retired:{counts[1] - counts[0]}"]


# -- a Daily's three steps ----------------------------------------------------

def save(directory, root=ROOT):
    if store.state(root).get("generation") != store.generation(root):
        raise CorpusError(f"{DB} was not made from this checkout's corpus")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    base = git("rev-parse", "HEAD", cwd=root).stdout.strip()
    store.snapshot(Path(root) / DB, directory / "run.db")
    (directory / "run.json").write_text(json.dumps({"base": base}))
    return base


def _base(directory):
    return json.loads((Path(directory) / "run.json").read_text())["base"]


def _tip(remote, root):
    git("fetch", "--quiet", remote, "main", cwd=root)
    return git("rev-parse", "FETCH_HEAD", cwd=root).stdout.strip()


def _landed(run, base, tip, root):
    """True when a push succeeded although its reply was lost."""
    return bool(git("log", "--format=%H", "--fixed-strings", f"--grep=Daily-Run: {run}",
                    f"{base}..{tip}", cwd=root).stdout.strip())


def land(directory, run, root=ROOT, remote="origin"):
    """Main's newest commit in this checkout, with the saved run's rows packed on top."""
    root, base = Path(root), _base(directory)
    tip = _tip(remote, root)
    if _landed(run, base, tip, root):
        print("This run is already on main.")
        return LANDED
    with tempfile.TemporaryDirectory(prefix="corpus-land-") as tmp:
        old, published, out = (Path(tmp) / n for n in ("base.db", "published.db", "out.db"))
        export(base, old, root)
        export(tip, published, root)
        merged(old, published, Path(directory) / "run.db", out)
        # The site is rendered again from the result, so only small state files
        # the pipeline wrote are carried across.
        keep = {n: (root / n).read_bytes() for n in git(
            "diff", "--name-only", "HEAD", "--", ".github/state", cwd=root).stdout.splitlines()
            if (root / n).is_file()}
        git("reset", "--quiet", "--hard", tip, cwd=root)
        git("clean", "-fdq", "--", "output", cwd=root)
        for name, content in keep.items():
            (root / name).write_bytes(content)
        for suffix in store.SIDECARS:
            Path(str(root / DB) + suffix).unlink(missing_ok=True)
        store.write(root / DB, out.read_bytes())
        store.record(root, "", store.generation(root))
    pack(root, run, "analyzed")
    return 0


def persist(directory, run, subject, root=ROOT, remote="origin"):
    base, local = _base(directory), Path(directory) / "run.db"
    message = f"{subject}\n\nDaily-Run: {run}\n"
    with tempfile.TemporaryDirectory(prefix="corpus-persist-") as tmp:
        old, published, out = (Path(tmp) / n for n in ("base.db", "published.db", "out.db"))
        export(base, old, root)
        if _same_rows(old, local):
            print("No newly collected records to persist.")
            return 0
        reason = "main kept advancing"
        for _ in range(ATTEMPTS):
            tip = _tip(remote, root)
            if _landed(run, base, tip, root):
                print("This run's database is already on main.")
                return 0
            try:
                export(tip, published, root)
                merged(old, published, local, out)
                files = files_for(out, generation_at(tip, root), run, "analyzed")
            except (Exception, SystemExit) as exc:  # noqa: BLE001 - every refusal is salvaged
                reason = f"{type(exc).__name__}: {exc}"
                break
            commit = commit_tree(tip, files, message, root)
            if git("push", remote, f"{commit}:refs/heads/main", cwd=root, check=False).returncode == 0:
                print(f"::warning title=Run persisted::{subject} ({commit[:10]})")
                return 0
        branch = f"salvage/{run}"
        files = store.split(local, run_id=run, stage="analyzed", parent=generation_at(base, root))
        commit = commit_tree(base, files, message, root)
        kept = git("push", remote, f"{commit}:refs/heads/{branch}", cwd=root, check=False)
        where = f"kept on {branch}" if kept.returncode == 0 else "NOT kept: " + kept.stderr.strip()
        print(f"::error title=Run not on main::{' '.join(reason.split())[:600]} | database {where}")
        return 1


# -- people and pull requests -------------------------------------------------

def check(base, head="HEAD", root=ROOT):
    """What `head` removes from `base`, less what its own commits accept by name."""
    if git("ls-tree", base, "--", store.FOLDER, DB, cwd=root).stdout == git(
            "ls-tree", head, "--", store.FOLDER, DB, cwd=root).stdout:
        print("The corpus is the same at both commits.")
        return []
    messages = git("log", "--format=%B", f"{base}..{head}", cwd=root).stdout
    allow = re.findall(rf"^{ACCEPT}: (\S+)", messages, re.M)
    with tempfile.TemporaryDirectory(prefix="corpus-check-") as tmp:
        for name, ref in (("old", base), ("new", head)):
            export(ref, f"{tmp}/{name}", root)
        print(summary(f"{tmp}/old", f"{tmp}/new"))
        return regressions(f"{tmp}/old", f"{tmp}/new", allow)


def resolve(root=ROOT):
    """During a stopped rebase or merge, merge the rows and pack the result."""
    root = Path(root)
    for local, base in (("REBASE_HEAD", "REBASE_HEAD^"), ("MERGE_HEAD", None)):
        if git("rev-parse", "--verify", "--quiet", local, cwd=root, check=False).returncode == 0:
            break
    else:
        raise CorpusError("no rebase or merge is waiting in this checkout")
    published = "HEAD"
    if base is None:
        base = git("merge-base", "HEAD", local, cwd=root).stdout.strip()
        # Published ids win, so main's side must be the published one.
        if git("merge-base", "--is-ancestor", "HEAD", "origin/main", cwd=root,
               check=False).returncode != 0:
            published, local = local, published
    with tempfile.TemporaryDirectory(prefix="corpus-resolve-") as tmp:
        paths = [Path(tmp) / n for n in ("base.db", "published.db", "local.db", "out.db")]
        for ref, path in zip((base, published, local), paths):
            export(ref, path, root)
        merged(*paths)
        files = files_for(paths[3], generation_at(published, root), "resolved")
        # Safe to replace only if the working file is one of the three sides.
        sides = {store.digest_file(path) for path in paths[:3]}
        known = not (root / DB).exists() or store.digest_file(root / DB) in sides
    shutil.rmtree(root / store.FOLDER, ignore_errors=True)
    (root / store.FOLDER / "pages").mkdir(parents=True)
    for name, content in files.items():
        store.write(root / name, content, beside=root)
    git("rm", "--quiet", "--cached", "--force", "--ignore-unmatch", "--", DB, cwd=root)
    git("add", "-A", "--", store.FOLDER, cwd=root)
    print("Rows merged and staged. Continue the rebase or merge.")
    store.open_corpus(root, discard=known)


def carry(current, target):
    """Add to `target` every row, attempt and retirement recorded since it."""
    from scripts.reconcile_db import normalize_schema
    normalize_schema(target)
    with contextlib.closing(sqlite3.connect(target)) as con:
        con.execute("ATTACH ? AS cur", (current,))
        shared = _tables(con, "main") & _tables(con, "cur")
        if "retired_article_urls" in shared:
            con.execute("INSERT OR IGNORE INTO retired_article_urls SELECT * FROM cur.retired_article_urls")
            retired = [i for i, url in con.execute("SELECT id, url FROM articles").fetchall()
                       if is_retired(con, url)]
            children = [t for t in sorted(_tables(con, "main"))
                        if "article_id" in {c[1] for c in _info(con, "main", t)}]
            for ident in retired:
                for table in children:
                    con.execute(f"DELETE FROM {table} WHERE article_id=?", (ident,))
                con.execute("DELETE FROM articles WHERE id=?", (ident,))
        # Creation order puts parents before the rows that refer to them.
        for table, in con.execute("SELECT name FROM main.sqlite_master WHERE type='table' "
                                  "ORDER BY rowid").fetchall():
            if table in shared - {"retired_article_urls"}:
                names = {c[1] for c in _info(con, "cur", table)}
                cols = ",".join(c[1] for c in _info(con, "main", table) if c[1] in names)
                con.execute(f"INSERT OR IGNORE INTO main.{table} ({cols}) SELECT {cols} FROM cur.{table}")
        for col in ("processing_attempts", "title_translation_attempts"):
            con.execute(f"UPDATE articles SET {col}=c.{col} FROM cur.articles c WHERE c.id=articles.id "
                        f"AND c.url=articles.url AND COALESCE(c.{col},0)>COALESCE(articles.{col},0)")
        con.commit()


def restore(ref, exact=False, decision=None, root=ROOT):
    """Go back to the database of `ref`. Prints every loss, and refuses an unexplained one."""
    root = Path(root)
    store.open_corpus(root)
    if store.changed(root):
        raise CorpusError(f"{DB} holds unpacked rows; pack or discard them first")
    with tempfile.TemporaryDirectory(prefix="corpus-restore-") as tmp:
        old, new = f"{tmp}/old.db", f"{tmp}/new.db"
        Path(old).write_bytes(store.stored(root))
        export(ref, new, root)
        if not exact:
            try:
                carry(old, new)
            except sqlite3.Error as exc:
                raise CorpusError(f"later rows do not fit the earlier database ({exc})") from None
        print(summary(old, new))
        losses = regressions(old, new)
        for loss in losses:
            print("LOSES", loss)
        if losses and not decision:
            raise CorpusError("this restore loses what main holds; name the founder's decision "
                              "with --decision")
        store.write(root / DB, Path(new).read_bytes())
    pack(root, "restore", "collected", ["restore"] if losses else [])
    if losses:
        print(f"Commit corpus/ with this line in the message:\n{ACCEPT}: restore {decision}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)

    def command(name, *arguments):
        c = sub.add_parser(name)
        for flags, options in arguments:
            c.add_argument(*flags, **options)
    run = (("--run",), {"required": True})
    folder = (("--dir",), {"required": True})
    command("open", (("--discard",), {"action": "store_true"}))
    command("pack", (("--run",), {"default": "local"}),
            (("--allow",), {"action": "append", "default": [], "metavar": "KIND:KEY"}))
    command("unchanged")
    command("verify")
    command("check", (("base",), {}), (("head",), {"nargs": "?", "default": "HEAD"}))
    command("diff", (("base",), {}), (("head",), {"nargs": "?", "default": "HEAD"}))
    command("export", (("ref",), {}), (("out",), {}))
    command("resolve")
    command("restore", (("ref",), {}), (("--decision",), {}),
            (("--exact",), {"action": "store_true", "help": "drop what was added since"}))
    command("save", folder)
    command("land", folder, run)
    command("persist", folder, run, (("--subject",), {"required": True}))
    a = p.parse_args(argv)
    root = Path.cwd()
    try:
        return run_command(a, root)
    except (CorpusError, store.EvidenceContractError) as exc:
        print(f"::error title=Corpus::{exc}")
        return 1


def run_command(a, root):
    if a.command == "open":
        print("Opened" if store.open_corpus(root, a.discard) else "Already open:", DB,
              store.generation(root)[:12])
    elif a.command == "pack":
        pack(root, a.run, allow=a.allow)
        for item in a.allow:
            print(f"Commit with this line in the message:\n{ACCEPT}: {item}")
    elif a.command == "unchanged":
        if store.state(root).get("generation") != store.generation(root) or store.changed(root):
            raise CorpusError(f"{DB} is not what this checkout's corpus holds")
        print(f"{DB} is unchanged.")
    elif a.command == "verify":
        with tempfile.TemporaryDirectory(prefix="corpus-verify-") as tmp:
            Path(tmp, "db").write_bytes(store.stored(root))
            manifest = store.parse((root / store.MANIFEST).read_bytes())[0]
            store.verify_snapshot(Path(tmp, "db"), manifest)
            altered = altered_bodies(Path(tmp, "db"))
            if altered:
                raise CorpusError("%d article(s) whose text does not match their own hash: %s" % (
                    len(altered), ", ".join(map(str, altered[:5]))))
        warning = store.size_warning(manifest["snapshot_bytes"])
        if warning:
            print(f"::warning title=Corpus size::{warning}")
        print("OK: %d articles, %.1f MiB, generation %s" % (
            manifest["article_count"], manifest["snapshot_bytes"] / store.PART,
            manifest["generation"][:12]))
    elif a.command == "check":
        refuse(check(a.base, a.head, root))
        print("OK: nothing the base holds is removed or reset.")
    elif a.command == "diff":
        with tempfile.TemporaryDirectory(prefix="corpus-diff-") as tmp:
            for name, ref in (("old", a.base), ("new", a.head)):
                export(ref, f"{tmp}/{name}", root)
            print(summary(f"{tmp}/old", f"{tmp}/new").replace("; ", "\n      "))
    elif a.command == "export":
        export(a.ref, a.out, root)
    elif a.command == "resolve":
        resolve(root)
    elif a.command == "restore":
        restore(a.ref, a.exact, a.decision, root)
    elif a.command == "save":
        print("Saved this run's database; it started from", save(a.dir, root)[:10])
    elif a.command == "land":
        return land(a.dir, a.run, root)
    elif a.command == "persist":
        return persist(a.dir, a.run, a.subject, root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
