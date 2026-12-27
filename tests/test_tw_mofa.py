"""Offline fixtures for the verified Taiwan link path. No live requests."""
import json
import os
import sqlite3
import unittest
from unittest import mock

import pipeline
from core import tw_mofa_links as tw
from core.collection import status as st
from core.registry import SourceRegistry
from migrations.runner import apply_all
from scraper.sources import tw_access, tw_mofa as source


def listing(key="1329"):
    index, feed = source.endpoints(key)
    href = f"News_Content.aspx?n={key}&amp;s=123456"
    html = (f'<a href="{feed}">RSS</a><table><tr><td>2026-01-02</td><td>'
            f'<a href="{href}">A &amp; B</a></td></tr></table>')
    xml = (f'<rss><channel><title>{source.ISSUER}-{source.CHANNELS[key][0]}</title>'
           f'<item><title>A &amp; B</title><link>{source.ROOT}{href}</link>'
           '<pubDate>Thu, 01 Jan 2026 16:00:00 GMT</pubDate>'
           '<description>Do not retain this body</description></item></channel></rss>')
    return html, xml.encode()


def batch():
    rows, report = [], {}
    for key in source.CHANNELS:
        found, report[key] = source.matches(key, *listing(key), "2026-01-02")
        rows.extend(found)
    return rows, report


class Publisher(unittest.TestCase):
    def test_exact_taipei_date_channel_and_projection(self):
        rows, report = batch()
        self.assertEqual(len(rows), 2)
        self.assertNotIn("retain", json.dumps([rows, report]))
        self.assertEqual(rows[0]["date"], "2026-01-02")
        self.assertEqual(rows[0]["title"], "A & B")
        html, xml = listing()
        html = html.replace("</table>", '<tr><td>2026-01-02</td><td><a href="News_Content.aspx?'
                            'n=1329&amp;s=123490">Newer</a></td></tr></table>')
        verified, note = source.matches("1329", html, xml, "2026-01-02")
        self.assertEqual(verified, rows[:1])
        self.assertEqual(note["held"], 1)

    def test_untrusted_changes_and_additions_fail_closed(self):
        html, xml = listing()
        for data in (xml.replace(b"A &amp;", b"C &amp;"), xml.replace(b"16:00", b"15:00"),
                     xml.replace(b"1329", b"1330"), xml.replace(b".tw/", b".tw.example/"),
                     xml.replace(b"</item>", b"<source>Other</source></item>"),
                     xml.replace(b"</item>", b"<title>X</title></item>"),
                     b"<!DOCTYPE rss>" + xml, xml[:-5]):
            with self.assertRaises(source.Hold):
                source.matches("1329", html, data, "2026-01-02")
        with self.assertRaises(source.Hold):
            source.matches("1329", html, xml, "2026-01-01")
        with self.assertRaises(source.Hold):
            source.check_notice("<div>License Grant and Scope changed</div>")

    def test_block_or_changed_notice_stops_before_any_listing(self):
        for rules, calls in (("User-agent: *\nDisallow: /", 1), ("User-agent: *\nAllow: /", 2)):
            m = source.Ministry()
            with mock.patch.object(m, "_request", side_effect=[rules, "changed"]) as request:
                with self.assertRaises(ValueError):
                    m.collect()
                self.assertEqual(request.call_count, calls)
                self.assertEqual(m.evidence, [])

    def test_routes_are_bounded(self):
        m = source.Ministry()
        a, b = listing("1329"), listing("1330")
        with mock.patch.object(m, "_request", side_effect=["User-agent: *\nAllow: /", "", *a, *b]) as req, \
                mock.patch.object(source, "check_notice"):
            self.assertEqual(m.collect(), batch())
            self.assertEqual([r.args[0] for r in req.call_args_list],
                             [source.ROOT + "robots.txt", source.NOTICE,
                              *source.endpoints("1329"), *source.endpoints("1330")])
        self.assertEqual({r.slug for r in tw_access.ROUTES}, {"tw_cga", "tw_mpb", "tw_mpb_open"})
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(tw_access, "access_lines") as probe:
            self.assertEqual(tw_access.editor_checks(), [])
            probe.assert_not_called()


class Admission(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        from migrations.versions import m0029_taiwan_official_metadata as migration
        # Use the actual project migration chain with its normal base schema.
        from tests.test_migrations import build_legacy_db
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "fixture.db"
            build_legacy_db(db)
            with sqlite3.connect(db) as conn:
                apply_all(conn)
                conn.backup(self.conn)
            conn.close()
        self.assertTrue(migration.is_already_applied(self.conn))

    def test_repeats_revisions_and_bad_hashes(self):
        with self.conn:
            self.assertEqual(tw.admit(self.conn, batch(), "daily-1-1", "a"*40), (2, 0, 0))
            self.assertEqual(tw.admit(self.conn, batch(), "daily-2-1", "b"*40), (0, 2, 0))
            changed = batch()
            changed[0][0]["title"] = "New title"
            changed[1]["1329"]["feed_sha256"] = "c"*64
            self.assertEqual(tw.admit(self.conn, changed, "daily-3-1", "c"*40), (1, 1, 0))
        links = tw.public_links(self.conn)
        self.assertEqual(len(links), 2)
        self.assertIn("New title", {r["title_original"] for r in links})
        self.assertTrue(all(tw.OGDL in r["processing_note"] for r in links))
        self.assertEqual(3, self.conn.execute("SELECT count(*) FROM official_document_versions").fetchone()[0])
        self.conn.execute("UPDATE official_document_versions SET capture_sha256=?", ("9"*64,))
        with self.assertRaises(tw.Hold):
            tw.public_links(self.conn)

    def test_forbidden_fields_and_missing_provenance_do_not_write(self):
        for field in ("body", "media", "summary", "description"):
            data = batch()
            data[0][0][field] = "no"
            with self.assertRaises(tw.Hold):
                tw.admit(self.conn, data, "daily-4-1", "e"*40)
        self.assertEqual(tw.public_links(self.conn), [])
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO official_document_collection_runs VALUES "
                              "('unknown','x','x','x','x','x')")

    def test_real_dispatch_offline_and_scheduled(self):
        env = {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": tw.REPO,
               "GITHUB_REF": "refs/heads/main", "GITHUB_WORKFLOW_REF": tw.WORKFLOW,
               "GITHUB_EVENT_NAME": "schedule", "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "1"}

        def dispatch(dry=False):
            return pipeline.run_governed_manual_sources([tw.FAMILY], 1, SourceRegistry(), [],
                                                       dry_run=dry)[0]

        with mock.patch.object(source.Ministry, "collect", return_value=batch()) as collect:
            with mock.patch.dict(os.environ, {}, clear=True):
                self.assertEqual(dispatch().status, st.SKIPPED_DISABLED)
            with mock.patch.dict(os.environ, env), mock.patch.object(pipeline.db, "get_conn", return_value=self.conn), \
                    mock.patch.object(tw, "daily_identity", return_value=("daily-123-1", "d"*40)):
                self.assertEqual(dispatch(True).status, st.SKIPPED_DISABLED)
                collect.assert_not_called()
                result = dispatch()
                self.assertEqual((result.desk_id, result.status, result.new_documents), ("taiwan", st.OK, 2))
                collect.side_effect = source.Hold("licence_changed")
                self.assertEqual(dispatch().status, st.ADAPTER_ERROR)
                self.assertEqual(len(tw.public_links(self.conn)), 2)
