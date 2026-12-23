"""How the database is kept in Git: fixed-size parts and one manifest.

`pla_watch.db` is the working file every program reads and writes. Git does not
track it. Git tracks `corpus/pages/N-N-N.part`, consecutive 1 MiB slices of a
closed copy of that file, and `corpus/manifest.json`, which names the
generation, its parent and the SHA-256 of the whole and of each part. No tracked
file grows with the corpus, and a commit stores only the slices that changed.

`ensure()` makes the working file from the parts whenever a checkout has moved.
It never replaces a file holding rows that are in no generation, and never
leaves a partly written one.

Git ignores the working file, so it replaces it without asking when it visits a
commit from before 24 December 2026, which tracks that name. A second hard link
to the file, in Git's own folder, keeps the rows; the next open brings them back.

The manifest is `core.evidence_snapshot`'s contract plus the part digests.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from core.evidence_snapshot import (EvidenceContractError, digest_file, manifest_for_backup,
                                    validate_manifest, verify_snapshot)

ROOT = Path(__file__).resolve().parents[1]
DB, STATE, KEPT = "pla_watch.db", "pla_watch.db.generation", "pla_watch.db.kept"
FOLDER, MANIFEST = "corpus", "corpus/manifest.json"
PART = 1024 * 1024
SIDECARS = ("-wal", "-shm", "-journal")
# With the file itself, everything SQLite needs to recover its committed rows.
COPIED = ("", "-wal", "-journal")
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


def copy(source, target):
    for suffix in COPIED:
        if os.path.exists(str(source) + suffix):
            shutil.copyfile(str(source) + suffix, str(target) + suffix)


def snapshot(source, target):
    """A complete closed copy: with rows still in a write-ahead log, without
    those of a transaction that was killed before it committed."""
    with tempfile.TemporaryDirectory(prefix="corpus-copy-") as tmp:
        copy(source, "%s/db" % tmp)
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
    # Dotfiles are the desktop's, such as .DS_Store.
    names = [p.relative_to(root).as_posix() for p in (root / FOLDER / "pages").glob("[!.]*")]
    try:
        return join((root / MANIFEST).read_bytes(), names,
                    lambda name: (root / name).read_bytes())
    except (CorpusError, OSError) as exc:
        raise CorpusError("%s. `git checkout -- corpus && git clean -fdq corpus` returns to the "
                          "committed corpus; %s is not touched by it." % (exc, DB)) from None


def generation(root=ROOT):
    return parse((Path(root) / MANIFEST).read_bytes())[0]["generation"]


def state(root=ROOT):
    """What the working file was last made from, or {}."""
    try:
        return json.loads((Path(root) / STATE).read_text())
    except (OSError, ValueError):
        return {}


def private(root):
    """This checkout's own Git folder, or None outside a repository."""
    git = Path(root) / ".git"
    try:
        if git.is_file():
            git = Path(root) / git.read_text().split("gitdir:", 1)[1].strip()
    except (OSError, IndexError):
        return None
    return git if git.is_dir() else None


def rebasing(folder):
    return any((folder / name).exists() for name in ("rebase-merge", "rebase-apply"))


def keep(root):
    """Point the second link at the working file, wherever links are possible."""
    folder, db = private(root), Path(root) / DB
    if folder is None or not db.exists():
        return
    kept, new = folder / KEPT, folder / ("%s.%d" % (KEPT, os.getpid()))
    try:
        if not (kept.exists() and os.path.samefile(kept, db)):
            os.link(db, new)
            os.replace(new, kept)
    except OSError:
        new.unlink(missing_ok=True)


def left_behind(root):
    """The kept file, when Git replaced or removed a working file with unsaved rows."""
    folder, db = private(root), Path(root) / DB
    kept = folder / KEPT if folder else None
    known = state(root).get("fingerprint")
    if not known or kept is None or not kept.exists() or (
            db.exists() and os.path.samefile(kept, db)):
        return None
    log = Path(str(db) + "-wal")
    if not db.exists() and log.exists() and log.stat().st_size:
        return kept     # its last rows are in the log it left
    return kept if fingerprint(kept) != known else None


@contextlib.contextmanager
def locked(root):
    """One process at a time opens or packs a checkout."""
    with open(Path(root) / (DB + ".lock"), "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def record(root, content_fingerprint, made_from):
    path = Path(root) / STATE
    temporary = path.with_name("%s.%d" % (path.name, os.getpid()))
    temporary.write_text(json.dumps({"generation": made_from, "fingerprint": content_fingerprint}))
    os.replace(temporary, path)
    keep(root)


def write(path, content):
    """Replace a file in one step."""
    path = Path(path)
    temporary = path.parent / ("%s.tmp-%d" % (DB, os.getpid()))
    try:
        with open(temporary, "wb") as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def write_parts(root, files):
    """Replace all of corpus/ at once, so that a kill leaves the old one or the new."""
    root = Path(root)
    new, old = (root / ("%s.%s" % (DB, name)) for name in ("corpus-new", "corpus-old"))
    for stale in (new, old):
        shutil.rmtree(stale, ignore_errors=True)
    try:
        for name, content in files.items():
            path = new / Path(name).relative_to(FOLDER)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        if (root / FOLDER).exists():
            os.rename(root / FOLDER, old)
        os.rename(new, root / FOLDER)
    finally:
        restore_parts(root)
        for stale in (new, old):
            shutil.rmtree(stale, ignore_errors=True)


def restore_parts(root):
    """Undo the one moment in write_parts() when no corpus/ exists."""
    old = Path(root) / (DB + ".corpus-old")
    if old.exists() and not (Path(root) / FOLDER).exists():
        os.rename(old, Path(root) / FOLDER)


def changed(root=ROOT):
    """True when the working file holds anything its generation does not."""
    known = state(root).get("fingerprint")
    return known is None or fingerprint(Path(root) / DB) != known


def open_corpus(root=ROOT, discard=False):
    """Make the working file match this checkout. True when it was rewritten."""
    root = Path(root)
    restore_parts(root)
    if not discard and _is_open(root):
        keep(root)
        return False
    with locked(root):
        # Another process may have opened it, and added rows, while this one waited.
        if not discard and _is_open(root):
            return False
        return _open(root, discard)


def _is_open(root):
    db, folder = root / DB, private(root)
    if not db.exists() or state(root).get("generation") != generation(root):
        return False
    if folder and (rebasing(folder) or (folder / "MERGE_HEAD").exists()) and (
            folder / KEPT).exists() and not os.path.samefile(folder / KEPT, db):
        raise CorpusError("a merge or rebase put another branch's %s here; finish it with `python "
                          "scripts/corpus_commit.py resolve`, or abort it" % DB)
    return True


def _open(root, discard):
    db, current = root / DB, generation(root)
    if not discard:
        kept = left_behind(root)
        if kept and state(root)["generation"] == current:
            shutil.copyfile(kept, db)
            record(root, state(root)["fingerprint"], current)
            print("%s: brought back unsaved rows that a Git checkout had replaced" % DB,
                  file=sys.stderr)
            return True
        if kept:
            raise CorpusError(
                "a Git checkout replaced %s while it held unsaved rows. They are in %s. Go back to "
                "the commit they were made on and run any command there to have them again, or drop "
                "them with `python scripts/corpus_commit.py open --discard`" % (DB, kept))
        if db.exists():
            manifest = parse((root / MANIFEST).read_bytes())[0]
            if digest_file(db) == manifest["snapshot_sha256"]:
                record(root, fingerprint(db), current)
                return False
            if changed(root):
                with tempfile.TemporaryDirectory(prefix="corpus-open-") as tmp:
                    write(tmp + "/db", stored(root))
                    if fingerprint(tmp + "/db") == fingerprint(db):
                        record(root, fingerprint(db), current)
                        return False
                raise CorpusError(
                    "%s holds rows that are not in this checkout's corpus. Go back to the commit "
                    "they were made on and pack them there, or drop them with "
                    "`python scripts/corpus_commit.py open --discard`" % DB)
        elif os.path.exists(str(db) + "-wal") and os.path.getsize(str(db) + "-wal"):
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
