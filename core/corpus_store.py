"""How the database is kept in Git: fixed-size parts and one manifest.

`pla_watch.db` is the working file every program reads and writes. Git does not
track it. Git tracks `corpus/pages/N-N-N.part`, consecutive 1 MiB slices of a
closed copy of that file, and `corpus/manifest.json`, which names the
generation, its parent and the SHA-256 of the whole and of each part. No tracked
file grows with the corpus, and a commit stores only the slices that changed.

`ensure()` makes the working file from the parts whenever a checkout has moved.
It replaces a file only when a commit holds all its rows, and only while no
other program has it open. Anything else it refuses, and `open --set-aside`
moves it out of the way. Nothing here ever deletes rows.

Git ignores the working file, so it replaces it without asking when it visits a
commit from before 24 December 2026, and `git clean -x` deletes it. A second
hard link in Git's folder keeps such a file until its rows are accounted for.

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
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

from core.evidence_snapshot import (EvidenceContractError, digest_file, manifest_for_backup,
                                    validate_manifest, verify_snapshot)

ROOT = Path(__file__).resolve().parents[1]
DB, STATE, KEPT = "pla_watch.db", "pla_watch.db.generation", "pla_watch.db.kept"
ASIDE = "pla_watch.db.aside"
FOLDER, MANIFEST = "corpus", "corpus/manifest.json"
PART = 1024 * 1024
SIDECARS = ("-wal", "-shm", "-journal")
# How many earlier generations a manifest names, so that a check needs no history.
LINEAGE = 64
# The largest corpus this path has been measured at. Not a host limit. How to
# raise it: docs/RECONCILIATION_AND_CI.md, "Size".
LIMIT = 960 * PART
# From WARN every check says so; from ALERT the Daily's alert job fails each day.
WARN, ALERT = 0.7, 0.85


class CorpusError(RuntimeError):
    """The stored corpus is incomplete, or opening it would lose local rows."""


#: Also takes back staged files, which `git checkout HEAD -- corpus` leaves.
GO_BACK = "`git restore --source=HEAD --staged --worktree corpus && git clean -fdq corpus`"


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


def read_blobs(ref, names, cwd=None):
    """{name: bytes} at a commit, in one Git process."""
    out = subprocess.run(["git", "cat-file", "--batch"], cwd=cwd, check=True, stdout=subprocess.PIPE,
                         input="".join(f"{ref}:{n}\n" for n in names).encode()).stdout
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
    out = subprocess.run(["git", "ls-tree", "-r", "--name-only", "-z", ref, "--", FOLDER + "/"],
                         cwd=cwd, check=True, text=True, stdout=subprocess.PIPE).stdout
    return [n for n in out.split("\0") if n]


def tracked(ref, cwd=None):
    """The database at any commit: the parts, or the single file before them."""
    names = stored_names(ref, cwd)
    if not names:
        return read_blobs(ref, [DB], cwd)[DB]
    blobs = read_blobs(ref, names, cwd)
    if MANIFEST not in blobs:
        raise CorpusError(f"{MANIFEST} is missing at {ref}")
    manifest = blobs.pop(MANIFEST)
    return join(manifest, blobs, blobs.__getitem__)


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
    """The file's committed content, whatever journal mode it was last opened in."""
    with tempfile.TemporaryDirectory(prefix="corpus-print-") as tmp:
        snapshot(path, tmp + "/db")
        return _print(Path(tmp, "db").read_bytes())


def sound(path):
    """False for a damaged file. Depending on its version, SQLite reports or raises."""
    try:
        with closing(sqlite3.connect(str(path))) as con:
            return con.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    except sqlite3.DatabaseError:
        return False


def has_articles(path):
    with closing(sqlite3.connect(str(path))) as con:
        return bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='articles'").fetchone())


def _print(content):
    """Opening a database in WAL mode rewrites the header's version bytes and
    change counters without changing a row; those bytes are left out."""
    content = bytearray(content)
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
        raise CorpusError("%s. %s returns to the committed corpus; rows that were never committed "
                          "stay in %s. If that changes nothing, the commit itself is incomplete: go to "
                          "the one before it and run `open --set-aside` there, then `open --from FILE`"
                          % (exc, GO_BACK, DB)) from None


def _manifest(root):
    try:
        return parse((Path(root) / MANIFEST).read_bytes())[0]
    except OSError:
        raise CorpusError("%s is missing: %s brings it back" % (MANIFEST, GO_BACK)) from None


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
    """The working file as this code left it: which file, the generation it was
    made from with the earlier ones, and what it held then."""
    try:
        return json.loads(_state_path(root).read_text())
    except (OSError, ValueError):
        return {}


def _identity(path):
    found = os.stat(path)
    return [found.st_ino, found.st_size, found.st_mtime_ns]


def _inode(path):
    """The file's inode, or None for one that is missing or empty."""
    with contextlib.suppress(OSError):
        found = os.stat(path)
        return found.st_ino if found.st_size else None


def _ours(root):
    """True when the working file is the one this code left, or a copy of it with its link."""
    db, inode, kept = Path(root) / DB, _inode(Path(root) / DB), _kept(root)
    return inode is not None and (inode == state(root).get("inode") or bool(
        kept and digest_file(kept) == digest_file(db)))


def _kept(root):
    """The second link when it is another file than the working one, or None."""
    db = Path(root) / DB
    for folder in (private(root), Path(root)):
        if folder and (folder / KEPT).exists() and not (
                db.exists() and os.path.samefile(folder / KEPT, db)):
            return folder / KEPT
    return None


def keep(root):
    """Point the second link at the working file."""
    db = Path(root) / DB
    if private(root) is None:
        return
    # A checkout on another volume cannot have the link in Git's folder.
    for folder in (private(root), Path(root)):
        new = folder / ("%s.%d" % (KEPT, os.getpid()))
        try:
            if not ((folder / KEPT).exists() and os.path.samefile(folder / KEPT, db)):
                os.link(db, new)
                os.replace(new, folder / KEPT)
            return
        except OSError:
            new.unlink(missing_ok=True)


def record(root, content_fingerprint, made_from):
    """Take the working file for this checkout's own. `made_from` is newest first."""
    db, path = Path(root) / DB, _state_path(root)
    keep(root)
    temporary = path.with_name("%s.%d" % (path.name, os.getpid()))
    temporary.write_text(json.dumps({
        "generation": made_from[0], "lineage": list(made_from[1:]),
        "fingerprint": content_fingerprint, "inode": _inode(db), "file": _identity(db)}))
    os.replace(temporary, path)


def replace(temporary, path):
    """os.replace() for a tool that rewrites the working file whole."""
    root, known = Path(path).resolve().parent, {}
    if Path(path).name == DB:
        known = state(root)
    ours = known and known.get("inode") == _inode(path)
    os.replace(temporary, path)
    if ours:
        record(root, known["fingerprint"], [known["generation"], *known["lineage"]])


@contextlib.contextmanager
def _alone(db):
    """Keep every other program from committing to a file while it is moved.

    Yields an open handle on it. Closing any handle ends this process's locks on
    the file, so nothing else may open it in the meantime.
    """
    if db is None or _inode(db) is None:
        yield None
        return
    with open(db, "rb") as handle, closing(
            sqlite3.connect(str(db), timeout=1, isolation_level=None)) as con:
        try:
            # Fails while any program has the file open in WAL mode. In the
            # other mode SQLite itself refuses a later write to a moved file.
            con.execute("PRAGMA journal_mode=DELETE")
            con.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as exc:
            raise CorpusError("another program is using %s (%s). Close it and run this again"
                              % (DB, exc)) from None
        except sqlite3.DatabaseError:
            pass    # not a database, so no program is using it as one
        yield handle


def install(root, content, content_fingerprint, made_from, seen=None):
    """Replace the working file in one step. `seen` is what it held when it was
    judged replaceable; None replaces it whatever it holds."""
    root, db = Path(root), Path(root) / DB
    for stale in root.glob(DB + ".tmp-*"):
        stale.unlink()
    temporary = root / ("%s.tmp-%d" % (DB, os.getpid()))
    try:
        try:
            _write(temporary, content)
        except OSError as exc:
            raise CorpusError("%s cannot be written here (%s). Nothing was changed"
                              % (DB, exc.strerror)) from None
        # Git may have put another file here while a program still writes to the old one.
        with _alone(_kept(root)), _alone(db) as present:
            if seen is not None and _print(present.read() if present else b"") != seen:
                raise CorpusError("another program wrote to %s meanwhile; run this again" % DB)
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
    """Replace all of corpus/ at once, so that a kill leaves the old one or the new.

    True when Git then knows every new part: `git commit -a` includes it, and
    `git stash` refuses instead of leaving it out. Nothing is staged.
    """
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
    return private(root) is not None and _git(
        root, "add", "--intent-to-add", "--ignore-removal", "--", FOLDER).returncode == 0


def restore_parts(root):
    """Undo the one moment in write_parts() when no corpus/ exists."""
    old = Path(root) / (DB + ".corpus-old")
    if old.exists() and not (Path(root) / FOLDER).exists():
        os.rename(old, Path(root) / FOLDER)


@contextlib.contextmanager
def locked(root):
    """One process at a time opens or packs a checkout. Not reentrant."""
    try:
        handle = open(Path(root) / (DB + ".lock"), "w")
    except OSError as exc:
        raise CorpusError("this folder cannot be written to, so %s cannot be made here (%s)"
                          % (DB, exc.strerror)) from None
    with handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        restore_parts(root)
        yield


def _git(root, *args):
    return subprocess.run(["git", *args], cwd=str(root), text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})


def check_not_merging(root, thorough=False):
    """Stop while Git waits for somebody to merge the database."""
    folder = private(root)
    waiting = folder and any((folder / name).exists() for name in (
        "rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD"))
    if not (waiting or thorough and folder) or not _git(
            root, "ls-files", "--unmerged", "--", FOLDER, DB).stdout:
        return
    raise CorpusError(
        "both sides changed the database: run `python scripts/corpus_commit.py resolve`, or abort the "
        "merge or rebase" if waiting else
        "a stash was applied on top of another database. Git still has the stash: go back with "
        "%s, then `git stash branch NAME` puts it where it was made, to be committed and merged" % GO_BACK)


def _commits(root, looked_for, path):
    # -m: a merge commit can be the only one that holds what `resolve` made.
    return list(dict.fromkeys(_git(root, "log", "--all", "--reflog", "-m", "--format=%H", looked_for,
                                   "--", path).stdout.split())) if private(root) else []


def commit_with(root, generation):
    """A commit whose own database is this generation, with every part of it, or None."""
    if not generation:
        return None
    # HEAD too: a part may have been added after the commit with its manifest.
    for commit in [*_commits(root, '-S"generation": "%s"' % generation, MANIFEST), "HEAD"]:
        # A commit may only have replaced or removed it, or may lack a part.
        with contextlib.suppress(CorpusError, subprocess.CalledProcessError):
            names = dict.fromkeys(stored_names(commit, root), commit)
            if _git(root, "rev-parse", "--verify", "--quiet", commit + "^3").stdout:
                # `git stash -u` keeps new files in a third parent.
                names = {**dict.fromkeys(stored_names(commit + "^3", root), commit + "^3"), **names}
            blobs = {}
            for ref in set(names.values()):
                blobs.update(read_blobs(ref, [n for n in names if names[n] == ref], root))
            manifest = blobs.pop(MANIFEST, b"")
            if parse(manifest)[0]["generation"] == generation:
                join(manifest, blobs, blobs.__getitem__)
                return commit[:10]
    return None


def _committed_file(root):
    """True for a whole file from before the change, as some commit holds it."""
    blob = _git(root, "hash-object", "--no-filters", "--", DB).stdout.strip()
    return bool(blob and _commits(root, "--find-object=" + blob, DB))


def _logs(db):
    return [log for log in (Path(str(db) + "-wal"), Path(str(db) + "-journal"))
            if log.exists() and log.stat().st_size]


def loose(root):
    """(the files whose rows no commit is known to hold, what the working file holds).

    A file is accounted for when it holds what corpus/ does, or what a generation
    did that is in a commit or that corpus/ was made from.
    """
    root = Path(root)
    db, known, kept, inode = root / DB, state(root), _kept(root), _inode(root / DB)
    made, lineage, present = known.get("generation"), [], None
    with contextlib.suppress(CorpusError, OSError):     # a stopped merge leaves a mixture
        lineage = generations((root / MANIFEST).read_bytes())
        present = _print(stored(root))
    settled = made in lineage or bool(commit_with(root, made))

    def holds(path):
        try:
            return fingerprint(path)
        except CorpusError:
            return None

    def accounted(held):
        return held is not None and (held == present or settled and held == known.get("fingerprint"))
    found, seen = [], None
    if inode and (_ours(root) or not _logs(db)):
        seen = holds(db)
        if not accounted(seen) and not _committed_file(root):
            found.append(db)
    elif inode or _logs(db):
        # The log is of the file that was here before. Opening this one would mix them.
        found += [db] if inode else _logs(db)
    if kept and not accounted(holds(kept)):
        found.append(kept)
    if known and not kept and inode is None and not found:
        print("%s was gone and no second copy was left. Rows it held that were never packed are lost."
              % DB, file=sys.stderr)
    return found, seen


def changed(root=ROOT):
    """True when the working file holds anything its generation does not."""
    known = state(root).get("fingerprint")
    return known is None or fingerprint(Path(root) / DB) != known


def open_corpus(root=ROOT, set_aside=False):
    """Make the working file match this checkout. True when it was rewritten."""
    root = Path(root)
    check_not_merging(root)
    if not set_aside:
        with contextlib.suppress(OSError, CorpusError):
            if _is_open(root):
                return False
    with locked(root):
        return open_locked(root, set_aside)


def _is_open(root):
    known = state(root)
    return (known.get("generation") == generation(root)
            and known.get("file") == _identity(root / DB))


def open_locked(root, set_aside=False):
    check_not_merging(root, thorough=True)
    db, known = root / DB, state(root)
    _manifest(root)     # says how to repair a missing one
    made_from = generations((root / MANIFEST).read_bytes())
    if known.get("generation") == made_from[0] and not set_aside and _ours(root):
        # A program wrote to it since; it is still this checkout's.
        record(root, known["fingerprint"], made_from)
        return False
    content = stored(root)
    wanted = _print(content)
    found, seen = loose(root)
    if found and not set_aside:
        raise CorpusError(
            "%s may hold rows that no commit holds, so nothing was changed. If they were made on another "
            "commit, go back to it and run `pack`. Otherwise `python scripts/corpus_commit.py open "
            "--set-aside` moves them away, opens this checkout's database and says how to get them back"
            % " and ".join(map(str, found)))
    if found:
        _set_aside(root, found)
        seen = seen if _inode(db) else None
    if seen == wanted:
        record(root, wanted, made_from)
        return False
    install(root, content, wanted, made_from, seen)
    return True


def _set_aside(root, found):
    """Move files into a new folder, with a log beside the one it belongs to."""
    db, known, kept, ours = root / DB, state(root), _kept(root), _ours(root)
    folder = (private(root) or root) / ASIDE / time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    while folder.exists():
        folder = folder.with_name(folder.name + "x")
    with _alone(kept), _alone(db) if ours or not _logs(db) else contextlib.nullcontext():
        logs = _logs(db)
        files = [(name, path) for name, path in (("replaced", kept), ("present", db))
                 if path and _inode(path) and (logs or path in found)]
        # Only the log of a file this code left is known to belong to it. Beside
        # another file it would mix in rows, or damage it.
        beside = files[0][0] if ours and len(files) == 1 else "log"
        for log in logs:
            (folder / beside).mkdir(parents=True, exist_ok=True)
            shutil.copyfile(log, folder / beside / log.name)
        for name, path in files:
            (folder / name).mkdir(parents=True, exist_ok=True)
            if known and (ours or name == "replaced"):
                (folder / name / "made-from.json").write_text(json.dumps(
                    [known["generation"], *known["lineage"]]))
            shutil.move(str(path), str(folder / name / DB))
        for suffix in SIDECARS:
            Path(str(db) + suffix).unlink(missing_ok=True)
    for name, _ in files:
        print("Moved to %s" % (folder / name / DB))
    if files:
        print("To work on with it: `python scripts/corpus_commit.py open --from FILE`.")
    if logs and beside == "log":
        print("%s holds rows a program wrote last, to such a file or to one Git has since removed. "
              "`open --from FILE` leaves them out. To include them, first copy the log beside FILE, "
              "and compare the rows it then prints: a log of another file mixes in that file's rows."
              % (folder / beside))
    print("Delete %s when nothing in it is needed." % folder)


def take(root, source):
    """Make a database file the working file, on the corpus it was made from."""
    root, source = Path(root), Path(source)
    check_not_merging(root)
    with locked(root):
        made_from = generations((root / MANIFEST).read_bytes())
        origin = source.parent / "made-from.json"
        if origin.exists():
            earlier = json.loads(origin.read_text())
            if made_from[0] not in earlier:
                commit = next(filter(None, (commit_with(root, g) for g in earlier)), None)
                raise CorpusError("%s was made from another database%s. Go back to it, take the file "
                                  "there, commit, and merge" % (source, ", which is in commit " + commit
                                                                if commit else ""))
        found, seen = loose(root)
        if found:
            raise CorpusError("%s may hold rows that no commit holds. Run `open --set-aside` first"
                              % " and ".join(map(str, found)))
        with tempfile.TemporaryDirectory(prefix="corpus-take-") as tmp:
            # SQLite writes a log into its file when it closes it, so only a copy is opened.
            pair = [source, *_logs(source)]
            try:
                before = [_identity(path) for path in pair]
                for path in pair:
                    shutil.copyfile(path, tmp + "/from" + path.name[len(source.name):])
                if before != [_identity(path) for path in pair]:
                    raise CorpusError("another program is writing to %s. Close it and run this again"
                                      % source)
            except OSError as exc:
                raise CorpusError("%s cannot be read (%s)" % (source, exc.strerror)) from None
            whole = False
            with contextlib.suppress(CorpusError):
                snapshot(tmp + "/from", tmp + "/db")
                whole = sound(tmp + "/db") and has_articles(tmp + "/db")
            if not whole:
                raise CorpusError("%s is not a whole database%s. Nothing was changed" % (
                    source, " together with the log beside it, which may be another file's: move the "
                    "log away and try again" if _logs(source) else ""))
            install(root, Path(tmp, "db").read_bytes(), _print(stored(root)), made_from, seen)


def size_warning(size):
    """None, or how close the corpus is to its measured limit."""
    if size > LIMIT:
        raise CorpusError("the corpus is %.0f MiB, over its %.0f MiB measured limit "
                          "(core/corpus_store.py)" % (size / PART, LIMIT / PART))
    if size > LIMIT * WARN:
        return ("the corpus is %.0f MiB, %.0f%% of its measured limit. Above it no Daily can be saved. "
                "To raise it: docs/RECONCILIATION_AND_CI.md, Size" % (size / PART, 100 * size / LIMIT))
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
