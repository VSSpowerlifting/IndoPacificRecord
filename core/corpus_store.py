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
commit from before 24 December 2026, which tracks that name. Git always makes a
new file and a program writes into the one that is there, so the file's inode
says whose it is. A second hard link, in Git's folder, keeps the rows of a file
that was replaced or deleted. A file of unknown origin is never used, and never
overwritten unless a commit holds it.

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
import subprocess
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
# How many earlier generations a manifest names, so that a check needs no history.
LINEAGE = 64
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
        parts, lineage = manifest.pop("parts"), manifest.pop("lineage")
        validate_manifest(manifest)
        if lineage[:1] != ([manifest["parent"]] if manifest["parent"] else []):
            raise ValueError("lineage")
    except (ValueError, KeyError, AttributeError, TypeError) as exc:
        raise CorpusError("%s is unreadable (%s)" % (MANIFEST, exc)) from None
    size = manifest["snapshot_bytes"]
    if (type(parts) is not list or len(parts) != -(-size // PART)
            or not all(type(p) is str and re.fullmatch("[0-9a-f]{64}", p) for p in parts)):
        raise CorpusError("%s does not list one digest for each part" % MANIFEST)
    return manifest, parts


def generations(content):
    """The generation a manifest names, then those it was made from, newest first."""
    return [parse(content)[0]["generation"], *json.loads(content)["lineage"]]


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


def split(database, *, run_id, stage, lineage=()):
    """{path: bytes} for a database made from `lineage[0]`, with the manifest last."""
    with tempfile.TemporaryDirectory(prefix="corpus-split-") as tmp:
        closed = Path(tmp, "db")
        snapshot(database, closed)
        content = closed.read_bytes()
        manifest = manifest_for_backup(closed, run_id=run_id, stage=stage,
                                       parent=lineage[0] if lineage else None)
    files = {part_name(n): content[at:at + PART]
             for n, at in enumerate(range(0, len(content), PART))}
    manifest["parts"] = [hashlib.sha256(piece).hexdigest() for piece in files.values()]
    manifest["lineage"] = list(lineage[:LINEAGE])
    files[MANIFEST] = (json.dumps(manifest, indent=1, sort_keys=True) + "\n").encode()
    return files


def snapshot(source, target):
    """A complete closed copy of what is committed, also while others write.

    The open read transaction rolls back what a killed writer left, and keeps
    the pages it can see from changing. The log is copied first, because closing
    the copied file ends SQLite's lock on it.
    """
    wal = Path(str(source) + "-wal")
    with tempfile.TemporaryDirectory(prefix="corpus-copy-") as tmp:
        try:
            if not Path(source).exists():
                raise sqlite3.OperationalError("no such file")
            with closing(sqlite3.connect(str(source), isolation_level=None)) as held:
                held.execute("BEGIN")
                held.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
                if wal.exists():
                    shutil.copyfile(wal, tmp + "/db-wal")
                shutil.copyfile(source, tmp + "/db")
            with closing(sqlite3.connect(tmp + "/db")) as con:
                con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                con.execute("PRAGMA journal_mode=DELETE")
        except sqlite3.Error as exc:
            raise CorpusError("%s cannot be read as a database (%s)" % (source, exc)) from None
        shutil.move(tmp + "/db", target)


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


def _manifest(root):
    try:
        return parse((Path(root) / MANIFEST).read_bytes())[0]
    except OSError:
        raise CorpusError("%s is missing: `git checkout -- corpus` brings it back" % MANIFEST) from None


def generation(root=ROOT):
    return _manifest(root)["generation"]


def private(root):
    """This checkout's own Git folder, or None outside a repository."""
    git = Path(root) / ".git"
    try:
        if git.is_file():
            git = Path(root) / git.read_text().split("gitdir:", 1)[1].strip()
    except (OSError, IndexError):
        return None
    return git if git.is_dir() else None


def _state_path(root):
    # In Git's folder where there is one, so `git clean` cannot remove it.
    return (private(root) or Path(root)) / STATE


def state(root=ROOT):
    """The working file as this code left it: which file, made from which
    generation, and what it held then."""
    try:
        return json.loads(_state_path(root).read_text())
    except (OSError, ValueError):
        return {}


def _set_state(root, **values):
    path = _state_path(root)
    temporary = path.with_name("%s.%d" % (path.name, os.getpid()))
    temporary.write_text(json.dumps(values))
    os.replace(temporary, path)


def _identity(path):
    found = os.stat(path)
    return [found.st_ino, found.st_size, found.st_mtime_ns]


def _inode(path):
    """The file's inode, or None for one that is missing or empty."""
    with contextlib.suppress(OSError):
        found = os.stat(path)
        return found.st_ino if found.st_size else None


def _kept(root):
    """The second link, or None. A folder on another volume cannot have it in Git's."""
    for folder in (private(root), Path(root)):
        if folder and (folder / KEPT).exists():
            return folder / KEPT
    return None


def keep(root, source=None):
    """Point the second link at the working file, or at its coming replacement."""
    source, kept = source or Path(root) / DB, _kept(root)
    if private(root) is None or kept and os.path.samefile(kept, source):
        return
    for folder in (private(root), Path(root)):
        new = folder / ("%s.%d" % (KEPT, os.getpid()))
        try:
            os.link(source, new)
            os.replace(new, folder / KEPT)
            return
        except OSError:
            new.unlink(missing_ok=True)


def record(root, content_fingerprint, made_from):
    """Take the working file for this checkout's own."""
    db = Path(root) / DB
    keep(root)
    _set_state(root, generation=made_from, fingerprint=content_fingerprint,
               inode=_inode(db), file=_identity(db))


def replace(temporary, path):
    """os.replace() for a tool that rewrites the working file whole."""
    os.replace(temporary, path)
    root = Path(path).resolve().parent
    known = state(root)
    if Path(path).name == DB and known:
        record(root, known["fingerprint"], known["generation"])


def install(root, content, content_fingerprint, made_from):
    """Replace the working file. The state is written first and names both files,
    so that a kill at any moment is recognised and finished by the next open."""
    db = Path(root) / DB
    temporary = Path(root) / ("%s.tmp-%d" % (DB, os.getpid()))
    try:
        _write(temporary, content)
        _set_state(root, generation=made_from, fingerprint=content_fingerprint,
                   inode=_inode(temporary), before=_inode(db))
        keep(root, temporary)
        # Only now: a full disk must not cost a log that holds rows.
        for suffix in SIDECARS:
            Path(str(db) + suffix).unlink(missing_ok=True)
        os.replace(temporary, db)
    finally:
        temporary.unlink(missing_ok=True)
    record(root, content_fingerprint, made_from)


def _write(path, content):
    with open(path, "wb") as out:
        out.write(content)
        out.flush()
        os.fsync(out.fileno())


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


@contextlib.contextmanager
def locked(root):
    """One process at a time opens or packs a checkout. Not reentrant."""
    with open(Path(root) / (DB + ".lock"), "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        restore_parts(root)
        yield


def _git(root, *args):
    return subprocess.run(["git", *args], cwd=str(root), text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})


def check_not_merging(root):
    """Stop while Git waits for somebody to merge the database."""
    folder = private(root)
    if folder and any((folder / name).exists() for name in (
            "rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD")) and (
            _git(root, "ls-files", "--unmerged", "--", FOLDER, DB).stdout):
        raise CorpusError("both sides changed the database: run `python scripts/corpus_commit.py "
                          "resolve`, or abort the merge or rebase")


def _in_git(root):
    """True when a commit or the index holds these bytes, so nothing is lost with them."""
    if private(root) is None:
        return False
    blob = _git(root, "hash-object", "--no-filters", "--", str(Path(root) / DB)).stdout.strip()
    return bool(blob) and _git(root, "cat-file", "-e", blob).returncode == 0


def _rebuilt(root, kept, target):
    """The kept file as a complete database, with the log that belongs to it.

    Whatever removed the file's first name set its change time. A log written
    after that moment is another database's.
    """
    removed = os.stat(kept).st_ctime_ns
    shutil.copyfile(kept, target)
    for suffix in ("-wal", "-journal"):
        log = Path(str(Path(root) / DB) + suffix)
        if log.exists() and os.stat(log).st_mtime_ns <= removed:
            shutil.copyfile(log, str(target) + suffix)
    with closing(sqlite3.connect(str(target))) as con:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        con.execute("PRAGMA journal_mode=DELETE")
        if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("damaged")


def _replaced_rows(root):
    """The kept file, when it holds unpacked rows and is no longer the working file."""
    db, kept, known = Path(root) / DB, _kept(root), state(root)
    log = Path(str(db) + "-wal")
    logged = log.exists() and log.stat().st_size > 0
    stray = CorpusError("%s-wal holds rows of a database that was replaced or deleted. Close any "
                        "program that still uses it; `open --discard` drops them" % DB)
    if known.get("fingerprint") is None:
        if logged and _inode(db) is None:
            raise stray
        return None
    if kept and db.exists() and os.path.samefile(kept, db):
        return None
    if not kept:
        raise CorpusError("%s was replaced or deleted, and no second copy could be kept that would "
                          "show whether it held unpacked rows. `open --discard` goes on without them"
                          % DB)
    with tempfile.TemporaryDirectory(prefix="corpus-kept-") as tmp:
        try:
            _rebuilt(root, kept, tmp + "/db")
            if fingerprint(tmp + "/db") != known["fingerprint"]:
                return kept
        except (sqlite3.Error, CorpusError):
            return kept
    if logged and log.stat().st_mtime_ns > os.stat(kept).st_ctime_ns:
        raise stray
    return None


def changed(root=ROOT):
    """True when the working file holds anything its generation does not."""
    known = state(root).get("fingerprint")
    return known is None or fingerprint(Path(root) / DB) != known


def unpacked(root):
    """The file whose rows no generation holds, or None. Also during a merge."""
    db, known = Path(root) / DB, state(root)
    inode = _inode(db)
    if inode and inode == known.get("inode"):
        return db if changed(root) else None
    rows = _replaced_rows(root)
    if rows or not inode or inode == known.get("before") or _in_git(root):
        return rows
    return db


def open_corpus(root=ROOT, discard=False, recover=False):
    """Make the working file match this checkout. True when it was rewritten."""
    root = Path(root)
    check_not_merging(root)
    if not (discard or recover):
        with contextlib.suppress(OSError, CorpusError):
            if _is_open(root):
                return False
    with locked(root):
        return open_locked(root, discard, recover)


def _is_open(root):
    known = state(root)
    return (known.get("generation") == generation(root)
            and known.get("file") == _identity(root / DB))


def open_locked(root, discard=False, recover=False):
    db, manifest, known = root / DB, _manifest(root), state(root)
    current, inode = manifest["generation"], _inode(db)
    ours = inode is not None and inode == known.get("inode")
    if not discard:
        # First of all: whatever is there now, were rows lost sight of?
        kept = None if ours else _replaced_rows(root)
        if recover:
            _bring_back(root, kept, known, current)
            return True
        if kept:
            raise CorpusError(
                "%s was replaced or deleted while it held unpacked rows. They are in %s. On the "
                "commit they were made on, `python scripts/corpus_commit.py open --recover` brings "
                "them back; `open --discard` drops them" % (DB, kept))
        if ours and known["generation"] == current:
            # A program wrote to it since; it is still this checkout's.
            record(root, known["fingerprint"], current)
            return False
        if inode is not None and inode != known.get("before") and not (ours and not changed(root)):
            if _same_content(root, db, manifest):
                record(root, fingerprint(db), current)
                return False
            if ours:
                raise CorpusError(
                    "%s holds rows that are not in this checkout's corpus. Go back to the commit "
                    "they were made on and pack them there, or drop them with "
                    "`python scripts/corpus_commit.py open --discard`" % DB)
            if not _in_git(root):
                raise CorpusError(
                    "%s is not the file this checkout made, and no commit holds it. If you do not need "
                    "it, run `python scripts/corpus_commit.py open --discard`. If you do, move it "
                    "away, open the checkout's own, and copy it over that with `cp`" % DB)
    with tempfile.TemporaryDirectory(prefix="corpus-open-") as tmp:
        content = stored(root)
        _write(tmp + "/db", content)
        install(root, content, fingerprint(tmp + "/db"), current)
    return True


def _same_content(root, db, manifest):
    """True when the file holds what corpus/ does, as after a pack that was killed."""
    if digest_file(db) == manifest["snapshot_sha256"]:
        return True
    with tempfile.TemporaryDirectory(prefix="corpus-same-") as tmp:
        _write(tmp + "/db", stored(root))
        try:
            return fingerprint(db) == fingerprint(tmp + "/db")
        except CorpusError:
            return False


def _bring_back(root, kept, known, current):
    if not kept:
        raise CorpusError("nothing to recover here")
    if known["generation"] != current:
        raise CorpusError("go back to the commit those rows were made on, then recover them")
    with tempfile.TemporaryDirectory(prefix="corpus-recover-") as tmp:
        try:
            _rebuilt(root, kept, tmp + "/db")
        except sqlite3.Error as exc:
            raise CorpusError("%s is not a whole database (%s): a program was killed while it wrote. "
                              "Nothing was changed; copy that file before trying to repair it"
                              % (kept, exc)) from None
        install(root, Path(tmp, "db").read_bytes(), known["fingerprint"], current)


def size_warning(size):
    """None, or how close the corpus is to its measured limit."""
    if size > LIMIT:
        raise CorpusError("the corpus is %.0f MiB, over its %.0f MiB measured limit "
                          "(core/corpus_store.py)" % (size / PART, LIMIT / PART))
    if size > LIMIT * WARN:
        return "the corpus is %.0f MiB, %.0f%% of its measured limit" % (
            size / PART, 100 * size / LIMIT)
    return None


def ensure(path=None, required=True):
    """Before reading the working file: open it if this checkout has moved.

    `required=False` is for a caller that handles a tree with no database.
    """
    if path is not None and os.path.realpath(path) != os.path.realpath(ROOT / DB):
        return
    if (ROOT / MANIFEST).exists() or private(ROOT):
        open_corpus(ROOT)
    elif required and not (ROOT / DB).exists():
        raise CorpusError("this checkout has neither %s nor %s" % (MANIFEST, DB))


__all__ = ["CorpusError", "EvidenceContractError", "ensure", "open_corpus", "verify_snapshot"]
