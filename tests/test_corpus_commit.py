"""
A finished Daily reaches main, or is kept; an older database never replaces it.

Real Git repositories and the production schema, in temporary folders. No
network, no model, no production file.
"""

from __future__ import annotations

import contextlib
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import corpus_commit as cc
from tests.test_reconcile import add_article, add_run, build_legacy_db, migrate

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
        shutil.copyfile(_seed(), self.work / "pla_watch.db")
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

    def overtake(self, sql=None):
        """Another writer publishes first: a colliding article, or `sql`."""
        self.clone(self.other)
        if sql:
            execute(self.other / "pla_watch.db", sql)
        else:
            self.collect("other", at=self.other)
        self.git("commit", "-qam", "other writer", at=self.other)
        self.git("push", "-q", "origin", "HEAD:main", at=self.other)

    def published(self, ref="origin/main"):
        """{article tag: id} at a ref, read from Git."""
        self.git("fetch", "-q")
        path = self.tmp / "read.db"
        cc.blob_to(ref, path, cwd=str(self.work))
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
        cc.save(self.saved, cwd=str(self.repo.work))

    def persist(self):
        return cc.persist(self.saved, "9-1", "Persist collection", cwd=str(self.repo.work))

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
        self.repo.git("commit", "-qam", "Daily update")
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
        self.repo.git("commit", "-qam", "Daily update\n\nDaily-Run: 9-1")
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


class Regressions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.old, self.new = Path(tmp.name) / "old.db", Path(tmp.name) / "new.db"
        shutil.copyfile(_seed(), self.old)
        execute(self.old, "UPDATE articles SET processing_attempts=2 WHERE id=1")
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
