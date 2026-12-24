"""
A Daily that another writer overtakes keeps everything it admitted and tried.

The Daily commits pla_watch.db after a long run. When a link writer commits in
the meantime, git hands both databases to `scripts/reconcile_db.py`. Synthetic
rows in copies of a migrated database: no network, no model, no real text.
"""

from __future__ import annotations

import contextlib
import shutil
import sqlite3
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from migrations.versions import (m0008_korea_official_source_metadata as m0008,
                                 m0011_korea_dapa_metadata_source_separation as m0011)
from scripts.promote_shadow_records import PROVENANCE_DDL
from tests.test_reconcile import add_article, add_run, build_legacy_db, digest, migrate, rdb

SHA, GIT = "a" * 64, "b" * 40


def run(path, sql, *args):
    """One statement, left in the file itself: the cases copy files, not logs."""
    with contextlib.closing(sqlite3.connect(str(path))) as con:
        rows = con.execute(sql, args).fetchall()
        con.commit()
        con.execute("PRAGMA journal_mode=DELETE")
        return rows


def insert(path, table, **row):
    run(path, "INSERT INTO %s (%s) VALUES (%s)" % (
        table, ",".join(row), ",".join("?" * len(row))), *row.values())


def mindef(slug, **over):
    return dict(dict(
        source_identity=slug, publisher_posted_date="2026-12-17",
        canonical_official_url="https://www.mindef.gov.sg/news-and-events/latest-releases/%s/" % slug,
        source_git_commit=GIT, metadata_version_sha256=SHA, content_sha256=SHA,
        capture_sha256=SHA, title_sha256=SHA, first_seen_run="1-1", official_issuer="sg_mindef",
        public_scope="official_link_only", admitted_at_utc="2026-12-18T00:00:00Z"), **over)


def machine(slug):
    return dict(source_family="sg_mindef_releases", source_identity=slug,
                metadata_version_sha256=SHA, content_sha256=SHA, capture_sha256=SHA,
                source_git_commit=GIT, source_run="1-1", summary="MINDEF said a synthetic thing.",
                categories_json="[]", model_flagged=0, model_id="m", prompt_version="v",
                quality_sha256=SHA, policy_sha256=SHA)


def afp(number, seen="1-1"):
    return dict(source_family="ph_afp_articles", source_identity="afp:%d" % number,
                desk="philippines", publisher_posted_date="2026-12-18",
                canonical_official_url="https://www.afp.mil.ph/news/synthetic-%d" % number,
                official_issuer="ph_afp", official_publisher="ph_afp", source_git_commit=GIT,
                metadata_version_sha256=SHA, first_seen_run=seen,
                release_scope="official_link_only", release_proof_sha256=SHA,
                released_at_utc="2026-12-18T00:00:00Z")


def korea(article_id, attempts=0, state="pending"):
    return dict(source_identity="korea-policy:156790001", article_id=article_id,
                canonical_official_url="https://www.korea.kr/briefing/pressReleaseView.do?newsId=156790001",
                publisher_posted_date="2026-12-17", original_text_sha256=SHA,
                document_heading_sha256=SHA, release_decision_sha256=SHA, policy_sha256=SHA,
                bridge_version="1", state="admitted", processing_state=state,
                processing_attempts=attempts, first_seen_at_utc="x", updated_at_utc="x")


class OvertakenDaily(unittest.TestCase):
    """`origin` is the other writer's commit; `local` is the Daily's."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base, self.origin, self.local, self.out = (
            Path(tmp.name) / n for n in ("base.db", "origin.db", "local.db", "out.db"))
        build_legacy_db(self.base)
        migrate(self.base)
        run(self.base, "SELECT 1")

    def fork(self):
        shutil.copyfile(self.base, self.origin)
        shutil.copyfile(self.base, self.local)

    def merge(self):
        before = [digest(p) for p in (self.base, self.origin, self.local)]
        con, report = rdb.reconcile(*map(str, (self.base, self.origin, self.local, self.out)))
        problems = rdb.gates(con, *map(str, (self.origin, self.local, self.out)))
        con.close()
        self.assertEqual(problems, [])
        self.assertEqual(before, [digest(p) for p in (self.base, self.origin, self.local)])
        return report

    def test_korea_links_merge_across_the_0027_table_rebuild(self):
        """One side still has the table from before 0027; the other holds a PDF link
        and one without captured text."""
        def link(news_id, issuer, **over):
            prefix = "korea-policy:" if issuer == "kr_mnd" else "korea-dapa-policy:"
            return dict(dict(
                source_identity=prefix + news_id, publisher_posted_date="2026-12-17",
                canonical_official_url="https://www.korea.kr/briefing/pressReleaseView.do?newsId=" + news_id,
                source_git_commit=GIT, source_db_sha256=SHA, candidate_version_sha256=SHA,
                original_title_sha256=SHA, original_text_sha256=SHA, publisher_html_sha256=SHA,
                original_hwpx_sha256=SHA, official_issuer=issuer, official_republisher="kr_policy_briefing",
                source_language="ko", authority_tier="B", originality="syndicated",
                public_scope="official_link_only", admitted_at_utc="2026-12-18T00:00:00Z",
                released_at_utc="2026-12-18T00:00:00Z"), **over)
        table = "korea_official_source_records"
        insert(self.base, table, **link("156790001", "kr_mnd"))
        self.fork()
        # Give the base and the published side the 0011 table back.
        for path in (self.base, self.origin):
            names = [r[1] for r in run(path, "PRAGMA table_info(%s)" % table)
                     if r[1] not in m0008.COLUMNS_0027]
            rows = run(path, "SELECT %s FROM %s" % (",".join(names), table))
            run(path, "DROP TABLE " + table)
            run(path, m0011.SCHEMA.replace(m0011.TEMP, table))
            for row in rows:
                insert(path, table, **dict(zip(names, row)))
            run(path, "DELETE FROM schema_migrations WHERE version>='0027'")
        insert(self.origin, table, **link("156790002", "kr_dapa"))
        insert(self.local, table, **link("156790003", "kr_mnd", original_document_format="pdf",
                                         original_hwpx_sha256=None, original_pdf_sha256=SHA))
        insert(self.local, table, **link("156790004", "kr_mnd", original_document_format="not_captured",
                                         original_title_sha256=None, original_text_sha256=None,
                                         original_hwpx_sha256=None))
        merged = [("korea-dapa-policy:156790002", "hwpx", SHA, None),
                  ("korea-policy:156790001", "hwpx", SHA, None),
                  ("korea-policy:156790003", "pdf", None, SHA),
                  ("korea-policy:156790004", "not_captured", None, None)]
        for origin, local in ((self.origin, self.local), (self.local, self.origin)):
            self.origin, self.local = origin, local
            self.out.unlink(missing_ok=True)
            self.merge()
            self.assertEqual(run(self.out, "SELECT source_identity,original_document_format,"
                                 "original_hwpx_sha256,original_pdf_sha256 FROM %s ORDER BY 1" % table),
                             merged)

    def test_a_link_and_its_paid_explanation_survive_another_writers_commit(self):
        self.fork()
        insert(self.origin, "regional_official_source_links", **afp(9001))
        insert(self.local, "singapore_mindef_source_records", **mindef("17dec26-nr"))
        insert(self.local, "daily_machine_records", **machine("17dec26-nr"))
        self.merge()
        self.assertEqual(run(self.out, "SELECT source_identity FROM daily_machine_records"),
                         [("17dec26-nr",)])
        self.assertEqual(run(self.out, "SELECT source_identity FROM singapore_mindef_source_records"),
                         [("17dec26-nr",)])
        self.assertEqual(run(self.out, "SELECT source_identity FROM regional_official_source_links"),
                         [("afp:9001",)])

    def test_merging_the_result_again_changes_nothing(self):
        self.fork()
        insert(self.origin, "regional_official_source_links", **afp(9001))
        insert(self.local, "singapore_mindef_source_records", **mindef("17dec26-nr"))
        self.merge()
        shutil.copyfile(self.out, self.origin)
        self.out.unlink()
        merged = digest(self.origin)
        self.merge()
        with contextlib.closing(sqlite3.connect(str(self.out))) as con:
            con.execute("PRAGMA journal_mode=DELETE")
            con.execute("ATTACH ? AS before", (str(self.origin),))
            for table, in con.execute("SELECT name FROM before.sqlite_master WHERE type='table' "
                                      "AND name NOT LIKE 'sqlite_%'").fetchall():
                self.assertEqual(con.execute(f"SELECT * FROM {table} EXCEPT SELECT * FROM "
                                             f"before.{table}").fetchall(), [], table)
        self.assertEqual(digest(self.origin), merged)

    def test_a_withdrawal_on_either_side_is_kept(self):
        insert(self.base, "singapore_mindef_source_records", **mindef("16dec26-nr"))
        insert(self.base, "singapore_mindef_source_records", **mindef("17dec26-nr"))
        self.fork()
        run(self.local, "UPDATE singapore_mindef_source_records SET public_scope='held' "
                        "WHERE source_identity='16dec26-nr'")
        run(self.origin, "UPDATE singapore_mindef_source_records SET public_scope='held' "
                         "WHERE source_identity='17dec26-nr'")
        self.merge()
        self.assertEqual(run(self.out, "SELECT DISTINCT public_scope FROM "
                                       "singapore_mindef_source_records"), [("held",)])

    def test_an_explanation_one_side_holds_stays_held(self):
        for slug in ("16dec26-nr", "17dec26-nr"):
            insert(self.base, "singapore_mindef_source_records", **mindef(slug))
            insert(self.base, "daily_machine_records", **machine(slug))
        self.fork()
        for path, slug in ((self.local, "16dec26-nr"), (self.origin, "17dec26-nr")):
            run(path, "UPDATE daily_machine_records SET publication_state='held' "
                      "WHERE source_identity=?", slug)
        self.merge()
        self.assertEqual(run(self.out, "SELECT source_identity, publication_state FROM "
                                       "daily_machine_records ORDER BY 1"),
                         [("16dec26-nr", "held"), ("17dec26-nr", "held")])

    def test_a_row_changed_differently_on_both_sides_is_named_and_mains_stays(self):
        insert(self.base, "regional_official_source_links", **afp(9001))
        self.fork()
        for path, day in ((self.origin, "2026-12-01"), (self.local, "2026-12-02")):
            run(path, "UPDATE regional_official_source_links SET publisher_posted_date=?", day)
        self.assertEqual(self.merge()["both_changed"], [
            "regional_official_source_links ph_afp_articles/afp:9001: publisher_posted_date"])
        self.assertEqual(run(self.out, "SELECT publisher_posted_date FROM "
                                       "regional_official_source_links"), [("2026-12-01",)])

    def test_two_runs_that_admit_the_same_link_do_not_conflict(self):
        """A failed Daily and its retry differ in when, not in what."""
        self.fork()
        for path, seen in ((self.origin, "1-1"), (self.local, "2-1")):
            insert(path, "regional_official_source_links", **dict(
                afp(9001, seen), released_at_utc="2026-12-18T0%s:00:00Z" % seen[0]))
        self.assertEqual(self.merge()["both_changed"], [])

    def test_a_link_main_withdrew_does_not_stop_a_run_that_explained_it(self):
        insert(self.base, "singapore_mindef_source_records", **mindef("16dec26-nr"))
        self.fork()
        run(self.origin, "DELETE FROM singapore_mindef_source_records")
        insert(self.local, "daily_machine_records", **machine("16dec26-nr"))
        self.assertIn("parent_missing", self.merge()["both_changed"][0])

    def test_korea_attempts_follow_the_article_to_its_published_id(self):
        self.fork()
        add_run(self.origin, 60)
        add_article(self.origin, 7000, 60, "other-writer")
        add_run(self.local, 61)
        add_article(self.local, 7000, 61, "korea")
        insert(self.local, "korea_corpus_admissions", **korea(7000, 2, "retryable"))
        self.merge()
        self.assertEqual(run(self.out, "SELECT a.url, k.processing_attempts FROM "
                                       "korea_corpus_admissions k JOIN articles a ON a.id=k.article_id"),
                         [("http://www.81.cn/x/korea.html", 2)])
        self.assertEqual(run(self.out, "SELECT COUNT(*) FROM articles WHERE id=7000 "
                                       "AND url LIKE '%other-writer%'"), [(1,)])

    def test_attempt_counts_are_never_reset_by_a_merge(self):
        add_run(self.base, 60)
        for n, tag in ((7000, "tried"), (7001, "both")):
            add_article(self.base, n, 60, tag)
        self.fork()
        insert(self.origin, "regional_official_source_links", **afp(9001))
        run(self.local, "UPDATE articles SET processing_state='retriable', processing_attempts=2, "
                        "title_translation_attempts=3, title_translation_attempt_source=?", SHA)
        # Another side that also worked on an article keeps its own count.
        run(self.origin, "UPDATE articles SET processing_attempts=4 WHERE id=7001")
        self.merge()
        self.assertEqual(run(self.out, "SELECT processing_attempts, title_translation_attempts "
                                       "FROM articles WHERE id IN (7000,7001) ORDER BY id"),
                         [(2, 3), (4, 3)])

    def decided(self, *tags):
        """Articles main has already screened and summarised."""
        add_run(self.base, 60)
        for n, tag in enumerate(tags, 7000):
            add_article(self.base, n, 60, tag)
        run(self.base, "UPDATE articles SET passed_relevance=1, analyzed_at='x', "
                       "summary_english='first', model_id='m1' WHERE id>=7000")
        run(self.base, "INSERT INTO article_categories SELECT id, 1 FROM articles WHERE id>=7000")
        self.fork()
        insert(self.origin, "regional_official_source_links", **afp(9001))

    def test_a_correction_to_a_decided_article_is_kept(self):
        """It used to vanish with every gate green, and git dropped the commit."""
        self.decided("summary", "body", "category", "untouched")
        run(self.local, "UPDATE articles SET summary_english='corrected', model_id='m2' WHERE id=7000")
        run(self.local, "UPDATE articles SET text_original='repaired', content_hash='h2', "
                        "title_english='Headline' WHERE id=7001")
        run(self.local, "UPDATE article_categories SET category_id=2 WHERE article_id=7002")
        report = self.merge()
        self.assertEqual(report["both_changed"], [])
        self.assertEqual(
            run(self.out, "SELECT summary_english, model_id, text_original, title_english, "
                          "(SELECT group_concat(category_id) FROM article_categories WHERE article_id=a.id) "
                          "FROM articles a WHERE id>=7000 ORDER BY id"),
            [("corrected", "m2", "body summary", None, "1"),
             ("first", "m1", "repaired", "Headline", "1"),
             ("first", "m1", "body category", None, "2"),
             ("first", "m1", "body untouched", None, "1")])

    def test_when_both_sides_edit_one_article_main_wins_and_it_is_named(self):
        self.decided("both")
        run(self.origin, "UPDATE articles SET summary_english='theirs' WHERE id=7000")
        run(self.local, "UPDATE articles SET summary_english='mine', title_english='Kept' "
                        "WHERE id=7000")
        report = self.merge()
        self.assertEqual(report["both_changed"], ["article 7000: summary_english"])
        # The headline was edited on one side only, so it is not part of the conflict.
        self.assertEqual(run(self.out, "SELECT summary_english, title_english FROM articles "
                                       "WHERE id=7000"), [("theirs", "Kept")])

    def test_the_gate_catches_a_dropped_edit(self):
        self.decided("summary")
        run(self.local, "UPDATE articles SET summary_english='corrected' WHERE id=7000")
        with unittest.mock.patch.object(rdb, "merge_articles"):
            con, _ = rdb.reconcile(*map(str, (self.base, self.origin, self.local, self.out)))
        problems = rdb.gates(con, *map(str, (self.origin, self.local, self.out)))
        con.close()
        self.assertTrue(any("lost in the merge" in p for p in problems), problems)

    def test_a_table_no_rule_names_is_carried(self):
        """The next migration's table, and the small ones nobody listed."""
        run(self.base, "CREATE TABLE added_next_year (name TEXT PRIMARY KEY, value TEXT)")
        for name in ("changed", "removed", "theirs"):
            insert(self.base, "added_next_year", name=name, value="old")
        self.fork()
        run(self.origin, "UPDATE added_next_year SET value='main' WHERE name='theirs'")
        run(self.local, "UPDATE added_next_year SET value='new' WHERE name='changed'")
        run(self.local, "DELETE FROM added_next_year WHERE name='removed'")
        insert(self.local, "added_next_year", name="added", value="new")
        insert(self.local, "categories", slug="new-topic", display_name="New topic")
        run(self.local, "UPDATE sources SET notes='moved' WHERE slug='pla_daily'")
        self.assertEqual(self.merge()["both_changed"], [])
        self.assertEqual(run(self.out, "SELECT name, value FROM added_next_year ORDER BY name"),
                         [("added", "new"), ("changed", "new"), ("theirs", "main")])
        self.assertEqual(run(self.out, "SELECT COUNT(*) FROM categories WHERE slug='new-topic'"), [(1,)])
        self.assertEqual(run(self.out, "SELECT notes FROM sources WHERE slug='pla_daily'"), [("moved",)])

    def test_a_row_both_sides_changed_in_such_a_table_is_named(self):
        run(self.base, "CREATE TABLE added_next_year (name TEXT PRIMARY KEY, value TEXT)")
        insert(self.base, "added_next_year", name="n", value="old")
        self.fork()
        run(self.origin, "UPDATE added_next_year SET value='main'")
        run(self.local, "UPDATE added_next_year SET value='mine'")
        self.assertEqual(self.merge()["both_changed"], ["added_next_year n: value"])
        self.assertEqual(run(self.out, "SELECT value FROM added_next_year"), [("main",)])

    def test_one_number_given_to_two_different_rows_stops_the_merge(self):
        run(self.base, "CREATE TABLE counted (id INTEGER PRIMARY KEY, value TEXT)")
        self.fork()
        insert(self.origin, "counted", id=1, value="main")
        insert(self.local, "counted", id=1, value="mine")
        with self.assertRaisesRegex(ValueError, "would lose 1 change.*counted 1"):
            self.merge()

    def test_an_article_deleted_without_a_retirement_stops_the_merge(self):
        self.decided("kept")
        run(self.local, "DELETE FROM article_categories WHERE article_id=7000")
        run(self.local, "DELETE FROM articles WHERE id=7000")
        with self.assertRaisesRegex(ValueError, "would lose 1 change.*deleted here"):
            self.merge()

    def test_attempts_on_both_sides_are_not_a_conflict_for_a_person(self):
        self.decided("tried")
        run(self.base, "UPDATE articles SET analyzed_at=NULL WHERE id=7000")
        self.fork()
        for path, count in ((self.origin, 2), (self.local, 1)):
            run(path, "UPDATE articles SET processing_attempts=?, processing_state='retriable', "
                      "processing_last_failed_at=? WHERE id=7000", count, "t%d" % count)
        self.assertEqual(self.merge()["both_changed"], [])

    def test_a_hold_is_not_lost_to_an_attempt_on_the_other_side(self):
        self.decided("held")
        run(self.base, "UPDATE articles SET analyzed_at=NULL WHERE id=7000")
        self.fork()
        run(self.origin, "UPDATE articles SET processing_attempts=2, processing_state='retriable' WHERE id=7000")
        run(self.local, "UPDATE articles SET processing_state='paused', "
                        "processing_reason='retry_budget_exhausted' WHERE id=7000")
        self.assertEqual(self.merge()["both_changed"],
                         ["article 7000: processing_state, processing_reason"])

    def pending(self, **origin):
        """An article awaiting its summary: the run finishes it, and main changes it too."""
        self.decided("pending")
        run(self.base, "UPDATE articles SET analyzed_at=NULL, summary_english=NULL, "
                       "text_english='old', processing_attempts=1 WHERE id=7000")
        self.fork()
        run(self.local, "UPDATE articles SET analyzed_at='now', summary_english='made', "
                        "processing_attempts=NULL WHERE id=7000")
        run(self.origin, "UPDATE articles SET %s WHERE id=7000" % ",".join(
            c + "=?" for c in origin), *origin.values())
        return self.merge()["both_changed"], run(
            self.out, "SELECT text_english, summary_english, passed_relevance, processing_attempts "
                      "FROM articles WHERE id=7000")[0]

    def test_a_finished_analysis_does_not_undo_a_correction_on_main(self):
        both, row = self.pending(text_english="corrected")
        self.assertEqual(row, ("corrected", None, 1, 1))
        self.assertIn("summary_english", both[0])

    def test_a_rejection_on_main_does_not_stop_the_run_that_accepted_it(self):
        both, row = self.pending(passed_relevance=0)
        self.assertEqual(row, ("old", None, 0, 1))
        self.assertIn("summary_english", both[0])

    def test_a_finished_analysis_ends_the_attempts_main_recorded(self):
        both, row = self.pending(processing_attempts=2)
        self.assertEqual((both, row), ([], ("old", "made", 1, None)))

    def test_main_keeps_the_desk_settings_it_changed_during_a_run(self):
        self.fork()
        run(self.origin, "UPDATE desks SET public_status='paused' WHERE desk_id='philippines'")
        self.assertEqual(self.merge()["both_changed"], [])
        self.assertEqual(run(self.out, "SELECT public_status FROM desks WHERE desk_id='philippines'"),
                         [("paused",)])

    def test_a_retirement_taken_back_stops_the_merge(self):
        insert(self.base, "retired_article_urls", url_sha256=SHA, original_article_id=6999,
               source_slug="pla_daily", retired_at="x", selection_sha256=SHA)
        self.fork()
        run(self.local, "DELETE FROM retired_article_urls")
        with self.assertRaisesRegex(ValueError, "retirement a+ .removed or changed here"):
            self.merge()

    def test_the_gate_catches_a_published_value_the_merge_changed(self):
        self.decided("kept")
        run(self.origin, "UPDATE articles SET summary_english='main' WHERE id=7000")
        con, _ = rdb.reconcile(*map(str, (self.base, self.origin, self.local, self.out)))
        con.execute("UPDATE main.articles SET summary_english='first' WHERE id=7000")
        con.commit()
        problems = rdb.gates(con, *map(str, (self.origin, self.local, self.out)))
        con.close()
        self.assertIn("1 published value(s) of summary_english changed by the merge", problems)

    def test_an_article_retired_on_main_takes_its_child_rows_along(self):
        from core.retired_article_urls import url_sha256
        self.decided("gone")
        run(self.base, "CREATE TABLE child (article_id INTEGER PRIMARY KEY, note TEXT)")
        self.fork()
        url = run(self.base, "SELECT url FROM articles WHERE id=7000")[0][0]
        run(self.origin, "DELETE FROM article_categories WHERE article_id=7000")
        run(self.origin, "DELETE FROM articles WHERE id=7000")
        insert(self.origin, "retired_article_urls", url_sha256=url_sha256(url),
               original_article_id=7000, source_slug="pla_daily", retired_at="x", selection_sha256=SHA)
        insert(self.local, "child", article_id=7000, note="late")
        run(self.local, "UPDATE articles SET summary_english='corrected' WHERE id=7000")
        report = self.merge()
        self.assertEqual(report["retired_edits"], [url])
        self.assertEqual(run(self.out, "SELECT COUNT(*) FROM child"), [(0,)])

    def test_the_first_failure_time_is_kept(self):
        self.decided("failed")
        run(self.local, "UPDATE articles SET processing_state='retriable', processing_attempts=1, "
                        "processing_first_failed_at='t1', processing_last_failed_at='t1' WHERE id=7000")
        self.merge()
        self.assertEqual(run(self.out, "SELECT processing_first_failed_at FROM articles WHERE id=7000"),
                         [("t1",)])

    def both_collected(self, tag="new"):
        """The run and its retry took in the same article, under different numbers."""
        self.fork()
        for path, run_id, number in ((self.origin, 60, 7000), (self.local, 61, 7005)):
            add_run(path, run_id)
            add_article(path, number, run_id, tag)

    def test_work_on_an_article_both_runs_collected_is_carried_where_main_has_none(self):
        for decided in ("passed_relevance=1, relevance_score=0.9, analyzed_at='x', summary_english='made', "
                        "is_significant=1", "passed_relevance=0, relevance_score=0.1",
                        "processing_state='retriable', processing_attempts=2",
                        "title_english='Headline'"):
            for path in (self.origin, self.local, self.out):
                path.unlink(missing_ok=True)
            with self.subTest(decided):
                self.both_collected()
                run(self.local, "UPDATE articles SET %s WHERE id=7005" % decided)
                self.assertEqual(self.merge()["both_changed"], [])
                where = decided.replace(", ", " AND ")
                self.assertEqual(run(self.out, "SELECT id FROM articles WHERE " + where), [(7000,)])

    def test_two_different_decisions_on_such_an_article_are_named(self):
        self.both_collected()
        run(self.origin, "UPDATE articles SET passed_relevance=1, relevance_score=0.9 WHERE id=7000")
        run(self.local, "UPDATE articles SET passed_relevance=0, relevance_score=0.1 WHERE id=7005")
        self.assertIn("article 7000: ", self.merge()["both_changed"][0])
        self.assertEqual(run(self.out, "SELECT passed_relevance FROM articles WHERE id=7000"), [(1,)])

    def test_a_headline_main_cleared_is_not_put_back(self):
        self.decided("wrong")
        run(self.base, "UPDATE articles SET title_english='Wrong', title_translation_source_sha256=? "
                       "WHERE id=7000", SHA)
        self.fork()
        run(self.origin, "UPDATE articles SET title_english=NULL, title_translation_source_sha256=NULL "
                         "WHERE id=7000")
        run(self.local, "UPDATE articles SET summary_english='later' WHERE id=7000")
        self.assertEqual(self.merge()["both_changed"], [])
        self.assertEqual(run(self.out, "SELECT title_english, title_translation_source_sha256, "
                                       "summary_english FROM articles WHERE id=7000"),
                         [(None, None, "later")])

    def test_a_reset_attempt_count_is_named_when_main_tried_again(self):
        self.decided("reset")
        run(self.base, "UPDATE articles SET title_translation_attempts=1 WHERE id=7000")
        self.fork()
        run(self.origin, "UPDATE articles SET title_translation_attempts=2 WHERE id=7000")
        run(self.local, "UPDATE articles SET title_translation_attempts=0 WHERE id=7000")
        self.assertEqual(self.merge()["both_changed"], ["article 7000: title_translation_attempts"])
        self.assertEqual(run(self.out, "SELECT title_translation_attempts FROM articles WHERE id=7000"),
                         [(2,)])

    def test_an_explanation_whose_source_main_revised_or_held_is_named(self):
        """Main's boundary triggers refuse the row; the rest of the run lands."""
        from migrations.versions import m0022_singapore_mindef_source_records as m0022
        for name, event in m0022.BOUNDARY_TRIGGERS:
            run(self.base, "DROP TRIGGER IF EXISTS " + name)
            run(self.base, m0022._boundary_trigger(name, event))
        for slug in ("16dec26-nr", "17dec26-nr"):
            insert(self.base, "singapore_mindef_source_records", **mindef(slug))
        insert(self.base, "daily_machine_records", **machine("16dec26-nr"))
        self.fork()
        run(self.origin, "UPDATE singapore_mindef_source_records SET public_scope='held' "
                         "WHERE source_identity='16dec26-nr'")
        run(self.origin, "UPDATE singapore_mindef_source_records SET metadata_version_sha256=? "
                         "WHERE source_identity='17dec26-nr'", "c" * 64)
        insert(self.local, "daily_machine_records", **machine("17dec26-nr"))
        run(self.local, "UPDATE daily_machine_records SET policy_sha256=? "
                        "WHERE source_identity='16dec26-nr'", "d" * 64)
        insert(self.local, "regional_official_source_links", **afp(9001))
        both = self.merge()["both_changed"]
        self.assertEqual(len(both), 2, both)
        for slug in ("16dec26-nr", "17dec26-nr"):
            self.assertIn("daily_machine_records sg_mindef_releases/" + slug, " ".join(both))
        self.assertEqual(run(self.out, "SELECT source_identity FROM regional_official_source_links"),
                         [("afp:9001",)])

    def test_an_original_main_corrected_is_not_put_back(self):
        """The run's checkout still has the pin of the earlier text."""
        from core import daily_record_originals as originals
        family = originals.AFP
        insert(self.base, "regional_official_source_links", **afp(9001))
        insert(self.base, "daily_machine_records", **dict(
            machine("afp:9001"), source_family=family, summary="The AFP said a synthetic thing."))
        original = dict(source_family=family, source_identity="afp:9001", capture_sha256=SHA,
                        title_original="T", text_original="first")
        insert(self.base, "daily_record_originals", **original)
        self.fork()
        run(self.origin, "UPDATE daily_record_originals SET text_original='corrected'")
        insert(self.local, "regional_official_source_links", **afp(9002))
        pin = dict.fromkeys(originals.VERSION_FIELDS, SHA)
        pin.update(title_sha256=originals.text_hash("T"), public_text_sha256=originals.text_hash("first"))
        with unittest.mock.patch.object(originals, "load_pins", return_value={family: {"afp:9001": pin}}):
            self.assertEqual(self.merge()["both_changed"], [])
            self.assertEqual(run(self.out, "SELECT text_original FROM daily_record_originals"),
                             [("corrected",)])
            # Withdrawn on either side, it goes.
            self.out.unlink()
            run(self.local, "UPDATE daily_machine_records SET publication_state='held'")
            self.merge()
            self.assertEqual(run(self.out, "SELECT COUNT(*) FROM daily_record_originals"), [(0,)])

    def pinned_original(self, text="first"):
        """A released AFP record with one original, and the pins that allow `text`."""
        from core import daily_record_originals as originals
        insert(self.base, "regional_official_source_links", **afp(9001))
        insert(self.base, "daily_machine_records", **dict(
            machine("afp:9001"), source_family=originals.AFP, summary="The AFP said a synthetic thing."))
        insert(self.base, "daily_record_originals", source_family=originals.AFP,
               source_identity="afp:9001", capture_sha256=SHA, title_original="T", text_original="first")
        self.fork()
        insert(self.origin, "regional_official_source_links", **afp(9002))
        pin = dict.fromkeys(originals.VERSION_FIELDS, SHA)
        pin.update(title_sha256=originals.text_hash("T"), public_text_sha256=originals.text_hash(text))
        return unittest.mock.patch.object(originals, "load_pins",
                                          return_value={originals.AFP: {"afp:9001": pin}})

    def test_an_original_withdrawn_or_corrected_here_is_carried_when_main_moved(self):
        with self.pinned_original("corrected"):
            for change, left in (("DELETE FROM daily_record_originals", []),
                                 ("UPDATE daily_record_originals SET text_original='corrected'",
                                  [("corrected",)])):
                shutil.copyfile(self.base, self.local)
                self.out.unlink(missing_ok=True)
                run(self.local, change)
                self.assertEqual(self.merge()["both_changed"], [])
                self.assertEqual(run(self.out, "SELECT text_original FROM daily_record_originals"), left)

    def test_an_original_both_sides_changed_is_named_and_mains_stays(self):
        with self.pinned_original("corrected"):
            for change in ("DELETE FROM daily_record_originals",
                           "UPDATE daily_record_originals SET text_original='corrected'"):
                shutil.copyfile(self.base, self.local)
                self.out.unlink(missing_ok=True)
                run(self.origin, "UPDATE daily_record_originals SET text_original='main'")
                run(self.local, change)
                self.assertIn("changed or withdrawn on main", self.merge()["both_changed"][0])
                self.assertEqual(run(self.out, "SELECT text_original FROM daily_record_originals"),
                                 [("main",)])

    def test_an_original_changed_without_its_pin_is_named_and_mains_stays(self):
        with self.pinned_original():
            run(self.local, "UPDATE daily_record_originals SET text_original='unpinned'")
            self.assertIn("not allowed by its record or its pin", self.merge()["both_changed"][0])
            self.assertEqual(run(self.out, "SELECT text_original FROM daily_record_originals"), [("first",)])

    def test_a_korean_ledger_row_goes_with_its_articles_analysis(self):
        """Two runs tried one record; only this one finished it."""
        add_run(self.base, 60)
        add_article(self.base, 7000, 60, "korea")
        insert(self.base, "korea_corpus_admissions", **korea(7000))
        analysed = ("UPDATE articles SET passed_relevance=1, analyzed_at='t', summary_english='s' "
                    "WHERE id=7000")
        for finished, other in ((self.local, self.origin), (self.origin, self.local)):
            self.fork()
            self.out.unlink(missing_ok=True)
            run(finished, analysed)
            run(finished, "UPDATE korea_corpus_admissions SET processing_state='processed', "
                          "processing_attempts=1, qa_version='q'")
            run(other, "UPDATE korea_corpus_admissions SET processing_state='retryable', "
                       "processing_attempts=2, processing_reason='failed'")
            self.merge()
            self.assertEqual(run(self.out, "SELECT processing_state, qa_version FROM "
                                           "korea_corpus_admissions"), [("processed", "q")])
            self.assertEqual(run(self.out, "SELECT summary_english FROM articles WHERE id=7000"), [("s",)])

    def test_a_summary_that_was_not_carried_is_still_owed(self):
        """Main corrected the translation while this run summarised the old one."""
        add_run(self.base, 60)
        add_article(self.base, 7000, 60, "korea")
        insert(self.base, "korea_corpus_admissions", **korea(7000, 1, "retryable"))
        run(self.base, "UPDATE articles SET passed_relevance=1, text_english='first' WHERE id=7000")
        for corrected in (True, False):
            self.fork()
            self.out.unlink(missing_ok=True)
            if corrected:
                run(self.origin, "UPDATE articles SET text_english='corrected' WHERE id=7000")
            run(self.local, "UPDATE articles SET summary_english='s', analyzed_at='t' WHERE id=7000")
            run(self.local, "UPDATE korea_corpus_admissions SET processing_state='processed', "
                            "processing_attempts=2")
            both = " ".join(self.merge()["both_changed"])
            self.assertEqual("korea_corpus_admissions" in both, corrected)
            self.assertEqual(run(self.out, "SELECT processing_state, processing_attempts FROM "
                                           "korea_corpus_admissions"),
                             [("retryable" if corrected else "processed", 2)])

    def test_a_hold_made_here_is_carried_although_the_summary_was_not(self):
        add_run(self.base, 60)
        add_article(self.base, 7000, 60, "korea")
        insert(self.base, "korea_corpus_admissions", **korea(7000, 1, "retryable"))
        for theirs, reason in ((None, "here"), ("main", "main")):
            self.fork()
            self.out.unlink(missing_ok=True)
            run(self.origin, "UPDATE articles SET text_english='corrected' WHERE id=7000")
            if theirs:      # main's own reason is not replaced
                run(self.origin, "UPDATE korea_corpus_admissions SET state='held', hold_reason='main'")
            run(self.local, "UPDATE articles SET text_english='t', analyzed_at='t' WHERE id=7000")
            run(self.local, "UPDATE korea_corpus_admissions SET processing_state='processed', "
                            "state='held', hold_reason='here'")
            both = " ".join(self.merge()["both_changed"])
            self.assertEqual("hold_reason" in both, bool(theirs))
            self.assertEqual(run(self.out, "SELECT state, hold_reason, processing_state FROM "
                                           "korea_corpus_admissions"), [("held", reason, "retryable")])

    def test_a_korean_ledger_row_stays_with_the_text_main_kept(self):
        """Both runs translated it. Main's summary is held, so nothing pays for another."""
        add_run(self.base, 60)
        add_article(self.base, 7000, 60, "korea")
        insert(self.base, "korea_corpus_admissions", **korea(7000))
        self.fork()
        for side, text, state in ((self.origin, "main", "qa_held"), (self.local, "here", "retryable")):
            run(side, "UPDATE articles SET passed_relevance=1, text_english=? WHERE id=7000", text)
            run(side, "UPDATE korea_corpus_admissions SET processing_state=?, processing_attempts=1", state)
        both = self.merge()["both_changed"]
        self.assertIn("korea_corpus_admissions", " ".join(both))
        self.assertEqual(run(self.out, "SELECT processing_state FROM korea_corpus_admissions"),
                         [("qa_held",)])
        self.assertEqual(run(self.out, "SELECT text_english FROM articles WHERE id=7000"), [("main",)])

    def test_a_review_that_opens_a_parent_and_holds_its_explanation_is_carried_whole(self):
        """The trigger refuses the explanation's change until its parent is open."""
        from migrations.versions import m0022_singapore_mindef_source_records as m0022
        for name, event in m0022.BOUNDARY_TRIGGERS:
            run(self.base, "DROP TRIGGER IF EXISTS " + name)
            run(self.base, m0022._boundary_trigger(name, event))
        insert(self.base, "singapore_mindef_source_records", **mindef("16dec26-nr"))
        insert(self.base, "daily_machine_records", **machine("16dec26-nr"))
        opened = run(self.base, "SELECT public_scope FROM singapore_mindef_source_records")
        run(self.base, "UPDATE singapore_mindef_source_records SET public_scope='held'")
        self.fork()
        run(self.local, "UPDATE singapore_mindef_source_records SET public_scope=?", *opened[0])
        run(self.local, "UPDATE daily_machine_records SET publication_state='held'")
        insert(self.origin, "regional_official_source_links", **afp(9001))
        self.assertEqual(self.merge()["both_changed"], [])
        self.assertEqual(run(self.out, "SELECT public_scope FROM singapore_mindef_source_records"), opened)
        self.assertEqual(run(self.out, "SELECT publication_state FROM daily_machine_records"), [("held",)])

    def test_a_record_main_withdrew_stays_withdrawn_when_this_side_finished_it(self):
        add_run(self.base, 60)
        add_article(self.base, 7000, 60, "korea")
        insert(self.base, "korea_corpus_admissions", **korea(7000))
        self.fork()
        run(self.local, "UPDATE articles SET passed_relevance=1, analyzed_at='t' WHERE id=7000")
        run(self.local, "UPDATE korea_corpus_admissions SET processing_state='processed'")
        run(self.origin, "UPDATE korea_corpus_admissions SET state='withdrawn', processing_state='paused'")
        self.assertEqual(len(self.merge()["both_changed"]), 1)
        self.assertEqual(run(self.out, "SELECT state, processing_state FROM korea_corpus_admissions"),
                         [("withdrawn", "paused")])

    def test_a_revised_publication_that_was_explained_does_not_stop_the_run(self):
        """Its parent is held, which takes the explanation from readers."""
        from migrations.runner import connect
        from scripts.verify_db_current import check
        insert(self.base, "singapore_mindef_source_records", **mindef("16dec26-nr"))
        insert(self.base, "daily_machine_records", **machine("16dec26-nr"))
        for change, orphaned in (("UPDATE singapore_mindef_source_records SET public_scope='held'", False),
                                 ("DELETE FROM singapore_mindef_source_records", True)):
            run(self.base, change)
            with contextlib.closing(connect(self.base)) as con:
                self.assertEqual("orphan" in " ".join(check(con)), orphaned)

    def test_what_this_side_never_decided_is_not_a_conflict(self):
        self.fork()
        for path in (self.origin, self.local):
            add_run(path, 60)
            add_article(path, 7000, 60, "both")
            run(path, "UPDATE articles SET passed_relevance=NULL, relevance_reasoning=NULL, "
                      "relevance_score=NULL WHERE id=7000")
        run(self.origin, "UPDATE articles SET passed_relevance=1, relevance_reasoning='main' WHERE id=7000")
        self.assertEqual(self.merge()["both_changed"], [])

    def test_a_reference_by_slug_or_url_is_copied_as_it_is(self):
        run(self.base, "CREATE TABLE rel (name TEXT PRIMARY KEY, slug TEXT REFERENCES sources(slug))")
        self.fork()
        insert(self.origin, "regional_official_source_links", **afp(9001))
        insert(self.local, "rel", name="n", slug="pla_daily")
        self.merge()
        self.assertEqual(run(self.out, "SELECT slug FROM rel"), [("pla_daily",)])

    def test_no_table_points_at_a_number_the_merge_does_not_translate(self):
        with contextlib.closing(sqlite3.connect(str(self.base))) as con:
            for table, in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                for key in con.execute('PRAGMA foreign_key_list("%s")' % table).fetchall():
                    target, column = key[2], key[4] or "id"
                    self.assertTrue(column != "id" or target in ("articles", "sources", "scrape_runs")
                                    or table == "article_categories", (table, key))

    def test_a_corrected_result_of_an_earlier_run_is_carried(self):
        add_run(self.base, 60)
        for slug in ("pla_daily", "mod_china"):
            insert(self.base, "source_run_results", scrape_run_id=60, source_slug=slug, status="ok")
        self.fork()
        insert(self.origin, "regional_official_source_links", **afp(9001))
        run(self.local, "UPDATE source_run_results SET error_detail='late' WHERE source_slug='pla_daily'")
        self.assertEqual(self.merge()["both_changed"], [])
        self.assertEqual(run(self.out, "SELECT source_slug, error_detail FROM source_run_results "
                                       "ORDER BY 1"), [("mod_china", None), ("pla_daily", "late")])

    def test_a_reference_to_an_article_is_found_whatever_its_column_is_called(self):
        run(self.base, "CREATE TABLE rel (name TEXT PRIMARY KEY, original_id INTEGER REFERENCES articles(id))")
        self.fork()
        for path, run_id, tag in ((self.origin, 60, "theirs"), (self.local, 61, "mine")):
            add_run(path, run_id)
            add_article(path, 7000, run_id, tag)
        insert(self.local, "rel", name="n", original_id=7000)
        self.merge()
        self.assertEqual(run(self.out, "SELECT a.url FROM rel JOIN articles a ON a.id=rel.original_id"),
                         [("http://www.81.cn/x/mine.html",)])

    def test_a_shadow_promotion_receipt_is_kept(self):
        run(self.base, PROVENANCE_DDL)
        self.fork()
        insert(self.local, "shadow_promotions", url="https://example.test/1", desk="japan",
               source_slug="s", promoted_at="x", database_sha256=SHA, overlay_sha256=SHA,
               capture_content_sha256=SHA, capture_sha256=SHA, captured_at="x",
               promoted_title_sha256=SHA, promoted_body_sha256=SHA)
        self.merge()
        self.assertEqual(run(self.out, "SELECT url FROM shadow_promotions"),
                         [("https://example.test/1",)])


if __name__ == "__main__":
    unittest.main()
