"""AFP/Kemhan public-site binding — disposable SQLite and template contracts.

No production DB, shadow checkout, website or live publisher is read or written.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from jinja2 import Environment, FileSystemLoader

from core import official_link_index
from core.regional_official_link_release import SCHEMA_SQL
from core.regional_official_link_render import (
    RegionalRenderHold, load_admitted_links,
)
from tests.test_regional_official_link_render import insert

ROOT = Path(__file__).resolve().parents[1]


def desk(slug):
    return SimpleNamespace(
        slug=slug,
        name={"philippines": "Philippines Desk",
              "indonesia": "Indonesia Desk",
              "vietnam": "Vietnam Desk",
              "japan": "Japan Desk"}[slug],
        route=slug + ".html",
        scope="Single verified institutional source family",
        status="shadow",
        status_label="Shadow — original texts not admitted",
        status_explanation="The public corpus remains unavailable",
        record_count=None,
        limits=[],
    )


def template_env():
    from tests.preview_filters import with_filters
    return with_filters(Environment(loader=FileSystemLoader(
        str(ROOT / "site" / "preview" / "templates")),
        autoescape=True, trim_blocks=True, lstrip_blocks=True))


def index_pages_for(slug, references, **ctx):
    """{route: html} for the bounded desk's full official-link index, rendered
    by the production renderer exactly as build() writes it.

    generate_preview loads config (and dotenv), so it is imported here, not
    at module level: the source-free wiring job installs only jinja2 and never
    calls this helper.
    """
    sys.path.insert(0, str(ROOT / "site" / "preview"))
    import generate_preview as gp
    return gp.render_official_link_index(
        template_env(), desk(slug), references, title="Indo-Pacific Record",
        maintainer=SimpleNamespace(name="Example Maintainer",
                                   email="staff@example.invalid"), **ctx)


def html_for(slug, references, *, index_rows=None, **extra):
    """The desk page. `index_rows`, when given, is the full admitted set the
    desk's index context counts while `references` is the listed subset, as
    build() passes a bounded desk (Japan, Vietnam)."""
    env = template_env()
    return env.get_template("desk.html").render(
        title="Indo-Pacific Record", page=slug + ".html",
        desk=desk(slug),
        maintainer=SimpleNamespace(name="Example Maintainer",
                                   email="staff@example.invalid"),
        regional_official_links=references,
        official_link_index=(official_link_index.desk_context(
                                 slug, references if index_rows is None
                                 else index_rows)
                             if slug in official_link_index.INDEX_DESKS
                             else None),
        public_source_links=[],
        published_research=[],
        public_source_options=[],
        public_reference_languages=[],
        indonesia_official_links=[], indonesia_press_links=[],
        us_pacom_official_links=[], uscc_official_links=[],
        us_treasury_official_links=[],
        korea_public_links=[], korea_additional_links=[],
        display_limits=[], source_options=[],
        **extra,
    )


class RegionalLiveSiteWiring(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "source-index-test.sqlite"
        conn = sqlite3.connect(str(self.db))
        conn.execute("CREATE TABLE scratch (n INTEGER)")
        conn.commit()
        conn.close()

    def migrate(self):
        con = sqlite3.connect(str(self.db))
        con.execute(SCHEMA_SQL)
        con.commit()
        return con

    def _digest(self):
        return hashlib.sha256(self.db.read_bytes()).hexdigest()

    def test_missing_source_index_does_not_claim_any_live_feed(self):
        before = self._digest()
        rows = load_admitted_links(self.db, "philippines")
        self.assertEqual(rows, [])
        h = html_for("philippines", rows)
        self.assertNotIn("data-regional-official-source-id", h)
        self.assertNotIn("Verified official-source links admitted", h)
        self.assertEqual(self._digest(), before)
        self.assertFalse(Path(str(self.db) + "-wal").exists())
        self.assertFalse(Path(str(self.db) + "-shm").exists())

    def test_migrated_but_empty_does_not_claim_live_feed(self):
        conn = self.migrate()
        conn.close()
        self.assertEqual(load_admitted_links(self.db, "indonesia"), [])
        self.assertNotIn("data-regional-official-source-id",
                         html_for("indonesia", []))

    def test_admitted_afp_source_is_html_escaped_and_not_corpus_promotion(self):
        conn = self.migrate()
        insert(conn)
        conn.commit()
        conn.close()
        before = self._digest()
        rows = load_admitted_links(self.db, "philippines")
        self.assertEqual(len(rows), 1)
        page = html_for("philippines", rows)
        self.assertIn('data-regional-official-source-id="afp:1499"', page)
        self.assertIn("https://www.afp.mil.ph/news/fictional-exercise", page)
        self.assertIn('datetime="2026-10-15"', page)
        self.assertIn("AFP official source", page)
        self.assertIn("Official links and machine explanations, published automatically", page)
        self.assertIn("Verified official publisher references", page)
        self.assertIn("Records with original text</dt><dd>None yet</dd>", page)
        self.assertNotIn("Kemhan Berita official source", page)
        self.assertNotIn("title_original", page)
        self.assertEqual(self._digest(), before)
        self.assertFalse(Path(str(self.db) + "-wal").exists())
        self.assertFalse(Path(str(self.db) + "-shm").exists())

    def test_each_record_said_to_show_original_text_is_linked(self):
        def record(number, original):
            return {"source_identity": "afp:%d" % number, "source_label": "AFP",
                    "source_family": "ph_afp_articles", "publisher": "Fictional",
                    "record_path": "record/source-%d.html" % number,
                    "published_date": "2026-10-%02d" % number, "url": "#",
                    "summary": "Fictional.", "categories": [], "model_flagged": False,
                    "original_title": None, "original_text": original}

        def not_covered(records):
            page = html_for("philippines", [], daily_machine_records=records)
            cell = re.search(r"<dt><strong>Not covered</strong></dt>\s*<dd>(.*?)</dd>",
                             page, re.S).group(1)
            return cell, re.findall(r'<a href="([^"]+)">([^<]+)</a>', cell)

        cell, links = not_covered([record(1, None)])
        self.assertIn("No Record shows an original title or text yet.", cell)
        self.assertEqual(links, [])
        cell, links = not_covered([record(2, None), record(1, "Text.")])
        self.assertIn("1 AFP Record shows", cell)
        self.assertEqual(links, [("record/source-1.html", "AFP Record of 2026-10-01")])
        cell, links = not_covered([record(3, "Text."), record(2, None), record(1, "Text.")])
        self.assertIn("2 AFP Records show", cell)
        self.assertEqual(links, [("record/source-3.html", "AFP Record of 2026-10-03"),
                                 ("record/source-1.html", "AFP Record of 2026-10-01")])

    def test_only_correct_desk_can_render_admitted_link(self):
        conn = self.migrate()
        insert(conn)
        conn.commit()
        conn.close()
        self.assertEqual(load_admitted_links(self.db, "indonesia"), [])
        self.assertNotIn("data-regional-official-source-id",
                         html_for("indonesia", []))

    def test_kemhan_first_party_does_not_appear_as_republisher(self):
        conn = self.migrate()
        sid = "kemhan:/2026/10/15/fictional-ministry-article.html"
        insert(conn, family="id_kemhan_news", desk="indonesia",
               ident=sid,
               url="https://www.kemhan.go.id/2026/10/15/fictional-ministry-article.html",
               issuer=None, publisher="id_kemhan")
        conn.commit()
        conn.close()
        rows = load_admitted_links(self.db, "indonesia")
        page = html_for("indonesia", rows)
        self.assertIn(sid, page)
        self.assertIn("Kemhan Berita official source", page)
        self.assertIn("Indonesian Ministry of Defense", page)
        self.assertNotIn("AFP official source", page)

    def test_existing_but_corrupt_source_index_is_hard_failure(self):
        conn = sqlite3.connect(str(self.db))
        conn.execute("CREATE TABLE regional_official_source_links (source_family TEXT)")
        conn.commit()
        conn.close()
        with self.assertRaisesRegex(RegionalRenderHold,
                                    "regional_source_index_unavailable_or_schema_drift"):
            load_admitted_links(self.db, "philippines")

    def test_hostile_database_url_is_rejected_before_html_render(self):
        conn = self.migrate()
        insert(conn, url="https://example.invalid/news/fictional-exercise")
        conn.commit()
        conn.close()
        with self.assertRaises(ValueError):
            load_admitted_links(self.db, "philippines")

    def test_shadow_or_unknown_desk_cannot_be_read(self):
        for slug in ("china", "singapore", "korea", "ph_afp_articles"):
            with self.subTest(slug=slug):
                with self.assertRaisesRegex(RegionalRenderHold,
                                            "not_a_supported_regional_live_desk"):
                    load_admitted_links(self.db, slug)

    def test_public_generator_references_only_db_reader(self):
        source = (ROOT / "site/preview/generate_preview.py").read_text(
            encoding="utf-8")
        self.assertIn("load_admitted_links(db_path, slug)", source)
        # The desk receives the DB rows, bounded to the newest
        # DESK_LINK_LIMIT; the full index is rendered from the same rows.
        self.assertIn("desk_regional_links = regional_official_links", source)
        self.assertIn("regional_official_links=desk_regional_links", source)
        self.assertIn("official_link_index_mod.latest(desk.slug, index_rows)", source)
        self.assertNotIn("stage_afp_kemhan_official_links", source)
        self.assertNotIn("reconcile_ph_afp_first23_originals", source)
        template = (ROOT / "site/preview/templates/desk.html").read_text(
            encoding="utf-8")
        self.assertIn("regional_official_links | default([])", template)
        self.assertIn("data-regional-official-source-id", template)

    def test_vietnam_desk_lists_five_newest_records_and_links_the_archive(self):
        """The published-records list is fixed-length (Daily class B2): with
        more than five QA-published explanations the desk lists the newest
        five, newest first, and the archive link counts and reaches them all."""
        import re
        records = [{"id": 900 + n, "published_date": "2026-11-%02d" % (20 - n),
                    "title_english": "Synthetic Vietnam record %d" % n,
                    "title_kind": "machine", "summary_lead": "Synthetic lead.",
                    "state": "analyzed", "state_label": "Analyzed",
                    "institution": "Synthetic ministry", "source_name": "Synthetic",
                    "source_slug": "synthetic-vn", "language_label": "Vietnamese"}
                   for n in range(8)]
        html = html_for("vietnam", [], vietnam_records=records)
        start = html.index("data-vietnam-published-records")
        archive = html.index("archive.html?desk=vietnam&amp;scope=published", start)
        section = html[start:html.index("</a>", archive) + 4]
        linked = re.findall(r'href="record/(\d+)\.html"', section)
        self.assertEqual(linked, ["900", "901", "902", "903", "904"])
        for n in range(5, 8):
            self.assertNotIn("record/%d.html" % (900 + n), html)
        self.assertIn('href="archive.html?desk=vietnam&amp;scope=published'
                      '&amp;record_type=archive_record">'
                      "Browse all 8 published Vietnam records</a>", section)
        # Fewer than five: every record, and the same archive link.
        few = html_for("vietnam", [], vietnam_records=records[:3])
        self.assertEqual(re.findall(r'href="record/(\d+)\.html"', few),
                         ["900", "901", "902"])
        self.assertIn("Browse all 3 published Vietnam records", few)

    def test_japan_desk_says_when_coast_guard_links_continue_in_the_archive(self):
        """On 19 Dec 2026 three new Coast Guard links pushed three older ones
        off a list of five that neither said so nor linked the rest."""
        import re
        rows = [{"source_identity": "jcg-en:%d" % (9800 - n), "published_date": "2026-12-01",
                 "source_label": "JCG", "record_path": "record/source-%d.html" % n,
                 "metadata_label": "Source metadata %d" % n,
                 "url": "https://www.kaiho.mlit.go.jp/e/topics_archive/article%d.html" % (9800 - n)}
                for n in range(23)]
        for count, shown in ((8, 8), (10, 10), (23, 10)):
            with self.subTest(count):
                html = html_for("japan", [], daily_metadata_records=rows[:count])
                self.assertEqual(re.findall(r'data-metadata-source="([^"]+)"', html),
                                 [r["source_identity"] for r in rows[:shown]])
                self.assertEqual(html.count(
                    '<a href="archive.html?desk=japan&amp;scope=published'
                    '&amp;record_type=official_link">Browse all %d Japan '
                    'official links in the archive</a>' % count), 1)
                self.assertEqual("Showing the latest 10 of 23." in html, count == 23)
                self.assertNotIn('href="archive.html?desk=japan"', html)


if __name__ == "__main__":
    unittest.main()
