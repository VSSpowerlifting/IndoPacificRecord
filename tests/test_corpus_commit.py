"""
The database is stored whole, never goes back by accident, and no run is lost.

Real Git repositories and the production schema, in temporary folders. No
network, no model, no production file.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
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
from core import evidence_snapshot
from processing.metadata import compute_content_hash
from scripts import corpus_commit as cc
from tests.test_reconcile import add_article, add_run, build_legacy_db, migrate
from tests.test_reconcile_daily_rows import GIT, SHA, afp, insert, korea, machine, mindef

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


def vietnam(ident, number):
    return dict(source_family="vn_vpcp_official_documents_vi", source_identity=ident, desk="vietnam",
                canonical_official_url="https://vanban.chinhphu.vn/?pageid=27160&docid=%d" % number,
                publisher_posted_date="2026-12-18", official_issuer="vn_vpcp",
                official_publisher="vn_government_portal", source_git_commit=GIT,
                metadata_version_sha256=SHA, first_seen_run="1-1", release_scope="official_link_only",
                release_proof_sha256=SHA, released_at_utc="x")


def aside(root):
    """`open --set-aside`; returns the files it moved away, the replaced one first."""
    with contextlib.redirect_stdout(io.StringIO()):
        store.open_corpus(root, set_aside=True)
    folders = sorted((store.private(root) or Path(root)).glob(store.ASIDE + "/*"))
    return sorted(folders[-1].glob("*/pla_watch.db"), reverse=True) if folders else []


def regain(root, which=0):
    """Do what the message says: set aside, then work on with the file."""
    store.take(root, aside(root)[which])


class Repo:
    def __init__(self, tmp):
        self.tmp, self.work, self.other = tmp, tmp / "work", tmp / "other"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(tmp / "origin.git")], check=True)
        self.clone(self.work)
        for name in (".gitignore", ".gitattributes"):
            shutil.copyfile(REPO_ROOT / name, self.work / name)
        (self.work / "corpus/pages").mkdir(parents=True)
        for name, content in store.split(_seed(), run_id="seed", stage="collected").items():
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
                           ("commit.gpgsign", "false"),
                           # Git's background upkeep adds and removes files while a test copies .git.
                           ("maintenance.auto", "false")):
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
        self.assertEqual(cc.check("origin/main~1", "origin/main", self.repo.work), [])

    def test_a_merge_its_own_gates_refuse_is_kept_apart(self):
        """The gates and the schema check are asked, and either one stops the run."""
        self.repo.collect("day")
        self.save()
        self.repo.overtake()
        for target in ("scripts.reconcile_db.gates", "scripts.verify_db_current.check"):
            with self.subTest(target), mock.patch(target, return_value=["a named problem"]):
                said = io.StringIO()
                with contextlib.redirect_stdout(said):
                    self.assertEqual(self.persist(), 1)
                self.assertIn("a named problem", said.getvalue())
                self.repo.git("push", "-q", "origin", ":salvage/9-1")
        self.assertEqual(self.repo.subjects(), ["other writer", "seed"])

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
        self.assertIn(cc.generations_at("origin/main", self.repo.work)[0],
                      cc.generations_at("origin/salvage/9-1", self.repo.work)[1:])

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


    def test_a_damaged_database_is_not_saved(self):
        with contextlib.closing(sqlite3.connect(str(self.repo.work / "pla_watch.db"))) as con:
            root = con.execute("SELECT rootpage FROM sqlite_master WHERE name='articles'").fetchone()[0]
            size = con.execute("PRAGMA page_size").fetchone()[0]
        with open(self.repo.work / "pla_watch.db", "r+b") as f:
            f.seek((root - 1) * size)
            f.write(b"\xff" * 64)
        with self.assertRaisesRegex(cc.CorpusError, "damaged|cannot be read"):
            self.save()

    def test_a_file_sqlite_refuses_to_check_is_damaged(self):
        """Newer versions raise where older ones return a report."""
        with mock.patch.object(store.sqlite3, "connect", side_effect=sqlite3.DatabaseError("malformed")):
            self.assertFalse(store.sound(self.repo.work / "pla_watch.db"))
        self.assertTrue(store.sound(self.repo.work / "pla_watch.db"))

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
        self.assertIn("\n  Main's version kept: article 7000: summary_english", said.getvalue())
        self.assertEqual(len(execute(self.db, "SELECT 1 FROM articles WHERE id=7001")), 1)

    def test_a_run_from_before_a_migration_still_lands(self):
        self.repo.collect("day")
        insert(self.db, "source_run_results", scrape_run_id=61, source_slug="pla_daily", status="ok")
        cc.save(self.saved, self.repo.work)
        self.repo.overtake("ALTER TABLE source_run_results ADD COLUMN later INTEGER")
        self.assertEqual(self.land(), 0)
        self.assertEqual(execute(self.db, "SELECT source_slug, later FROM source_run_results"),
                         [("pla_daily", None)])

    def test_a_migration_newer_than_this_code_does_not_stop_the_run(self):
        self.repo.collect("day")
        cc.save(self.saved, self.repo.work)
        self.publish_from_other("migration", [
            ("DROP INDEX idx_korea_corpus_processing",),
            ("CREATE INDEX idx_korea_corpus_processing ON korea_corpus_admissions(state)",),
        ], "schema:idx_korea_corpus_processing")
        self.repo.git("commit", "-q", "--amend", "-m", "migration", at=self.repo.other)
        self.repo.git("push", "-qf", "origin", "HEAD:main", at=self.repo.other)
        self.assertEqual(self.land(), 0)
        self.assertEqual(self.repo.git("status", "--porcelain", "--", "corpus") != "", True)

    def test_a_run_already_on_main_is_reported(self):
        self.repo.collect("day")
        cc.save(self.saved, self.repo.work)
        self.repo.commit("Daily update\n\nDaily-Run: 9-1")
        self.repo.git("push", "-q", "origin", "HEAD:main")
        self.assertEqual(self.land(), cc.LANDED)

    def publish_from_other(self, message, sql, *allow):
        other = self.repo.other
        if not other.exists():
            self.repo.clone(other)
        self.repo.git("pull", "-q", "origin", "main", at=other)
        store.open_corpus(other)
        for statement in sql:
            execute(other / "pla_watch.db", *statement)
        self.repo.commit("\n".join([message, "", *("Corpus-Accept: " + a for a in allow)]),
                         at=other, allow=allow)
        self.repo.git("push", "-q", "origin", "HEAD:main", at=other)

    def test_a_loss_main_accepted_during_the_run_does_not_stop_it(self):
        from core.retired_article_urls import url_sha256
        execute(self.db, "UPDATE articles SET summary_english='wrong', processing_attempts=2 WHERE id=7000")
        self.repo.collect("retire", 7005, 65)
        self.repo.commit("day before")
        self.repo.git("push", "-q", "origin", "HEAD:main")
        self.repo.collect("day", 7006, 66)
        cc.save(self.saved, self.repo.work)
        url = execute(self.db, "SELECT url FROM articles WHERE id=7005")[0][0]
        self.publish_from_other("withdraw a summary and retire one", [
            ("UPDATE articles SET summary_english=NULL WHERE id=7000",),
            ("DELETE FROM articles WHERE id=7005",),
            ("INSERT INTO retired_article_urls (url_sha256, original_article_id, source_slug, "
             "retired_at, selection_sha256) VALUES (?,7005,'pla_daily','x',?)", url_sha256(url), SHA),
        ], "erased:7000", "retired:1")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.land(), 0)
        self.assertEqual(execute(self.db, "SELECT id, summary_english FROM articles WHERE id>=7000"),
                         [(7000, None), (7006, None)])

    def test_a_run_from_before_a_restore_is_kept_apart(self):
        execute(self.db, "UPDATE articles SET summary_english='bad' WHERE id=7000")
        self.repo.commit("bad")
        self.repo.git("push", "-q", "origin", "HEAD:main")
        self.repo.collect("day")
        cc.save(self.saved, self.repo.work)
        self.publish_from_other("restore", [
            ("UPDATE articles SET summary_english=NULL WHERE id=7000",)], "erased:7000")
        self.repo.git("commit", "-q", "--amend", "-m", "restore\n\nCorpus-Accept: restore D-1",
                      at=self.repo.other)
        self.repo.git("push", "-qf", "origin", "HEAD:main", at=self.repo.other)
        with self.assertRaisesRegex(cc.CorpusError, "no longer holds.*erased:7000"):
            self.land()

    def test_an_explanation_of_an_earlier_source_version_is_named(self):
        insert(self.db, "singapore_mindef_source_records", **mindef("release"))
        self.repo.commit("link")
        self.repo.git("push", "-q", "origin", "HEAD:main")
        insert(self.db, "daily_machine_records", **machine("release"))
        cc.save(self.saved, self.repo.work)
        self.repo.overtake("UPDATE singapore_mindef_source_records SET metadata_version_sha256='%s'"
                           % ("c" * 64))
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            self.assertEqual(self.land(), 0)
        self.assertIn("Explanation of an earlier source version::1: sg_mindef_releases/release",
                      said.getvalue())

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


    def test_an_original_withdrawn_by_its_pin_meanwhile_does_not_stop_the_run(self):
        """This checkout has the older pins, so only main's own check judges it."""
        self.repo.collect("day")
        cc.save(self.saved, self.repo.work)
        self.repo.overtake()
        gone = ("row", "daily_record_originals/ph_afp_articles/afp:1", "pinned original(s) missing")
        real = cc.losses

        def losses(published, candidate):
            return real(published, candidate) + [gone] * (Path(published).name == "base.db")
        with mock.patch.object(cc, "losses", losses):
            self.assertEqual(self.land(), 0)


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
        with self.assertRaisesRegex(store.CorpusError, "no commit holds"):
            store.open_corpus(self.root)
        with self.assertRaisesRegex(store.CorpusError, "no commit holds"):
            cc.pack(self.root, "test")
        self.assertEqual(execute(self.db, "SELECT COUNT(*) FROM articles WHERE id=7002"), [(1,)])
        self.assertTrue(aside(self.root))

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
        for name, content in store.split(self.db, run_id="t", stage="collected").items():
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
        with self.assertRaisesRegex(store.CorpusError, "no commit holds"):
            store.open_corpus(self.root)
        regain(self.root)
        self.assertEqual(execute(self.db, "SELECT COUNT(*) FROM articles WHERE id=7001"), [(1,)])
        self.assertTrue(store.changed(self.root))

    def before_the_change(self):
        """The old form of this database, as a commit; returns (that commit, this one)."""
        now = self.repo.git("rev-parse", "HEAD")
        self.repo.git("checkout", "-q", "--orphan", "before")
        self.repo.git("rm", "-rq", "--cached", ".")
        # Another database than this checkout's, as an old commit's would be.
        execute(self.db, "UPDATE articles SET summary_english='old form' WHERE id=7000")
        self.repo.git("add", "-f", "pla_watch.db")
        self.repo.git("commit", "-qm", "old form")
        old = self.repo.git("rev-parse", "HEAD")
        self.repo.git("checkout", "-qf", now)
        aside(self.root)
        return old, now

    def summary(self):
        return execute(self.db, "SELECT summary_english FROM articles WHERE id=7000")[0][0]

    def test_a_file_git_put_here_is_never_taken_for_this_checkouts(self):
        """A cherry-pick or a mixed reset leaves the old form behind under the same name."""
        old, now = self.before_the_change()
        self.repo.git("checkout", "-q", old, "--", "pla_watch.db")
        self.repo.git("reset", "-q", now)
        self.assertEqual(self.summary(), "old form")
        self.assertTrue(store.open_corpus(self.root))
        self.assertIsNone(self.summary())
        self.repo.git("checkout", "-q", old, "--", "pla_watch.db")
        self.repo.git("reset", "-q", now)
        with self.assertRaisesRegex(cc.CorpusError, "nothing was packed"):
            cc.pack(self.root, "test")
        self.assertIsNone(self.summary())
        self.repo.collect("unsaved")
        self.repo.git("checkout", "-q", old, "--", "pla_watch.db")
        self.repo.git("reset", "-q", now)
        for attempt in (store.open_corpus, cc.pack):
            with self.assertRaisesRegex(store.CorpusError, "no commit holds"):
                attempt(self.root)
        regain(self.root)
        self.assertEqual(execute(self.db, "SELECT COUNT(*) FROM articles WHERE id=7001"), [(1,)])

    def test_rows_a_tool_wrote_by_replacing_the_file_survive_such_a_visit(self):
        old, now = self.before_the_change()
        new = self.root / "pla_watch.db.new"
        shutil.copyfile(self.db, new)
        execute(new, "UPDATE articles SET summary_english='admitted' WHERE id=7000")
        store.replace(new, self.db)
        self.repo.git("checkout", "-qf", old)
        self.repo.git("checkout", "-qf", now)
        with self.assertRaisesRegex(store.CorpusError, "no commit holds"):
            store.open_corpus(self.root)
        regain(self.root)
        self.assertEqual(self.summary(), "admitted")

    def test_every_tool_that_replaces_the_file_goes_through_the_store(self):
        found = subprocess.run(["git", "grep", "-nE", r"os\.replace\(.*(db_path|str\(db\)|source)\)",
                                "--", "*.py", ":!tests"], cwd=str(REPO_ROOT), text=True,
                               stdout=subprocess.PIPE).stdout
        self.assertEqual(found, "")

    def test_cleaning_the_folder_does_not_lose_unpacked_rows_silently(self):
        self.repo.collect("unsaved")
        self.repo.git("clean", "-fdxq")
        self.assertFalse(self.db.exists())
        with self.assertRaisesRegex(store.CorpusError, "no commit holds"):
            store.open_corpus(self.root)
        regain(self.root)
        self.assertTrue(store.changed(self.root))
        self.repo.git("clean", "-fdxq")
        self.assertTrue(aside(self.root))
        self.assertFalse(store.changed(self.root))

    def test_an_empty_file_is_filled_and_a_lone_log_is_not_used(self):
        self.db.write_bytes(b"")
        self.assertTrue(store.open_corpus(self.root))
        self.assertIsNone(self.summary())
        self.db.unlink()
        Path(str(self.db) + "-wal").write_bytes(b"x")
        for fresh in (False, True):
            if fresh:
                for name in (store.STATE, store.KEPT):
                    (self.root / ".git" / name).unlink()
            with self.assertRaisesRegex(store.CorpusError, "-wal may hold rows"):
                store.open_corpus(self.root)
        aside(self.root)
        self.assertIsNone(self.summary())
        self.assertEqual([p.read_bytes() for p in (self.root / ".git" / store.ASIDE).glob("*/log/*")], [b"x"])

    def unpack(self, text="unpacked"):
        execute(self.db, "UPDATE articles SET summary_english=? WHERE id=7000", text)

    def test_adding_the_file_by_force_does_not_lose_its_rows(self):
        self.unpack()
        self.repo.git("add", "-f", "pla_watch.db")
        self.assertFalse(store.open_corpus(self.root))
        self.assertTrue(store.changed(self.root))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(cc.pack(self.root))
        self.assertEqual(self.summary(), "unpacked")

    def put(self, content):
        """Another file under the name, as Git or a copy leaves one."""
        new = self.root / "pla_watch.db.other"
        new.write_bytes(content)
        new.rename(self.db)

    def test_a_partial_or_unknown_file_is_never_taken_for_this_checkouts(self):
        whole = self.db.read_bytes()
        self.unpack()
        self.put(whole[:40960])
        with self.assertRaisesRegex(store.CorpusError, "no commit holds"):
            store.open_corpus(self.root)
        regain(self.root)
        self.assertEqual(self.summary(), "unpacked")
        aside(self.root)
        self.put(whole[:40960])
        for attempt in (store.open_corpus, cc.pack):
            with self.assertRaisesRegex(store.CorpusError, "no commit holds"):
                attempt(self.root)
        self.put(whole)
        self.assertFalse(store.open_corpus(self.root))

    def test_a_recovery_does_not_mix_in_another_databases_log(self):
        self.unpack()
        self.db.unlink()
        self.put(_seed().read_bytes())
        log = Path(str(self.db) + "-wal")
        con = sqlite3.connect(str(self.db))
        self.addCleanup(con.close)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("UPDATE articles SET title_english='x'")
        con.commit()
        self.assertGreater(log.stat().st_size, 0)
        regain(self.root)
        self.assertEqual(len(list((self.root / ".git" / store.ASIDE).glob("*/log/*-wal"))), 1)
        self.assertEqual(execute(self.db, "PRAGMA integrity_check"), [("ok",)])
        self.assertEqual((self.summary(), execute(self.db, "SELECT COUNT(*) FROM articles WHERE "
                                                           "title_english='x'")), ("unpacked", [(0,)]))

    def test_rows_only_in_the_log_are_recovered_with_their_file(self):
        """The tool was killed, and Git then replaced the file but not the log."""
        whole = self.db.read_bytes()
        con = sqlite3.connect(str(self.db))
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("UPDATE articles SET summary_english='logged' WHERE id=7000")
        con.commit()
        log = Path(str(self.db) + "-wal").read_bytes()
        con.close()
        aside(self.root)
        with contextlib.closing(sqlite3.connect(str(self.db))) as con:
            con.execute("PRAGMA journal_mode=WAL")
        Path(str(self.db) + "-wal").write_bytes(log)
        self.put(whole)
        with self.assertRaisesRegex(store.CorpusError, "no commit holds"):
            store.open_corpus(self.root)
        found = aside(self.root)[0]
        shutil.copyfile(next(found.parents[1].glob("log/*-wal")), str(found) + "-wal")
        store.take(self.root, found)
        self.assertEqual(self.summary(), "logged")

    def test_a_damaged_second_copy_is_moved_away_and_never_used(self):
        self.unpack()
        kept = self.root / ".git" / store.KEPT
        page = execute(self.db, "SELECT rootpage FROM sqlite_master WHERE name='articles'")[0][0]
        size = execute(self.db, "PRAGMA page_size")[0][0]
        self.db.unlink()
        damaged = bytearray(kept.read_bytes())
        damaged[(page - 1) * size:(page - 1) * size + 64] = b"\xff" * 64
        kept.write_bytes(damaged)
        found = aside(self.root)
        with self.assertRaisesRegex(store.CorpusError, "not a whole database"):
            store.take(self.root, found[0])
        self.assertTrue(found[0].exists())
        self.assertFalse(store.changed(self.root))

    def everywhere(self):
        """The summary in every file that still exists, wherever it was left."""
        files = [self.db, self.root / ".git" / store.KEPT,
                 *(self.root / ".git" / store.ASIDE).glob("*/*/pla_watch.db")]
        return {execute(f, "SELECT summary_english FROM articles WHERE id=7000")[0][0]
                for f in files if f.exists() and f.stat().st_size}

    def test_a_replacement_killed_at_any_step_loses_nothing(self):
        old, now = self.before_the_change()
        steps = [(store, "_write"), (store, "keep"), (store.os, "replace"), (store, "record"),
                 (store.shutil, "move"), (store, "install")]
        for unpacked in (False, True):
            for owner, name in steps:
                for before in (True, False):
                    if name == "move" and not unpacked:
                        continue
                    with self.subTest(step=name, before=before, unpacked=unpacked):
                        aside(self.root)
                        shutil.rmtree(self.root / ".git" / store.ASIDE, ignore_errors=True)
                        if unpacked:
                            self.unpack()
                        self.repo.git("checkout", "-q", old, "--", "pla_watch.db")
                        self.repo.git("reset", "-q", now)
                        real = getattr(owner, name)

                        def then_die(*args, **kwargs):
                            if not before:
                                real(*args, **kwargs)
                            raise KeyboardInterrupt
                        with mock.patch.object(owner, name, then_die), \
                                contextlib.redirect_stdout(io.StringIO()):
                            self.assertRaises(KeyboardInterrupt, store.open_corpus, self.root, unpacked)
                        if unpacked:
                            self.assertIn("unpacked", self.everywhere())
                        try:
                            store.open_corpus(self.root)
                        except store.CorpusError:
                            self.assertTrue(unpacked)
                            aside(self.root)
                        if unpacked:
                            self.assertIn("unpacked", self.everywhere())
                        self.assertIsNone(self.summary())
                        self.assertFalse(store.changed(self.root))

    def test_a_folder_that_cannot_hold_the_second_copy_says_so(self):
        """A worktree on a volume without hard links."""
        for name in (store.STATE, store.KEPT):
            (self.root / ".git" / name).unlink()
        with mock.patch.object(store.os, "link", side_effect=OSError(18, "Cross-device link")):
            aside(self.root)
            self.unpack()
            self.db.unlink()
            with contextlib.redirect_stderr(io.StringIO()) as said:
                store.open_corpus(self.root)
            self.assertIn("no second copy", said.getvalue())

    def test_rows_packed_but_never_committed_are_not_replaced(self):
        """Putting corpus/ back undoes the pack, not the rows."""
        for more in (False, True):
            for undo in (("checkout", "HEAD", "--", "corpus"), ("reset", "-q", "--hard")):
                with self.subTest(undo=undo, more=more):
                    self.unpack()
                    with contextlib.redirect_stdout(io.StringIO()):
                        cc.pack(self.root)
                    if more:
                        self.unpack("edited again")
                    self.repo.git(*undo)
                    self.repo.git("clean", "-fdq", "corpus")
                    for attempt in (store.open_corpus, cc.pack):
                        with self.assertRaisesRegex(store.CorpusError, "no commit holds"):
                            attempt(self.root)
                    regain(self.root)
                    self.assertEqual(self.summary(), "edited again" if more else "unpacked")
                    self.assertTrue(store.changed(self.root))
                    aside(self.root)

    def test_rows_in_a_merge_commit_only_are_accounted_for(self):
        repo = self.stop("merge")
        with contextlib.redirect_stdout(io.StringIO()):
            cc.resolve(repo.work)
        repo.git("commit", "-qm", "merge")
        repo.git("checkout", "-q", "origin/main")
        self.assertTrue(store.open_corpus(repo.work))

    def test_a_file_moved_into_place_never_costs_rows(self):
        """Edited copies put back by rename, with and without earlier unpacked rows."""
        for earlier in (False, True):
            for forced in (False, True):
                with self.subTest(earlier=earlier, forced=forced):
                    if earlier:
                        self.unpack("first")
                    copy = self.root / "pla_watch.db.copy"
                    shutil.copyfile(self.db, copy)
                    execute(copy, "UPDATE articles SET summary_english='second' WHERE id=7000")
                    os.replace(copy, self.db)
                    if forced:
                        self.repo.git("add", "-f", "pla_watch.db")
                    for attempt in (store.open_corpus, cc.pack):
                        with self.assertRaisesRegex(store.CorpusError, "no commit holds"):
                            attempt(self.root)
                    found = aside(self.root)
                    self.assertEqual([execute(f, "SELECT summary_english FROM articles WHERE id=7000")
                                      for f in found], [[("first",)]] * earlier + [[("second",)]])
                    store.take(self.root, found[-1])
                    self.assertEqual(self.summary(), "second")
                    self.repo.git("reset", "-q")
                    aside(self.root)

    def test_a_file_another_program_has_open_is_not_replaced(self):
        self.repo.overtake()
        self.repo.git("pull", "-q", "origin", "main")
        program = subprocess.Popen([sys.executable, "-c", (
            "import sqlite3, sys\n"
            "con = sqlite3.connect('pla_watch.db')\n"
            "con.execute('PRAGMA journal_mode=WAL')\n"
            "con.execute('SELECT * FROM articles').fetchall()\n"
            "print('ready', flush=True); sys.stdin.readline()\n"
            "con.execute(\"UPDATE articles SET summary_english='late' WHERE id=7000\")\n"
            "con.commit(); con.close()\n")], cwd=str(self.root), text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        program.stdout.readline()
        with self.assertRaisesRegex(store.CorpusError, "another program is using"):
            store.open_corpus(self.root)
        # Git, or anything else, takes the name away; the program still has the file.
        os.rename(self.db, self.root / "pla_watch.db.elsewhere")
        for attempt in (False, True):
            with self.assertRaisesRegex(store.CorpusError, "another program is using|no commit holds"):
                store.open_corpus(self.root, attempt)
        program.communicate("\n")
        found = aside(self.root)[0]
        # The row is in a log, and nothing proves which file that belongs to.
        for log in found.parents[1].glob("log/*"):
            shutil.copyfile(log, str(found) + log.name[len("pla_watch.db"):])
        self.follow(found)
        self.assertEqual(self.summary(), "late")

    def test_a_replaced_file_a_program_still_writes_to_is_not_set_aside(self):
        program = subprocess.Popen([sys.executable, "-c", (
            "import sqlite3, sys\n"
            "con = sqlite3.connect('pla_watch.db')\n"
            "con.execute('PRAGMA journal_mode=WAL')\n"
            "con.execute(\"UPDATE articles SET summary_english='early' WHERE id=7000\")\n"
            "con.commit(); con.execute('PRAGMA wal_checkpoint(TRUNCATE)')\n"
            "print('ready', flush=True); sys.stdin.readline(); con.close()\n")],
            cwd=str(self.root), text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        program.stdout.readline()
        self.db.unlink()
        with self.assertRaisesRegex(store.CorpusError, "another program is using"):
            store.open_corpus(self.root, set_aside=True)
        program.communicate("\n")
        regain(self.root)
        self.assertEqual(self.summary(), "early")

    def test_a_row_written_after_the_file_was_judged_stops_its_replacement(self):
        self.repo.overtake()
        self.repo.git("pull", "-q", "origin", "main")
        real = store._write

        def meanwhile(*args):
            self.unpack("meanwhile")
            real(*args)
        with mock.patch.object(store, "_write", meanwhile), \
                self.assertRaisesRegex(store.CorpusError, "wrote to pla_watch.db meanwhile"):
            store.open_corpus(self.root)
        self.assertEqual(self.summary(), "meanwhile")

    def follow(self, found):
        """Go to the commit that the refusal names, and take the file there."""
        with self.assertRaisesRegex(store.CorpusError, "which is in commit") as refused:
            store.take(self.root, found)
        self.repo.git("checkout", "-q", re.search("in commit ([0-9a-f]+)", str(refused.exception))[1])
        store.take(self.root, found)

    def test_a_file_is_sent_back_to_the_commit_it_was_made_on(self):
        """Later manifests name that generation too, as the one they were made from."""
        for later in range(1, 4):
            with self.subTest(later=later):
                start = self.repo.git("rev-parse", "HEAD")
                self.unpack("mine")
                for n in range(later):
                    self.repo.overtake("UPDATE articles SET significance_reasoning='%d-%d' WHERE id=7000"
                                       % (later, n))
                self.repo.git("pull", "-q", "origin", "main")
                self.follow(aside(self.root)[0])
                self.assertEqual(self.repo.git("rev-parse", "HEAD"), start)
                self.assertEqual(self.summary(), "mine")
                aside(self.root)
                self.repo.git("checkout", "-q", "origin/main")
                store.open_corpus(self.root)

    def grow(self, known=False):
        """Pack rows that need one more part."""
        self.unpack(os.urandom(store.PART * 2 // 3).hex())
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            cc.pack(self.root)
        self.assertIn("until then `git stash` refuses", said.getvalue())
        if not known:       # as after `git reset`
            self.repo.git("reset", "-q")
            self.assertIn("??", self.repo.git("status", "--porcelain", "corpus"))
        return self.summary()

    def test_git_knows_a_new_part_at_once(self):
        grown = self.grow(known=True)
        stash = subprocess.run(["git", "stash"], cwd=str(self.root), stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
        self.assertNotEqual(stash.returncode, 0)
        self.repo.git("switch", "-qc", "work")
        self.repo.git("commit", "-qam", "work")
        self.repo.git("switch", "-q", "main")
        store.open_corpus(self.root)
        self.assertIsNone(self.summary())
        self.repo.git("switch", "-q", "work")
        store.open_corpus(self.root)
        self.assertEqual(self.summary(), grown)

    def test_registering_a_new_part_stages_nothing(self):
        """A commit of another file must not take half of the database along."""
        self.grow()
        self.repo.git("add", "-A")
        self.repo.git("commit", "-qm", "grown")
        with contextlib.redirect_stdout(io.StringIO()):
            cc.restore("HEAD~1", exact=True, decision="test", root=self.root)
        self.assertIn(" D corpus/pages", self.repo.git("status", "--porcelain", "corpus"))
        self.assertEqual(self.repo.git("diff", "--cached", "--name-only"), "")

    def test_a_new_part_git_could_not_register_is_said_to_be_left_out(self):
        self.unpack(os.urandom(store.PART * 2 // 3).hex())
        (self.root / ".git/index.lock").touch()
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            cc.pack(self.root)
        self.assertIn("`git stash` and `git commit -a` leave it out", said.getvalue())

    def test_a_copy_inside_another_repository_leaves_that_one_alone(self):
        copy = self.root / "copy"
        copy.mkdir()
        shutil.copytree(self.root / "corpus", copy / "corpus")
        store.open_corpus(copy)
        execute(copy / "pla_watch.db", "UPDATE articles SET summary_english='x' WHERE id=7000")
        with contextlib.redirect_stdout(io.StringIO()):
            cc.pack(copy)
        self.assertEqual(self.repo.git("status", "--porcelain"), "?? copy/")

    def test_a_commit_that_removed_the_corpus_is_passed_over(self):
        """The guide's own way to undo the change leaves such a commit."""
        self.repo.git("branch", "topic")
        self.unpack("newest")
        self.repo.commit("newest")
        self.repo.git("switch", "-qc", "undone")
        self.repo.git("rm", "-rqf", "corpus")
        with mock.patch.dict(os.environ, GIT_COMMITTER_DATE="2030-01-01T00:00:00Z"):
            self.repo.git("commit", "-qm", "undo")      # so that Git lists it first
        self.repo.git("switch", "-q", "main")
        store.open_corpus(self.root)
        self.repo.git("switch", "-q", "topic")
        self.assertTrue(store.open_corpus(self.root))

    def test_a_part_added_by_a_second_commit_counts(self):
        self.grow()
        self.repo.git("commit", "-qam", "without the part")
        self.repo.git("add", "-A", "corpus")
        self.repo.git("commit", "-qm", "the part")
        self.assertTrue(store.commit_with(self.root, store.generation(self.root)))

    def test_an_incomplete_commit_has_a_way_out(self):
        grown = self.grow()
        self.repo.git("commit", "-qam", "without the part")
        self.repo.git("clean", "-fdq", "corpus")
        with self.assertRaisesRegex(store.CorpusError, "go to the one before it"):
            cc.pack(self.root)
        self.repo.git("checkout", "-q", "HEAD~1")
        regain(self.root)
        self.assertEqual(self.summary(), grown)

    def test_a_file_that_is_no_corpus_is_not_taken(self):
        empty = self.root / "empty.db"
        empty.touch()
        with self.assertRaisesRegex(store.CorpusError, "not a whole database"):
            store.take(self.root, empty)
        self.assertFalse(store.changed(self.root))

    def go_back(self, reader=store.open_corpus):
        """Run the command that the refusal prints, word for word."""
        with self.assertRaises(store.CorpusError) as refused:
            reader(self.root)
        command = str(refused.exception).split("`")[1]
        subprocess.run(command, shell=True, cwd=str(self.root), check=True)

    def test_a_commit_or_stash_without_a_new_part_does_not_count_as_holding_it(self):
        for name, leave in (("stash", [("stash", "-q")]), ("stash all", [("stash", "-q", "-u")]), ("commit", [
                ("switch", "-qc", "work"), ("commit", "-qam", "work"), ("switch", "-q", "main")])):
            with self.subTest(name):
                grown = self.grow()
                for step in leave:
                    self.repo.git(*step)
                if name == "stash all":
                    store.open_corpus(self.root)
                    self.repo.git("stash", "pop", "-q")
                    store.open_corpus(self.root)
                else:
                    self.go_back()
                    with self.assertRaisesRegex(store.CorpusError, "no commit holds"):
                        store.open_corpus(self.root)
                    regain(self.root)
                self.assertEqual(self.summary(), grown)
                self.repo.git("reset", "-q", "--hard")
                self.repo.git("clean", "-fdq", "corpus")
                aside(self.root)

    def test_verify_does_not_advise_anything_while_a_merge_waits(self):
        repo = self.stop("rebase")
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(repo.work)
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            self.assertEqual(cc.main(["verify"]), 1)
        self.assertIn("corpus_commit.py resolve", said.getvalue())

    def test_the_way_back_also_clears_a_staged_new_part(self):
        self.grow()
        self.repo.git("add", "-A", "corpus")
        (self.root / "corpus/pages/stray.part").write_bytes(b"x")
        self.go_back(store.stored)
        self.assertEqual(self.repo.git("status", "--porcelain", "corpus"), "")
        store.stored(self.root)

    def test_a_stash_with_a_new_part_can_be_put_where_it_was_made(self):
        grown = self.grow()
        self.repo.git("add", "-A", "corpus")
        self.repo.git("stash", "-q")
        self.repo.overtake("UPDATE articles SET summary_english='theirs' WHERE id=7000")
        self.repo.git("pull", "-q", "origin", "main")
        subprocess.run(["git", "stash", "pop", "-q"], cwd=str(self.root), stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        self.go_back()
        self.repo.git("stash", "branch", "mine")
        store.open_corpus(self.root)
        self.assertEqual(self.summary(), grown)

    def test_a_wrong_log_never_changes_the_file_it_was_put_beside(self):
        self.unpack("mine")
        found = aside(self.root)[0]
        execute(self.db, "DELETE FROM article_categories")
        con = sqlite3.connect(str(self.db))
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("CREATE TABLE other AS SELECT * FROM articles")
        con.commit()
        shutil.copyfile(str(self.db) + "-wal", str(found) + "-wal")
        con.close()
        aside(self.root)
        before = {p.name: p.read_bytes() for p in found.parent.iterdir()}
        with contextlib.suppress(store.CorpusError):
            store.take(self.root, found)
        self.assertEqual({p.name: p.read_bytes() for p in found.parent.iterdir()}, before)
        aside(self.root)
        Path(str(found) + "-wal").unlink()
        store.take(self.root, found)
        self.assertEqual(self.summary(), "mine")

    def test_a_log_git_left_behind_is_kept_apart_from_the_file(self):
        """It may be of the database of the commit that was visited in between."""
        self.unpack("mine")
        self.db.unlink()
        Path(str(self.db) + "-wal").write_bytes(b"another database's log")
        found = aside(self.root)[0]
        self.assertEqual([p.name for p in found.parents[1].glob("log/*")], ["pla_watch.db-wal"])
        self.assertFalse(Path(str(found) + "-wal").exists())
        store.take(self.root, found)
        self.assertEqual(self.summary(), "mine")

    def test_a_file_of_unknown_origin_names_every_value_it_replaces(self):
        copy = self.root / "copy.db"
        shutil.copyfile(self.db, copy)
        said = io.StringIO()
        execute(copy, "UPDATE articles SET summary_english='older' WHERE id=7000")
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.root)
        with contextlib.redirect_stdout(said):
            self.assertEqual(cc.main(["open", "--from", "copy.db"]), 0)
        self.assertIn("DIFFERS articles/7000: summary_english", said.getvalue())

    def test_a_disk_that_cannot_take_the_file_is_named(self):
        self.repo.overtake()
        self.repo.git("pull", "-q", "origin", "main")
        with mock.patch.object(store, "_write", side_effect=OSError(28, "No space left on device")), \
                self.assertRaisesRegex(store.CorpusError, "No space left on device.*Nothing was changed"):
            store.open_corpus(self.root)
        self.assertTrue(store.open_corpus(self.root))

    def test_taking_a_file_does_not_replace_other_loose_rows(self):
        self.unpack("first")
        found = aside(self.root)[0]
        self.unpack("second")
        with self.assertRaisesRegex(store.CorpusError, "no commit holds"):
            store.take(self.root, found)
        self.assertEqual(self.summary(), "second")

    def test_a_copied_checkout_opens(self):
        for with_git in (True, False):
            for unpacked in (False, True):
                with self.subTest(with_git=with_git, unpacked=unpacked):
                    source, copy = (self.repo.tmp / ("%s-%s-%s" % (n, with_git, unpacked)) for n in "ab")
                    shutil.copytree(self.root, source, ignore=None if with_git else
                                    shutil.ignore_patterns(".git"))
                    (source / "pla_watch.db").unlink()
                    aside(source)
                    if unpacked:
                        execute(source / "pla_watch.db", "UPDATE articles SET summary_english='mine'")
                    shutil.copytree(source, copy)
                    if unpacked and not with_git:
                        with self.assertRaisesRegex(store.CorpusError, "no commit holds"):
                            store.open_corpus(copy)
                    else:
                        store.open_corpus(copy)
                        self.assertEqual(store.changed(copy), unpacked)

    def test_a_stash_applied_on_another_database_says_what_to_do(self):
        self.unpack()
        with contextlib.redirect_stdout(io.StringIO()):
            cc.pack(self.root)
        self.repo.git("stash", "-q")
        self.repo.overtake("UPDATE articles SET summary_english='main' WHERE id=7000")
        aside(self.root)
        self.repo.git("pull", "-q", "origin", "main")
        subprocess.run(["git", "stash", "pop"], cwd=str(self.root), stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        with self.assertRaisesRegex(store.CorpusError, "stash branch"):
            store.open_corpus(self.root)
        self.repo.git("checkout", "HEAD", "--", "corpus")
        self.repo.git("clean", "-fdq", "corpus")
        store.open_corpus(self.root)
        self.assertEqual(self.summary(), "main")
        self.repo.git("stash", "branch", "mine")
        store.open_corpus(self.root)
        self.assertEqual(self.summary(), "unpacked")

    def test_a_worktree_on_another_volume_keeps_the_copy_in_its_own_folder(self):
        for name in (store.STATE, store.KEPT):
            (self.root / ".git" / name).unlink()
        real = store.os.link

        def link(source, target):
            if ".git" in str(target):
                raise OSError(18, "Cross-device link")
            real(source, target)
        with mock.patch.object(store.os, "link", link):
            aside(self.root)
            self.unpack()
            self.db.unlink()
            regain(self.root)
        self.assertEqual(self.summary(), "unpacked")

    def test_a_missing_manifest_is_named(self):
        (self.root / store.MANIFEST).unlink()
        with self.assertRaisesRegex(store.CorpusError, "git restore --source=HEAD"):
            store.open_corpus(self.root)
        with mock.patch.object(store, "ROOT", self.root), self.assertRaises(store.CorpusError):
            store.ensure(self.db)

    def test_rows_written_while_a_restore_runs_stop_it(self):
        self.unpack("first")
        self.repo.commit("first")
        real = cc.files_for

        def meanwhile(*args, **kwargs):
            self.unpack("meanwhile")
            return real(*args, **kwargs)
        with contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(cc, "files_for", meanwhile), \
                self.assertRaisesRegex(cc.CorpusError, "no commit holds"):
            cc.restore("HEAD~1", decision="test", root=self.root)
        self.assertEqual(self.summary(), "meanwhile")
        self.assertEqual(self.repo.git("status", "--porcelain", "corpus"), "")

    def test_a_reader_that_names_the_file_through_a_link_opens_it_too(self):
        link = self.repo.tmp / "link"
        link.symlink_to(self.root)
        self.db.unlink()
        with mock.patch.object(store, "ROOT", self.root):
            store.ensure(link / "pla_watch.db")
        self.assertTrue(self.db.exists())

    def test_a_second_process_waits_for_the_first(self):
        with store.locked(self.root):
            other = subprocess.Popen([sys.executable, "-c", (
                "import sys; sys.path.insert(0, %r)\n"
                "from core import corpus_store as store\n"
                "store.open_corpus('.', set_aside=True)\n") % str(REPO_ROOT)], cwd=str(self.root))
            with self.assertRaises(subprocess.TimeoutExpired):
                other.wait(1.5)
        self.assertEqual(other.wait(30), 0)

    def test_a_manifest_that_misdescribes_its_database_is_refused(self):
        manifest = json.loads((self.root / store.MANIFEST).read_text())
        parts, lineage = manifest.pop("parts"), manifest.pop("lineage")
        manifest.pop("generation")
        manifest["article_count"] += 1
        manifest["generation"] = evidence_snapshot.digest_bytes(
            b"IPR-S2-GENERATION-V1\0" + evidence_snapshot.canonical_bytes(manifest))
        manifest.update(parts=parts, lineage=lineage)
        (self.root / store.MANIFEST).write_text(json.dumps(manifest))
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(store.EvidenceContractError):
            cc.run_command(mock.Mock(command="verify"), self.root)

    def test_the_size_limit_warns_first_then_refuses(self):
        self.assertIsNone(store.size_warning(store.LIMIT // 2))
        self.assertIn("80%", store.size_warning(int(store.LIMIT * 0.8)))
        with self.assertRaises(store.CorpusError):
            store.size_warning(store.LIMIT + 1)

    def test_the_daily_alerts_well_before_the_limit(self):
        size = store.parse((self.root / store.MANIFEST).read_bytes())[0]["snapshot_bytes"]
        for used, warns, fails in ((0.5, False, False), (0.8, True, False), (0.9, True, True)):
            with self.subTest(used), mock.patch.object(store, "LIMIT", size / used):
                said = io.StringIO()
                with contextlib.redirect_stdout(said):
                    if fails:
                        with self.assertRaisesRegex(store.CorpusError, "90%.*RECONCILIATION_AND_CI"):
                            cc.run_command(mock.Mock(command="size"), self.root)
                    else:
                        cc.run_command(mock.Mock(command="size"), self.root)
                self.assertEqual("::warning" in said.getvalue(), warns and not fails)
        workflow = (store.ROOT / ".github/workflows/daily_update.yml").read_text()
        gate = workflow[workflow.index("- name: Health gate"):workflow.index("source-health:")]
        self.assertIn("if ! python scripts/corpus_commit.py size; then\n            note ", gate)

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

    def test_nothing_reads_or_packs_while_a_merge_waits(self):
        repo = self.stop("merge")
        for attempt in (store.open_corpus, cc.pack,
                        lambda root: cc.run_command(mock.Mock(command="unchanged"), root)):
            with self.assertRaisesRegex(store.CorpusError, "corpus_commit.py resolve"):
                attempt(repo.work)

    def test_a_merge_settled_by_taking_one_side_is_refused(self):
        repo = self.stop("merge", theirs="UPDATE articles SET summary_english='main' WHERE id=7000")
        repo.git("checkout", "--ours", "--", "corpus")
        repo.git("add", "-A")
        repo.git("commit", "-qm", "merge")
        self.assertEqual(cc.check("origin/main", "HEAD", repo.work)[0][0], "lineage")

    def test_a_resolve_that_is_killed_can_be_run_again(self):
        repo = self.stop("merge")
        with contextlib.redirect_stdout(io.StringIO()):
            for step in ("open_locked", "write_parts"):
                real = getattr(store, step)

                def then_die(*args, **kwargs):
                    if step == "write_parts":
                        real(*args, **kwargs)
                    raise KeyboardInterrupt
                with mock.patch.object(store, step, then_die):
                    self.assertRaises(KeyboardInterrupt, cc.resolve, repo.work)
            cc.resolve(repo.work)
        repo.git("commit", "-qm", "merge")
        self.assertEqual(repo.published("HEAD"), {"published": 7000, "other": 7001, "mine": 7002})
        self.assertEqual(cc.check("origin/main", "HEAD", repo.work), [])

    def test_a_resolve_killed_after_it_replaced_the_file_can_be_run_again(self):
        repo = self.stop("merge")
        with contextlib.redirect_stdout(io.StringIO()):
            with mock.patch.object(store, "record", side_effect=KeyboardInterrupt):
                self.assertRaises(KeyboardInterrupt, cc.resolve, repo.work)
            cc.resolve(repo.work)
        repo.git("commit", "-qm", "merge")
        self.assertEqual(repo.published("HEAD"), {"published": 7000, "other": 7001, "mine": 7002})

    def test_rows_written_while_a_merge_is_resolved_stop_it(self):
        repo = self.stop("merge")
        real = cc.files_for

        def meanwhile(*args, **kwargs):
            execute(repo.work / "pla_watch.db", "UPDATE articles SET summary_english='late' WHERE id=7000")
            return real(*args, **kwargs)
        before = (repo.work / store.MANIFEST).read_bytes()
        with contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(cc, "files_for", meanwhile), \
                self.assertRaisesRegex(cc.CorpusError, "no commit holds"):
            cc.resolve(repo.work)
        self.assertEqual(execute(repo.work / "pla_watch.db", "SELECT summary_english FROM articles "
                                                             "WHERE id=7000"), [("late",)])
        self.assertEqual((repo.work / store.MANIFEST).read_bytes(), before)

    def test_resolve_does_not_guess_which_side_is_mains(self):
        repo = self.stop("merge")
        repo.git("update-ref", "-d", "refs/remotes/origin/main")
        with self.assertRaisesRegex(cc.CorpusError, "git fetch origin main"):
            cc.resolve(repo.work)

    def test_one_branch_at_a_time(self):
        repo = self.stop("merge")
        head = repo.work / ".git/MERGE_HEAD"
        head.write_text(head.read_text() * 2)
        with self.assertRaisesRegex(cc.CorpusError, "one branch at a time"):
            cc.resolve(repo.work)

    def test_a_cherry_pick_keeps_both_sides(self):
        repo = corpus_repo(self)
        repo.overtake()
        repo.collect("mine")
        repo.commit("mine")
        mine = repo.git("rev-parse", "HEAD")
        repo.git("fetch", "-q")
        repo.git("checkout", "-q", "origin/main")
        store.open_corpus(repo.work)
        subprocess.run(["git", "cherry-pick", mine], cwd=str(repo.work),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with contextlib.redirect_stdout(io.StringIO()):
            cc.resolve(repo.work)
        self.assertEqual(execute(repo.work / "pla_watch.db", "SELECT id FROM articles WHERE id>=7000"),
                         [(7000,), (7001,), (7002,)])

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
        aside(repo.work)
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
        (repo.work / "corpus/pages").mkdir(parents=True)
        repo.git("checkout", "-q", "-f", "-b", "after", old)
        with contextlib.redirect_stdout(io.StringIO()):
            shutil.rmtree(repo.work / "corpus", ignore_errors=True)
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
        self.assertEqual(cc.check("HEAD~1", "HEAD", self.root)[0][0], "lineage")
        self.repo.git("checkout", "-q", "HEAD~3", "--", "corpus")
        self.repo.git("commit", "-q", "--amend", "-m", "staler")
        self.assertEqual(cc.check("HEAD~1", "HEAD", self.root)[0][0], "lineage")

    def test_an_accepted_loss_is_printed(self):
        execute(self.db, "UPDATE articles SET summary_english='x' WHERE id=7000")
        self.repo.commit("summary")
        execute(self.db, "UPDATE articles SET summary_english=NULL WHERE id=7000")
        with self.assertRaisesRegex(cc.CorpusError, "summary_english is now empty: erased:7000"):
            cc.pack(self.root, "test")
        self.repo.commit("wipe\n\nCorpus-Accept: erased:7000", allow=["erased:7000"])
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            self.assertEqual(cc.check("HEAD~1", "HEAD", self.root), [])
        self.assertIn("ACCEPTED LOSS 1 article(s) whose summary_english", said.getvalue())

    def test_accepting_one_loss_does_not_accept_another(self):
        execute(self.db, "UPDATE articles SET summary_english='x', model_id='m' WHERE id=7000")
        self.repo.commit("summary")
        execute(self.db, "UPDATE articles SET summary_english=NULL WHERE id=7000")
        execute(self.db, "UPDATE articles SET analyzed_at=NULL WHERE id=7000")
        self.repo.commit("wipe\n\nCorpus-Accept: erased:7000", allow=["erased:7000", "decision:7000"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual([l[:2] for l in cc.check("HEAD~1", "HEAD", self.root)], [("decision", "7000")])

    def test_it_runs_before_anything_is_installed(self):
        """The pull request job checks the corpus before `pip install`."""
        insert(self.db, "regional_official_source_links", **afp(9001))
        self.repo.commit("link")
        execute(self.db, "DELETE FROM regional_official_source_links")
        row = "row:regional_official_source_links/ph_afp_articles/afp:9001"
        self.repo.commit("remove\n\nCorpus-Accept: " + row, allow=[row])
        done = subprocess.run([sys.executable, "-S", "-c", (
            "import sys; sys.path.insert(0, %r)\n"
            "from scripts import corpus_commit as cc\n"
            "sys.exit(len(cc.check('HEAD~1', 'HEAD', %r)))") % (str(REPO_ROOT), str(self.root))],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("ACCEPTED LOSS", done.stdout)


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

    def test_work_done_since_is_kept(self):
        """Attempts, holds, and a decision or summary the earlier database had not reached."""
        add_article(self.db, 7002, 60, "pending")
        insert(self.db, "korea_corpus_admissions", **korea(7000, 1, "retryable"))
        execute(self.db, "UPDATE articles SET title_translation_attempts=1 WHERE id=7000")
        self.repo.commit("earlier")
        execute(self.db, "UPDATE articles SET passed_relevance=1, analyzed_at='t', "
                         "summary_english='since' WHERE id=7002")
        execute(self.db, "INSERT INTO article_categories VALUES (7002, 1)")
        execute(self.db, "UPDATE articles SET title_translation_attempts=3 WHERE id=7000")
        execute(self.db, "UPDATE korea_corpus_admissions SET processing_attempts=4, "
                         "processing_state='paused'")
        self.repo.commit("since")
        out = self.restore()
        self.assertEqual(execute(self.db, "SELECT summary_english, passed_relevance FROM articles "
                                          "WHERE id=7002"), [("since", 1)])
        self.assertEqual(execute(self.db, "SELECT category_id FROM article_categories "
                                          "WHERE article_id=7002"), [(1,)])
        self.assertEqual(execute(self.db, "SELECT title_translation_attempts FROM articles "
                                          "WHERE id=7000"), [(3,)])
        self.assertEqual(execute(self.db, "SELECT processing_attempts, processing_state FROM "
                                          "korea_corpus_admissions"), [(4, "paused")])
        self.assertIn("STAYS korea_corpus_admissions korea-policy:156790001: attempts made since", out)

    def test_what_was_held_or_withdrawn_since_is_not_released_again(self):
        insert(self.db, "singapore_mindef_source_records", **mindef("release"))
        insert(self.db, "daily_machine_records", **machine("release"))
        insert(self.db, "korea_corpus_admissions", **korea(7000))
        self.repo.commit("released")
        execute(self.db, "UPDATE daily_machine_records SET publication_state='held'")
        execute(self.db, "UPDATE singapore_mindef_source_records SET public_scope='held'")
        execute(self.db, "UPDATE korea_corpus_admissions SET state='withdrawn'")
        execute(self.db, "UPDATE articles SET summary_english='damaged again' WHERE id=7000")
        self.repo.commit("held")
        out = self.restore()
        self.assertEqual(out.count("held or withdrawn since"), 3, out)
        for table, column in (("daily_machine_records", "publication_state"),
                              ("singapore_mindef_source_records", "public_scope"),
                              ("korea_corpus_admissions", "state")):
            self.assertIn(execute(self.db, "SELECT %s FROM %s" % (column, table)),
                          ([("held",)], [("withdrawn",)]))
        self.assertEqual(execute(self.db, "SELECT summary_english FROM articles WHERE id=7000"),
                         [("damaged",)])

    def test_categories_go_back_whole_and_are_named(self):
        execute(self.db, "INSERT INTO article_categories VALUES (7000, 1)")
        self.repo.commit("earlier")
        execute(self.db, "UPDATE article_categories SET category_id=2 WHERE article_id=7000")
        self.repo.commit("wrong category")
        self.assertIn("RETURNS articles/7000 to its earlier categories", self.restore())
        self.assertEqual(execute(self.db, "SELECT category_id FROM article_categories "
                                          "WHERE article_id=7000"), [(1,)])

    def test_a_database_from_an_earlier_schema_gives_only_what_it_held(self):
        """Fewer tables and columns, and a source with another number."""
        slug = "SELECT s.slug FROM articles a JOIN sources s ON s.id=a.source_id WHERE a.id=7000"
        before = execute(self.db, slug)
        earlier = self.repo.tmp / "earlier.db"
        cc.export("HEAD~1", earlier, self.root)
        execute(earlier, "DROP TABLE korea_corpus_admissions")
        execute(earlier, "ALTER TABLE articles DROP COLUMN processing_reason")
        execute(earlier, "UPDATE sources SET id=id+500")
        execute(earlier, "UPDATE articles SET source_id=source_id+500")
        insert(self.db, "korea_corpus_admissions", **korea(7000, 1, "retryable"))
        execute(self.db, "UPDATE articles SET processing_reason='kept' WHERE id=7000")
        self.repo.commit("since")
        with mock.patch.object(cc, "export", lambda ref, path, root: shutil.copyfile(earlier, path)):
            self.restore()
        self.assertEqual(execute(self.db, "SELECT summary_english, processing_reason FROM articles "
                                          "WHERE id=7000"), [("good", "kept")])
        self.assertEqual(execute(self.db, slug), before)
        self.assertEqual(execute(self.db, "SELECT COUNT(*) FROM korea_corpus_admissions"), [(1,)])

    def test_a_restore_that_is_killed_can_be_run_again(self):
        with mock.patch.object(store, "open_locked", side_effect=KeyboardInterrupt):
            self.assertRaises(KeyboardInterrupt, self.restore)
        self.assertIn("No row changed", self.restore())
        self.assertEqual(execute(self.db, "SELECT summary_english FROM articles WHERE id=7000"), [("good",)])

    def test_a_packed_change_is_committed_before_a_restore_replaces_it(self):
        execute(self.db, "UPDATE articles SET summary_english='only here' WHERE id=7000")
        with contextlib.redirect_stdout(io.StringIO()):
            cc.pack(self.root)
        for exact in (False, True):
            with self.assertRaisesRegex(cc.CorpusError, "no commit does"):
                self.restore(exact=exact, decision="test")
        self.assertEqual(execute(self.db, "SELECT summary_english FROM articles WHERE id=7000"),
                         [("only here",)])

    def test_an_analysis_finished_since_is_kept(self):
        """Screening had already accepted the article then."""
        add_article(self.db, 7002, 60, "pending")
        execute(self.db, "UPDATE articles SET passed_relevance=1 WHERE id=7002")
        self.repo.commit("accepted")
        execute(self.db, "UPDATE articles SET analyzed_at='t', summary_english='since' WHERE id=7002")
        execute(self.db, "INSERT INTO article_categories VALUES (7002, 1)")
        self.repo.commit("analysed")
        self.assertNotIn("LOSES", self.restore())
        self.assertEqual(execute(self.db, "SELECT summary_english, analyzed_at FROM articles "
                                          "WHERE id=7002"), [("since", "t")])

    def test_a_row_removed_since_is_named_and_a_withdrawn_link_stays_away(self):
        for n, ident in ((1, "d-1"), (2, "d-2")):
            insert(self.db, "regional_official_source_links", **vietnam(ident, n))
        self.repo.commit("links")
        execute(self.db, "DELETE FROM regional_official_source_links")
        self.repo.commit("removed", allow=[
            "row:regional_official_source_links/vn_vpcp_official_documents_vi/d-%d" % n for n in (1, 2)])
        with mock.patch.object(cc, "_withdrawn", return_value={"vn_vpcp_official_documents_vi/d-1"}):
            out = self.restore()
        self.assertIn("STAYS regional_official_source_links vn_vpcp_official_documents_vi/d-1: withdrawn", out)
        self.assertIn("RETURNS regional_official_source_links/vn_vpcp_official_documents_vi/d-2, removed", out)
        self.assertEqual(execute(self.db, "SELECT source_identity FROM regional_official_source_links"),
                         [("d-2",)])

    def test_every_value_that_goes_back_is_named(self):
        self.assertIn("RETURNS articles/7000 to its earlier summary_english", self.restore())

    def test_an_exact_restore_names_each_loss_and_needs_a_decision(self):
        with self.assertRaisesRegex(cc.CorpusError, "--decision"):
            self.restore(exact=True)
        self.assertFalse(store.changed(self.root))
        out = self.restore(exact=True, decision="DECISION_LOG-2026-12-24")
        self.assertIn("article(s) missing or renumbered: article:7001", out)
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
        return cc.described(cc.regressions(self.old, self.new, allow))

    def test_an_unchanged_or_extended_database_passes(self):
        self.assertEqual(cc.regressions(self.old, self.new), [])
        add_article(self.new, 7001, 60, "new")
        self.assertEqual(self.after("UPDATE articles SET summary_english='edited' WHERE id=7000"), [])

    def test_an_older_database_is_refused(self):
        add_article(self.old, 7001, 60, "later")
        self.assertIn("article(s) missing", cc.described(cc.regressions(self.old, self.new))[0])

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

    def test_other_losses_in_any_table_are_named(self):
        insert(self.old, "korea_corpus_admissions", **dict(korea(7000, 2, "retryable"),
               processing_reason="timeout", qa_version="q1"))
        insert(self.old, "regional_official_source_links", **afp(9001))
        execute(self.old, "UPDATE articles SET title_translation_attempts=2, "
                          "title_translation_attempt_source=? WHERE id=7000", SHA)
        for sql, reason in (
                ("UPDATE korea_corpus_admissions SET processing_reason=NULL", None),
                ("UPDATE korea_corpus_admissions SET qa_version=NULL", "erased:korea_corpus_admissions/"),
                ("UPDATE korea_corpus_admissions SET processing_attempts=0", "attempts:korea_corpus"),
                ("UPDATE articles SET title_translation_attempts=1 WHERE id=7000", "headline attempts"),
                ("UPDATE articles SET source_id=(SELECT id FROM sources WHERE slug='mod_china') "
                 "WHERE id=7000", "attribution:7000"),
                ("DELETE FROM regional_official_source_links", "row:regional_official_source_links/")):
            with self.subTest(sql):
                shutil.copyfile(self.old, self.new)
                said = " ".join(self.after(sql))
                self.assertIn(reason, said) if reason else self.assertEqual(said, "")

    def test_a_guard_no_migration_makes_is_still_missed(self):
        """core.mindef_public_boundary makes its triggers when it separates a source."""
        execute(self.old, "CREATE TRIGGER mindef_public_x BEFORE DELETE ON sources BEGIN SELECT 1; END")
        self.assertIn("schema:mindef_public_x", cc.described(cc.regressions(self.old, self.new))[0])

    def test_a_table_rebuilt_without_its_check_is_named(self):
        for path, check in ((self.old, " CHECK(n>0)"), (self.new, "")):
            execute(path, "CREATE TABLE guarded (n INTEGER PRIMARY KEY%s)" % check)
        self.assertIn("schema:guarded", cc.described(cc.regressions(self.old, self.new))[0])
        shutil.copyfile(self.old, self.new)
        self.assertEqual(self.after("ALTER TABLE guarded ADD COLUMN more TEXT"), [])

    def test_a_pending_article_may_be_turned_down(self):
        execute(self.old, "UPDATE articles SET analyzed_at=NULL WHERE id=7000")
        shutil.copyfile(self.old, self.new)
        self.assertEqual(self.after("UPDATE articles SET passed_relevance=0 WHERE id=7000"), [])

    def test_a_document_whose_new_title_left_the_subjects_loses_its_link(self):
        family, ident = "vn_vpcp_official_documents_vi", "d-1"

        def version(path, subject, sha):
            insert(path, "official_document_versions", source_family=family, source_identity=ident,
                   metadata_sha256=sha, metadata_json=json.dumps({"subject": subject}),
                   capture_sha256=SHA, first_observed_utc="x", source_run="1-1", collector_commit=GIT)
        version(self.old, "quốc phòng", SHA)
        insert(self.old, "regional_official_source_links", **vietnam(ident, 1))
        shutil.copyfile(self.old, self.new)
        self.assertIn("row(s) missing", self.after("DELETE FROM regional_official_source_links")[0])
        version(self.new, "lễ hội", "c" * 64)
        self.assertEqual(cc.regressions(self.old, self.new), [])

    def test_desk_files_may_clear_what_they_set(self):
        """Every Daily copies desks/*/manifest.json into these tables."""
        execute(self.old, "UPDATE sources SET notes='n', silence_threshold_days=3")
        shutil.copyfile(self.old, self.new)
        self.assertEqual(self.after("UPDATE sources SET notes=NULL, silence_threshold_days=NULL"), [])
        self.assertIn("row:sources/", " ".join(self.after("DELETE FROM sources WHERE slug='mod_china'")))

    def test_a_held_record_may_lose_what_only_an_admitted_one_needs(self):
        insert(self.old, "korea_corpus_admissions", **korea(7000))
        shutil.copyfile(self.old, self.new)
        clear = "UPDATE korea_corpus_admissions SET document_heading_sha256=NULL"
        self.assertEqual(self.after(clear + ", state='held', hold_reason='changed'"), [])

    def test_no_article_field_is_emptied_and_no_pause_lifted_unseen(self):
        execute(self.old, "UPDATE articles SET prompt_version='p', processing_state='paused', "
                          "analyzed_at=NULL WHERE id=7000")
        for sql, reason in (
                ("UPDATE articles SET prompt_version=NULL WHERE id=7000", "erased:7000"),
                ("UPDATE articles SET scrape_run_id=NULL WHERE id=7000", "erased:7000"),
                ("UPDATE articles SET processing_state=NULL WHERE id=7000", "hold:7000"),
                ("UPDATE articles SET processing_state='retriable' WHERE id=7000", "hold:7000"),
                ("UPDATE articles SET processing_state=NULL, analyzed_at='now' WHERE id=7000", None)):
            with self.subTest(sql):
                shutil.copyfile(self.old, self.new)
                said = " ".join(self.after(sql))
                self.assertIn(reason, said) if reason else self.assertEqual(said, "")

    def test_a_pinned_original_must_stay(self):
        """While its record is released: a withdrawal takes it along."""
        from core import daily_record_originals
        insert(self.old, "regional_official_source_links", **dict(afp(1), source_identity="pinned"))
        insert(self.old, "daily_machine_records", **dict(machine("pinned"), source_family="ph_afp_articles",
                                                         summary="The AFP said a synthetic thing."))
        with contextlib.closing(sqlite3.connect(str(self.old))) as con:
            for name, in con.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND "
                                     "tbl_name='daily_record_originals'").fetchall():
                con.execute("DROP TRIGGER " + name)
            cols = [r[1] for r in con.execute("PRAGMA table_info(daily_record_originals)")]
            con.execute("PRAGMA ignore_check_constraints=ON")
            con.execute("INSERT INTO daily_record_originals VALUES (%s)" % ",".join("?" * len(cols)),
                        ["ph_afp_articles", "pinned"] + [SHA] * (len(cols) - 2))
            con.commit()
            con.execute("PRAGMA journal_mode=DELETE")
        shutil.copyfile(self.old, self.new)
        execute(self.new, "DELETE FROM daily_record_originals")
        with mock.patch.object(daily_record_originals, "load_pins",
                               return_value={"ph_afp_articles": {"pinned": {}}}):
            self.assertIn("pinned original(s)", cc.described(cc.regressions(self.old, self.new))[0])
            self.assertEqual(self.after("UPDATE daily_machine_records SET publication_state='held'"), [])
        with mock.patch.object(daily_record_originals, "load_pins", return_value={}):
            self.assertEqual(cc.regressions(self.old, self.new), [])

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
