"""How the database is kept in Git: fixed-size parts and one manifest.

`pla_watch.db` is the working file every program reads and writes. Git does not
track it. Git tracks `corpus/pages/N-N-N.part`, consecutive 1 MiB slices of a
closed copy of that file, and `corpus/manifest.json`, which names the
generation, its parent and the SHA-256 of the whole and of each part. No tracked
file grows with the corpus, and a commit stores only the slices that changed.

`ensure()` makes the working file from the parts whenever a checkout has moved.
It never replaces a file holding rows that are in no generation, and never
leaves a partly written one.

The manifest is `core.evidence_snapshot`'s contract plus the part digests.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from core.evidence_snapshot import (EvidenceContractError, digest_file, manifest_for_backup,
                                    validate_manifest, verify_snapshot)

ROOT = Path(__file__).resolve().parents[1]
DB, STATE = "pla_watch.db", "pla_watch.db.generation"
FOLDER, MANIFEST = "corpus", "corpus/manifest.json"
PART = 1024 * 1024
SIDECARS = ("-wal", "-shm", "-journal")
# The largest corpus this path has been measured at. Not a host limit: measure
# opening, merging and rendering again before raising it.
LIMIT = 512 * PART
WARN = 0.7


class CorpusError(RuntimeError):
    """The stored corpus is incomplete, or opening it would lose local rows."""


def part_name(number):
    """Part 34 is `0-3-4.part`.

    The dashes matter. Git looks for the earlier version of a file by a hash of
    its path that confuses numbers written together: past about 200 parts it
    would send whole parts again, 31 MB for one day at 240 MiB.
    """
    return "%s/pages/%s.part" % (FOLDER, "-".join("%03d" % number))


def parse(content):
    """A manifest and its part digests, both checked against each other."""
    try:
        manifest = json.loads(content)
        parts = manifest.pop("parts")
        validate_manifest(manifest)
    except (ValueError, KeyError, AttributeError, TypeError) as exc:
        raise CorpusError("%s is unreadable (%s)" % (MANIFEST, exc)) from None
    size = manifest["snapshot_bytes"]
    if (type(parts) is not list or len(parts) != -(-size // PART)
            or not all(type(p) is str and re.fullmatch("[0-9a-f]{64}", p) for p in parts)):
        raise CorpusError("%s does not list one digest for each part" % MANIFEST)
    return manifest, parts


def join(content, names, read):
    """The database bytes. `names` are the stored parts; `read(name)` returns one."""
    manifest, digests = parse(content)
    expected = [part_name(n) for n in range(len(digests))]
    for label, extra in (("missing", set(expected) - set(names)),
                         ("not in the manifest", set(names) - set(expected))):
        if extra:
            raise CorpusError("%s: %s" % (label, ", ".join(sorted(extra)[:5])))
    pieces = []
    for name, digest in zip(expected, digests):
        piece = read(name)
        if hashlib.sha256(piece).hexdigest() != digest:
            raise CorpusError("%s does not match the manifest" % name)
        pieces.append(piece)
    joined = b"".join(pieces)
    if hashlib.sha256(joined).hexdigest() != manifest["snapshot_sha256"]:
        raise CorpusError("the parts do not make the database the manifest names")
    return joined


def split(database, *, run_id, stage, parent):
    """{path: bytes} for a database, with the manifest last."""
    with tempfile.TemporaryDirectory(prefix="corpus-split-") as tmp:
        closed = Path(tmp, "db")
        snapshot(database, closed)
        content = closed.read_bytes()
        manifest = manifest_for_backup(closed, run_id=run_id, stage=stage, parent=parent)
    files = {part_name(n): content[at:at + PART]
             for n, at in enumerate(range(0, len(content), PART))}
    manifest["parts"] = [hashlib.sha256(piece).hexdigest() for piece in files.values()]
    files[MANIFEST] = (json.dumps(manifest, indent=1, sort_keys=True) + "\n").encode()
    return files


def snapshot(source, target):
    """A complete closed copy, including rows still in a write-ahead log."""
    with tempfile.TemporaryDirectory(prefix="corpus-copy-") as tmp:
        for suffix in ("", "-wal"):
            if os.path.exists(str(source) + suffix):
                shutil.copyfile(str(source) + suffix, "%s/db%s" % (tmp, suffix))
        with closing(sqlite3.connect("%s/db" % tmp)) as con:
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            con.execute("PRAGMA journal_mode=DELETE")
        shutil.move("%s/db" % tmp, target)


def fingerprint(path):
    """The file's content, whatever journal mode it was last opened in.

    Opening a database in WAL mode rewrites the header's version bytes and
    change counters without changing a row; those bytes are left out.
    """
    with tempfile.TemporaryDirectory(prefix="corpus-print-") as tmp:
        snapshot(path, tmp + "/db")
        content = bytearray(Path(tmp, "db").read_bytes())
    for start, stop in ((18, 20), (24, 28), (92, 100)):
        content[start:stop] = bytes(stop - start)
    return hashlib.sha256(content).hexdigest()


def stored(root=ROOT):
    """The database bytes this checkout's parts make."""
    root = Path(root)
    names = [p.relative_to(root).as_posix() for p in (root / FOLDER / "pages").glob("*")]
    try:
        return join((root / MANIFEST).read_bytes(), names,
                    lambda name: (root / name).read_bytes())
    except CorpusError as exc:
        raise CorpusError("%s. If packing was interrupted, `git checkout -- corpus` and "
                          "pack again; %s still holds the rows." % (exc, DB)) from None


def generation(root=ROOT):
    return parse((Path(root) / MANIFEST).read_bytes())[0]["generation"]


def state(root=ROOT):
    """What the working file was last made from, or {}."""
    try:
        return json.loads((Path(root) / STATE).read_text())
    except (OSError, ValueError):
        return {}


def record(root, content_fingerprint, made_from):
    path = Path(root) / STATE
    temporary = path.with_name("%s.%d" % (path.name, os.getpid()))
    temporary.write_text(json.dumps({"generation": made_from, "fingerprint": content_fingerprint}))
    os.replace(temporary, path)


def write(path, content, beside=None):
    """Replace a file in one step. `beside` holds the temporary copy, so that a
    killed write never leaves a stray file among the parts."""
    path = Path(path)
    temporary = Path(beside or path.parent) / ("%s.tmp-%d" % (DB, os.getpid()))
    try:
        with open(temporary, "wb") as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def changed(root=ROOT):
    """True when the working file holds anything its generation does not."""
    known = state(root).get("fingerprint")
    return known is None or fingerprint(Path(root) / DB) != known


def open_corpus(root=ROOT, discard=False):
    """Make the working file match this checkout. True when it was rewritten."""
    root = Path(root)
    db, current = root / DB, generation(root)
    if db.exists() and state(root).get("generation") == current and not discard:
        return False
    if db.exists() and not discard:
        manifest = parse((root / MANIFEST).read_bytes())[0]
        if digest_file(db) == manifest["snapshot_sha256"]:
            record(root, fingerprint(db), current)
            return False
        if changed(root):
            raise CorpusError(
                "%s holds rows that are not in this checkout's corpus. Keep them with "
                "`python scripts/corpus_commit.py save --dir <folder>`, or drop them with "
                "`python scripts/corpus_commit.py open --discard`." % DB)
    elif not discard and os.path.exists(str(db) + "-wal") and os.path.getsize(str(db) + "-wal"):
        raise CorpusError("%s-wal is left from a database that is gone; remove it first" % DB)
    content = stored(root)
    for suffix in SIDECARS:
        Path(str(db) + suffix).unlink(missing_ok=True)
    write(db, content)
    record(root, fingerprint(db), current)
    return True


def ensure(path=None, required=True):
    """Before reading the working file: open it if this checkout has moved.

    `required=False` is for a caller that handles a tree with no database.
    """
    if path is not None and os.path.abspath(path) != str(ROOT / DB):
        return
    if (ROOT / MANIFEST).exists():
        open_corpus(ROOT)
    elif required and not (ROOT / DB).exists():
        raise CorpusError("this checkout has neither %s nor %s" % (MANIFEST, DB))


def size_warning(size):
    """None, or how close the corpus is to its measured limit."""
    if size > LIMIT:
        raise CorpusError("the corpus is %.0f MiB, over its %.0f MiB measured limit "
                          "(core/corpus_store.py)" % (size / PART, LIMIT / PART))
    if size > LIMIT * WARN:
        return "the corpus is %.0f MiB, %.0f%% of its measured limit" % (
            size / PART, 100 * size / LIMIT)
    return None


__all__ = ["CorpusError", "EvidenceContractError", "ensure", "open_corpus", "verify_snapshot"]
