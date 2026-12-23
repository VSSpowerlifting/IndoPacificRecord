"""
The database is stored whole, never goes back by accident, and no run is lost.

Real Git repositories and the production schema, in temporary folders. No
network, no model, no production file.
"""

from __future__ import annotations

import contextlib
import io
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import corpus_store as store
from processing.metadata import compute_content_hash
from scripts import corpus_commit as cc
from tests.test_reconcile import add_article, add_run, build_legacy_db, migrate
from tests.test_reconcile_daily_rows import insert, machine, mindef

REPO_ROOT = Path(__file__).resolve().parents[1]
_SEED = {}


def _seed():
    """One migrated database per test process; building it is the slow part."""
    if "path" not in _SEED:
        _SEED["dir"] = tempfile.TemporaryDirectory()
        path = Path(_SEED["dir"].name) / "seed.db"
        build_legacy_db(path)
        migrate(path)
        add_run(path, 60)
        add_article(path, 7000, 60, "published")
        execute(path, "UPDATE articles SET passed_relevance=1, analyzed_at='x', "
                      "processing_attempts=NULL WHERE id=7000")
        _SEED["path"] = path
    return _SEED["path"]


def execute(path, sql, *args):
    with contextlib.closing(sqlite3.connect(str(path))) as con:
        rows = con.execute(sql, args).fetchall()
        con.commit()
        con.execute("PRAGMA journal_mode=DELETE")
        return rows


class Repo:
    def __init__(self, tmp):
        self.tmp, self.work, self.other = tmp, tmp / "work", tmp / "other"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(tmp / "origin.git")], check=True)
        self.clone(self.work)
        for name in (".gitignore", ".gitattributes"):
            shutil.copyfile(REPO_ROOT / name, self.work / name)
        (self.work / "corpus/pages").mkdir(parents=True)
        for name, content in store.split(_seed(), run_id="seed", stage="collected", parent=None).items():
            (self.work / name).write_bytes(content)
        store.open_corpus(self.work)
        (self.work / "output").mkdir()
        (self.work / "output/index.html").write_text("baseline render")
        self.git("add", "-A")
        self.git("commit", "-qm", "seed")
        self.git("push", "-q", "origin", "HEAD:main")
        self.git("fetch", "-q")

    def clone(self, path):
        subprocess.run(["git", "clone", "-q", str(self.tmp / "origin.git"), str(path)],
                       check=True, stderr=subprocess.DEVNULL)
        for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"),
                           ("commit.gpgsign", "false")):
            self.git("config", key, value, at=path)

    def git(self, *args, at=None):
        return subprocess.run(["git", *args], cwd=str(at or self.work), check=True, text=True,
                              stdout=subprocess.PIPE).stdout.strip()

    def subjects(self, ref="origin/main"):
        self.git("fetch", "-q")
        return self.git("log", "--format=%s", ref).splitlines()

    def collect(self, tag, article_id=7001, run_id=61, at=None):
        db = (at or self.work) / "pla_watch.db"
        add_run(db, run_id)
        add_article(db, article_id, run_id, tag)
        execute(db, "UPDATE articles SET passed_relevance=1 WHERE id=?", article_id)

    def overtake(self, sql=None, push=True):
        """Another writer publishes first: a colliding article, or `sql`."""
        if not self.other.exists():
            self.clone(self.other)
        self.git("pull", "-q", "origin", "main", at=self.other)
        store.open_corpus(self.other)
        if sql:
            execute(self.other / "pla_watch.db", sql)
        else:
            self.collect("other", at=self.other)
        self.commit("other writer", at=self.other)
        if push:
            self.git("push", "-q", "origin", "HEAD:main", at=self.other)

    def commit(self, message, at=None, allow=()):
        at = at or self.work
        with contextlib.redirect_stdout(io.StringIO()):
            cc.pack(at, "test", allow=allow)
        self.git("add", "-A", at=at)
        self.git("commit", "-qm", message, at=at)

    def published(self, ref="origin/main"):
        """{article tag: id} at a ref, read from Git."""
        self.git("fetch", "-q")
        path = self.tmp / "read.db"
        cc.export(ref, path, self.work)
        return {url.rsplit("/", 1)[1][:-5]: i for i, url in
                execute(path, "SELECT id, url FROM articles WHERE id>=7000")}


def corpus_repo(case):
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    return Repo(Path(tmp.name))


class Persist(unittest.TestCase):
    def setUp(self):
        self.repo = corpus_repo(self)
        self.saved = self.repo.tmp / "corpus"

    def save(self):
        cc.save(self.saved, self.repo.work)

    def persist(self):
        return cc.persist(self.saved, "9-1", "Persist collection", self.repo.work)

    def test_both_writers_are_kept_when_main_moved(self):
        self.repo.collect("day")
        self.save()
        self.repo.overtake()
        self.assertEqual(self.persist(), 0)
        self.assertEqual(self.repo.published(), {"published": 7000, "other": 7001, "day": 7002})

    def test_an_unfinished_rebase_does_not_stop_it(self):
        self.repo.collect("day")
        self.save()
        self.repo.overtake()
        self.repo.commit("Daily update")
        self.repo.git("fetch", "-q")
        subprocess.run(["git", "rebase", "origin/main"], cwd=str(self.repo.work),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.assertTrue((self.repo.work / ".git/rebase-merge").is_dir())
        self.assertEqual(self.persist(), 0)
        self.assertIn("day", self.repo.published())

    def test_rows_still_in_the_write_ahead_log_are_kept(self):
        con = sqlite3.connect(str(self.repo.work / "pla_watch.db"))
        self.addCleanup(con.close)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("UPDATE articles SET summary_english='late' WHERE id=7000")
        con.commit()
        self.save()
        self.assertEqual(execute(self.saved / "run.db", "SELECT summary_english FROM articles "
                                                        "WHERE id=7000"), [("late",)])

    def test_a_run_already_on_main_is_not_added_twice(self):
        """The push succeeded and only its reply was lost."""
        self.repo.collect("day")
        self.save()
        self.repo.commit("Daily update\n\nDaily-Run: 9-1")
        self.repo.git("push", "-q", "origin", "HEAD:main")
        self.assertEqual(self.persist(), 0)
        self.assertEqual(self.repo.subjects(), ["Daily update", "seed"])

    def test_a_refused_run_is_kept_on_its_own_branch(self):
        execute(self.repo.work / "pla_watch.db", "UPDATE articles SET text_original='altered' WHERE id=7000")
        self.repo.collect("day")
        self.save()
        self.assertEqual(self.persist(), 1)
        self.assertEqual(self.repo.subjects(), ["seed"])
        self.assertIn("day", self.repo.published("origin/salvage/9-1"))

    def test_a_push_that_keeps_losing_is_kept_on_its_own_branch(self):
        self.repo.collect("day")
        self.save()
        real = cc.git

        def main_never_accepts(*args, **kwargs):
            if args[0] == "push" and args[-1].endswith("refs/heads/main"):
                return subprocess.CompletedProcess(args, 1, "", "rejected")
            return real(*args, **kwargs)
        with mock.patch.object(cc, "git", main_never_accepts):
            self.assertEqual(self.persist(), 1)
        self.assertIn("day", self.repo.published("origin/salvage/9-1"))


    def test_a_fetch_that_fails_once_is_tried_again(self):
        self.repo.collect("day")
        self.save()
        real, calls = cc._tip, []

        def once(*args):
            calls.append(args)
            if len(calls) == 1:
                raise subprocess.CalledProcessError(128, "git fetch")
            return real(*args)
        with mock.patch.object(cc, "_tip", once), mock.patch.object(cc.time, "sleep"):
            self.assertEqual(self.persist(), 0)
        self.assertIn("day", self.repo.published())


class Land(unittest.TestCase):
    """The Daily's ordinary commit, on whatever main has become."""

    def setUp(self):
        self.repo = corpus_repo(self)
        self.saved = self.repo.tmp / "corpus"
        self.db = self.repo.work / "pla_watch.db"

    def land(self):
        return cc.land(self.saved, "9-1", self.repo.work)

    def test_it_starts_from_the_newest_main_every_time(self):
        self.repo.collect("day")
        (self.repo.work / "output/index.html").write_text("stale render")
        state = self.repo.work / ".github/state"
        cc.save(self.saved, self.repo.work)
        self.repo.overtake()
        self.assertEqual(self.land(), 0)
        self.assertEqual((self.repo.work / "output/index.html").read_text(), "baseline render")
        self.repo.overtake("UPDATE articles SET summary_english='later' WHERE id=7000")
        self.assertEqual(self.land(), 0)
        self.repo.git("add", "-A")
        self.repo.git("commit", "-qm", "Daily update")
        self.repo.git("push", "-q", "origin", "HEAD:main")
        self.assertEqual(self.repo.published(), {"published": 7000, "other": 7001, "day": 7002})
        self.assertEqual(execute(self.db, "SELECT summary_english FROM articles WHERE id=7000"),
                         [("later",)])
        self.assertFalse(state.exists())

    def test_a_run_that_changed_no_row_ends_clean(self):
        cc.save(self.saved, self.repo.work)
        self.assertEqual(self.land(), 0)
        self.assertFalse(store.changed(self.repo.work))
        self.assertEqual(self.repo.git("status", "--porcelain"), "")

    def test_a_correction_main_overrode_is_named_and_the_rest_lands(self):
        execute(self.db, "UPDATE articles SET summary_english='mine' WHERE id=7000")
        self.repo.collect("day")
        cc.save(self.saved, self.repo.work)
        self.repo.overtake("UPDATE articles SET summary_english='main' WHERE id=7000")
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            self.assertEqual(self.land(), 0)
        self.assertIn("::warning title=Main's version kept::1: article 7000", said.getvalue())
        self.assertEqual(len(execute(self.db, "SELECT 1 FROM articles WHERE id=7001")), 1)

    def test_a_run_from_before_a_migration_still_lands(self):
        self.repo.collect("day")
        insert(self.db, "source_run_results", scrape_run_id=61, source_slug="pla_daily", status="ok")
        cc.save(self.saved, self.repo.work)
        self.repo.overtake("ALTER TABLE source_run_results ADD COLUMN later INTEGER")
        self.assertEqual(self.land(), 0)
        self.assertEqual(execute(self.db, "SELECT source_slug, later FROM source_run_results"),
                         [("pla_daily", None)])

    def test_a_run_already_on_main_is_reported(self):
        self.repo.collect("day")
        cc.save(self.saved, self.repo.work)
        self.repo.commit("Daily update\n\nDaily-Run: 9-1")
        self.repo.git("push", "-q", "origin", "HEAD:main")
        self.assertEqual(self.land(), cc.LANDED)

    def test_rows_main_gave_up_since_the_run_began_are_not_brought_back(self):
        self.repo.overtake()
        self.repo.git("pull", "-q", "origin", "main")
        store.open_corpus(self.repo.work)
        self.repo.collect("day", article_id=7002, run_id=62)
        cc.save(self.saved, self.repo.work)
        cc.restore("HEAD~1", exact=True, decision="test", root=self.repo.other)
        self.repo.git("add", "-A", at=self.repo.other)
        self.repo.git("commit", "-qm", "restore", at=self.repo.other)
        self.repo.git("push", "-q", "origin", "HEAD:main", at=self.repo.other)
        with self.assertRaisesRegex(cc.CorpusError, "no longer holds"):
            self.land()


class Stored(unittest.TestCase):
    """What Git holds, and what a checkout makes of it."""

    def setUp(self):
        self.repo = corpus_repo(self)
        self.root, self.db = self.repo.work, self.repo.work / "pla_watch.db"

    def test_a_round_trip_returns_the_same_bytes_in_small_parts(self):
        self.repo.collect("day")
        self.repo.commit("day")
        before = self.db.read_bytes()
        self.db.unlink()
        store.open_corpus(self.root)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual(self.repo.git("ls-files", "pla_watch.db*"), "")
        self.assertLessEqual(max(p.stat().st_size for p in (self.root / "corpus/pages").iterdir()),
                             store.PART)

    def test_git_can_tell_every_part_name_from_the_others(self):
        """Git's pack_name_hash; a shared value makes a push resend whole parts."""
        def name_hash(name):
            value = 0
            for byte in name.encode():
                value = ((value >> 2) + (byte << 24)) & 0xFFFFFFFF
            return value
        names = [store.part_name(n) for n in range(store.LIMIT // store.PART)]
        self.assertEqual(names, sorted(set(names)))
        self.assertEqual(len({name_hash(n) for n in names}), len(names))
        self.assertLess(len({name_hash("corpus/pages/%05d.part" % n) for n in range(512)}), 512)

    def test_reading_or_switching_journal_mode_is_not_a_change(self):
        with contextlib.closing(sqlite3.connect(str(self.db))) as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("SELECT * FROM articles").fetchall()
        self.assertFalse(store.changed(self.root))
        self.assertFalse(cc.pack(self.root, "test"))
        self.assertEqual(self.repo.git("status", "--porcelain"), "")
        execute(self.db, "UPDATE articles SET summary_english='x' WHERE id=7000")
        self.assertTrue(store.changed(self.root))

    def test_another_commit_is_opened_and_unsaved_rows_are_never_replaced(self):
        self.repo.overtake()
        self.repo.git("pull", "-q", "origin", "main")
        self.assertTrue(store.open_corpus(self.root))
        self.assertEqual(execute(self.db, "SELECT COUNT(*) FROM articles WHERE id=7001"), [(1,)])
        self.repo.collect("mine", 7002, 62)
        self.repo.git("checkout", "-q", "HEAD~1")
        with self.assertRaisesRegex(store.CorpusError, "not in this checkout's corpus"):
            store.open_corpus(self.root)
        with self.assertRaisesRegex(store.CorpusError, "not made from this checkout"):
            cc.pack(self.root, "test")
        self.assertEqual(execute(self.db, "SELECT COUNT(*) FROM articles WHERE id=7002"), [(1,)])
        self.assertTrue(store.open_corpus(self.root, discard=True))

    def test_every_kind_of_damage_is_named_and_leaves_no_database(self):
        part, manifest = self.root / store.part_name(0), self.root / store.MANIFEST
        whole = part.read_bytes()

        def flip():
            part.write_bytes(whole[:5000] + bytes([whole[5000] ^ 1]) + whole[5001:])
        for name, damage in (
                ("flipped", flip),
                ("truncated", lambda: part.write_bytes(whole[:-1])),
                ("empty", lambda: part.write_bytes(b"")),
                ("deleted", part.unlink),
                ("extra", lambda: (part.parent / "0-9-9.part").write_bytes(b"x")),
                ("conflict", lambda: manifest.write_text("<<<<<<< HEAD\n" + manifest.read_text())),
                ("no manifest digest", lambda: manifest.write_text("{}"))):
            with self.subTest(name):
                self.repo.git("checkout", "-q", "--", "corpus")
                self.repo.git("clean", "-fdq", "corpus")
                self.db.unlink(missing_ok=True)
                damage()
                with self.assertRaisesRegex(store.CorpusError, "corpus/"):
                    store.open_corpus(self.root)
                self.assertFalse(self.db.exists())

    def test_text_changed_with_every_storage_digest_redone_is_still_caught(self):
        title, text = "\u6807\u9898", "\u6b63\u6587"
        execute(self.db, "UPDATE articles SET title_original=?, text_original=?, content_hash=?",
                title, text, compute_content_hash(title, text))
        self.assertEqual(self.pack_and_verify(), 0)
        execute(self.db, "UPDATE articles SET text_original='altered' WHERE id=7000")
        self.assertEqual(self.pack_and_verify(), 1)

    def pack_and_verify(self):
        for name, content in store.split(self.db, run_id="t", stage="collected", parent=None).items():
            (self.root / name).write_bytes(content)
        run = subprocess.run([sys.executable, str(REPO_ROOT / "scripts/corpus_commit.py"), "verify"],
                             cwd=str(self.root), text=True, capture_output=True)
        self.assertEqual("does not match their own hash: 7000" in run.stdout, bool(run.returncode),
                         run.stdout + run.stderr)
        return run.returncode

    def test_a_killed_pack_leaves_a_whole_corpus_and_every_row(self):
        """At each of the two moments the folder is moved, in a real process."""
        self.repo.collect("day")
        for step in (1, 2):
            with self.subTest(step):
                killed = subprocess.run([sys.executable, "-c", (
                    "import os, sys; sys.path.insert(0, %r)\n"
                    "from scripts import corpus_commit as cc\n"
                    "real, seen = os.rename, []\n"
                    "def rename(a, b):\n"
                    "    if 'pla_watch.db.corpus-' in str(a) + str(b):\n"
                    "        seen.append(a)\n"
                    "        if len(seen) == %d: os._exit(9)\n"
                    "    real(a, b)\n"
                    "os.rename = rename\n"
                    "cc.pack('.', 'test')\n") % (str(REPO_ROOT), step)],
                    cwd=str(self.root), capture_output=True, text=True)
                self.assertEqual(killed.returncode, 9, killed.stderr)
                self.assertEqual((self.root / "corpus").exists(), step == 1)
                self.assertFalse(store.open_corpus(self.root))
                store.stored(self.root)
        self.repo.commit("day")
        self.assertEqual(self.repo.published("HEAD"), {"published": 7000, "day": 7001})

    def test_a_dropped_transaction_is_not_packed(self):
        """A writer killed before it committed leaves a hot rollback journal."""
        subprocess.run([sys.executable, "-c", (
            "import os, sqlite3\n"
            "con = sqlite3.connect('pla_watch.db', isolation_level=None)\n"
            "con.execute('PRAGMA cache_size=1')\n"
            "con.execute('BEGIN')\n"
            "con.execute(\"UPDATE articles SET summary_english='half' || hex(zeroblob(20000))\")\n"
            "con.execute(\"CREATE TABLE filler AS SELECT hex(zeroblob(3000000)) AS x\")\n"
            "os._exit(9)\n")], cwd=str(self.root))
        self.assertTrue((self.root / "pla_watch.db-journal").exists())
        self.assertFalse(cc.pack(self.root, "test"))

    def test_rows_another_program_adds_while_packing_stay_unpacked(self):
        self.repo.collect("day")
        real = cc.files_for

        def meanwhile(*args, **kwargs):
            self.repo.collect("late", 7002, 62)
            return real(*args, **kwargs)
        with mock.patch.object(cc, "files_for", meanwhile), contextlib.redirect_stdout(io.StringIO()):
            cc.pack(self.root, "test")
        self.assertTrue(store.changed(self.root))
        self.repo.commit("both")
        self.assertEqual(self.repo.published("HEAD"), {"published": 7000, "day": 7001, "late": 7002})

    def test_compacting_the_file_is_not_a_change(self):
        execute(self.db, "VACUUM")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(cc.pack(self.root, "test"))
        self.assertFalse(store.changed(self.root))

    def test_a_desktop_file_among_the_parts_is_ignored(self):
        (self.root / "corpus/pages/.DS_Store").write_bytes(b"x")
        store.stored(self.root)

    def test_unsaved_rows_survive_a_visit_to_a_commit_from_before(self):
        """Git ignores the working file, so it overwrites it without a word."""
        repo = self.repo
        now = repo.git("rev-parse", "HEAD")
        repo.git("checkout", "-q", "--orphan", "before")
        repo.git("rm", "-rq", "--cached", ".")
        repo.git("add", "-f", "pla_watch.db")
        repo.git("commit", "-qm", "old form")
        old = repo.git("rev-parse", "HEAD")
        repo.git("checkout", "-qf", now)
        store.open_corpus(self.root)
        repo.collect("unsaved")
        repo.git("checkout", "-qf", old)
        self.assertEqual(execute(self.db, "SELECT COUNT(*) FROM articles WHERE id=7001"), [(0,)])
        repo.git("checkout", "-qf", now)
        with contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertTrue(store.open_corpus(self.root))
        self.assertIn("brought back", said.getvalue())
        self.assertEqual(execute(self.db, "SELECT COUNT(*) FROM articles WHERE id=7001"), [(1,)])
        self.assertTrue(store.changed(self.root))

    def test_the_size_limit_warns_first_then_refuses(self):
        self.assertIsNone(store.size_warning(store.LIMIT // 2))
        self.assertIn("80%", store.size_warning(int(store.LIMIT * 0.8)))
        with self.assertRaises(store.CorpusError):
            store.size_warning(store.LIMIT + 1)

    def test_a_stopped_rebase_or_merge_keeps_both_sides(self):
        for command in ("rebase", "merge"):
            with self.subTest(command):
                repo = corpus_repo(self)
                repo.collect("mine")
                repo.commit("mine")
                repo.overtake()
                repo.git("fetch", "-q")
                stopped = subprocess.run(["git", command, "origin/main"], cwd=str(repo.work),
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.assertNotEqual(stopped.returncode, 0)
                with contextlib.redirect_stdout(io.StringIO()):
                    cc.resolve(repo.work)
                if command == "rebase":
                    subprocess.run(["git", "-c", "core.editor=true", "rebase", "--continue"],
                                   cwd=str(repo.work), check=True, stdout=subprocess.DEVNULL)
                else:
                    repo.git("commit", "-qm", "merge")
                self.assertEqual(repo.published("HEAD"), {"published": 7000, "other": 7001, "mine": 7002})
                self.assertFalse(store.open_corpus(repo.work))

    def stop(self, command, mine=None, theirs=None):
        """A repository where `command` stopped on two different databases."""
        repo = corpus_repo(self)
        if mine:
            execute(repo.work / "pla_watch.db", mine)
        else:
            repo.collect("mine")
        repo.commit("mine")
        repo.overtake(theirs)
        repo.git("fetch", "-q")
        subprocess.run(["git", command, "origin/main"], cwd=str(repo.work),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return repo

    def test_a_merge_after_a_finished_rebase_uses_the_merge(self):
        """Git leaves REBASE_HEAD behind, naming a commit long since rebased."""
        repo = self.stop("rebase")
        with contextlib.redirect_stdout(io.StringIO()):
            cc.resolve(repo.work)
        subprocess.run(["git", "-c", "core.editor=true", "rebase", "--continue"],
                       cwd=str(repo.work), check=True, stdout=subprocess.DEVNULL)
        repo.git("update-ref", "--no-deref", "REBASE_HEAD", "HEAD")
        repo.collect("second", 7003, 63)
        repo.commit("second")
        self.assertRaisesRegex(cc.CorpusError, "no rebase or merge", cc.resolve, repo.work)
        repo.overtake("UPDATE articles SET summary_english='later' WHERE id=7000")
        repo.git("fetch", "-q")
        subprocess.run(["git", "merge", "origin/main"], cwd=str(repo.work),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with contextlib.redirect_stdout(io.StringIO()):
            cc.resolve(repo.work)
        repo.git("commit", "-qm", "merge")
        self.assertEqual(repo.published("HEAD"),
                         {"published": 7000, "other": 7001, "mine": 7002, "second": 7003})

    def test_a_value_both_sides_changed_needs_a_person(self):
        change = "UPDATE articles SET summary_english='%s' WHERE id=7000"
        repo = self.stop("merge", change % "mine", change % "main")
        with self.assertRaisesRegex(cc.CorpusError, "article 7000: summary_english.*--keep-main"):
            cc.resolve(repo.work)
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            cc.resolve(repo.work, keep_main=True)
        self.assertIn("Main's version kept::1: article 7000", said.getvalue())
        self.assertEqual(execute(repo.work / "pla_watch.db", "SELECT summary_english FROM articles "
                                                             "WHERE id=7000"), [("main",)])

    def test_an_aborted_merge_leaves_the_branch_and_its_database(self):
        repo = self.stop("merge")
        with contextlib.redirect_stdout(io.StringIO()):
            cc.resolve(repo.work)
        repo.git("merge", "--abort")
        store.open_corpus(repo.work, discard=True)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(cc.pack(repo.work))
        self.assertEqual(repo.published("HEAD"), {"published": 7000, "mine": 7001})

    def test_a_salvage_branch_merges_into_a_branch_with_its_own_commit(self):
        repo = corpus_repo(self)
        repo.git("checkout", "-qb", "salvage")
        repo.collect("day")
        repo.commit("salvaged")
        repo.git("checkout", "-q", "main")
        repo.overtake()
        repo.git("pull", "-q", "origin", "main")
        store.open_corpus(repo.work)
        (repo.work / "note").write_text("x")
        repo.git("add", "note")
        repo.git("commit", "-qm", "note")
        subprocess.run(["git", "merge", "salvage"], cwd=str(repo.work),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with contextlib.redirect_stdout(io.StringIO()):
            cc.resolve(repo.work)
        repo.git("commit", "-qm", "merge")
        self.assertEqual(repo.published("HEAD"), {"published": 7000, "other": 7001, "day": 7002})

    def test_a_branch_from_before_the_change_can_still_be_merged(self):
        """Its rows are in a tracked pla_watch.db, which main no longer has."""
        repo = corpus_repo(self)
        repo.git("checkout", "-q", "--orphan", "before")
        repo.git("rm", "-rq", "--cached", ".")
        shutil.rmtree(repo.work / "corpus")
        repo.git("add", "-f", "pla_watch.db", "output")
        repo.git("commit", "-qm", "old form")
        old = repo.git("rev-parse", "HEAD")
        repo.collect("branch")
        repo.git("commit", "-qam", "branch work")
        branch = repo.git("rev-parse", "HEAD")
        store.split(_seed(), run_id="seed", stage="collected", parent=None)
        (repo.work / "corpus/pages").mkdir(parents=True)
        repo.git("checkout", "-q", "-f", "-b", "after", old)
        with contextlib.redirect_stdout(io.StringIO()):
            shutil.rmtree(repo.work / "corpus", ignore_errors=True)
            (repo.work / store.STATE).unlink()
            cc.pack(repo.work, "cutover")
        repo.git("rm", "-q", "--cached", "pla_watch.db")
        repo.git("add", "-A")
        repo.git("commit", "-qm", "cutover")
        repo.collect("main")
        repo.commit("main work")
        repo.git("push", "-qf", "origin", "HEAD:main")
        repo.git("fetch", "-q")
        repo.git("checkout", "-q", "-f", branch)
        subprocess.run(["git", "merge", "origin/main"], cwd=str(repo.work),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with contextlib.redirect_stdout(io.StringIO()):
            cc.resolve(repo.work)
        repo.git("commit", "-qm", "merge")
        self.assertEqual(repo.published("HEAD"), {"published": 7000, "main": 7001, "branch": 7002})
        self.assertEqual(repo.git("ls-files", "pla_watch.db"), "")


class Check(unittest.TestCase):
    """What a pull request may do to the database."""

    def setUp(self):
        self.repo = corpus_repo(self)
        self.root, self.db = self.repo.work, self.repo.work / "pla_watch.db"

    def test_an_earlier_database_committed_again_is_refused(self):
        """Nothing is missing from it but corrections, which no row count shows."""
        execute(self.db, "UPDATE articles SET summary_english='first' WHERE id=7000")
        self.repo.commit("first")
        execute(self.db, "UPDATE articles SET summary_english='corrected' WHERE id=7000")
        self.repo.commit("correction")
        self.repo.collect("day")
        self.repo.commit("day")
        self.repo.git("checkout", "-q", "HEAD~1", "--", "corpus")
        self.repo.git("commit", "-qm", "stale")
        self.assertIn("already replaced", cc.check("HEAD~1", "HEAD", self.root)[0])
        self.repo.git("checkout", "-q", "HEAD~3", "--", "corpus")
        self.repo.git("commit", "-q", "--amend", "-m", "staler")
        self.assertIn("already replaced", cc.check("HEAD~1", "HEAD", self.root)[0])

    def test_an_accepted_loss_is_printed(self):
        execute(self.db, "UPDATE articles SET summary_english='x' WHERE id=7000")
        self.repo.commit("summary")
        execute(self.db, "UPDATE articles SET summary_english=NULL WHERE id=7000")
        with self.assertRaisesRegex(cc.CorpusError, "summary_english is now empty: 7000"):
            cc.pack(self.root, "test")
        self.repo.commit("wipe\n\nCorpus-Accept: erased:7000", allow=["erased:7000"])
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            self.assertEqual(cc.check("HEAD~1", "HEAD", self.root), [])
        self.assertIn("ACCEPTED LOSS 1 article(s) whose summary_english", said.getvalue())


class Restore(unittest.TestCase):
    def setUp(self):
        self.repo = corpus_repo(self)
        self.root, self.db = self.repo.work, self.repo.work / "pla_watch.db"
        execute(self.db, "UPDATE articles SET summary_english='good' WHERE id=7000")
        self.repo.commit("good")
        execute(self.db, "UPDATE articles SET summary_english='damaged' WHERE id=7000")
        self.repo.collect("later")
        execute(self.db, "UPDATE articles SET processing_attempts=2 WHERE id=1")
        self.repo.commit("damage and later work")

    def restore(self, **options):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cc.restore("HEAD~1", root=self.root, **options)
        return out.getvalue()

    def test_it_goes_back_and_keeps_what_was_added_since(self):
        self.restore()
        self.assertEqual(execute(self.db, "SELECT summary_english FROM articles WHERE id=7000"), [("good",)])
        self.assertEqual(execute(self.db, "SELECT processing_attempts FROM articles WHERE id=1"), [(2,)])
        self.assertEqual(execute(self.db, "SELECT passed_relevance FROM articles WHERE id=7001"), [(1,)])
        self.repo.git("add", "-A")
        self.repo.git("commit", "-qm", "restore")
        self.assertEqual(cc.check("HEAD~1", "HEAD", self.root), [])

    def test_a_retirement_made_since_stays_retired(self):
        from core.retired_article_urls import url_sha256
        url = execute(self.db, "SELECT url FROM articles WHERE id=7000")[0][0]
        execute(self.db, "DELETE FROM articles WHERE id=7000")
        execute(self.db, "INSERT INTO retired_article_urls (url_sha256, original_article_id, "
                         "source_slug, retired_at, selection_sha256) VALUES (?,7000,'pla_daily','x',?)",
                url_sha256(url), "a" * 64)
        self.repo.commit("retire", allow=["retired:1"])
        with contextlib.redirect_stdout(io.StringIO()):
            cc.restore("HEAD~2", root=self.root)
        self.assertEqual(execute(self.db, "SELECT id FROM articles WHERE id>=7000"), [(7001,)])

    def test_later_machine_records_return_with_their_parents(self):
        """Their trigger refuses a row whose parent is not there yet."""
        insert(self.db, "singapore_mindef_source_records", **mindef("release"))
        insert(self.db, "daily_machine_records", **machine("release"))
        self.repo.commit("machine record")
        with contextlib.redirect_stdout(io.StringIO()):
            cc.restore("HEAD~2", root=self.root)
        self.assertEqual(execute(self.db, "SELECT source_identity FROM daily_machine_records"),
                         [("release",)])

    def test_every_value_that_goes_back_is_named(self):
        self.assertIn("RETURNS article 7000 to its earlier summary_english", self.restore())

    def test_an_exact_restore_names_each_loss_and_needs_a_decision(self):
        with self.assertRaisesRegex(cc.CorpusError, "--decision"):
            self.restore(exact=True)
        self.assertFalse(store.changed(self.root))
        out = self.restore(exact=True, decision="DECISION_LOG-2026-12-24")
        self.assertIn("article(s) missing or renumbered: 7001", out)
        self.repo.git("add", "-A")
        self.repo.git("commit", "-qm", "restore")
        self.assertTrue(cc.check("HEAD~1", "HEAD", self.root))
        self.repo.git("commit", "-q", "--amend", "-m",
                      "restore\n\nCorpus-Accept: restore DECISION_LOG-2026-12-24")
        self.assertEqual(cc.check("HEAD~1", "HEAD", self.root), [])


class EveryReader(unittest.TestCase):
    """A program that opens the working database first makes sure it is current."""

    # These name the file only to refuse it: they work on other databases.
    REFUSE_IT = {"core/corpus_store.py", "scripts/prepare_vietnam_mps_pilot.py",
                 "scripts/promote_shadow_records.py", "scripts/review_shadow_state.py",
                 "scripts/review_vietnam_shadow_state.py"}

    def test_direct_connections_open_the_corpus_first(self):
        tracked = subprocess.run(["git", "ls-files", "*.py"], cwd=str(REPO_ROOT), check=True,
                                 text=True, stdout=subprocess.PIPE).stdout.split()
        for name in tracked:
            if name.startswith("tests/") or name in self.REFUSE_IT:
                continue
            text = (REPO_ROOT / name).read_text(encoding="utf-8")
            if "sqlite3.connect(" in text and re.search(r'"pla_watch\.db"|\bDB_PATH\b', text):
                with self.subTest(name):
                    self.assertRegex(text, r"\bensure\(|corpus_store as store")

    def test_no_guard_asks_git_about_the_untracked_file(self):
        """For an ignored path `git diff` and `git status` always say unchanged."""
        found = subprocess.run(
            ["git", "grep", "-nE", r"(git |\"git\").*(add|diff|status|show|ls-files|checkout|archive)"
             r".*pla_watch\.db", "--", ".github", "scripts", "*.sh", "pipeline.py"],
            cwd=str(REPO_ROOT), text=True, stdout=subprocess.PIPE).stdout.splitlines()
        self.assertEqual([l for l in found if "git ls-files -- 'pla_watch.db*'" not in l], [])

    def test_a_clean_checkout_pin_also_asks_about_the_database(self):
        """`git status` cannot see the ignored file."""
        pin = 'test -z "$(git status --porcelain --untracked-files=all)"'
        for path in sorted((REPO_ROOT / ".github/workflows").glob("*.yml")):
            for job in re.split(r"^  (?=[\w-]+:\s*$)", path.read_text(encoding="utf-8"), flags=re.M):
                for found in re.finditer(re.escape(pin), job):
                    opened = job.rfind("corpus_commit.py open", 0, found.start())
                    if opened >= 0:
                        with self.subTest(path.name):
                            near = job[max(0, found.start() - 700):found.end() + 300]
                            self.assertIn("corpus_commit.py unchanged", near)

    def test_every_job_whose_shell_uses_the_database_opens_it(self):
        for path in sorted((REPO_ROOT / ".github/workflows").glob("*.yml")):
            for job in re.split(r"^  (?=[\w-]+:\s*$)", path.read_text(encoding="utf-8"), flags=re.M):
                code = "\n".join(l for l in job.splitlines() if not l.strip().startswith("#"))
                used = code.find("pla_watch.db")
                if used < 0:
                    continue
                with self.subTest(path.name + ": " + job.split(":")[0]):
                    opened = min((i for i in (code.find("corpus_commit.py open"),
                                              code.find("cat corpus/pages/*.part")) if i >= 0),
                                 default=len(code))
                    self.assertLess(opened, used + len("pla_watch.db") + 200)


class Regressions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.old, self.new = Path(tmp.name) / "old.db", Path(tmp.name) / "new.db"
        shutil.copyfile(_seed(), self.old)
        execute(self.old, "UPDATE articles SET processing_attempts=2 WHERE id=1")
        execute(self.old, "INSERT OR IGNORE INTO article_categories VALUES (7000, 1)")
        shutil.copyfile(self.old, self.new)

    def after(self, sql, *args, allow=()):
        execute(self.new, sql, *args)
        return cc.regressions(self.old, self.new, allow)

    def test_an_unchanged_or_extended_database_passes(self):
        self.assertEqual(cc.regressions(self.old, self.new), [])
        add_article(self.new, 7001, 60, "new")
        self.assertEqual(self.after("UPDATE articles SET summary_english='edited' WHERE id=7000"), [])

    def test_an_older_database_is_refused(self):
        add_article(self.old, 7001, 60, "later")
        self.assertIn("article(s) missing", cc.regressions(self.old, self.new)[0])

    def test_each_loss_is_named(self):
        for sql, reason in (
                ("UPDATE articles SET id=7999 WHERE id=7000", "renumbered"),
                ("UPDATE articles SET passed_relevance=NULL WHERE id=7000", "passed_relevance"),
                ("UPDATE articles SET text_original='x' WHERE id=7000", "text_original"),
                ("UPDATE articles SET processing_attempts=0 WHERE id=1", "recorded attempts"),
                ("DELETE FROM scrape_runs WHERE id=60", "scrape_runs/60"),
                ("DROP TRIGGER guard_retired_article_id_reuse", "guard_retired_article_id_reuse"),
                ("UPDATE articles SET passed_relevance=0 WHERE id=7000", "opposite relevance"),
                ("DELETE FROM article_categories", "no category left"),
                ("DROP TABLE official_document_versions", "official_document_versions"),
                ("ALTER TABLE articles DROP COLUMN processing_reason", "processing_reason")):
            with self.subTest(sql):
                shutil.copyfile(self.old, self.new)
                execute(self.new, "PRAGMA foreign_keys=OFF")
                self.assertIn(reason, " ".join(self.after(sql)))

    def test_every_table_is_covered_including_one_added_later(self):
        for path in (self.old, self.new):
            execute(path, "CREATE TABLE added_next_year (name TEXT PRIMARY KEY)")
            execute(path, "INSERT INTO added_next_year VALUES ('kept')")
        self.assertIn("added_next_year/kept", " ".join(self.after("DELETE FROM added_next_year")))

    def test_success_may_clear_an_attempt_count(self):
        self.assertEqual(self.after("UPDATE articles SET processing_attempts=NULL, "
                                    "analyzed_at='now' WHERE id=1"), [])

    def test_a_retirement_must_be_announced(self):
        from core.retired_article_urls import url_sha256
        url = execute(self.new, "SELECT url FROM articles WHERE id=7000")[0][0]
        execute(self.new, "DELETE FROM articles WHERE id=7000")
        self.assertTrue(cc.regressions(self.old, self.new))
        retire = ("INSERT INTO retired_article_urls (url_sha256, original_article_id, source_slug, "
                  "retired_at, selection_sha256) VALUES (?,7000,'pla_daily','x',?)")
        self.assertIn("new retirement", " ".join(self.after(retire, url_sha256(url), "a" * 64)))
        self.assertEqual(cc.regressions(self.old, self.new, ["retired:1"]), [])


if __name__ == "__main__":
    unittest.main()
