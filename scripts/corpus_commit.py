#!/usr/bin/env python3
"""The one way the database reaches Git, and the one way it comes back.

  open      make pla_watch.db from this checkout's corpus/ (automatic for most tools)
            --set-aside: first move away a file with rows that no commit holds
            --from FILE: work on with such a file
  pack      write changed rows into corpus/, ready for `git add corpus`
  unchanged fail if pla_watch.db holds anything corpus/ does not
  verify    prove corpus/ is whole and sound
  check     refuse commits that would remove or reset what a base ref holds
  diff      count the rows added, changed and removed between two refs
  export    write the database of any commit to a file, whichever form it used
  resolve   settle a rebase or merge that stopped on corpus/
  restore   put an earlier generation's values back, keeping what was added since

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
from core.corpus_store import CorpusError, read_blobs, stored_names, tracked  # noqa: E402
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
# Written from desks/*/manifest.json.
CONFIGURED = {"desks", "institutions", "sources"}
# Any other article column may change but not become empty. These say how far the
# work on an article is, or belong to a value that may be replaced.
MAY_EMPTY = re.compile("processing_|title_translation_|title_translated_at|significance_reasoning")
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
            store.snapshot(source, f"{tmp}/{name}")
        con = sqlite3.connect(f"{tmp}/new")
        try:
            con.execute("ATTACH ? AS pub", (f"{tmp}/pub",))
            yield con
        finally:
            con.close()


def _q(name):
    return '"%s"' % name.replace('"', '""')


def _tables(con, schema):
    return {r[0] for r in con.execute(
        f"SELECT name FROM {schema}.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}


def _info(con, schema, table):
    return con.execute(f"PRAGMA {schema}.table_info({_q(table)})").fetchall()


def _objects(con, schema):
    return {(kind, name): sql for kind, name, sql in con.execute(
        f"SELECT type, name, sql FROM {schema}.sqlite_master WHERE name NOT LIKE 'sqlite_%'")}


def _extended(con, table, before, after):
    """True when a table only gained columns: SQLite writes them after the last one."""
    before, after = ("".join(sql.split()) for sql in (before, after))
    start = len(os.path.commonprefix([before, after]))
    return after.endswith(before[start:]) and len(_info(con, "main", table)) > len(
        _info(con, "pub", table))


def _expected(published):
    """What the schema becomes when this checkout's pending migrations are applied."""
    from migrations.runner import apply_all, connect
    with tempfile.TemporaryDirectory(prefix="corpus-schema-") as tmp:
        store.snapshot(published, f"{tmp}/db")
        with contextlib.closing(connect(f"{tmp}/db")) as con:
            apply_all(con, sync_config=False)
            return _objects(con, "main")


def _withdrawn(con):
    """Vietnam documents whose newest title left the desk's subjects: their link goes."""
    from core.collection.vietnam_sources import topics
    if "official_document_versions" not in _tables(con, "main"):
        return set()
    newest = {f"{family}/{ident}": metadata for family, ident, metadata in con.execute(
        "SELECT source_family, source_identity, metadata_json FROM main.official_document_versions "
        "WHERE source_family='vn_vpcp_official_documents_vi' ORDER BY first_observed_utc")}
    return {document for document, metadata in newest.items() if not topics(json.loads(metadata))}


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
        moved = [k for k in before if after.get(k) != before[k] and not (
            k[0] == "table" and (k not in after or _extended(con, k[1], before[k], after[k])))]
        if moved:
            expected = _expected(published)     # a migration may replace one
            lost("schema", sorted(k[1] for k in moved if after.get(k) != expected.get(k)),
                 "table(s), trigger(s), index(es) or view(s) dropped or altered")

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
            names = {r[1] for r in info}
            key = [r[1] for r in sorted(info, key=lambda r: r[5]) if r[5]]
            missing = names - {r[1] for r in _info(con, "main", table)}
            lost("column", sorted(f"{table}.{c}" for c in missing), "column(s) missing")
            if not key:
                lost("table", [table], "table(s) with no primary key, so rows cannot be checked")
            if not key or set(key) & missing:
                continue
            ident, t = ",".join("p." + _q(c) for c in key), _q(table)
            same = " AND ".join(f"m.{_q(c)} IS p.{_q(c)}" for c in key)
            # What hangs on a retired article goes with it.
            spared = (" AND p.article_id NOT IN (SELECT id FROM retired_here)"
                      if "article_id" in names else "")
            rows = ["/".join(map(str, r)) for r in con.execute(
                f"SELECT {ident} FROM pub.{t} p WHERE NOT EXISTS (SELECT 1 FROM main.{t} m "
                f"WHERE {same})" + spared)]
            if table == "regional_official_source_links" and rows:
                rows = sorted(set(rows) - _withdrawn(con))
            lost("row", [f"{table}/{r}" for r in rows], "row(s) missing")
            # Desk files decide these tables, and every Daily copies them in.
            compared = set() if table in CONFIGURED else names - missing - set(key)
            # A held record loses what only an admitted one must have.
            kept_state = " AND m.state IS NOT 'held'" if "state" in names - missing else ""
            for col in sorted(compared):
                def changed(kind, where, what):
                    lost(kind, [f"{table}/{'/'.join(map(str, r))}" for r in con.execute(
                        f"SELECT {ident} FROM pub.{t} p JOIN main.{t} m ON {same} WHERE {where}")],
                        what)
                if col.endswith("_reason"):
                    continue    # it explains a hold, and ends with it
                c = _q(col)
                changed("erased", f"COALESCE(p.{c},'')<>'' AND COALESCE(m.{c},'')=''" + kept_state,
                        f"row(s) of {table} whose {col} is now empty")
                if col.endswith("_attempts"):
                    changed("attempts", f"COALESCE(m.{c},0) < COALESCE(p.{c},0)",
                            f"row(s) of {table} with fewer {col}")
        if "daily_record_originals" in ours & theirs:
            from core.daily_record_originals import load_pins, released_parent
            pins = load_pins()
            lost("row", [f"daily_record_originals/{f}/{i}" for f, i in con.execute(
                "SELECT source_family, source_identity FROM pub.daily_record_originals EXCEPT "
                "SELECT source_family, source_identity FROM main.daily_record_originals")
                if i in pins.get(f, {}) and released_parent(con, f, i)],
                 "pinned original(s) missing")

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
        # One accepted by screening may still be turned down before its analysis.
        articles("decision", "p.passed_relevance <> m.passed_relevance AND "
                 "NOT (p.passed_relevance=1 AND p.analyzed_at IS NULL)",
                 "article(s) with the opposite relevance decision")
        for col in sorted(cols - {"id", "passed_relevance", "analyzed_at"} - set(ORIGINALS)):
            if not MAY_EMPTY.match(col):
                articles("erased", f"COALESCE(p.{col},'')<>'' AND COALESCE(m.{col},'')=''",
                         f"article(s) whose {col} is now empty")
        if {"processing_state", "analyzed_at"} <= cols:
            articles("hold", "p.processing_state='paused' AND m.processing_state IS NOT 'paused' "
                     "AND m.analyzed_at IS p.analyzed_at AND m.passed_relevance IS p.passed_relevance",
                     "article(s) no longer paused, without a decision")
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
    """One line for each kind of loss. A key is what accepts it: `pack --allow KEY`."""
    groups = {}
    for kind, key, what in found:
        groups.setdefault(what, []).append(f"{kind}:{key}")
    return [f"{len(keys)} {what}: {', '.join(keys[:show])}" + (", ..." if len(keys) > show else "")
            for what, keys in groups.items()]


def regressions(published, candidate, allow=()):
    """The losses that `allow` does not name as `kind:key`; `retired:<count>` for a retirement."""
    return [l for l in losses(published, candidate) if f"{l[0]}:{l[1]}" not in set(allow)]


def refuse_losses(found):
    """Print each loss in full, then stop with the short version."""
    for line in described(found, show=len(found)):
        print("LOSS", line)
    refuse(described(found))


def _same_rows(a, b):
    """True when both files hold the same schema and the same rows."""
    with _pair(a, b) as con:
        if _objects(con, "main") != _objects(con, "pub"):
            return False
        for table in map(_q, _tables(con, "main")):
            both = [f"SELECT * FROM {schema}.{table}" for schema in ("main", "pub")]
            count = "SELECT (SELECT COUNT(*) FROM main.{0}) <> (SELECT COUNT(*) FROM pub.{0})"
            if con.execute(count.format(table)).fetchone()[0] or any(
                    con.execute(f"{x} EXCEPT {y} LIMIT 1").fetchone() for x, y in (both, both[::-1])):
                return False
        return True


def export(ref, path, cwd=None):
    Path(path).write_bytes(tracked(ref, cwd))


def generations_at(ref, cwd=None):
    """The generation at a commit and those it was made from; none before the parts."""
    if not stored_names(ref, cwd):
        return []
    return store.generations(read_blobs(ref, [store.MANIFEST], cwd)[store.MANIFEST])


def files_for(db, lineage, run, stage="collected"):
    """What a commit stores for `db`; refuses a corpus over the measured limit."""
    warning = store.size_warning(os.path.getsize(db))
    if warning:
        print(f"::warning title=Corpus size::{warning}")
    return store.split(db, run_id=run, stage=stage, lineage=lineage)


def pack(root=ROOT, run="local", stage="collected", allow=()):
    """Write the working file's changes into corpus/. True when anything changed."""
    root = Path(root)
    with store.locked(root), tempfile.TemporaryDirectory(prefix="corpus-pack-") as tmp:
        paged = (root / store.MANIFEST).exists()
        if paged:
            store.check_not_merging(root)
            # Settles a pack that was killed after it wrote corpus/.
            if store.open_locked(root):
                raise CorpusError(f"{DB} was another commit's database, with nothing in it that no "
                                  "commit holds. This checkout's was opened; nothing was packed")
        new, old = f"{tmp}/new.db", f"{tmp}/old.db"
        store.snapshot(root / DB, new)
        Path(old).write_bytes(store.stored(root) if paged else tracked("HEAD", root))
        same = paged and _same_rows(old, new)
        if same:
            print("No row changed; corpus/ is as it was.")
        else:
            refuse_losses(regressions(old, new, allow))
            lineage = store.generations((root / store.MANIFEST).read_bytes()) if paged else []
            files = files_for(new, lineage, run, stage)
            print(summary(old, new))
            fresh = [n for n in files if not (root / n).exists()] if paged else []
            known = store.write_parts(root, files)
            if fresh:
                print("New: %s. Add it with `git add -A corpus`; until then `git stash` %s."
                      % (", ".join(fresh), "refuses" if known else
                         "and `git commit -a` leave it out"))
        # What was packed, not what the file holds by now: a row another program
        # commits while this runs stays in the file and counts as unpacked.
        store.record(root, store.fingerprint(new),
                     store.generations((root / store.MANIFEST).read_bytes()))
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
                count = con.execute(f"SELECT COUNT(*) FROM {schema}.{_q(table)}").fetchone()[0]
                found[table] = (count, 0, 0) if table in ours else (0, 0, count)
                continue
            info = _info(con, "main", table)
            shared = [r[1] for r in info if r[1] in {c[1] for c in _info(con, "pub", table)}]
            key = [r[1] for r in info if r[5]] or shared
            t, match = _q(table), " AND ".join(f"a.{_q(c)} IS b.{_q(c)}" for c in key)
            only = "SELECT COUNT(*) FROM {}.%s a WHERE NOT EXISTS (SELECT 1 FROM {}.%s b WHERE %s)" % (
                t, t, match)
            changed = " OR ".join(f"a.{_q(c)} IS NOT b.{_q(c)}" for c in shared)
            row = (con.execute(only.format("main", "pub")).fetchone()[0],
                   con.execute(f"SELECT COUNT(*) FROM main.{t} a JOIN pub.{t} b ON {match} "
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
             if before.get((kind, name)) != after.get((kind, name))
             and (kind != "table" or (kind, name) in before.keys() & after.keys())]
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
                    con.execute(f"ALTER TABLE main.{_q(table)} ADD COLUMN {_q(name)} {kind}"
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


def accepted(commits, root):
    """The losses that these commits' messages accept by name."""
    messages = git("log", "--format=%B", commits, cwd=root).stdout
    return set(re.findall(rf"^{ACCEPT}: (\S+)", messages, re.M))


def merged(base, published, local, out, accept=(), explained=(), unattended=True):
    """`local`'s changes since `base`, brought onto `published`.

    Refuses when anything `local` changed would be missing from the result.
    Where both sides changed one value main's stays: an unattended run names it
    in its log, and a person must accept it first (`resolve --keep-main`).
    `accept` names what `local` may remove, `explained` what main's commits did.
    """
    from migrations.runner import connect
    from scripts.reconcile_db import gates, reconcile
    from scripts.verify_db_current import check as currency
    if Path(base).read_bytes() == Path(published).read_bytes():
        shutil.copyfile(local, out)
    else:
        # Main lost what this side started from: it was restored, or damaged.
        # Merging could bring that back. The ledger settles retirements, and a
        # migration newer than this checkout's code is main's own.
        # So is an original withdrawn by its pin: this checkout has the older pins.
        gone = [l for l in regressions(base, published, explained)
                if l[0] not in ("retired", "schema") and not l[1].startswith("daily_record_originals/")]
        if gone:
            raise CorpusError("main no longer holds what this side started from, so this change must "
                              "be made again on the current main: " + "; ".join(described(gone)))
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
            print("\n".join(f"BOTH CHANGED {item}" for item in both))
            raise CorpusError(
                "both sides changed %d value(s): %s. Where main is right, take its value on this "
                "side; `resolve --keep-main` does so for all of them" % (len(both), "; ".join(both[:20])))
        for title, items in (("Main's version kept", both),
                             ("Edit to a retired article dropped", report["retired_edits"]),
                             ("Explanation of an earlier source version",
                              sorted(_unbound(out) - _unbound(published) - _unbound(local)))):
            if items:
                print(f"::warning title={title}::{len(items)}: {'; '.join(items)[:3000]}")
                print("\n".join(f"  {title}: {item}" for item in items))
    with contextlib.closing(connect(Path(out))) as con:
        problems = currency(con)
        con.execute("PRAGMA journal_mode=DELETE")
    refuse(problems + described(regressions(published, out, accept)))


# -- a Daily's three steps ----------------------------------------------------

def save(directory, root=ROOT):
    if store.open_corpus(root):
        raise CorpusError(f"{DB} was not this run's database; there is nothing to save")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    base = git("rev-parse", "HEAD", cwd=root).stdout.strip()
    store.snapshot(Path(root) / DB, directory / "run.db")
    if not store.sound(directory / "run.db"):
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
        merged(old, published, Path(directory) / "run.db", out,
               explained=accepted(f"{base}..{tip}", root))
        # The site is rendered again from the result, so only small state files
        # the pipeline wrote are carried across.
        keep = {n: (root / n).read_bytes() for n in git(
            "diff", "--name-only", "HEAD", "--", ".github/state", cwd=root).stdout.splitlines()
            if (root / n).is_file()}
        git("reset", "--quiet", "--hard", tip, cwd=root)
        git("clean", "-fdq", "--", "output", store.FOLDER, cwd=root)
        for name, content in keep.items():
            (root / name).write_bytes(content)
        store.install(root, out.read_bytes(), "",
                      store.generations((root / store.MANIFEST).read_bytes()))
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
                merged(old, published, local, out, explained=accepted(f"{base}..{tip}", root))
                files = files_for(out, generations_at(tip, root), run, "analyzed")
            except (Exception, SystemExit) as exc:  # noqa: BLE001 - every refusal is salvaged
                reason = f"{type(exc).__name__}: {exc}"
                break
            commit = commit_tree(tip, files, message, root)
            if git("push", remote, f"{commit}:refs/heads/main", cwd=root, check=False).returncode == 0:
                print(f"::warning title=Run persisted::{subject} ({commit[:10]})")
                return 0
        branch = f"salvage/{run}"
        files = store.split(local, run_id=run, stage="analyzed", lineage=generations_at(base, root))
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
    current = generations_at(base, root)
    if current and current[0] not in generations_at(head, root):
        return [("lineage", current[0][:12], f"generation(s) of {base} that the database at {head} was "
                 "not made from. Undo a merge that was settled by hand; then merge main and run "
                 "`resolve`, or go back with `restore`")]
    allow = accepted(f"{base}..{head}", root)
    with tempfile.TemporaryDirectory(prefix="corpus-check-") as tmp:
        for name, ref in (("old", base), ("new", head)):
            export(ref, f"{tmp}/{name}", root)
        print(summary(f"{tmp}/old", f"{tmp}/new"))
        changes = [l for l in reverted(f"{tmp}/old", f"{tmp}/new") if not l.startswith("articles/")]
        print("\n".join("CHANGED " + l.replace(" to its earlier ", ": ") for l in changes[:100]))
        found = losses(f"{tmp}/old", f"{tmp}/new")
    agreed = [l for l in found if "restore" in allow or f"{l[0]}:{l[1]}" in allow]
    for line in described(agreed, show=50):
        print("ACCEPTED LOSS", line)
    return [l for l in found if l not in agreed]


def _waiting(root):
    """(base, published, local) of the merge, rebase or cherry-pick that stopped here."""
    folder = store.private(root) or Path("/nonexistent")
    # REBASE_HEAD outlives the rebase that wrote it, so it proves nothing alone.
    if (folder / "rebase-merge").exists() or (folder / "rebase-apply").exists():
        return "REBASE_HEAD^", "HEAD", "REBASE_HEAD"
    if (folder / "CHERRY_PICK_HEAD").exists():
        return "CHERRY_PICK_HEAD^", "HEAD", "CHERRY_PICK_HEAD"
    if (folder / "REVERT_HEAD").exists():
        raise CorpusError("abort the revert; `restore` undoes a change to the database")
    if not (folder / "MERGE_HEAD").exists():
        raise CorpusError("no rebase or merge is waiting in this checkout")
    if len((folder / "MERGE_HEAD").read_text().split()) != 1:
        raise CorpusError("merge one branch at a time")

    # Published ids win, so the side holding more of main is the published one.
    def behind(ref):
        run = git("rev-list", "--count", f"{ref}..origin/main", cwd=root, check=False)
        if run.returncode:
            raise CorpusError("which side is main's cannot be told without `git fetch origin main`")
        return int(run.stdout)
    sides = ("HEAD", "MERGE_HEAD") if behind("HEAD") <= behind("MERGE_HEAD") else ("MERGE_HEAD", "HEAD")
    return (git("merge-base", "HEAD", "MERGE_HEAD", cwd=root).stdout.strip(), *sides)


def refuse_unpacked(root):
    found, _ = store.loose(root)
    if found:
        raise CorpusError(" and ".join(map(str, found)) + " may hold rows that no commit holds. Leave "
                          "any merge or rebase with --abort, commit them or run `open --set-aside`, "
                          "and start again")


def resolve(root=ROOT, keep_main=False):
    """During a stopped rebase or merge, merge the rows and stage the result."""
    root = Path(root)
    base, published, local = _waiting(root)
    refuse_unpacked(root)
    print("Merging", git("log", "-1", "--format=%h %s", local, cwd=root).stdout.strip())
    with tempfile.TemporaryDirectory(prefix="corpus-resolve-") as tmp:
        paths = [Path(tmp) / n for n in ("base.db", "published.db", "local.db", "out.db")]
        for ref, path in zip((base, published, local), paths):
            export(ref, path, root)
        # The branch accepted its own losses when it was packed; main's check
        # reads them again from its commit messages.
        accept = {f"{kind}:{key}" for kind, key, _ in losses(paths[0], paths[2])}
        merged(*paths, accept=accept, explained=accepted(f"{base}..{published}", root),
               unattended=keep_main)
        files = files_for(paths[3], generations_at(published, root), "resolved")
    with store.locked(root):
        refuse_unpacked(root)       # another program may have written meanwhile
        store.write_parts(root, files)
        git("rm", "--quiet", "--cached", "--force", "--ignore-unmatch", "--", DB, cwd=root)
        git("add", "-A", "--", store.FOLDER, cwd=root)
        store.open_locked(root)
    print("Rows merged and staged. Continue the rebase or merge.")


def restored(present, earlier, out):
    """`present` with every value `earlier` held. Returns what stays as it is now."""
    from migrations.runner import apply_all, connect
    from scripts.reconcile_db import reconcile
    from scripts.verify_db_current import check as currency
    try:
        con, report = reconcile(present, present, earlier, out, restoring=True)
        con.close()
        kept = report["both_changed"] + [f"{url}: retired" for url in report["retired_edits"]]
        with _pair(present, out) as con:
            back = {f"{f}/{i}" for f, i in con.execute(
                "SELECT source_family, source_identity FROM main.regional_official_source_links EXCEPT "
                "SELECT source_family, source_identity FROM pub.regional_official_source_links")
                } & _withdrawn(con) if "regional_official_source_links" in _tables(con, "pub") else set()
        with contextlib.closing(connect(Path(out))) as con:
            for link in sorted(back):
                con.execute("DELETE FROM regional_official_source_links WHERE source_family=? AND "
                            "source_identity=?", link.split("/", 1))
                kept.append(f"regional_official_source_links {link}: withdrawn since")
            con.commit()
            apply_all(con)      # desk settings come from this checkout's files
            problems = currency(con)
            con.execute("PRAGMA journal_mode=DELETE")
    except (ValueError, SystemExit, sqlite3.Error) as exc:
        raise CorpusError(f"the earlier values do not fit the present database: {exc}") from None
    refuse(problems)
    return kept


def restore(ref, exact=False, decision=None, root=ROOT):
    """Go back to the database of `ref`. Prints every loss, and refuses an unexplained one."""
    root = Path(root)
    store.open_corpus(root)
    refuse_unpacked(root)
    # A restore that was not committed holds nothing that no commit does.
    manifest = store.parse((root / store.MANIFEST).read_bytes())[0]
    if manifest["run_id"] != "restore" and not store.commit_with(root, manifest["generation"]):
        raise CorpusError("corpus/ holds a packed change that no commit does. Commit it first, so that "
                          "it can be brought back")
    with tempfile.TemporaryDirectory(prefix="corpus-restore-") as tmp:
        old, earlier, new = (f"{tmp}/{n}.db" for n in ("old", "earlier", "new"))
        Path(old).write_bytes(store.stored(root))
        export(ref, earlier, root)
        kept = []
        if exact:
            shutil.copyfile(earlier, new)
        else:
            kept = restored(old, earlier, new)
        print(summary(old, new))
        lost = losses(old, new)
        for line in described(lost, show=len(lost)):
            print("LOSES", line)
        for line in reverted(old, new) + added(old, new):
            print("RETURNS", line)
        for line in kept:
            print("STAYS", line)
        if lost and not decision:
            raise CorpusError("this restore loses what main holds; name the founder's decision "
                              "with --decision")
        if _same_rows(old, new):
            print("No row changed; corpus/ is as it was.")
            return
        lineage = store.generations((root / store.MANIFEST).read_bytes())
        files = files_for(new, lineage, "restore")
        with store.locked(root):
            refuse_unpacked(root)
            store.write_parts(root, files)
            store.open_locked(root)
    if lost:
        print(f"Commit corpus/ with this line in the message:\n{ACCEPT}: restore {decision}")
    if exact:
        print("New articles will take numbers that dropped ones had, so an old link can show another "
              "article.\nRun `python scripts/verify_db_current.py --repair` and pack again if it "
              "applies a migration this earlier database lacks.")


def reverted(old, new):
    """A line for every row both hold with different values, naming the columns."""
    found = []
    with _pair(old, new) as con:
        for table in sorted(_tables(con, "main") & _tables(con, "pub")):
            info = _info(con, "pub", table)
            held = {r[1] for r in _info(con, "main", table)}
            key = [r[1] for r in sorted(info, key=lambda r: r[5]) if r[5] and r[1] in held]
            cols = [r[1] for r in info if r[1] in held and r[1] not in key]
            if not key or not cols:
                continue
            differs = [f"p.{_q(c)} IS NOT m.{_q(c)}" for c in cols]
            for row in con.execute(
                    f"SELECT {', '.join('p.' + _q(c) for c in key)}, {', '.join(differs)} "
                    f"FROM pub.{_q(table)} p JOIN main.{_q(table)} m ON "
                    + " AND ".join(f"m.{_q(c)} IS p.{_q(c)}" for c in key)
                    + f" WHERE {' OR '.join(differs)}"):
                ident = "/".join(map(str, row[:len(key)]))
                names = ", ".join(c for c, d in zip(cols, row[len(key):]) if d)
                found.append(f"{table}/{ident} to its earlier {names}")
        sets = "SELECT article_id, GROUP_CONCAT(category_id) FROM (SELECT * FROM {}.article_categories " \
               "ORDER BY 1, 2) GROUP BY 1"
        before, after = (dict(con.execute(sets.format(s))) for s in ("pub", "main"))
        found += [f"articles/{i} to its earlier categories" for i in sorted(before)
                  if i in after and before[i] != after[i]]
    return found


def added(old, new):
    """A line for every row that only `new` holds."""
    found = []
    with _pair(old, new) as con:
        for table in sorted(_tables(con, "main") & _tables(con, "pub") - {"article_categories"}):
            key = [_q(r[1]) for r in sorted(_info(con, "pub", table), key=lambda r: r[5]) if r[5]]
            if key:
                found += ["%s/%s, removed since" % (table, "/".join(map(str, row))) for row in con.execute(
                    "SELECT {0} FROM main.{1} EXCEPT SELECT {0} FROM pub.{1}".format(
                        ", ".join(key), _q(table)))]
    return found


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)

    def command(name, *arguments):
        c = sub.add_parser(name)
        for flags, options in arguments:
            c.add_argument(*flags, **options)
    run = (("--run",), {"required": True})
    folder = (("--dir",), {"required": True})
    command("open", (("--set-aside",), {"action": "store_true",
                     "help": "first move away a file with rows that no commit holds"}),
            (("--from",), {"metavar": "FILE", "dest": "source", "help": "work on with a file set aside"}))
    command("pack", (("--run",), {"default": "local"}),
            (("--allow",), {"action": "append", "default": [], "metavar": "KIND:KEY"}))
    command("unchanged")
    command("verify")
    command("size")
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
        if a.source:
            store.take(root, a.source)
            with tempfile.TemporaryDirectory(prefix="corpus-take-") as tmp:
                Path(tmp, "stored").write_bytes(store.stored(root))
                store.snapshot(root / DB, f"{tmp}/taken")
                print(f"{DB} is now {a.source}. Against this checkout's corpus:\n"
                      + summary(f"{tmp}/stored", f"{tmp}/taken"))
                if not (Path(a.source).parent / "made-from.json").exists():
                    print("Nothing says which commit it was made on. Every value below replaces this "
                          "checkout's, also one that main has corrected since:")
                    print("\n".join("DIFFERS " + line.replace(" to its earlier ", ": ") for line in
                                    reverted(f"{tmp}/stored", f"{tmp}/taken")[:200]))
            return 0
        print("Opened" if store.open_corpus(root, a.set_aside) else "Already open:", DB,
              store.generation(root)[:12])
    elif a.command == "pack":
        pack(root, a.run, allow=a.allow)
        for item in a.allow:
            print(f"Commit with this line in the message:\n{ACCEPT}: {item}")
    elif a.command == "unchanged":
        store.check_not_merging(root)
        if store.state(root).get("generation") != store.generation(root) or store.changed(root):
            raise CorpusError(f"{DB} is not what this checkout's corpus holds")
        print(f"{DB} is unchanged.")
    elif a.command == "verify":
        store.check_not_merging(root)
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
    elif a.command == "size":
        size = store.parse((root / store.MANIFEST).read_bytes())[0]["snapshot_bytes"]
        warning = store.size_warning(size)
        if size > store.LIMIT * store.ALERT:
            raise CorpusError(warning)
        print(f"::warning title=Corpus size::{warning}" if warning else
              "OK: %.0f of %.0f MiB" % (size / store.PART, store.LIMIT / store.PART))
    elif a.command == "check":
        refuse_losses(check(a.base, a.head, root))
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
