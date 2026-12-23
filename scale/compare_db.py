#!/usr/bin/env python3
"""Independent logical comparator for two SQLite databases.

    compare_db.py OLD.db NEW.db [--rowids strict|order|ignore]
                  [--accounted LEDGER.json] [--emit-ledger FILE] [--json FILE]
    compare_db.py --digest DB            one digest line per table, and a total
    compare_db.py --self-check [--real DB]

Uses only the standard library and imports nothing from the repository, so it
cannot inherit a serializer's blind spot.

Compared: every table's rows (value AND storage class of every column, plus
rowid), the exact SQL of every table, index, trigger and view, column lists,
sqlite_sequence, user_version, application_id and encoding. Also run on both
sides: integrity_check and foreign_key_check.
Reported as notes, never failures: page_size, journal mode, auto_vacuum, file
size, free pages and creation order of schema objects.

Committed rows that are only in a -wal are INCLUDED: with a sidecar present the
file and its sidecars are copied and recovered in a scratch directory. Neither
input is ever opened in place for writing.

--accounted: a JSON list of the exact differences a transformation is allowed
to make (write one with --emit-ledger, then add a "reason" to each entry). Every
difference must match one entry by table, row, column, old digest and new
digest; an entry that matches nothing is a failure too.

Exit: 0 equal (or fully accounted), 1 different, 2 the comparison is not valid
(missing, empty, corrupt or identical-file input). 2 is never a pass.
"""
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import struct
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path


class Invalid(Exception):
    """The comparison would prove nothing."""


class Text(bytes):
    """TEXT exactly as stored. A BLOB arrives as plain bytes, so they differ."""


def q(name):
    return '"' + name.replace('"', '""') + '"'


def tag(value):
    """Type-preserving canonical bytes for one value."""
    if value is None:
        return b"N"
    if type(value) is int:
        return b"I" + str(value).encode()
    if type(value) is float:
        return b"R" + struct.pack(">d", value)        # keeps -0.0 and inf apart
    if type(value) is Text:
        return b"T" + bytes(value)
    if type(value) is bytes:
        return b"B" + value
    raise Invalid("unexpected Python type %r" % type(value))


def sha(value):
    return hashlib.sha256(tag(value)).hexdigest()


def row_digest(values):
    h = hashlib.sha256()
    for v in values:
        t = tag(v)
        h.update(struct.pack(">Q", len(t)))
        h.update(t)
    return h.hexdigest()


class Conn(sqlite3.Connection):
    sidecars = None


@contextmanager
def opened(path):
    """A read-only connection that cannot change the input or miss its WAL."""
    path = Path(path)
    if not path.is_file():
        raise Invalid("%s: no such file" % path)
    if path.stat().st_size == 0:
        raise Invalid("%s: empty file" % path)
    with open(str(path), "rb") as fh:
        if fh.read(16) != b"SQLite format 3\0":
            raise Invalid("%s: not a SQLite database" % path)
    sides = [s for s in ("-wal", "-journal")
             if os.path.exists(str(path) + s) and os.path.getsize(str(path) + s)]
    scratch = None
    try:
        if sides:
            scratch = tempfile.mkdtemp(prefix="cmpdb-")
            target = os.path.join(scratch, "input.db")
            shutil.copyfile(str(path), target)
            for s in sides:
                shutil.copyfile(str(path) + s, target + s)
            con = sqlite3.connect(target, factory=Conn)
        else:
            con = sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1",
                                  uri=True, factory=Conn)
        con.text_factory = Text
        con.sidecars = sides
        try:
            yield con
        finally:
            con.close()
    except sqlite3.DatabaseError as exc:
        raise Invalid("%s: unreadable: %s" % (path, exc))
    finally:
        if scratch:
            shutil.rmtree(scratch, ignore_errors=True)


def s(value):
    return value.decode("utf-8", "surrogateescape") if isinstance(value, bytes) else value


def schema(con):
    out, order = {}, []
    for kind, name, tbl, sql in con.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY rowid"):
        out[(s(kind), s(name))] = (s(tbl), s(sql))
        order.append(s(name))
    return out, order


def tables(con):
    names = [s(r[0]) for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    for n in names:
        sql = s(con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
                            (n,)).fetchone()[0]) or ""
        if sql.lstrip().upper().startswith("CREATE VIRTUAL"):
            raise Invalid("virtual table %s: this comparator cannot prove it equal" % n)
    return names


def shape(con, table):
    """(columns, rowid alias or None, primary key columns, rowid is a real key)"""
    info = list(con.execute("PRAGMA table_xinfo(%s)" % q(table)))
    cols = [s(r[1]) for r in info if r[6] != 1]
    pk = [s(r[1]) for r in sorted((r for r in info if r[5]), key=lambda r: r[5])]
    lower = {c.lower() for c in cols}
    alias = next((a for a in ("rowid", "_rowid_", "oid") if a not in lower), None)
    if alias:
        try:
            con.execute("SELECT %s FROM %s LIMIT 0" % (alias, q(table)))
        except sqlite3.OperationalError:
            alias = None                                   # WITHOUT ROWID
    explicit = (len(pk) == 1 and next(s(r[2]) for r in info if s(r[1]) == pk[0]).upper()
                == "INTEGER" and alias is not None)
    return cols, alias, pk, explicit


def stream(con, table, cols, alias, pk):
    names = ",".join(q(c) for c in cols)
    if alias:
        cur = con.execute("SELECT %s,%s FROM %s ORDER BY %s" % (alias, names, q(table), alias))
        for r in cur:
            yield r[0], r[1:]
    else:
        idx = [cols.index(c) for c in pk]
        cur = con.execute("SELECT %s FROM %s ORDER BY %s" % (
            names, q(table), ",".join(q(c) for c in pk)))
        for r in cur:
            yield tuple(tag(r[i]) for i in idx), r


def merge(a, b):
    """Merge two streams in ascending Python key order: (key, row or None, row or None)."""
    end = object()
    x, y = next(a, end), next(b, end)
    while x is not end or y is not end:
        if y is end or (x is not end and x[0] < y[0]):
            yield x[0], x[1], None
            x = next(a, end)
        elif x is end or y[0] < x[0]:
            yield y[0], None, y[1]
            y = next(b, end)
        else:
            yield x[0], x[1], y[1]
            x, y = next(a, end), next(b, end)


def show(value):
    text = repr(bytes(value) if isinstance(value, bytes) else value)
    return type(value).__name__ + ":" + (text if len(text) < 70 else text[:67] + "...")


def pretty(key):
    if isinstance(key, tuple):
        return "|".join(k[1:].decode("utf-8", "backslashreplace") for k in key)
    return str(key)


def compare(old, new, rowids="strict"):
    """(differences, notes, stats). A difference is a ledger-shaped dict."""
    if os.path.exists(str(old)) and os.path.exists(str(new)) and os.path.samefile(str(old), str(new)):
        raise Invalid("both paths are the same file; nothing was compared")
    diffs, notes, stats = [], [], {}

    def add(kind, table, key="", column="", a="absent", b="absent", detail=""):
        diffs.append({"kind": kind, "table": table, "key": key, "column": column,
                      "old": a, "new": b, "detail": detail})

    with opened(old) as A, opened(new) as B:
        sides = (("old", A), ("new", B))
        for label, con in sides:
            if con.sidecars:
                notes.append("%s: read with its %s" % (label, ", ".join(con.sidecars)))
            got = [s(r[0]) for r in con.execute("PRAGMA integrity_check(3)")]
            if got != ["ok"]:
                raise Invalid("%s: integrity_check: %s" % (label, "; ".join(got)))
            if not tables(con):
                raise Invalid("%s: has no tables" % label)
            fk = con.execute("PRAGMA foreign_key_check").fetchall()
            if fk:
                add("foreign_key", s(fk[0][0]), str(fk[0][1]), "", detail="%s side: %d violation(s)"
                    % (label, len(fk)))
        for name in ("user_version", "application_id", "encoding"):
            a, b = (con.execute("PRAGMA " + name).fetchone()[0] for _, con in sides)
            if a != b:
                add("pragma", "", name, "", str(s(a)), str(s(b)))
        for name in ("page_size", "journal_mode", "auto_vacuum", "page_count", "freelist_count"):
            a, b = (con.execute("PRAGMA " + name).fetchone()[0] for _, con in sides)
            if a != b:
                notes.append("%s: %s -> %s" % (name, s(a), s(b)))
        sa, oa = schema(A)
        sb, ob = schema(B)
        for key in sorted(set(sa) | set(sb)):
            a, b = sa.get(key), sb.get(key)
            if a != b:
                add("schema", (a or b)[0], "%s %s" % key, "",
                    sha(Text(repr(a).encode("utf-8", "surrogateescape"))) if a else "absent",
                    sha(Text(repr(b).encode("utf-8", "surrogateescape"))) if b else "absent",
                    "missing in new" if b is None else "only in new" if a is None else "SQL changed")
        if oa != ob and set(oa) == set(ob):
            notes.append("schema objects were created in a different order")
        ta, tb = tables(A), tables(B)
        for t in sorted(set(ta) & set(tb)):
            ca, ra, pa, explicit = shape(A, t)
            cb, rb, pb, _ = shape(B, t)
            if ca != cb:
                add("columns", t, "", "", ",".join(ca), ",".join(cb))
            common = [c for c in ca if c in cb]
            if not common or (ra is None) != (rb is None):
                add("columns", t, "", "", "rowid=%s" % ra, "rowid=%s" % rb, "not comparable")
                continue
            by_key = ra is not None and not explicit and rowids != "strict" and pa and pa == pb
            count = [0, 0]
            if by_key or ra is None:      # sort here: SQL and Python order keys differently
                rows = []
                for con, alias in ((A, ra), (B, rb)):
                    idx = [common.index(c) for c in pa]
                    got = [(tuple(tag(r[i]) for i in idx), r)
                           for _, r in stream(con, t, common, alias, pa)]
                    rows.append(got)
                if by_key and rowids == "order" and {k for k, _ in rows[0]} == {k for k, _ in rows[1]} \
                        and [k for k, _ in rows[0]] != [k for k, _ in rows[1]]:
                    add("row_order", t, detail="same rows, different scan order")
                pairs = merge(iter(sorted(rows[0], key=lambda x: x[0])),
                              iter(sorted(rows[1], key=lambda x: x[0])))
            else:
                pairs = merge(stream(A, t, common, ra, pa), stream(B, t, common, rb, pb))
            for key, x, y in pairs:
                count[0] += x is not None
                count[1] += y is not None
                if x is None or y is None:
                    add("row", t, pretty(key), "", row_digest(x) if x is not None else "absent",
                        row_digest(y) if y is not None else "absent",
                        "missing in new" if y is None else "only in new")
                    continue
                for c, u, v in zip(common, x, y):
                    if u is v or (type(u) is type(v) and u == v and type(u) is not float):
                        continue
                    if tag(u) != tag(v):
                        add("value", t, pretty(key), c, sha(u), sha(v),
                            "%s -> %s" % (show(u), show(v)))
            stats[t] = count
        for t in set(ta) ^ set(tb):
            con = A if t in ta else B
            n = con.execute("SELECT COUNT(*) FROM " + q(t)).fetchone()[0]
            stats[t] = [n, 0] if t in ta else [0, n]
    if not sum(c[0] for c in stats.values()):
        raise Invalid("the old database holds no rows; equality would be vacuous")
    return diffs, notes, stats


IDENT = ("kind", "table", "key", "column", "old", "new")


def account(diffs, ledger):
    """Split into (unaccounted differences, problems with the ledger)."""
    if not isinstance(ledger, list):
        raise Invalid("the ledger must be a JSON list")
    known, problems = {}, []
    for n, e in enumerate(ledger):
        if not str(e.get("reason", "")).strip():
            problems.append("ledger entry %d has no reason" % n)
        k = tuple(e.get(f) for f in IDENT)
        if k in known:
            problems.append("ledger entry %d is a duplicate" % n)
        known[k] = n
    seen, left = set(), []
    for d in diffs:
        k = tuple(d[f] for f in IDENT)
        if k in known:
            seen.add(k)
        else:
            left.append(d)
    for k in set(known) - seen:
        problems.append("ledger entry %d matches no actual difference: %s" % (
            known[k], " ".join(str(x) for x in k[:4])))
    return left, problems


def digest(path):
    """{table: digest over ordered rowids and typed values}; also '' = schema."""
    out = {}
    with opened(path) as con:
        if [s(r[0]) for r in con.execute("PRAGMA integrity_check(1)")] != ["ok"]:
            raise Invalid("integrity_check failed")
        sch, _ = schema(con)
        out[""] = hashlib.sha256(repr(sorted(sch.items(), key=repr)).encode(
            "utf-8", "surrogateescape")).hexdigest()
        for t in tables(con):
            cols, alias, pk, _ = shape(con, t)
            h, n = hashlib.sha256(repr(cols).encode()), 0
            for key, row in stream(con, t, cols, alias, pk):
                h.update(repr(key).encode() if alias else b"")
                h.update(row_digest(row).encode())
                n += 1
            out[t] = "%d %s" % (n, h.hexdigest())
    if len(out) == 1:
        raise Invalid("no tables")
    return out


# ---------------------------------------------------------------- self-check
TORTURE = """
CREATE TABLE plain(id INTEGER PRIMARY KEY, a, b TEXT, c REAL, d BLOB, CHECK(id > 0));
CREATE TABLE keyed(k TEXT PRIMARY KEY, v);
CREATE TABLE nokey(v CHECK(v IS NOT 99));
CREATE TABLE wr(x TEXT, y INTEGER, z, PRIMARY KEY(x,y)) WITHOUT ROWID;
CREATE TABLE seq(id INTEGER PRIMARY KEY AUTOINCREMENT, v);
CREATE TABLE child(id INTEGER PRIMARY KEY, p INTEGER REFERENCES plain(id));
CREATE TABLE "odd ""name"(rowid, "sp ace");
CREATE INDEX ix ON plain(a) WHERE a IS NOT NULL;
CREATE VIEW vw AS SELECT a FROM plain;
CREATE TRIGGER tr BEFORE DELETE ON keyed BEGIN SELECT RAISE(ABORT,'kept'); END;
"""


def torture(path):
    con = sqlite3.connect(path)
    con.executescript(TORTURE)
    for r in [(1, 1, "x", 1.0, b"x"), (2, -0.0, "", 2.0, b""), (3, None, None, 0.0, None),
              (4, 1.0, "tail\0hidden", float("inf"), b"\0\1"), (5, 2 ** 63 - 1, "caf\u00e9", 1e-320, b"\xff"),
              (9, "\u4e2d\u6587 ", "line\r\n\u2028", 0.1 + 0.2, b"y")]:
        con.execute("INSERT INTO plain VALUES (?,?,?,?,?)", r)
    con.execute("UPDATE plain SET b=CAST(X'ff41' AS TEXT) WHERE id=3")
    con.executemany("INSERT INTO keyed VALUES (?,?)", [("a", 1), ("b", 2), ("c", 3)])
    con.executemany("INSERT INTO nokey VALUES (?)", [(1,), (1,), (2,)])
    con.executemany("INSERT INTO wr VALUES (?,?,?)", [("a", 1, None), ("a", 2, b"q"), ("a", 10, 0), ("a", 9, 0)])
    con.executemany("INSERT INTO seq(v) VALUES (?)", [(1,), (2,)])
    con.execute("DELETE FROM seq WHERE id=2")
    con.execute("INSERT INTO child VALUES (1,1)")
    con.execute('INSERT INTO "odd ""name" VALUES (7, 8)')
    con.commit()
    con.close()


DEFECTS = [
    ("value changed", "UPDATE plain SET a=2 WHERE id=1", "value"),
    ("integer became text", "UPDATE plain SET a='1' WHERE id=1", "value"),
    ("integer became real", "UPDATE plain SET a=1.0 WHERE id=1", "value"),
    ("NULL became empty text", "UPDATE plain SET a='' WHERE id=3", "value"),
    ("empty text became NULL", "UPDATE plain SET b=NULL WHERE id=2", "value"),
    ("blob became text", "UPDATE plain SET d='x' WHERE id=1", "value"),
    ("minus zero became zero", "UPDATE plain SET a=0.0 WHERE id=2", "value"),
    ("bytes after NUL lost", "UPDATE plain SET b='tail' WHERE id=4", "value"),
    ("invalid UTF-8 replaced", "UPDATE plain SET b=CAST(X'efbfbd41' AS TEXT) WHERE id=3", "value"),
    ("trailing space stripped", "UPDATE plain SET a=rtrim(a) WHERE id=9", "value"),
    ("CRLF normalised", "UPDATE plain SET b=replace(b,char(13),'') WHERE id=9", "value"),
    ("last float bit lost", "UPDATE plain SET c=0.3 WHERE id=9", "value"),
    ("unicode normalised", "UPDATE plain SET b='cafe'||char(769) WHERE id=5", "value"),
    ("row missing", "DELETE FROM child", "row"),
    ("duplicate row missing", "DELETE FROM nokey WHERE rowid=2", "row"),
    ("row added", "INSERT INTO keyed VALUES ('d',4)", "row"),
    ("rowid changed", "UPDATE nokey SET rowid=30 WHERE rowid=3", "row"),
    ("id renumbered", "UPDATE plain SET id=10 WHERE id=9", "row"),
    ("WITHOUT ROWID value", "UPDATE wr SET z=0 WHERE y=1", "value"),
    ("WITHOUT ROWID row missing", "DELETE FROM wr WHERE y=9", "row"),
    ("trigger dropped", "DROP TRIGGER tr", "schema"),
    ("trigger neutered", "DROP TRIGGER tr; CREATE TRIGGER tr BEFORE DELETE ON keyed BEGIN SELECT 1; END", "schema"),
    ("index dropped", "DROP INDEX ix", "schema"),
    ("view dropped", "DROP VIEW vw", "schema"),
    ("table dropped", "DROP TABLE nokey", "schema"),
    ("table added", "CREATE TABLE extra(a)", "schema"),
    ("column added", "ALTER TABLE keyed ADD COLUMN z", "columns"),
    ("CHECK removed", "DROP TABLE nokey; CREATE TABLE nokey(v); INSERT INTO nokey VALUES (1),(1),(2)", "schema"),
    ("user_version", "PRAGMA user_version=5", "pragma"),
    ("autoincrement high-water mark lost", "UPDATE sqlite_sequence SET seq=1", "value"),
    ("foreign key broken", "PRAGMA foreign_keys=OFF; UPDATE child SET p=77", "foreign_key"),
    ("odd names", 'UPDATE "odd ""name" SET "sp ace"=9', "value"),
]


def run(old, new, **k):
    try:
        d, n, _ = compare(old, new, **k)
        return (1 if d else 0), {x["kind"] for x in d}, d, n
    except Invalid as exc:
        return 2, {str(exc)}, [], []


def self_check(real=None):
    failed, ran = [], [0]

    def expect(name, ok, got=""):
        ran[0] += 1
        print("  %-4s %s%s" % ("ok" if ok else "FAIL", name, "" if ok else "  got %s" % (got,)))
        if not ok:
            failed.append(name)
    with tempfile.TemporaryDirectory(prefix="cmpdb-self-") as tmp:
        good, bad = os.path.join(tmp, "good.db"), os.path.join(tmp, "bad.db")
        torture(good)

        def fresh():
            for x in ("", "-wal", "-shm", "-journal"):
                if os.path.exists(bad + x):
                    os.remove(bad + x)
            shutil.copyfile(good, bad)
        for name, sql, kind in DEFECTS:
            fresh()
            con = sqlite3.connect(bad)
            con.executescript(sql)
            con.commit()
            con.close()
            code, kinds, _, _ = run(good, bad)
            expect("detects " + name, code == 1 and kind in kinds, (code, kinds))
        fresh()
        code, kinds, _, notes = run(good, bad)
        expect("equal copy passes", code == 0, kinds)
        con = sqlite3.connect(bad)
        con.execute("PRAGMA page_size=8192")
        con.execute("VACUUM")
        con.close()
        code, kinds, _, notes = run(good, bad)
        expect("VACUUM and page size are notes", code == 0 and any("page_size" in n for n in notes), (code, kinds))
        fresh()
        con = sqlite3.connect(bad)
        con.execute("UPDATE keyed SET rowid=rowid+100")
        con.commit()
        con.close()
        expect("implicit rowid shift fails strict", run(good, bad)[0] == 1)
        expect("implicit rowid shift passes order", run(good, bad, rowids="order")[0] == 0)
        con = sqlite3.connect(bad)
        con.execute("UPDATE keyed SET rowid=1 WHERE k='c'")
        con.commit()
        con.close()
        expect("changed scan order fails order", run(good, bad, rowids="order")[1] == {"row_order"})
        expect("changed scan order passes ignore", run(good, bad, rowids="ignore")[0] == 0)
        # A committed row that lives only in the -wal must be seen.
        fresh()
        con = sqlite3.connect(bad)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA wal_autocheckpoint=0")
        con.execute("INSERT INTO nokey VALUES ('only in the wal')")
        con.commit()
        held = os.path.join(tmp, "held.db")
        for x in ("", "-wal"):
            shutil.copyfile(bad + x, held + x)
        con.close()
        before = hashlib.sha256(open(held, "rb").read()).hexdigest()
        code, kinds, _, notes = run(good, held)
        expect("row only in -wal is seen", code == 1 and "row" in kinds, (code, kinds))
        expect("input file untouched", before == hashlib.sha256(open(held, "rb").read()).hexdigest()
               and not os.path.exists(held + "-shm"))
        # Comparisons that would prove nothing must not pass.
        empty = os.path.join(tmp, "empty.db")
        open(empty, "w").close()
        expect("missing file is invalid", run(good, os.path.join(tmp, "none.db"))[0] == 2)
        expect("zero-byte file is invalid", run(good, empty)[0] == 2)
        expect("same file twice is invalid", run(good, good)[0] == 2)
        ptr = os.path.join(tmp, "pointer.db")
        with open(ptr, "w") as fh:
            fh.write("version https://git-lfs.github.com/spec/v1\noid sha256:00\nsize 1\n")
        expect("pointer or text file is invalid", run(good, ptr)[0] == 2)
        bare = os.path.join(tmp, "bare.db")
        con = sqlite3.connect(bare)
        con.execute("CREATE TABLE t(a)")
        con.commit()
        con.close()
        expect("no rows on the old side is invalid", run(bare, good)[0] == 2)
        fresh()
        with open(bad, "r+b") as fh:
            fh.seek(4096 + 8)
            fh.write(os.urandom(2000))
        expect("corrupt page is invalid", run(good, bad)[0] == 2)
        # The ledger: exact, reasoned and with nothing left over.
        fresh()
        con = sqlite3.connect(bad)
        con.executescript("UPDATE plain SET a=2 WHERE id=1; UPDATE plain SET a=3 WHERE id=2;")
        con.close()
        d = run(good, bad)[2]
        led = [dict(x, reason="test") for x in d]
        expect("full ledger accounts for everything", account(d, led) == ([], []))
        expect("one unlisted change is left over", len(account(d, led[:1])[0]) == 1)
        expect("wrong new value is not covered", len(account(d, [led[0], dict(led[1], new="0" * 64)])[0]) == 1)
        expect("stale ledger entry is a problem", account(d[:1], led)[1] != [])
        expect("missing reason is a problem", account(d, [dict(x, reason=" ") for x in d])[1] != [])
        a, b = digest(good), digest(bad)
        expect("digest differs only where data does", {k for k in a if a[k] != b[k]} == {"plain"})
        if real:
            copy = os.path.join(tmp, "real.db")
            with opened(real) as con:
                con.execute("VACUUM INTO ?", (copy,))
            code, kinds, d, _ = run(real, copy, rowids="order")
            expect("real database: VACUUM INTO copy is equal", code == 0, (code, kinds, d[:3]))
            strict = run(real, copy)
            print("       (strict rowids on the vacuumed copy: exit %d, %d differences)" % (strict[0], len(strict[2])))
            con = sqlite3.connect(copy)
            con.execute("UPDATE articles SET text_original=text_original||' ' WHERE id="
                        "(SELECT max(id) FROM articles WHERE text_original IS NOT NULL)")
            con.commit()
            con.close()
            code, kinds, d, _ = run(real, copy, rowids="order")
            expect("real database: one added space is found", code == 1 and len(d) == 1
                   and d[0]["column"] == "text_original", d[:3])
    print("%d of %d self-checks passed" % (ran[0] - len(failed), ran[0]))
    return 1 if failed else 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("dbs", nargs="*")
    p.add_argument("--rowids", choices=("strict", "order", "ignore"), default="strict",
                   help="for tables whose rowid is not a declared key (default strict)")
    p.add_argument("--accounted")
    p.add_argument("--emit-ledger")
    p.add_argument("--json")
    p.add_argument("--digest")
    p.add_argument("--self-check", action="store_true")
    p.add_argument("--real")
    p.add_argument("--show", type=int, default=20)
    a = p.parse_args(argv)
    if a.self_check:
        return self_check(a.real)
    try:
        if a.digest:
            d = digest(a.digest)
            for t in sorted(d):
                print("%-45s %s" % (t or "(schema)", d[t]))
            print("%-45s %s" % ("TOTAL", hashlib.sha256(repr(sorted(d.items())).encode()).hexdigest()))
            return 0
        if len(a.dbs) != 2:
            p.error("two databases are needed")
        diffs, notes, stats = compare(a.dbs[0], a.dbs[1], a.rowids)
        left, problems = diffs, []
        if a.accounted:
            left, problems = account(diffs, json.loads(Path(a.accounted).read_text("utf-8")))
    except (Invalid, ValueError) as exc:
        print("INVALID: %s" % exc)
        return 2
    if a.emit_ledger:
        Path(a.emit_ledger).write_text(json.dumps([dict(d, reason="") for d in diffs], indent=1,
                                                  ensure_ascii=False).encode("utf-8", "backslashreplace").decode(), "utf-8")
    for n in notes:
        print("note: " + n)
    for d in left[:a.show]:
        print("DIFF %(kind)s %(table)s %(key)s %(column)s %(detail)s" % d)
    if len(left) > a.show:
        print("... and %d more" % (len(left) - a.show))
    for x in problems:
        print("LEDGER: " + x)
    result = {"equal": not diffs, "differences": len(diffs), "accounted": len(diffs) - len(left),
              "unaccounted": len(left), "ledger_problems": len(problems), "tables": len(stats),
              "rows_old": sum(c[0] for c in stats.values()), "rows_new": sum(c[1] for c in stats.values()),
              "rowids": a.rowids}
    print(json.dumps(result, sort_keys=True))
    if a.json:
        Path(a.json).write_text(json.dumps(dict(result, notes=notes, per_table=stats, diffs=left[:1000]),
                                           indent=1), "utf-8")
    return 1 if left or problems else 0


if __name__ == "__main__":
    sys.exit(main())
