#!/usr/bin/env python3
"""
Row-level reconciliation of a diverged `pla_watch.db`.

`scripts/corpus_commit.py` calls this whenever two sides changed the database.
Taking either side whole would discard a day of collection, and both sides may
have given the same article id to different articles (DECISION_LOG 2026-08-02).

What this does
--------------
Merges by `url` (the table's UNIQUE key) rather than by id, and treats the
two sides asymmetrically on purpose:

  ORIGIN is authoritative for identity. Its ids are already published as
  `output/article/<id>.html` and referenced by the sitemap and feed, so
  renumbering them would break live URLs.

  LOCAL rows have not been rendered (a `--no-analysis` capture does not
  generate the site), so they are safe to renumber above origin's max.

Merge rules
  1. Base = origin, every id preserved verbatim.
  2. Local articles whose url is absent from origin are inserted with fresh
     ids; `article_categories` and `scrape_run_id` follow the remap.
  3. Everything else is merged three ways, in every table there is: what only
     the local side changed since the base is carried, and what origin changed
     stays. Where both changed one value, origin's stays and is reported.
  4. A local change that ends up nowhere stops the merge.

Nothing is written to the working tree.
"""

import contextlib
import logging
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

# When a script beside this one runs, Python puts scripts/, not the repository
# root, on sys.path.
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.corpus_store import ensure
from core.retired_article_urls import (is_retired, has_retired_table,
    next_available_article_id, verify_no_active_retired_urls)

logger = logging.getLogger("reconcile_db")

# Never copied verbatim from the local side — both are remapped on insert.
ARTICLE_COLS_SKIP = {"id", "scrape_run_id"}

# Analysis-layer fields backfilled onto shared rows still pending in origin.
ANALYSIS_COLS = [
    "relevance_score",
    "relevance_reasoning",
    "passed_relevance",
    "title_english",
    "text_english",
    "summary_english",
    "analyzed_at",
    "is_significant",
    "significance_reasoning",
    "model_id",
]


# What has been tried on an article, and the receipt of a paid headline. Losing
# them on a merge would repeat the same model calls.
PROCESSING_COLS = ("processing_state", "processing_reason", "processing_attempts",
                   "processing_first_failed_at", "processing_last_failed_at", "prompt_version")
TITLE_ATTEMPT_COLS = ("title_translation_attempts", "title_translation_attempt_source",
                      "title_translation_state", "title_translation_claim",
                      "title_translation_claimed_at")
TITLE_RECEIPT_COLS = ("title_translation_source_sha256", "title_translation_value_sha256",
                      "title_translation_model", "title_translation_prompt",
                      "title_translated_at")


# What a person or a later stage may correct on an article the published side
# already holds. Each group moves whole: a summary never leaves its model id, nor
# a body its hash.
ANALYSIS_GROUP = tuple(c for c in ANALYSIS_COLS if c != "title_english")
EDIT_GROUPS = (
    ("title_original", "text_original", "content_hash", "published_date", "scraped_at"),
    ("title_english",),
    ANALYSIS_GROUP,
)


def _cleanup_sqlite_sidecars(*paths: str) -> None:
    """Remove the -shm/-wal files SQLite leaves beside every database it opens."""
    for path in paths:
        for suffix in ("-shm", "-wal"):
            try:
                os.remove(path + suffix)
            except OSError:
                pass


def columns(con, table):
    return [r[1] for r in con.execute(f"PRAGMA table_info({table})")]


def _attached_columns(con, schema, table):
    """Column names of a table in an ATTACHed database, or [] if absent."""
    try:
        return [r[1] for r in con.execute(f"PRAGMA {schema}.table_info({table})")]
    except sqlite3.Error:
        return []


# Tables every input must have, whatever its migration level.
LEGACY_TABLES = ("articles", "sources", "categories", "article_categories",
                 "scrape_runs")

# If a post-0001 table is present at all, it must carry at least these columns,
# or this script cannot read it safely. A legacy input that simply lacks the
# table is fine — that is what normalize_schema() exists for.
NEWER_TABLE_MINIMUM = {
    "source_run_results": ("scrape_run_id", "source_slug", "status"),
    "schema_migrations": ("version",),
    "desks": ("desk_id",),
    "institutions": ("institution_id", "desk_id"),
}


@contextlib.contextmanager
def read_only(path):
    """
    Read a database with no possibility of altering the original.

    A plain `sqlite3.connect()` can write to an input merely by opening it
    (journal/WAL recovery, checkpointing), and inputs written by this project
    are in WAL mode.

    A `mode=ro` URI is not a portable answer to that. For a read-only WAL
    database SQLite needs the `-wal`/`-shm` state, and since 3.22.0 it will
    open one when those files already exist, when they *can be created*, or
    when the database is immutable
    (https://www.sqlite.org/wal.html#read_only_databases). So the same call
    goes different ways on different machines: where that state cannot be
    established the open fails outright, and where the directory is writable
    SQLite may create and use the sidecars — succeeding, but leaving residue
    next to the input. A fresh `git clone` has no sidecars at all, because they
    are gitignored, which is exactly the state where the two behaviours diverge
    (DECISION_LOG 2026-08-14, corrected 2026-08-17).

    Neither branch is acceptable here. What this project needs is a read that
    is reliable everywhere, cannot mutate the input, and leaves nothing beside
    it. So: copy the database and any sidecars to a scratch directory and read
    the copy. Every recovery and sidecar effect lands in the scratch directory,
    the original is untouched by construction rather than by hoping, and a hot
    WAL is recovered into the copy instead of being ignored (dropping the
    `-wal` would silently hide committed rows from validation).

    Use this helper when a script needs read-only access to the tracked
    database. Current consumers are the reconciler's own validation gates, the
    deploy validator, and the source-liveness report.
    """
    ensure(path)
    tmpdir = tempfile.mkdtemp(prefix="dbread-")
    try:
        target = os.path.join(tmpdir, "input.db")
        shutil.copyfile(path, target)
        for suffix in ("-wal", "-shm"):
            side = str(path) + suffix
            if os.path.exists(side):
                shutil.copyfile(side, target + suffix)
        con = sqlite3.connect(target)
        try:
            yield con
        finally:
            con.close()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


#: Historical name. Kept so existing call sites keep working; new code should
#: use `read_only`, which is the same function.
_read_only = read_only


def validate_inputs(base_path, origin_path, local_path):
    """
    Read-only preflight over base, origin and local. Raises SystemExit on any
    defect, before the merge target is touched.

    The distinction that matters: **a legacy input is valid; a corrupt one is
    not.** Missing newer tables and a missing migration ledger are normal and
    expected — they are exactly what this script migrates. Internal corruption,
    dangling foreign keys, a missing legacy table, or a newer table that exists
    but is structurally unreadable are defects, and merging from them can only
    produce a wrong answer.
    """
    problems = []
    for label, path in (("base", base_path), ("origin", origin_path),
                        ("local", local_path)):
        try:
            ctx = _read_only(path)
            con = ctx.__enter__()
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{label}: cannot open for validation: {exc}")
            continue
        try:
            integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                problems.append(f"{label}: integrity_check: {integrity}")

            violations = con.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                problems.append(
                    f"{label}: {len(violations)} foreign key violation(s), "
                    f"e.g. {violations[:3]}"
                )

            present = {r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            for table in LEGACY_TABLES:
                if table not in present:
                    problems.append(f"{label}: required table '{table}' missing")

            for table, required in NEWER_TABLE_MINIMUM.items():
                if table not in present:
                    continue          # legitimately pre-migration
                cols = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
                missing = [c for c in required if c not in cols]
                if missing:
                    problems.append(
                        f"{label}: table '{table}' exists but lacks {missing}"
                    )
        except sqlite3.Error as exc:
            problems.append(f"{label}: unreadable: {exc}")
        finally:
            ctx.__exit__(None, None, None)

    if problems:
        raise SystemExit(
            "FATAL: reconciliation inputs failed validation; refusing to merge.\n  "
            + "\n  ".join(problems)
        )


def _has_table(con, schema, table):
    row = con.execute(
        f"SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name=?",
        (table,),
    ).fetchone()
    return row is not None


def merge_articles(con, restoring=False):
    """Carry what only the local side changed on an article both sides hold.

    Each group moves whole or not at all. An article the base lacks was
    collected by both sides; what neither had decided then counts as empty.
    `restoring` is described at reconcile().
    """
    shared = (set(_attached_columns(con, "loc", "articles"))
              & set(_attached_columns(con, "bse", "articles")) & set(columns(con, "articles")))
    kept = set()
    known = {url for url, in con.execute("SELECT url FROM bse.articles")}
    for names in EDIT_GROUPS:
        cols = [c for c in names if c in shared]
        if not cols:
            continue
        count = len(cols)
        for row in con.execute(
                "SELECT m.id, m.url, " + ", ".join(
                    f"{side}.{c}" for side in ("l", "b", "m") for c in cols) +
                " FROM main.articles m JOIN loc.articles l ON l.url=m.url "
                "LEFT JOIN bse.articles b ON b.url=m.url WHERE " +
                " OR ".join(f"l.{c} IS NOT b.{c}" for c in cols)).fetchall():
            values = tuple(row)[2:]
            local, before, published = (values[i * count:(i + 1) * count] for i in range(3))
            if local == published:
                continue
            if restoring and _unfinished(dict(zip(cols, local)), dict(zip(cols, published))):
                kept.add(row["url"])
                continue
            if published != before and not (
                    row["url"] not in known and _unfilled(dict(zip(cols, published)))):
                if names is ANALYSIS_GROUP:
                    kept.add(row["url"])    # its categories stay with it
                continue
            con.execute("UPDATE main.articles SET " + ", ".join(c + "=?" for c in cols)
                        + " WHERE id=?", [*local, row["id"]])

    local, before, published = (_categories(con, s) for s in ("loc", "bse", "main"))
    slugs = {slug: i for i, slug in con.execute("SELECT id, slug FROM main.categories")}
    shared_ids = con.execute("SELECT m.url, m.id FROM main.articles m "
                             "JOIN loc.articles l ON l.url=m.url").fetchall()
    for url, article_id in shared_ids:
        mine, base, theirs = (side.get(url, set()) for side in (local, before, published))
        if mine in (base, theirs) or theirs != base or url in kept or not mine <= set(slugs) or (
                restoring and not mine):
            continue
        con.execute("DELETE FROM main.article_categories WHERE article_id=?", (article_id,))
        con.executemany("INSERT INTO main.article_categories (article_id, category_id) "
                        "VALUES (?,?)", [(article_id, slugs[c]) for c in sorted(mine)])


def _unfilled(values):
    """True for a group nobody had filled: no decision, or no text at all."""
    if "passed_relevance" in values:
        return values["passed_relevance"] is None and values.get("analyzed_at") is None
    return all(v in (None, "") for v in values.values())


def _unfinished(then, now):
    """True when nobody had filled a group then, or its analysis was finished since."""
    return _unfilled(then) or (
        then.get("passed_relevance") == 1 and then.get("analyzed_at") is None
        and now.get("analyzed_at") is not None)


def _categories(con, schema):
    """{article url: category slugs}"""
    found = {}
    for url, slug in con.execute(
            f"SELECT a.url, k.slug FROM {schema}.article_categories c "
            f"JOIN {schema}.articles a ON a.id=c.article_id "
            f"JOIN {schema}.categories k ON k.id=c.category_id"):
        found.setdefault(url, set()).add(slug)
    return found


def merge_attempts(con, restoring=False):
    """Carry local attempts and headline receipts onto shared articles.

    Only where the published side still holds what both started from, or where
    the local analysis that ended the attempts was carried. A headline receipt
    follows its headline; without the headline it is void.
    """
    shared = (set(_attached_columns(con, "loc", "articles"))
              & set(_attached_columns(con, "bse", "articles")) & set(columns(con, "articles")))
    for names in (PROCESSING_COLS, TITLE_ATTEMPT_COLS, TITLE_RECEIPT_COLS):
        group = [c for c in names if c in shared]
        if not group:
            continue

        def differs(a, b):
            return "(" + " OR ".join(f"{a}.{c} IS NOT {b}.{c}" for c in group) + ")"
        where = f"{differs('l', 'b')} AND NOT {differs('m', 'b')}"
        if restoring and names is not TITLE_RECEIPT_COLS:
            where = "0"     # attempts made since then were made
        if names is TITLE_RECEIPT_COLS:
            where += " AND l.title_english IS m.title_english"
        elif names is PROCESSING_COLS and "analyzed_at" in shared:
            # An analysis ends its attempts: they go with it, or stay without it.
            where = (f"({where} AND (l.analyzed_at IS b.analyzed_at OR m.analyzed_at IS l.analyzed_at)) "
                     "OR (l.analyzed_at IS NOT NULL AND b.analyzed_at IS NULL "
                     f"AND m.analyzed_at IS l.analyzed_at AND {differs('m', 'l')})")
        for row in con.execute(
                f"SELECT m.id, {','.join('l.' + c for c in group)} FROM main.articles m "
                "JOIN loc.articles l ON l.url=m.url LEFT JOIN bse.articles b ON b.url=m.url "
                f"WHERE {where}").fetchall():
            con.execute(f"UPDATE main.articles SET {','.join(c + '=?' for c in group)} WHERE id=?",
                        [*tuple(row)[1:], row[0]])


#: What identifies a row when its number is only a local counter.
NATURAL_KEYS = {"articles": ("url",), "sources": ("slug",), "categories": ("slug",),
                "source_run_results": ("scrape_run_id", "source_slug")}
#: Columns that move only with their group.
GROUPED = {c for g in (*EDIT_GROUPS, PROCESSING_COLS, TITLE_ATTEMPT_COLS, TITLE_RECEIPT_COLS)
           for c in g}
#: Merged above or by rules of their own below.
NOT_ROWS = {"article_categories", "retired_article_urls", "schema_migrations",
            "daily_record_originals"}
#: When and by which run a row was taken in. Two runs that took in the same
#: thing differ here without disagreeing.
INTAKE = {"scraped_at", "scrape_run_id", "admitted_at_utc", "released_at_utc", "first_seen_run",
          "first_seen_at_utc", "updated_at_utc", "observed_at_utc", "applied_at", "created_at"}
#: Values that keep a record from readers, in whichever column says so.
WITHHELD = {"held", "withdrawn"}


def merge_rows(con, run_map, restoring=False):
    """Carry the local side's changes to every table, and prove that none is left.

    Reads what differs between the base and the local side in every table there
    is, so a table added later is covered without being listed. Articles come
    last and are only checked: the rules above have moved them. Returns
    (what both sides changed, where the published version stays;
    local edits to articles the published side retired).
    """
    both, retired, lost = [], set(), []
    out_ids = dict(con.execute("SELECT url, id FROM main.articles"))
    out_sources = dict(con.execute("SELECT slug, id FROM main.sources"))
    urls = {s: dict(con.execute(f"SELECT id, url FROM {s}.articles")) for s in ("bse", "loc")}
    slugs = {s: dict(con.execute(f"SELECT id, slug FROM {s}.sources")) for s in ("bse", "loc")}

    def tables(schema):
        return {r[0] for r in con.execute(f"SELECT name FROM {schema}.sqlite_master WHERE "
                                          "type='table' AND name NOT LIKE 'sqlite_%'")}

    points_at = {}

    def refused_row(table, label, exc):
        """An explanation whose source main withdrew, held or revised goes with it."""
        gone = table == "daily_machine_records" and any(
            reason in str(exc) for reason in ("parent_missing", "machine publication held"))
        (both if gone else lost).append(f"{label} ({exc})")

    def translated(table, row, schema):
        """A row as the output would number it, or None when its article is retired."""
        if table not in points_at:
            points_at[table] = {"article_id": "articles", "scrape_run_id": "scrape_runs", **{
                f[3]: f[2] for f in con.execute(f'PRAGMA main.foreign_key_list("{table}")')
                if f[4] in (None, "id")}}       # a slug or a URL means the same on both sides
        row = dict(row)
        for col, target in points_at[table].items():
            if row.get(col) is None:
                continue
            if target == "sources":
                row[col] = out_sources.get(slugs[schema].get(row[col]))
            elif target == "articles":
                url = urls[schema].get(row[col])
                if url not in out_ids and url and is_retired(con, url):
                    if schema == "loc":
                        retired.add(url)
                    return None
                row[col] = out_ids.get(url)
            elif target == "scrape_runs":
                row[col] = run_map.get(row[col], row[col])
        if table == "scrape_runs":
            row["id"] = run_map.get(row["id"], row["id"])
        return row

    def write(rows):
        """Carry these out; returns the refused ones with what refused them."""
        refused = []
        for row in rows:
            try:
                con.execute(row[2], row[3])
            except sqlite3.IntegrityError as exc:
                refused.append((row, exc))
        return refused

    ours, theirs, before_all = tables("main"), tables("loc"), tables("bse")
    waiting = []
    # Runs and sources first: other rows point at them.
    order = sorted((theirs | (before_all & ours)) - NOT_ROWS,
                   key=lambda t: (t == "articles", t not in ("scrape_runs", "sources"), t))
    for table in order:
        if table not in ours or table not in theirs:
            if not restoring:
                lost.append(f"table {table}")
            continue
        quoted = f'"{table}"'
        info = con.execute(f"PRAGMA main.table_info({quoted})").fetchall()
        local_cols = _attached_columns(con, "loc", table)
        unknown = set(local_cols) - {c[1] for c in info}
        if unknown and not restoring:
            lost += [f"column {table}.{c}" for c in sorted(unknown)]
            continue
        cols = [c[1] for c in info if c[1] in local_cols]
        numbered = NATURAL_KEYS.get(table)
        key = numbered or tuple(c[1] for c in sorted(info, key=lambda c: c[5]) if c[5]) or tuple(cols)
        # Two sides give the same number to different rows of such a table.
        counter = not numbered and len(key) == 1 and key != ("article_id",) and any(
            c[1] == key[0] and c[2].upper() == "INTEGER" for c in info)
        compared = [c for c in cols if not (numbered and c == "id")]
        names, base_cols = ",".join(f'"{c}"' for c in cols), _attached_columns(con, "bse", table)

        def differing(side, other):
            if not base_cols and side == "bse":
                return {}
            query = f"SELECT {names} FROM loc.{quoted}"
            if base_cols:
                known = ",".join(f'"{c}"' if c in base_cols else f'NULL AS "{c}"' for c in cols)
                pick = {"loc": names, "bse": known}
                query = (f"SELECT {pick[side]} FROM {side}.{quoted} EXCEPT "
                         f"SELECT {pick[other]} FROM {other}.{quoted}")
            found = {}
            for values in con.execute(query).fetchall():
                original = dict(zip(cols, values))
                row = translated(table, original, side)
                if row is not None:
                    found[tuple(row[k] for k in key)] = (row, original)
            return found

        after, before = differing("loc", "bse"), differing("bse", "loc")
        where = " AND ".join(f'"{k}" IS ?' for k in key)

        def finished_here(row):
            """True when the article this row belongs to took its decision from the local side."""
            return table == "korea_corpus_admissions" and con.execute(
                "SELECT 1 FROM main.articles m JOIN loc.articles l ON l.url=m.url "
                "LEFT JOIN bse.articles b ON b.url=m.url WHERE m.id=? AND l.passed_relevance IS NOT NULL "
                "AND m.text_english IS l.text_english AND m.summary_english IS l.summary_english "
                "AND m.passed_relevance IS l.passed_relevance AND m.analyzed_at IS l.analyzed_at AND "
                "(l.passed_relevance IS NOT b.passed_relevance OR l.analyzed_at IS NOT b.analyzed_at)",
                (row["article_id"],)).fetchone()

        def not_carried(row):
            """True when main's text stays on an article whose analysis was finished here."""
            return table == "korea_corpus_admissions" and con.execute(
                "SELECT 1 FROM main.articles m JOIN loc.articles l ON l.url=m.url "
                "JOIN bse.articles b ON b.url=m.url WHERE m.id=? AND l.analyzed_at IS NOT NULL "
                "AND l.analyzed_at IS NOT b.analyzed_at AND m.analyzed_at IS NOT l.analyzed_at",
                (row["article_id"],)).fetchone()

        def update(changed, row, ident):
            return (f"UPDATE main.{quoted} SET " + ",".join(f'"{c}"=?' for c in changed)
                    + f" WHERE {where}", [row[c] for c in changed] + list(ident))

        for ident in list(before) + [k for k in after if k not in before]:
            mine, old = (side.get(ident, (None, None))[0] for side in (after, before))
            label = f"{table} {'/'.join(map(str, ident))}"
            stored = con.execute(f"SELECT {names} FROM main.{quoted} WHERE {where}", ident).fetchone()
            now = dict(zip(cols, stored)) if stored else None
            if table == "articles" and now is None and is_retired(con, ident[0]):
                retired.add(ident[0])
                continue
            if mine is None:
                if now is None or restoring:
                    continue
                if table == "articles":
                    lost.append(label + " (deleted here)")
                elif any(now[c] != old[c] for c in compared):
                    both.append(label + ": deleted here")
                else:
                    con.execute(f"DELETE FROM main.{quoted} WHERE {where}", ident)
                continue
            missing = [c for c in compared if (old is None or mine[c] != old[c])
                       and (now is None or now[c] != mine[c])]
            if now and old is None:     # nothing here is not another opinion
                missing = [c for c in missing if c not in INTAKE and mine[c] not in (None, "")]
            if restoring and now:
                if any(now[c] in WITHHELD and mine[c] not in WITHHELD for c in cols):
                    both.append(label + ": held or withdrawn since")
                    continue
                missing = [c for c in missing if mine[c] not in (None, "")]
                if table == "articles":
                    skip = {*PROCESSING_COLS, *TITLE_ATTEMPT_COLS} | (
                        set(ANALYSIS_COLS) if _unfinished(mine, now) else set())
                    missing = [c for c in missing if c not in skip]
                elif any((now[c] or 0) > (mine[c] or 0) for c in cols if c.endswith("_attempts")):
                    both.append(label + ": attempts made since")
                    continue
            if table == "articles" and now:
                label = f"article {now['id']}"
                for group, count in ((PROCESSING_COLS, "processing_attempts"),
                                     (TITLE_ATTEMPT_COLS, "title_translation_attempts")):
                    # Both tried it: the higher count stands, with its own times.
                    # A count that was lowered here is a decision, and is named.
                    if (now.get(count) or 0) >= (mine.get(count) or 0) >= (
                            old and old.get(count) or 0):
                        missing = [c for c in missing if c not in group
                                   or not c.endswith(("_attempts", "_at"))]
                alone = [c for c in missing if old and now[c] == old[c] and c not in GROUPED]
                if alone:
                    con.execute(*update(alone, mine, ident))
                    missing = [c for c in missing if c not in alone]
            if not missing:
                continue
            if now and old and not_carried(now):
                # The work is still owed. What it cost is carried, and a hold made here.
                held = mine["state"] in WITHHELD and all(
                    now[c] == old[c] for c in ("state", "hold_reason"))
                carried = [c for c in missing if held and c in ("state", "hold_reason")
                           or c.endswith("_attempts") and mine[c] > (now[c] or 0)]
                if carried:
                    con.execute(*update(carried, mine, ident))
                both.append(f"{label}: {', '.join(c for c in missing if c not in carried)}")
            elif now and table != "articles" and old and all(now[c] == old[c] for c in missing):
                waiting.append((label, table, *update(missing, mine, ident)))
            elif now and now.get("state") not in WITHHELD and finished_here(now):
                # The article's analysis was carried, so the state of that work goes with it.
                con.execute(*update([c for c in missing if not c.endswith("_attempts")
                                     or mine[c] > now[c]], mine, ident))
            elif now and (old or not counter):
                both.append(f"{label}: {', '.join(missing)}")
            elif now or table == "articles":
                lost.append(label)
            elif old:
                both.append(label + ": deleted on main")
            else:
                free = numbered and con.execute(f"SELECT 1 FROM main.{quoted} WHERE id=?",
                                                (after[ident][1]["id"],)).fetchone() is None
                row = {c: mine[c] for c in cols if c in compared or free}
                waiting.append((label, table, "INSERT INTO main.%s (%s) VALUES (%s)" % (
                    quoted, ",".join(f'"{c}"' for c in row), ",".join("?" * len(row))),
                    list(row.values())))
        # Triggers refuse a row whose parent is not there or not open yet, so it waits.
        waiting = [w for w, _ in write(waiting)]

    while waiting:
        refused = write(waiting)
        if len(refused) == len(waiting):
            for (label, table, _, _), exc in refused:
                refused_row(table, label, exc)
            break
        waiting = [w for w, _ in refused]

    base, local, output = (_categories(con, s) for s in ("bse", "loc", "main"))
    for url in sorted(base.keys() | local.keys()):
        mine = local.get(url, set())
        if mine == base.get(url, set()) or mine == output.get(url, set()) or (
                restoring and not mine):
            continue
        if url in out_ids:
            both.append(f"article {out_ids[url]}: categories")
        elif is_retired(con, url):
            retired.add(url)
    if "retired_article_urls" in before_all & theirs and not restoring:
        lost += [f"retirement {row[0]} (removed or changed here)" for row in con.execute(
            "SELECT * FROM bse.retired_article_urls EXCEPT SELECT * FROM loc.retired_article_urls")]
    if lost:
        raise ValueError("the merge would lose %d change(s) made here: %s" % (
            len(lost), ", ".join(lost[:20])))
    return both, sorted(retired)


def normalize_schema(out_path):
    """
    Bring the output copy to the current schema BEFORE any row is merged.

    This is the fix for two defects found in review, both of which produced a
    silently wrong database with every gate passing:

      * A legacy origin blob made the merged output legacy too — no
        `source_run_results`, no `schema_migrations`, no `desks`, and a
        `scrape_runs` CHECK that does not accept 'degraded'. The schema
        regressed and the reconciler said nothing.
      * A local run with status 'degraded' could not be inserted into a
        pre-hotfix origin at all: the INSERT raised IntegrityError, the driver
        exited non-zero, and CI got a raw binary conflict — unattended, on the
        path where a conflict is most expensive.

    Migrating the output first makes the merge target always current, so the
    statuses and tables the local side may carry are supported before anything
    is inserted. Deliberately NOT left to `init_db()` on the next pipeline run:
    by then the regressed database has already been committed and pushed, and
    rows that reconciliation dropped are gone regardless of what a later
    migration rebuilds.

    Only the OUTPUT copy is touched. base/origin/local are read-only inputs.

    The import is local to this function and the whole migration chain is
    stdlib-only, so a merge runs on a CI runner before `pip install`.
    """
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)

    from migrations.runner import apply_all, applied_versions, connect, discover

    con = connect(out_path)
    try:
        # A run may still be on older code than main: rows made from the desk
        # manifests are merged like any others, not written again from here.
        has_desks = _has_table(con, "main", "desks")
        apply_all(con, sync_config=not has_desks)
        ledger = set(applied_versions(con))
        expected = {m.version for m in discover()}
        missing = sorted(expected - ledger)
        if missing:
            raise SystemExit(
                f"FATAL: migrations did not complete on the merge output; "
                f"missing {missing}. Refusing to merge into a database whose "
                "schema is not current."
            )
    finally:
        con.close()

    _cleanup_sqlite_sidecars(out_path)


def reconcile(base_path, origin_path, local_path, out_path, restoring=False):
    """Origin with the local side's changes since the base.

    `restoring` puts an earlier database's values back: it is the local side, and
    the present one is both base and origin. What the earlier one did not have
    yet, be it a row, a value, an attempt or a retirement, then stays.
    """
    # Nothing is copied or written until every input has been proven readable.
    validate_inputs(base_path, origin_path, local_path)

    shutil.copyfile(origin_path, out_path)

    # Schema first, rows second. See normalize_schema().
    normalize_schema(out_path)

    con = sqlite3.connect(out_path)
    con.row_factory = sqlite3.Row
    con.execute("ATTACH ? AS loc", (local_path,))
    con.execute("ATTACH ? AS bse", (base_path,))

    # Retirements are persistent decisions of the published (origin) side.
    # A divergent local branch cannot silently introduce or erase them.
    if _has_table(con, "loc", "retired_article_urls"):
        local_tombstones = {r[0] for r in con.execute(
            "SELECT url_sha256 FROM loc.retired_article_urls")}
        published_tombstones = {r[0] for r in con.execute(
            "SELECT url_sha256 FROM main.retired_article_urls")}
        if local_tombstones - published_tombstones:
            raise SystemExit(
                "FATAL: this side retired articles and main's database has moved since. Make the "
                "retirement again on a branch from the current main")
    verify_no_active_retired_urls(con)

    art_cols = columns(con, "articles")
    absent = [c for c in ANALYSIS_COLS if c not in art_cols]
    if absent:
        raise SystemExit(
            f"FATAL: schema lacks expected analysis columns {absent} — refusing "
            "to merge a database whose shape has changed underneath this script."
        )

    # ── 1. scrape_runs ────────────────────────────────────────────────────
    # Runs in local but not in base are local-authored. Origin may have reused
    # the same ids independently, so they always get fresh ones.
    base_runs = {r[0] for r in con.execute("SELECT id FROM bse.scrape_runs")}
    local_runs = [
        r for r in con.execute("SELECT * FROM loc.scrape_runs ORDER BY id")
        if r["id"] not in base_runs
    ]
    # Intersect with the local side's columns: the output is now migrated and may
    # legitimately carry columns a legacy local blob does not have. Reading a
    # missing key off the local row would raise mid-merge.
    local_run_cols = set(_attached_columns(con, "loc", "scrape_runs"))
    run_cols = [c for c in columns(con, "scrape_runs") if c in local_run_cols]
    next_run = con.execute("SELECT IFNULL(MAX(id),0) FROM scrape_runs").fetchone()[0] + 1

    run_map = {}
    for r in local_runs:
        run_map[r["id"]] = next_run
        con.execute(
            f"INSERT INTO scrape_runs ({','.join(run_cols)}) "
            f"VALUES ({','.join('?' * len(run_cols))})",
            [next_run if c == "id" else r[c] for c in run_cols],
        )
        next_run += 1

    # ── 2. local-only articles ────────────────────────────────────────────
    new_rows = con.execute(
        "SELECT * FROM loc.articles "
        "WHERE url NOT IN (SELECT url FROM main.articles) ORDER BY id"
    ).fetchall()
    local_art_cols = set(_attached_columns(con, "loc", "articles"))
    # `source_id` joins the skip list: a numeric source id is meaningless across
    # two independently evolved databases. Carrying it verbatim silently
    # re-attributed articles — a local PLA Daily article whose `sources.id`
    # happened to equal origin's `mod_china` id was merged AS mod_china, with
    # every gate green. Attribution is resolved by slug below.
    insert_cols = [
        c for c in art_cols
        if c not in ARTICLE_COLS_SKIP and c != "source_id" and c in local_art_cols
    ]

    # slug is the only stable source identity across databases.
    loc_slug_by_id = {
        r[0]: r[1] for r in con.execute("SELECT id, slug FROM loc.sources")
    }
    out_id_by_slug = {}
    for sid, slug in con.execute("SELECT id, slug FROM main.sources"):
        if slug in out_id_by_slug:
            raise SystemExit(
                f"FATAL: merge output has more than one source with slug "
                f"{slug!r}; source identity is ambiguous."
            )
        out_id_by_slug[slug] = sid

    def resolve_source(local_source_id, url):
        slug = loc_slug_by_id.get(local_source_id)
        if slug is None:
            raise SystemExit(
                f"FATAL: local article {url} references source_id "
                f"{local_source_id}, which has no row in local `sources`. "
                "Refusing to guess its origin."
            )
        out_id = out_id_by_slug.get(slug)
        if out_id is None:
            raise SystemExit(
                f"FATAL: local article {url} belongs to source {slug!r}, which "
                "does not exist in the merged database. Sources are configured "
                "through desk manifests and migrations — a source that cannot "
                "be mapped that way must be reviewed by a human, not invented "
                "from local metadata."
            )
        return out_id

    # A URL both sides hold must mean the same source on both sides.
    for r in con.execute(
        "SELECT l.url AS url, l.source_id AS lsid, m.source_id AS msid "
        "FROM loc.articles l JOIN main.articles m ON m.url = l.url"
    ):
        local_slug = loc_slug_by_id.get(r["lsid"])
        origin_row = con.execute(
            "SELECT slug FROM main.sources WHERE id = ?", (r["msid"],)
        ).fetchone()
        origin_slug = origin_row[0] if origin_row else None
        if local_slug != origin_slug and not restoring:
            raise SystemExit(
                f"FATAL: {r['url']} is attributed to {origin_slug!r} in origin "
                f"and {local_slug!r} in local. A shared URL with conflicting "
                "source attribution cannot be merged automatically."
            )

    next_id = next_available_article_id(con)

    art_map = {}
    for r in new_rows:
        if is_retired(con, r["url"]):
            continue
        art_map[r["id"]] = next_id
        con.execute(
            f"INSERT INTO articles (id, scrape_run_id, source_id, "
            f"{','.join(insert_cols)}) "
            f"VALUES ({','.join('?' * (len(insert_cols) + 3))})",
            [next_id,
             run_map.get(r["scrape_run_id"], r["scrape_run_id"]),
             resolve_source(r["source_id"], r["url"])]
            + [r[c] for c in insert_cols],
        )
        next_id += 1

    # ── 3. categories for inserted rows ───────────────────────────────────
    for old_id, new_id in art_map.items():
        for (cat_id,) in con.execute(
            "SELECT category_id FROM loc.article_categories WHERE article_id=?", (old_id,)
        ):
            con.execute(
                "INSERT OR IGNORE INTO article_categories (article_id, category_id) "
                "VALUES (?,?)", (new_id, cat_id))

    # ── 4. articles both sides hold ───────────────────────────────────────
    # A decision includes a rejection, which writes passed_relevance and leaves
    # analyzed_at NULL: 46 of those were once lost here (2026-08-04).
    merge_articles(con, restoring)
    merge_attempts(con, restoring)
    # Check both after inserting and after the shared-row backfill.
    verify_no_active_retired_urls(con)

    # ── 5. per-source collection results ──────────────────────────────────
    # Origin's rows are already in the output (it was the base copy). Local rows
    # are merged in on top. Without this, every per-source observation written
    # locally since the last push was silently deleted by the merge while every
    # gate passed — which is the steady-state daily shape once CI writes these
    # rows, so the observability Phase 2 added would have evaporated on contact
    # with the reconciler.
    #
    # SOURCE IDENTITY: `source_run_results.source_slug` is TEXT, so identity is
    # the slug itself. Numeric `sources.id` values are NOT comparable across two
    # independently evolved databases and are deliberately never used here — no
    # guessing is required, which is why this merge is safe to automate.
    #
    # RUN IDENTITY: local runs absent from base were renumbered above origin's
    # maximum in step 1. Their results must follow that remap, or they would
    # attach to an unrelated origin run — or to nothing.
    #
    # CONFLICT RULE: the natural key is (scrape_run_id, source_slug) AFTER the
    # remap. A true collision can only happen on a run both sides share (a run
    # present in base), where each side independently recorded the same source.
    # Published/origin wins, consistent with origin being authoritative for
    # identity everywhere else in this script. Local-only rows are always kept.
    if _has_table(con, "main", "source_run_results"):
        out_srr_cols = columns(con, "source_run_results")
        # Substantive payload: everything except the surrogate key. Two sides
        # allocate `id` independently, so it carries no meaning across a merge.
        cmp_cols = [c for c in out_srr_cols if c != "id"]

        # Expected map, built BEFORE the merge writes anything. Origin's rows
        # are already in the output because it was the base copy.
        expected = {
            (r["scrape_run_id"], r["source_slug"]):
                tuple(r[c] for c in cmp_cols)
            for r in con.execute("SELECT * FROM source_run_results")
        }

        if _has_table(con, "loc", "source_run_results"):
            loc_srr_cols = set(_attached_columns(con, "loc", "source_run_results"))
            unreadable = [c for c in cmp_cols if c not in loc_srr_cols]
            if unreadable:
                raise SystemExit(
                    "FATAL: local source_run_results lacks columns "
                    f"{unreadable}; the merge cannot be verified exactly. "
                    "Reconcile by hand."
                )
            copy_cols = [c for c in cmp_cols if c != "scrape_run_id"]

            # Run lineage. A local row's run must be provably one of:
            #   * local-authored and renumbered in step 1  -> run_map
            #   * inherited from the merge base            -> same id, verified
            # Anything else is unmappable. It is NOT enough that some run with
            # the same numeric id exists in the output: origin allocates ids
            # independently, so a dangling local id can coincide with a real and
            # entirely unrelated origin run. Attaching an observation there
            # misfiles analytical provenance, which is worse than losing it.
            local_run_ids = {
                r[0] for r in con.execute("SELECT id FROM loc.scrape_runs")
            }
            unmappable = []

            for r in con.execute("SELECT * FROM loc.source_run_results ORDER BY id"):
                local_run = r["scrape_run_id"]
                if local_run in run_map:
                    mapped_run = run_map[local_run]
                elif local_run in base_runs and local_run in local_run_ids:
                    mapped_run = local_run          # shared, base-inherited run
                else:
                    unmappable.append((local_run, r["source_slug"]))
                    continue

                if not con.execute(
                    "SELECT 1 FROM scrape_runs WHERE id=?", (mapped_run,)
                ).fetchone():
                    unmappable.append((local_run, r["source_slug"]))
                    continue

                key = (mapped_run, r["source_slug"])
                if key in expected:
                    # A true conflict: origin wins, and merge_rows() names it.
                    continue
                payload = []
                for c in cmp_cols:
                    payload.append(mapped_run if c == "scrape_run_id" else r[c])
                expected[key] = tuple(payload)
                con.execute(
                    f"INSERT INTO source_run_results "
                    f"(scrape_run_id, {','.join(copy_cols)}) "
                    f"VALUES ({','.join('?' * (len(copy_cols) + 1))})",
                    [mapped_run] + [r[c] for c in copy_cols],
                )

            if unmappable:
                raise SystemExit(
                    "FATAL: %d local source_run_result(s) reference a run whose "
                    "lineage cannot be proven (not local-authored, not inherited "
                    "from the merge base): %r. These are collection observations "
                    "with analytical provenance — reconciliation stops rather "
                    "than dropping them or attaching them to another run."
                    % (len(unmappable), unmappable[:5])
                )

        # Exact accounting. Not "does this slug appear somewhere" — that check
        # let a dropped row hide behind an unrelated row with the same slug.
        actual = {
            (r["scrape_run_id"], r["source_slug"]): tuple(r[c] for c in cmp_cols)
            for r in con.execute("SELECT * FROM source_run_results")
        }
        missing = sorted(set(expected) - set(actual))
        extra = sorted(set(actual) - set(expected))
        altered = sorted(
            k for k in set(expected) & set(actual) if expected[k] != actual[k]
        )
        if missing or extra or altered:
            raise SystemExit(
                "FATAL: source_run_results accounting failed — "
                f"missing={missing[:5]} unexpected={extra[:5]} altered={altered[:5]}"
            )

    # ── 6. every other table, and the accounting ──────────────────────────
    both, retired = merge_rows(con, run_map, restoring)

    # An original stays while its record on the output is released. The pins of
    # this checkout may be older than main's, so they do not judge main's rows.
    from core import daily_record_originals
    from migrations.versions.m0025_daily_record_originals import FIELDS
    pins = daily_record_originals.load_pins()
    con.execute("PRAGMA secure_delete=ON")     # a withdrawn text leaves the file too

    def originals(schema):
        return {} if not _has_table(con, schema, "daily_record_originals") else {
            tuple(r)[:2]: tuple(r) for r in con.execute(
                f"SELECT {', '.join(FIELDS)} FROM {schema}.daily_record_originals")}

    def drop(ident):
        con.execute("DELETE FROM main.daily_record_originals WHERE source_family=? AND "
                    "source_identity=?", ident)
    before, mine, published = (originals(s) for s in ("bse", "loc", "main"))
    for ident in sorted(before.keys() | mine.keys()):
        old, new, now = (side.get(ident) for side in (before, mine, published))
        if new in (old, now) or restoring and new is None:
            continue
        label = "daily_record_originals %s/%s: " % ident
        if now != old:
            both.append(label + "changed or withdrawn on main")
            continue
        drop(ident)
        if new and daily_record_originals.store(con, dict(zip(FIELDS, new)), pins) == "held":
            both.append(label + "not allowed by its record or its pin")
            if now:
                con.execute("INSERT INTO main.daily_record_originals VALUES (?,?,?,?,?)", now)
    for family, ident in con.execute(
            "SELECT source_family, source_identity FROM main.daily_record_originals").fetchall():
        if not daily_record_originals.released_parent(con, family, ident):
            drop((family, ident))

    con.commit()
    return con, {"both_changed": both, "retired_edits": retired}


REQUIRED_TABLES = (
    "articles", "sources", "categories", "article_categories", "scrape_runs",
    "schema_migrations", "desks", "institutions", "source_run_results",
)


def _statuses_in(path):
    """Distinct scrape_runs.status values present in a database file."""
    with _read_only(path) as probe:
        try:
            return {r[0] for r in probe.execute(
                "SELECT DISTINCT status FROM scrape_runs") if r[0] is not None}
        except sqlite3.Error:
            return set()


def _srr_keys(path):
    """(scrape_run_id, source_slug) pairs, or None when the table is absent."""
    with _read_only(path) as probe:
        try:
            has = probe.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name='source_run_results'").fetchone()
            if not has:
                return None
            return {(r[0], r[1]) for r in probe.execute(
                "SELECT scrape_run_id, source_slug FROM source_run_results")}
        except sqlite3.Error:
            return None


def _srr_payloads(path, payload_cols):
    """
    {(run, slug): payload tuple} or None when the table is absent.

    `payload_cols` must NOT include `scrape_run_id`: the run is part of the key,
    and a local row legitimately changes run id when its run is remapped.
    Including it would report every correctly remapped row as "payload altered".
    """
    with _read_only(path) as probe:
        probe.row_factory = sqlite3.Row
        try:
            has = probe.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name='source_run_results'").fetchone()
            if not has:
                return None
            cols = {r[1] for r in probe.execute(
                "PRAGMA table_info(source_run_results)")}
            if not set(payload_cols) <= cols:
                return None
            return {
                (r["scrape_run_id"], r["source_slug"]):
                    tuple(r[c] for c in payload_cols)
                for r in probe.execute("SELECT * FROM source_run_results")
            }
        except sqlite3.Error:
            return None


def _run_lineage(con, origin_path):
    """
    {local run id -> merged run id}, recovered independently of reconcile().

    `gates()` receives database paths, not reconcile()'s `run_map`, so lineage
    is re-derived here rather than taken on trust from the code under test:

      * a run inherited from the merge base keeps its id;
      * a local-authored run was renumbered above origin's maximum, so the
        candidates are exactly the output runs present in NEITHER the base nor
        origin, matched by their verbatim-copied payload.

    Excluding origin's ids is what makes this exact. Matching only against
    "not in base" was ambiguous: origin's own new runs are also absent from the
    base, and an origin run whose payload happened to equal a local run's — two
    runs created the same second with default counters, which is routine —
    absorbed the match and made a correctly merged result look unaccounted.

    A local run matching neither rule is deliberately absent from the result;
    callers treat missing lineage as unaccounted, never as "fine".
    """
    payload_cols = ["started_at", "completed_at", "articles_scraped",
                    "articles_new", "articles_analyzed", "errors", "status"]
    have = {r[1] for r in con.execute("PRAGMA table_info(scrape_runs)")}
    payload_cols = [c for c in payload_cols if c in have]
    sel = ", ".join(payload_cols)

    base_ids = {r[0] for r in con.execute("SELECT id FROM bse.scrape_runs")}
    out_ids = {r[0] for r in con.execute("SELECT id FROM main.scrape_runs")}

    with _read_only(origin_path) as probe:
        try:
            origin_ids = {r[0] for r in probe.execute("SELECT id FROM scrape_runs")}
        except sqlite3.Error:
            origin_ids = set()

    candidates = {}
    for row in con.execute(f"SELECT id, {sel} FROM main.scrape_runs"):
        if row[0] in base_ids or row[0] in origin_ids:
            continue
        candidates.setdefault(tuple(row[1:]), []).append(row[0])
    for ids in candidates.values():
        ids.sort()

    lineage = {}
    for row in con.execute(f"SELECT id, {sel} FROM loc.scrape_runs ORDER BY id"):
        local_id = row[0]
        if local_id in base_ids and local_id in out_ids:
            lineage[local_id] = local_id
            continue
        matches = candidates.get(tuple(row[1:]))
        if matches:
            lineage[local_id] = matches.pop(0)
    return lineage


def _url_slug_map(path):
    """{article url: source slug} for a database file, or {} if unreadable."""
    with _read_only(path) as probe:
        try:
            return {
                r[0]: r[1] for r in probe.execute(
                    "SELECT a.url, s.slug FROM articles a "
                    "JOIN sources s ON s.id = a.source_id")
            }
        except sqlite3.Error:
            return {}


def gates(con, origin_path, local_path, out_path):
    """
    Every check that must hold before this database may be considered.

    Expanded after review: the previous set proved row and id preservation but
    was silent about schema. A merge that dropped `source_run_results` entirely
    and reverted the `scrape_runs` CHECK passed all of it. **A missing table is
    now a failure, never treated as an empty one.**
    """
    problems = []

    # ── schema currency ───────────────────────────────────────────────────
    present = {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    for table in REQUIRED_TABLES:
        if table not in present:
            problems.append(
                f"required table '{table}' is missing from the merge output "
                "(a missing table is not an empty table)"
            )

    if "schema_migrations" in present:
        try:
            repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            if repo_root not in sys.path:
                sys.path.insert(0, repo_root)
            from migrations.runner import discover
            expected = {m.version for m in discover()}
            have = {r[0] for r in con.execute(
                "SELECT version FROM schema_migrations")}
            missing = sorted(expected - have)
            if missing:
                problems.append(f"migration ledger incomplete: missing {missing}")
        except Exception as exc:  # noqa: BLE001
            problems.append(f"could not verify migration ledger: {exc}")

    # The output must accept every status either input legitimately carries,
    # or inserting those runs would have raised — or will raise on the next
    # write of a status the merged file cannot represent.
    run_sql = con.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='scrape_runs'"
    ).fetchone()
    if run_sql:
        for status in sorted(_statuses_in(origin_path) | _statuses_in(local_path)):
            if f"'{status}'" not in run_sql[0]:
                problems.append(
                    f"merged scrape_runs CHECK does not accept status "
                    f"'{status}', which is present in an input database"
                )

    if con.execute("PRAGMA foreign_key_check").fetchall():
        problems.append("foreign_key_check reported violations")

    ok = con.execute("PRAGMA integrity_check").fetchone()[0]
    if ok != "ok":
        problems.append(f"integrity_check: {ok}")

    dupes = con.execute(
        "SELECT COUNT(*) FROM (SELECT url FROM articles GROUP BY url HAVING COUNT(*)>1)"
    ).fetchone()[0]
    if dupes:
        problems.append(f"{dupes} duplicate urls")

    # Published ids are load-bearing: no row carried over from base may move.
    drift = con.execute(
        "SELECT COUNT(*) FROM main.articles m JOIN bse.articles b USING(url) "
        "WHERE m.id <> b.id"
    ).fetchone()[0]
    if drift:
        problems.append(f"{drift} rows changed id relative to base")

    # Neither side may lose an article to the merge.
    for label, path in (("origin", origin_path), ("local", local_path)):
        probe = sqlite3.connect(out_path)
        probe.execute("ATTACH ? AS s", (path,))
        missing = [row[0] for row in probe.execute(
            "SELECT url FROM s.articles "
            "WHERE url NOT IN (SELECT url FROM main.articles)"
        )]
        # A retired URL from an out-of-date local branch is intentionally
        # missing, not a lost primary source: the published retirement ledger
        # explicitly records why its active article row must NOT be restored.
        lost = sum(1 for url in missing if not is_retired(probe, url))
        probe.close()
        if lost:
            problems.append(f"{lost} {label} urls missing from the merge")

    # Nor may either side lose a screening *decision*. Counting rows and ids is
    # not enough: the 2026-08-04 defect kept every article and every id, and
    # still discarded 46 relevance decisions, because a reverted row looks
    # exactly like an unscreened one. A decision is expensive (a paid call) and
    # is the audit record, so its loss has to be an error, not a diff nobody reads.
    for label, path in (("origin", origin_path), ("local", local_path)):
        probe = sqlite3.connect(out_path)
        probe.execute("ATTACH ? AS s", (path,))
        dropped = probe.execute(
            "SELECT COUNT(*) FROM s.articles s2 JOIN main.articles m USING(url) "
            " WHERE s2.passed_relevance IS NOT NULL AND m.passed_relevance IS NULL"
        ).fetchone()[0]
        probe.close()
        if dropped:
            problems.append(
                f"{dropped} {label} relevance decision(s) lost in the merge"
            )

    # An edit only the local side made must be in the output. Asked of the three
    # inputs directly, so a rule missing from the merge cannot pass its own gate.
    con.execute("ATTACH ? AS pub", (origin_path,))
    try:
        shared = set(columns(con, "articles"))
        for schema in ("loc", "bse", "pub"):
            shared &= set(_attached_columns(con, schema, "articles"))
        for names in (*EDIT_GROUPS, PROCESSING_COLS):
            cols = [c for c in names if c in shared]
            if not cols:
                continue

            def differs(a, b):
                return "(" + " OR ".join(f"{a}.{c} IS NOT {b}.{c}" for c in cols) + ")"
            # Attempts stay on main when the analysis that ended them does not land.
            carried = " AND l.analyzed_at IS b.analyzed_at" if names is PROCESSING_COLS else ""
            dropped = con.execute(
                "SELECT COUNT(*) FROM main.articles m JOIN loc.articles l ON l.url=m.url "
                "JOIN bse.articles b ON b.url=m.url JOIN pub.articles p ON p.url=m.url "
                f"WHERE {differs('l', 'b')} AND NOT {differs('p', 'b')} "
                f"AND {differs('m', 'l')}{carried}").fetchone()[0]
            if dropped:
                problems.append(f"{dropped} local edit(s) to {cols[0]} lost in the merge")
        # And the mirror image: nothing on main may change unless the local side
        # changed it. An analysis that is carried brings its attempts with it.
        for col in sorted(shared - {"id", "source_id", "scrape_run_id"}):
            carried = " AND m.analyzed_at IS p.analyzed_at" if (
                col in PROCESSING_COLS and "analyzed_at" in shared) else ""
            changed = con.execute(
                "SELECT COUNT(*) FROM main.articles m JOIN loc.articles l ON l.url=m.url "
                "JOIN bse.articles b ON b.url=m.url JOIN pub.articles p ON p.url=m.url "
                f"WHERE m.{col} IS NOT p.{col} AND l.{col} IS b.{col}{carried}").fetchone()[0]
            if changed:
                problems.append(f"{changed} published value(s) of {col} changed by the merge")
    finally:
        con.execute("DETACH pub")

    # ── per-source results survive from both sides ────────────────────────
    # Counting articles and decisions is not enough: local per-source rows were
    # being deleted wholesale while every other gate passed. Origin's keys are
    # compared directly; local's are compared after the run remap, because a
    # renumbered local run legitimately changes the key.
    merged_keys = _srr_keys(out_path)
    if merged_keys is None:
        problems.append("merge output has no source_run_results table")
    else:
        # Payload excludes `id` (surrogate) and `scrape_run_id` (part of the
        # key, and legitimately rewritten by the run remap).
        payload_cols = [c for c in columns(con, "source_run_results")
                        if c not in ("id", "scrape_run_id")]
        merged_payloads = _srr_payloads(out_path, payload_cols) or {}

        # Exact accounting, independently recomputed here. The earlier version
        # asked only whether a slug appeared *somewhere* in the output, so a
        # dropped row was invisible whenever any other row shared its slug.
        origin_payloads = _srr_payloads(origin_path, payload_cols)
        # What only the local side changed or removed since the base is its own.
        inherited = {(r[0], r[1]): tuple(r[2:]) for r in con.execute(
            "SELECT scrape_run_id, source_slug, %s FROM bse.source_run_results"
            % ", ".join(payload_cols))} if _has_table(con, "bse", "source_run_results") and set(
            payload_cols) <= set(_attached_columns(con, "bse", "source_run_results")) else {}
        mine = _srr_payloads(local_path, payload_cols) or {}
        origin_payloads = {k: v for k, v in (origin_payloads or {}).items()
                           if not (inherited.get(k) == v and mine.get(k) != v)}
        if origin_payloads:
            lost = sorted(set(origin_payloads) - set(merged_keys))
            if lost:
                problems.append(
                    f"{len(lost)} origin source_run_result(s) missing from the "
                    f"merge, e.g. {lost[:3]}"
                )
            changed = sorted(
                k for k in set(origin_payloads) & set(merged_payloads)
                if origin_payloads[k] != merged_payloads[k]
            )
            if changed:
                problems.append(
                    f"{len(changed)} origin source_run_result payload(s) altered "
                    f"by the merge, e.g. {changed[:3]}"
                )

        # Local rows are compared after the run remap. A local row is accounted
        # for when its (mapped run, slug) is present with an identical payload;
        # since only origin may win a true conflict, the alternative is that
        # origin already held that exact key.
        local_payloads = _srr_payloads(local_path, payload_cols)
        lineage = _run_lineage(con, origin_path) if local_payloads else {}
        if local_payloads:
            unaccounted = []
            for (local_run, slug), payload in sorted(local_payloads.items()):
                mapped = lineage.get(local_run)
                if mapped is None:
                    unaccounted.append((local_run, slug, "run lineage unproven"))
                    continue
                key = (mapped, slug)
                if key not in merged_payloads:
                    unaccounted.append((local_run, slug, "absent from merge"))
                    continue
                if (merged_payloads[key] != payload
                        and key not in (origin_payloads or {})):
                    unaccounted.append((local_run, slug, "payload altered"))
            if unaccounted:
                problems.append(
                    f"{len(unaccounted)} local source_run_result(s) unaccounted "
                    f"for, e.g. {unaccounted[:3]}"
                )

        accounted = set(origin_payloads or {}) | {
            (lineage[run], slug)
            for run, slug in (local_payloads or {}) if run in lineage
        }
        unexpected = sorted(set(merged_keys) - accounted)
        if unexpected:
            problems.append(
                f"{len(unexpected)} source_run_result(s) in the merge belong to "
                f"neither input, e.g. {unexpected[:3]}"
            )

        dupes = con.execute(
            "SELECT COUNT(*) FROM (SELECT scrape_run_id, source_slug "
            "FROM source_run_results GROUP BY 1,2 HAVING COUNT(*) > 1)"
        ).fetchone()[0]
        if dupes:
            problems.append(
                f"{dupes} duplicate source_run_result natural key(s) "
                "(scrape_run_id, source_slug)"
            )

        orphaned = con.execute(
            "SELECT COUNT(*) FROM source_run_results r "
            "LEFT JOIN scrape_runs s ON s.id = r.scrape_run_id "
            "WHERE s.id IS NULL"
        ).fetchone()[0]
        if orphaned:
            problems.append(
                f"{orphaned} source_run_result(s) reference a run that does not "
                "exist in the merged database"
            )

    # ── article attribution, by slug ──────────────────────────────────────
    # Numeric source ids may legitimately differ between two independently
    # evolved databases. What must never differ is which SOURCE an article is
    # attributed to. Comparing slugs catches the silent re-attribution that
    # carrying `source_id` verbatim used to produce.
    origin_urls = _url_slug_map(origin_path)
    local_urls = _url_slug_map(local_path)
    merged_urls = _url_slug_map(out_path)

    expected_urls = dict(origin_urls)
    for url, slug in local_urls.items():
        # A locally stored historical URL can be absent from the deliberately
        # reduced published collection. The published ledger is explicit proof
        # this is a retirement, not silent re-attribution of a surviving row.
        if url not in expected_urls and is_retired(con, url):
            continue
        if url in expected_urls:
            if expected_urls[url] != slug:
                problems.append(
                    f"{url} is attributed to {expected_urls[url]!r} in origin and "
                    f"{slug!r} in local — conflicting source attribution"
                )
        else:
            expected_urls[url] = slug

    misattributed = sorted(
        (url, expected_urls[url], merged_urls.get(url))
        for url in expected_urls
        if merged_urls.get(url) != expected_urls[url]
    )
    if misattributed:
        problems.append(
            f"{len(misattributed)} article(s) changed source in the merge, "
            f"e.g. {misattributed[:3]}"
        )

    return problems
