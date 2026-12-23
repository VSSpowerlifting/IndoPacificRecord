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
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import corpus_store as store  # noqa: E402
from core.corpus_store import CorpusError  # noqa: E402
from core.retired_article_urls import has_retired_table, is_retired  # noqa: E402
from processing.metadata import compute_content_hash, compute_held_content_hash  # noqa: E402

DB = store.DB
ATTEMPTS = 3
WAIT = 10  # seconds before asking GitHub again
LANDED = 10
# Checked by rules of their own in losses(): a category may be corrected, and an
# original component goes when its pin is withdrawn.
OWN_RULE = {"articles", "article_categories", "daily_record_originals"}
ORIGINALS = ("title_original", "text_original", "content_hash")
# A Daily fills these and never empties them; none of 149 changes to main did.
FILLED = ("published_date", "scraped_at", "relevance_score", "relevance_reasoning", "title_english",
          "text_english", "summary_english", "is_significant", "significance_reasoning", "model_id")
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
            store.copy(source, f"{tmp}/{name}")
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


def _objects(con, schema):
    return {(kind, name): sql for kind, name, sql in con.execute(
        f"SELECT type, name, sql FROM {schema}.sqlite_master "
        "WHERE type IN ('trigger','index','view') AND name NOT LIKE 'sqlite_%'")}


def _declared():
    """The triggers, indexes and views this checkout's own migrations make."""
    from migrations.runner import apply_all, connect
    with tempfile.TemporaryDirectory(prefix="corpus-schema-") as tmp:
        with contextlib.closing(sqlite3.connect(f"{tmp}/db")) as con:
            con.executescript((ROOT / "storage/schema.sql").read_text(encoding="utf-8"))
        with contextlib.closing(connect(f"{tmp}/db")) as con:
            apply_all(con)
            return _objects(con, "main")


def losses(published, candidate):
    """What `candidate` would take away from `published`: [(kind, key, what)].

    Every table is covered by its own primary key, so a table added later is
    covered without being listed here.
    """
    found = []

    def lost(kind, keys, what):
        found.extend((kind, str(key), what) for key in keys)

    with _pair(published, candidate) as con:
        ours, theirs = _tables(con, "main"), _tables(con, "pub")
        lost("table", sorted(theirs - ours), "table(s) missing")
        if not {"articles", "sources"} <= ours & theirs:
            return found or [("table", "articles", "table(s) missing")]
        before, after = _objects(con, "pub"), _objects(con, "main")
        moved = [k for k in before if after.get(k) != before[k]]
        if moved:
            # A migration may replace one; then this checkout's migrations say so.
            declared = _declared()
            lost("schema", [k[1] for k in moved if after.get(k) != declared.get(k)],
                 "trigger(s), index(es) or view(s) missing or altered")

        gone = con.execute("SELECT p.id, p.url FROM pub.articles p LEFT JOIN main.articles m "
                           "ON m.id=p.id AND m.url=p.url WHERE m.id IS NULL").fetchall()
        retired = [i for i, url in gone if is_retired(con, url)]
        lost("article", sorted({i for i, _ in gone} - set(retired)), "article(s) missing or renumbered")
        con.execute("CREATE TEMP TABLE retired_here(id INTEGER PRIMARY KEY)")
        con.executemany("INSERT INTO retired_here VALUES (?)", [(i,) for i in retired])
        if has_retired_table(con) and "retired_article_urls" in theirs:
            added = con.execute(
                "SELECT COUNT(*) FROM main.retired_article_urls WHERE url_sha256 NOT IN "
                "(SELECT url_sha256 FROM pub.retired_article_urls)").fetchone()[0]
            lost("retired", [added] if added else [], "new retirement batch(es), of this size")

        for table in sorted(theirs & ours - OWN_RULE):
            info = _info(con, "pub", table)
            key = [r[1] for r in sorted(info, key=lambda r: r[5]) if r[5]]
            missing = {r[1] for r in info} - {r[1] for r in _info(con, "main", table)}
            lost("column", sorted(f"{table}.{c}" for c in missing), "column(s) missing")
            if not key:
                lost("table", [table], "table(s) with no primary key, so rows cannot be checked")
            elif not set(key) & missing:
                # What hangs on a retired article goes with it.
                spared = (" AND p.article_id NOT IN (SELECT id FROM retired_here)"
                          if "article_id" in {r[1] for r in info} else "")
                lost("row", [table + "/" + "/".join(map(str, r)) for r in con.execute(
                    f"SELECT {','.join('p.' + c for c in key)} FROM pub.{table} p WHERE NOT EXISTS "
                    f"(SELECT 1 FROM main.{table} m WHERE "
                    + " AND ".join(f"m.{c} IS p.{c}" for c in key) + ")" + spared)], "row(s) missing")
        if "daily_record_originals" in ours & theirs:
            from core.daily_record_originals import load_pins
            pins = load_pins()
            lost("row", [f"daily_record_originals/{f}/{i}" for f, i in con.execute(
                "SELECT source_family, source_identity FROM pub.daily_record_originals EXCEPT "
                "SELECT source_family, source_identity FROM main.daily_record_originals")
                if i in pins.get(f, {})], "pinned original(s) missing")

        both = "FROM pub.articles p JOIN main.articles m ON m.id=p.id AND m.url=p.url "
        held = {r[1] for r in _info(con, "pub", "articles")}
        cols = held & {r[1] for r in _info(con, "main", "articles")}
        lost("column", sorted(f"articles.{c}" for c in held - cols), "column(s) missing")

        def articles(kind, where, what):
            lost(kind, [r[0] for r in con.execute(f"SELECT p.id {both} WHERE {where}")], what)
        for col in ("passed_relevance", "analyzed_at"):
            if col in cols:
                articles("decision", f"p.{col} IS NOT NULL AND m.{col} IS NULL",
                         f"article(s) lost {col}")
        articles("decision", "p.passed_relevance <> m.passed_relevance",
                 "article(s) with the opposite relevance decision")
        for col in FILLED:
            if col in cols:
                articles("erased", f"COALESCE(p.{col},'')<>'' AND COALESCE(m.{col},'')=''",
                         f"article(s) whose {col} is now empty")
        articles("categories", "EXISTS (SELECT 1 FROM pub.article_categories WHERE article_id=p.id) "
                 "AND NOT EXISTS (SELECT 1 FROM main.article_categories WHERE article_id=p.id)",
                 "article(s) with no category left")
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


def described(found, show=5):
    """One line for each kind of loss, naming the first few."""
    groups = {}
    for _, key, what in found:
        groups.setdefault(what, []).append(key)
    return [f"{len(keys)} {what}: {', '.join(keys[:show])}" for what, keys in groups.items()]


def regressions(published, candidate, allow=()):
    """The losses nobody accepted. `allow` names accepted ones as `kind:key`; a
    retirement needs `retired:<count>`, and `restore` accepts all."""
    if "restore" in allow:
        return []
    return described([l for l in losses(published, candidate) if f"{l[0]}:{l[1]}" not in set(allow)])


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
    store.restore_parts(root)
    with store.locked(root), tempfile.TemporaryDirectory(prefix="corpus-pack-") as tmp:
        paged = (root / store.MANIFEST).exists()
        current = store.generation(root) if paged else None
        if paged and store.state(root).get("generation") != current:
            raise CorpusError(f"{DB} was not made from this checkout's corpus; nothing was packed")
        new, old = f"{tmp}/new.db", f"{tmp}/old.db"
        store.snapshot(root / DB, new)
        Path(old).write_bytes(store.stored(root) if paged else tracked("HEAD", root))
        same = paged and _same_rows(old, new)
        if same:
            print("No row changed; corpus/ is as it was.")
        else:
            refuse(regressions(old, new, allow))
            files = files_for(new, current, run, stage)
            print(summary(old, new))
            store.write_parts(root, files)
        # What was packed, not what the file holds by now: a row another program
        # commits while this runs stays in the file and counts as unpacked.
        store.record(root, store.fingerprint(new), store.generation(root))
    with contextlib.suppress(sqlite3.OperationalError), \
            contextlib.closing(sqlite3.connect(str(root / DB), timeout=1)) as con:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        con.execute("PRAGMA journal_mode=DELETE")
    return not same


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
    with _pair(old, new) as con:
        before, after = _objects(con, "pub"), _objects(con, "main")
    rows += [f"{kind} {name} changed" for kind, name in sorted(before.keys() | after.keys())
             if before.get((kind, name)) != after.get((kind, name))]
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


def _align(path, newer):
    """Give an older copy the columns `newer` has gained, with their defaults."""
    with contextlib.closing(sqlite3.connect(path)) as con:
        con.execute("ATTACH ? AS pub", (str(newer),))
        for table in sorted(_tables(con, "main") & _tables(con, "pub")):
            have = {r[1] for r in _info(con, "main", table)}
            for _, name, kind, required, default, key in _info(con, "pub", table):
                if name not in have and not key:
                    con.execute(f"ALTER TABLE main.{table} ADD COLUMN {name} {kind}"
                                + (" NOT NULL" if required else "")
                                + (f" DEFAULT {default}" if default is not None else ""))
        con.commit()


def _unbound(path):
    """Machine explanations of an earlier version of their source. The site shows
    the source's metadata page instead until there is a new one."""
    from core.daily_sources import source_for
    found = set()
    with contextlib.closing(sqlite3.connect(path)) as con:
        con.row_factory = sqlite3.Row
        if not {"daily_machine_records", "regional_official_source_links"} <= _tables(con, "main"):
            return found
        for family, ident, version in con.execute(
                "SELECT source_family, source_identity, metadata_version_sha256 "
                "FROM daily_machine_records").fetchall():
            source = source_for(family)
            link = source.parent_link(con, ident) if source and source.parent else con.execute(
                "SELECT metadata_version_sha256 FROM regional_official_source_links "
                "WHERE source_family=? AND source_identity=?", (family, ident)).fetchone()
            if not link or link["metadata_version_sha256"] != version:
                found.add(f"{family}/{ident}")
    return found


def merged(base, published, local, out, accept=(), unattended=True):
    """`local`'s changes since `base`, brought onto `published`.

    Refuses when anything `local` changed would be missing from the result.
    Where both sides changed one value main's stays: an unattended run names it
    in its log, and a person must accept it first (`resolve --keep-main`).
    """
    from migrations.runner import connect
    from scripts.reconcile_db import gates, reconcile
    from scripts.verify_db_current import check as currency
    if Path(base).read_bytes() == Path(published).read_bytes():
        shutil.copyfile(local, out)
    else:
        # Rows this side started from are gone from main: it was restored, or
        # damaged. Merging would quietly bring them back.
        gone = [l for l in losses(base, published) if l[0] in ("table", "article", "row")]
        if gone:
            raise CorpusError("main no longer holds what this side started from: "
                              + "; ".join(described(gone)))
        with tempfile.TemporaryDirectory(prefix="corpus-merge-") as tmp:
            before, mine = f"{tmp}/base.db", f"{tmp}/local.db"
            store.snapshot(base, before)
            store.snapshot(local, mine)
            try:
                for older, newer in ((mine, published), (before, published), (before, mine)):
                    _align(older, newer)
                con, report = reconcile(before, str(published), mine, str(out))
            except (ValueError, SystemExit, sqlite3.Error) as exc:
                raise CorpusError(f"the two sides cannot be merged: {exc}") from None
            problems = gates(con, str(published), mine, str(out))
            con.close()
        refuse(problems)
        both = report["both_changed"]
        if both and not unattended:
            raise CorpusError(
                "both sides changed %d value(s): %s. Where main is right, take its value on this "
                "side; `resolve --keep-main` does so for all of them" % (len(both), "; ".join(both[:20])))
        for title, items in (("Main's version kept", both),
                             ("Edit to a retired article dropped", report["retired_edits"]),
                             ("Explanation of an earlier source version",
                              sorted(_unbound(out) - _unbound(published) - _unbound(local)))):
            if items:
                print(f"::warning title={title}::{len(items)}: {'; '.join(items)[:3000]}")
    with contextlib.closing(connect(Path(out))) as con:
        problems = currency(con)
        con.execute("PRAGMA journal_mode=DELETE")
    refuse(problems + regressions(published, out, accept))


# -- a Daily's three steps ----------------------------------------------------

def save(directory, root=ROOT):
    if store.state(root).get("generation") != store.generation(root):
        raise CorpusError(f"{DB} was not made from this checkout's corpus")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    base = git("rev-parse", "HEAD", cwd=root).stdout.strip()
    store.snapshot(Path(root) / DB, directory / "run.db")
    with contextlib.closing(sqlite3.connect(directory / "run.db")) as con:
        if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise CorpusError(f"{DB} is damaged; this run's database was not saved")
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
        git("clean", "-fdq", "--", "output", store.FOLDER, cwd=root)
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
            try:
                tip = _tip(remote, root)
                if _landed(run, base, tip, root):
                    print("This run's database is already on main.")
                    return 0
            except subprocess.CalledProcessError as exc:
                reason = f"main could not be read: {exc}"
                time.sleep(WAIT)
                continue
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
    allow = set(re.findall(rf"^{ACCEPT}: (\S+)", messages, re.M))
    if "restore" not in allow and _replaced(base, head, root):
        return [f"{head} holds a database that {base} has already replaced; use `restore`"]
    with tempfile.TemporaryDirectory(prefix="corpus-check-") as tmp:
        for name, ref in (("old", base), ("new", head)):
            export(ref, f"{tmp}/{name}", root)
        print(summary(f"{tmp}/old", f"{tmp}/new"))
        found = losses(f"{tmp}/old", f"{tmp}/new")
    accepted = [l for l in found if "restore" in allow or f"{l[0]}:{l[1]}" in allow]
    for line in described(accepted, show=50):
        print("ACCEPTED LOSS", line)
    return described([l for l in found if l not in accepted])


def _replaced(base, head, root):
    """True when `head` holds a database `base` had before its present one."""
    new, now = (generation_at(ref, root) for ref in (head, base))
    if None in (new, now) or new == now:
        return False
    blob = git("rev-parse", f"{head}:{store.MANIFEST}", cwd=root).stdout.strip()
    parent = store.parse(read_blobs(base, [store.MANIFEST], root)[store.MANIFEST])[0]["parent"]
    return new == parent or bool(git("log", "-1", "--format=%H", f"--find-object={blob}", base,
                                     "--", store.MANIFEST, cwd=root).stdout.strip())


def _waiting(root):
    """(base, published, local) of the merge or rebase that stopped here."""
    folder = store.private(root)
    # REBASE_HEAD outlives the rebase that wrote it, so it proves nothing alone.
    if folder and store.rebasing(folder):
        return "REBASE_HEAD^", "HEAD", "REBASE_HEAD"
    if not folder or not (folder / "MERGE_HEAD").exists():
        raise CorpusError("no rebase or merge is waiting in this checkout")
    if len((folder / "MERGE_HEAD").read_text().split()) != 1:
        raise CorpusError("merge one branch at a time")

    # Published ids win, so the side holding more of main is the published one.
    def behind(ref):
        run = git("rev-list", "--count", f"{ref}..origin/main", cwd=root, check=False)
        return int(run.stdout) if run.returncode == 0 else 0
    sides = ("HEAD", "MERGE_HEAD") if behind("HEAD") <= behind("MERGE_HEAD") else ("MERGE_HEAD", "HEAD")
    return (git("merge-base", "HEAD", "MERGE_HEAD", cwd=root).stdout.strip(), *sides)


def resolve(root=ROOT, keep_main=False):
    """During a stopped rebase or merge, merge the rows and stage the result."""
    root = Path(root)
    base, published, local = _waiting(root)
    kept = store.left_behind(root)
    if kept:
        raise CorpusError(f"{DB} held unsaved rows when this started, now in {kept}. Abort, run any "
                          "command that opens the database to have them again, and pack them first")
    print("Merging", git("log", "-1", "--format=%h %s", local, cwd=root).stdout.strip())
    with tempfile.TemporaryDirectory(prefix="corpus-resolve-") as tmp:
        paths = [Path(tmp) / n for n in ("base.db", "published.db", "local.db", "out.db")]
        for ref, path in zip((base, published, local), paths):
            export(ref, path, root)
        # The branch accepted its own losses when it was packed; main's check
        # reads them again from its commit messages.
        accept = {f"{kind}:{key}" for kind, key, _ in losses(paths[0], paths[2])}
        merged(*paths, accept=accept, unattended=keep_main)
        files = files_for(paths[3], generation_at(published, root), "resolved")
        # Safe to replace only if the working file is one of the three sides.
        sides = {store.digest_file(path) for path in paths[:3]}
        known = (not (root / DB).exists() or store.digest_file(root / DB) in sides
                 or not store.changed(root))
    if not known:
        raise CorpusError(f"{DB} holds unsaved rows; pack or discard them before merging")
    # From here an aborted merge must not take the file for this checkout's own.
    (root / store.STATE).unlink(missing_ok=True)
    store.write_parts(root, files)
    git("rm", "--quiet", "--cached", "--force", "--ignore-unmatch", "--", DB, cwd=root)
    git("add", "-A", "--", store.FOLDER, cwd=root)
    store.open_corpus(root, discard=True)
    print("Rows merged and staged. Continue the rebase or merge.")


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
        # Triggers refuse a row whose parent is not there yet, so a table that
        # fails waits for the others.
        waiting = sorted(shared - {"retired_article_urls"})
        while waiting:
            refused = {}
            for table in waiting:
                names = {c[1] for c in _info(con, "cur", table)}
                cols = ",".join(c[1] for c in _info(con, "main", table) if c[1] in names)
                try:
                    con.execute(
                        f"INSERT OR IGNORE INTO main.{table} ({cols}) SELECT {cols} FROM cur.{table}")
                except sqlite3.IntegrityError as exc:
                    refused[table] = exc
            if len(refused) == len(waiting):
                raise next(iter(refused.values()))
            waiting = sorted(refused)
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
        lost = losses(old, new)
        for loss in described(lost, show=len(lost)):
            print("LOSES", loss)
        for ident, cols in reverted(old, new).items():
            print(f"RETURNS article {ident} to its earlier {', '.join(cols)}")
        if lost and not decision:
            raise CorpusError("this restore loses what main holds; name the founder's decision "
                              "with --decision")
        store.write(root / DB, Path(new).read_bytes())
    pack(root, "restore", "collected", ["restore"] if lost else [])
    if lost:
        print(f"Commit corpus/ with this line in the message:\n{ACCEPT}: restore {decision}")
    if exact:
        print("Then run `python scripts/verify_db_current.py --repair` and pack again if it "
              "applies a migration this earlier database lacks.")


def reverted(old, new):
    """{article id: columns} for every article both hold with different values."""
    with _pair(old, new) as con:
        held = {r[1] for r in _info(con, "main", "articles")}
        cols = [r[1] for r in _info(con, "pub", "articles") if r[1] in held]
        differs = [f"p.{c} IS NOT m.{c}" for c in cols]
        return {row[0]: [c for c, d in zip(cols, row[1:]) if d] for row in con.execute(
            f"SELECT p.id, {', '.join(differs)} FROM pub.articles p JOIN main.articles m "
            f"ON m.id=p.id AND m.url=p.url WHERE {' OR '.join(differs)}")}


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
    command("resolve", (("--keep-main",), {"action": "store_true",
            "help": "where both sides changed a value, keep main's"}))
    command("restore", (("ref",), {}), (("--decision",), {}),
            (("--exact",), {"action": "store_true", "help": "drop what was added since"}))
    command("save", folder)
    command("land", folder, run)
    command("persist", folder, run, (("--subject",), {"required": True}))
    a = p.parse_args(argv)
    root = Path.cwd()
    try:
        if not (root / ".gitattributes").exists():
            raise CorpusError("run this from the top folder of a checkout")
        return run_command(a, root)
    except (CorpusError, store.EvidenceContractError) as exc:
        print(f"::error title=Corpus::{exc}")
    except subprocess.CalledProcessError as exc:
        print(f"::error title=Corpus::`{' '.join(map(str, exc.cmd))[:200]}` failed. A shallow clone "
              "may lack that commit: `git fetch origin <commit>`")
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
        print("OK: no loss that a commit message does not accept.")
    elif a.command == "diff":
        with tempfile.TemporaryDirectory(prefix="corpus-diff-") as tmp:
            for name, ref in (("old", a.base), ("new", a.head)):
                export(ref, f"{tmp}/{name}", root)
            print(summary(f"{tmp}/old", f"{tmp}/new").replace("; ", "\n      "))
    elif a.command == "export":
        export(a.ref, a.out, root)
    elif a.command == "resolve":
        resolve(root, a.keep_main)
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
