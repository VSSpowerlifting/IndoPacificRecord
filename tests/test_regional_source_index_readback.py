"""Synthetic index boundaries and read-only committed Vietnam source bindings."""
from __future__ import annotations

import hashlib
import copy
import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from core import official_link_index as link_index
from core.regional_official_link_release import SCHEMA_SQL
from scripts.verify_regional_source_index_readback import (
    ReadbackHold, MetadataOnlySourceParser, index_partition, latest_rows, main,
    validate_page, verify, vietnam_explanations, verify_vietnam_https,
)
from tests.test_regional_live_site_wiring import html_for, index_pages_for
from tests.test_regional_official_link_render import insert
from core.regional_official_link_render import load_admitted_links


class RegionalReadbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = self.root / "db.sqlite"
        self.site = self.root / "committed"
        self.pages = self.root / "deployed"
        self.site.mkdir()
        self.pages.mkdir()
        con = sqlite3.connect(str(self.db))
        con.execute("CREATE TABLE scratch (id INTEGER)")
        con.commit()
        con.close()
        self.make_pages()

    def make_pages(self):
        for desk in ("philippines", "indonesia"):
            (self.site / (desk + ".html")).write_text(
                html_for(desk, []), encoding="utf-8")

    def migrate(self):
        con=sqlite3.connect(str(self.db))
        con.execute(SCHEMA_SQL)
        con.commit()
        return con

    def admit_afp(self):
        con = self.migrate()
        insert(con)
        con.commit()
        con.close()
        self.make_pages_with_admitted()

    def make_pages_with_admitted(self):
        for desk in ("philippines", "indonesia"):
            rows = load_admitted_links(self.db, desk)
            (self.site / (desk + ".html")).write_text(
                html_for(desk, rows), encoding="utf-8")
            # The bounded desk's full index by month, as build() writes it.
            for route, html in index_pages_for(desk, rows).items():
                (self.site / route).parent.mkdir(parents=True, exist_ok=True)
                (self.site / route).write_text(html, encoding="utf-8")

    def digest(self):
        return hashlib.sha256(self.db.read_bytes()).hexdigest()

    def test_no_migration_has_zero_and_not_live(self):
        before=self.digest()
        packet=verify(self.db,self.site)
        self.assertEqual(packet["source_families"]["ph_afp_articles"][
            "admitted_official_link_count"],0)
        self.assertEqual(packet["source_families"]["id_kemhan_news"][
            "admitted_official_link_count"],0)
        self.assertEqual(self.digest(),before)
        self.assertFalse(Path(str(self.db)+"-wal").exists())
        self.assertFalse(Path(str(self.db)+"-shm").exists())

    def test_empty_source_index_cannot_masquerade_as_live(self):
        con=self.migrate()
        con.close()
        with self.assertRaisesRegex(ReadbackHold, "claimed_live_desk"):
            verify(self.db,self.site,require_records=True)

    def test_exact_rendered_record_matches_sqlite(self):
        self.admit_afp()
        before=self.digest()
        result=verify(self.db,self.site)
        self.assertEqual(result["source_families"]["ph_afp_articles"][
            "admitted_official_link_count"],1)
        self.assertEqual(result["source_families"]["id_kemhan_news"][
            "admitted_official_link_count"],0)
        self.assertEqual(self.digest(),before)

    def test_new_admitted_row_missing_from_rendered_page_holds(self):
        con=self.migrate()
        insert(con)
        con.commit()
        con.close()
        with self.assertRaisesRegex(ReadbackHold,
                                    "regional_source_section_presence_disagrees_with_db"):
            verify(self.db,self.site)

    def test_forged_unadmitted_extra_html_row_holds(self):
        con=self.migrate()
        con.close()
        fake=html_for("philippines", [{
            "source_identity":"afp:1499",
            "canonical_official_url":"https://www.afp.mil.ph/news/fake",
            "publisher_posted_date":"2026-10-15",
            "label":"AFP official source",
            "publisher_label":"Armed Forces of the Philippines"}])
        (self.site/"philippines.html").write_text(fake,encoding="utf-8")
        with self.assertRaisesRegex(ReadbackHold, "presence_disagrees_with_db"):
            verify(self.db,self.site)

    def test_tampered_official_url_rejected_against_db(self):
        self.admit_afp()
        page=self.site/"philippines.html"
        original=page.read_text(encoding="utf-8")
        page.write_text(original.replace(
            "https://www.afp.mil.ph/news/fictional-exercise",
            "https://www.afp.mil.ph/news/other-source"),
            encoding="utf-8")
        with self.assertRaisesRegex(ReadbackHold,
                                    "html_link_date_or_neutral_label_differs_from_db"):
            verify(self.db,self.site)

    def test_tampered_publisher_date_rejected_against_db(self):
        self.admit_afp()
        page=self.site/"philippines.html"
        page.write_text(page.read_text(encoding="utf-8").replace(
            'datetime="2026-10-15"','datetime="2026-10-14"'),
            encoding="utf-8")
        with self.assertRaisesRegex(ReadbackHold, "html_link_date_or_neutral_label"):
            verify(self.db,self.site)

    def test_duplicate_row_rejected_even_with_same_source_id(self):
        self.admit_afp()
        page=self.site/"philippines.html"
        original=page.read_text(encoding="utf-8")
        start=original.index('    <li data-regional-official-source-id="afp:1499"')
        end=original.index("</li>",start)+5
        page.write_text(original[:end]+original[start:end]+original[end:],
                        encoding="utf-8")
        with self.assertRaisesRegex(ReadbackHold,"rendered_official_source_count"):
            verify(self.db,self.site)

    def test_two_claimed_live_desks_require_two_eligible_source_rows(self):
        self.admit_afp()
        with self.assertRaisesRegex(ReadbackHold, "claimed_live_desk"):
            verify(self.db,self.site,require_records=True)

    def test_independent_afp_activation_does_not_require_kemhan_launch(self):
        self.admit_afp()
        receipt = verify(self.db, self.site, required_desks=("philippines",))
        self.assertEqual(receipt["source_families"]["ph_afp_articles"][
            "admitted_official_link_count"], 1)
        self.assertEqual(receipt["source_families"]["id_kemhan_news"][
            "admitted_official_link_count"], 0)

    def test_required_indonesia_launch_stays_held_if_only_afp_live(self):
        self.admit_afp()
        with self.assertRaisesRegex(ReadbackHold, "claimed_live_desk"):
            verify(self.db, self.site, required_desks=("indonesia",))

    def test_unknown_required_desk_cannot_be_promoted(self):
        with self.assertRaisesRegex(ReadbackHold,
                                    "unknown_required_regional_source_desk"):
            verify(self.db, self.site, required_desks=("atlantis",))

    def test_pages_byte_parity_succeeds_if_equal(self):
        self.admit_afp()
        shutil.copytree(self.site,self.pages,dirs_exist_ok=True)
        receipt=verify(self.db,self.site,pages_dir=self.pages)
        self.assertTrue(receipt["site_bytes_match_deployed_checkout"])
        self.assertFalse(receipt["actual_pages_deployed_by_this_check"])

    def test_changed_deployed_page_fails_even_with_same_number_of_links(self):
        self.admit_afp()
        shutil.copytree(self.site,self.pages,dirs_exist_ok=True)
        page=self.pages/"philippines.html"
        page.write_bytes(page.read_bytes()+b"\n<!-- injected stale edit -->\n")
        with self.assertRaisesRegex(ReadbackHold,"deployed_pages_route_differs"):
            verify(self.db,self.site,pages_dir=self.pages)

    def test_missing_published_page_always_fails(self):
        self.admit_afp()
        (self.site/"indonesia.html").unlink()
        with self.assertRaisesRegex(ReadbackHold,"committed_regional_desk_page_missing"):
            verify(self.db,self.site)

    def test_schema_present_but_corrupt_is_hard_hold(self):
        con=sqlite3.connect(str(self.db))
        con.execute("CREATE TABLE regional_official_source_links(id INTEGER)")
        con.commit()
        con.close()
        with self.assertRaises(Exception):
            verify(self.db,self.site)

    def row_with(self, *links):
        """The admitted AFP row with these record links appended to it."""
        html = (self.site / "philippines.html").read_text(encoding="utf-8")
        start = html.index('<li data-regional-official-source-id="afp:1499"')
        end = html.index("</li>", start)
        return (html[:end] + "".join('<a href="%s">IPR Record</a>' % h for h in links)
                + html[end:]), load_admitted_links(self.db, "philippines")

    def test_a_row_may_link_only_its_own_record(self):
        own, other = "record/source-" + "a" * 24 + ".html", "record/source-" + "b" * 24 + ".html"
        self.admit_afp()
        page, rows = self.row_with(own)
        self.assertEqual(validate_page(page, rows, records={"afp:1499": own}), 1)
        for records in (None, {}, {"afp:1499": other}, {"afp:1500": own}):
            with self.subTest(records=records), self.assertRaisesRegex(
                    ReadbackHold, "record_link_does_not_match_admitted_source"):
                validate_page(page, rows, records=records)

    def test_a_repeated_or_malformed_record_link_stays_held(self):
        self.admit_afp()
        own = "record/source-" + "a" * 24 + ".html"
        for links, reason in (((own, own), "more_than_one_record_link"),
                              (("../" + own,), "more_than_one_official_source_url"),
                              (("https://example.org/" + own,), "more_than_one_official_source_url"),
                              (("record/source-a.html",), "more_than_one_official_source_url")):
            with self.subTest(links=links):
                page, rows = self.row_with(*links)
                with self.assertRaisesRegex(ReadbackHold, reason):
                    validate_page(page, rows, records={"afp:1499": own})

    def test_a_record_link_needs_a_published_page(self):
        from scripts.verify_regional_source_index_readback import record_pages
        db = Path(__file__).resolve().parents[1] / "pla_watch.db"
        self.assertEqual(record_pages(db, self.site, "philippines"), {})
        from core.daily_machine_records import load_all
        path = next(r for r in load_all(db) if r["desk_id"] == "philippines")
        (self.site / "record").mkdir()
        (self.site / path["record_path"]).write_text("page", encoding="utf-8")
        self.assertEqual(record_pages(db, self.site, "philippines"),
                         {path["source_identity"]: path["record_path"]})

    def test_no_original_text_in_receipt(self):
        self.admit_afp()
        packet=verify(self.db,self.site)
        blob=json.dumps(packet)
        self.assertNotIn("original_title",blob)
        self.assertNotIn("publisher_body",blob)
        self.assertIn("source_families",packet)


class VietnamExplanationReadbackTests(unittest.TestCase):
    """Replay committed admissions read-only; no synthetic operational claim."""

    def site_dir(self):
        """The site tree under test: committed output/."""
        return self.db.parent / "output"

    def setUp(self):
        self.db = Path(__file__).resolve().parents[1] / "pla_watch.db"
        self.site = self.site_dir()
        self.page = self.site / "vietnam.html"
        self.all_rows = load_admitted_links(self.db, "vietnam")
        self.desk_html = self.page.read_text()
        # Every binding is read from the full admitted set, exactly as
        # verify() and verify_vietnam_https() read it.
        self.bindings = vietnam_explanations(self.db, self.all_rows)
        # The source under test is the newest admitted row that has a
        # published explanation, never a fixed identity: a bounded desk
        # moves older rows (and their explanation links) to month pages.
        bound = [r["source_identity"] for r in self.all_rows
                 if r["source_identity"] in self.bindings]
        self.assertTrue(bound, "committed corpus must carry an explanation "
                               "binding for these readback tests")
        self.sid = bound[0]
        self.route = self.bindings[self.sid]
        self.assertRegex(self.route, r"^record/[1-9][0-9]*\.html$")
        self.article_id = int(self.route[len("record/"):-len(".html")])
        # A bounded desk lists only its latest rows and links the full index;
        # a committed page rendered before bounding lists every row.
        self.bounded = 'href="vietnam-official-links.html"' in self.desk_html
        self.desk_rows = (latest_rows("vietnam", self.all_rows) if self.bounded
                          else self.all_rows)
        if any(r["source_identity"] == self.sid for r in self.desk_rows):
            # Test the binding where it is rendered: on the desk page...
            self.binding_page, self.rows, self.root = (
                self.page, self.desk_rows, "")
        else:
            # ...or on the month page that carries it, one folder down, with
            # that month's rows, exactly as verify_index checks it.
            month, items = next(
                (m, items) for m, items in index_partition("vietnam", self.all_rows)
                if any(r["source_identity"] == self.sid for r in items))
            self.binding_page = self.site / link_index.month_route("vietnam", month)
            self.rows, self.root = items, "../"
        self.html = self.binding_page.read_text()
        self.href = self.root + self.route
        # Every negative test below starts from a page that passes in full.
        self.assertEqual(validate_page(self.html, self.rows, explanations=self.bindings,
                                       ordered=True, root=self.root), len(self.rows))
        self.assertIn('href="' + self.href + '">Read', self.html)

    def test_committed_bibliography_and_explanation_share_exact_identity(self):
        before = hashlib.sha256(self.db.read_bytes()).hexdigest()
        self.assertEqual(validate_page(self.desk_html, self.desk_rows,
                                       explanations=self.bindings, ordered=True),
                         len(self.desk_rows))
        self.assertEqual(validate_page(self.html, self.rows,
                                       explanations=self.bindings, root=self.root),
                         len(self.rows))
        self.assertEqual(hashlib.sha256(self.db.read_bytes()).hexdigest(), before)
        self.assertEqual(self.page.read_text(), self.desk_html)
        self.assertEqual(self.binding_page.read_text(), self.html)
        self.assertFalse(Path(str(self.db) + "-wal").exists())
        self.assertFalse(Path(str(self.db) + "-shm").exists())

    def test_internal_link_needs_committed_admission_not_just_a_record_path(self):
        with self.assertRaisesRegex(ReadbackHold, "explanation_does_not_match"):
            validate_page(self.html, self.rows, root=self.root)
        wrong = dict(self.bindings, **{self.sid: "record/1.html"})
        with self.assertRaisesRegex(ReadbackHold, "explanation_does_not_match"):
            validate_page(self.html, self.rows, explanations=wrong, root=self.root)

    def test_vpcp_subject_stays_bibliography_separate_from_english_explanation(self):
        parser = MetadataOnlySourceParser(self.root)
        parser.feed(self.html)
        parser.close()
        row = next(r for r in parser.rows if r["source_identity"] == self.sid)
        expected = next(r for r in self.rows if r["source_identity"] == self.sid)
        self.assertEqual(row["label"].strip(), expected["document"]["document_number"])
        self.assertIn(expected["document"]["subject"], self.html)
        self.assertEqual(row["explanation"], self.href)
        self.assertNotIn("English machine explanation", row["label"])

    def test_second_official_url_stays_held_even_if_identical(self):
        row = next(r for r in self.rows if r["source_identity"] == self.sid)
        from html import escape
        # A second URL of the same family, naming another admitted document.
        family, number = self.sid.split(":")
        other = next(r["source_identity"].split(":")[1] for r in self.all_rows
                     if r["source_identity"] != self.sid
                     and r["source_identity"].split(":")[0] == family)
        sibling = row["canonical_official_url"].replace(number, other)
        self.assertNotEqual(sibling, row["canonical_official_url"])
        for url in (row["canonical_official_url"], sibling):
            changed = self.html.replace('href="' + self.href + '">Read',
                'rel="noopener noreferrer" href="' + escape(url, quote=True) + '">Read')
            self.assertNotEqual(changed, self.html)
            with self.subTest(url=url), self.assertRaisesRegex(
                    ReadbackHold, "more_than_one_official_source_url"):
                validate_page(changed, self.rows, explanations=self.bindings,
                              root=self.root)

    def test_repeated_explanation_is_not_an_extra_record_or_ignored(self):
        changed = self.html.replace('href="' + self.href + '">Read',
            'href="' + self.href + '">Duplicate</a><a href="' + self.href + '">Read')
        self.assertNotEqual(changed, self.html)
        with self.assertRaisesRegex(ReadbackHold, "more_than_one_published_explanation"):
            validate_page(changed, self.rows, explanations=self.bindings,
                          root=self.root)

    def test_same_official_url_under_conflicting_identities_stays_held(self):
        rows = copy.deepcopy(self.rows)
        self.assertGreaterEqual(len(rows), 2)
        rows[1]["canonical_official_url"] = rows[0]["canonical_official_url"]
        with self.assertRaisesRegex(ReadbackHold, "official_url_shared_by_source_identities"):
            validate_page(self.html, rows, explanations=self.bindings, root=self.root)

    def test_changed_bibliography_invalidates_stale_explanation(self):
        rows = copy.deepcopy(self.rows)
        row = next(r for r in rows if r["source_identity"] == self.sid)
        row["document"]["signatory"] = "Synthetic changed signatory"
        with self.assertRaisesRegex(ReadbackHold, "explanation_does_not_match"):
            vietnam_explanations(self.db, rows)

    def test_changed_content_or_rejected_qa_cannot_supply_explanation_binding(self):
        from scripts.reconcile_db import read_only
        for fault in ("content", "qa"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                db = Path(tmp) / "scratch.db"
                with read_only(str(self.db)) as source, sqlite3.connect(str(db)) as conn:
                    source.backup(conn)
                    if fault == "content":
                        changed = conn.execute("UPDATE articles SET content_hash=? WHERE id=?",
                                               ("a" * 64, self.article_id)).rowcount
                    else:
                        proof = json.loads(conn.execute("SELECT qa_json FROM vietnam_article_provenance "
                            "WHERE article_id=?", (self.article_id,)).fetchone()[0])
                        proof["outcome"] = "held_review"
                        changed = conn.execute(
                            "UPDATE vietnam_article_provenance SET qa_json=? WHERE article_id=?",
                            (json.dumps(proof), self.article_id)).rowcount
                    self.assertEqual(changed, 1)
                with self.assertRaisesRegex(ReadbackHold, "explanation_does_not_match"):
                    vietnam_explanations(db, self.rows)

    def test_different_official_url_cannot_borrow_an_admitted_explanation(self):
        rows = copy.deepcopy(self.rows)
        row = next(r for r in rows if r["source_identity"] == self.sid)
        row["canonical_official_url"] += "&unverified=1"
        with self.assertRaisesRegex(ReadbackHold, "explanation_does_not_match"):
            vietnam_explanations(self.db, rows)

    def test_internal_link_cannot_borrow_another_source_identity(self):
        changed = self.html.replace('data-regional-official-source-id="' + self.sid + '"',
                                    'data-regional-official-source-id="mps-vi:1"')
        self.assertNotEqual(changed, self.html)
        with self.assertRaisesRegex(ReadbackHold, "unadmitted_or_duplicate_source_id"):
            validate_page(changed, self.rows, explanations=self.bindings, root=self.root)

    def test_https_readback_requires_exact_bytes_and_same_source_binding(self):
        site = self.site
        if not self.bounded:
            # Committed output predates the bounded desk: the readback holds
            # until the next render publishes the desk and its full index.
            with self.assertRaises(ReadbackHold):
                verify_vietnam_https(self.db, site,
                                     fetch=lambda url: self.page.read_bytes())
            return
        def fetch(url):
            return (site / url.split("indopacificrecord.org/", 1)[1]).read_bytes()
        receipt = verify_vietnam_https(self.db, site, fetch=fetch)
        self.assertEqual(receipt["admitted_official_link_count"], len(self.all_rows))
        with self.assertRaisesRegex(ReadbackHold, "https_bytes_differ"):
            verify_vietnam_https(self.db, site,
                                 fetch=lambda url: fetch(url) + b"stale")


class BoundedVietnamExplanationReadbackTests(VietnamExplanationReadbackTests):
    """The same readback against the bounded desk and its full index.

    Committed output/ may still predate the bounded desk; the first Daily
    after it lands commits the bounded render. This tree is rendered from the
    tracked DB through the production templates the way build() renders it,
    so every test above also runs on that state before a Daily commits it.
    """

    def site_dir(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        site = Path(tmp.name)
        rows = load_admitted_links(self.db, "vietnam")
        explained = vietnam_explanations(self.db, rows)
        (site / "vietnam.html").write_text(
            html_for("vietnam", link_index.latest("vietnam", rows),
                     index_rows=rows, vietnam_explained=explained),
            encoding="utf-8")
        for route, html in index_pages_for(
                "vietnam", rows, vietnam_explained=explained).items():
            (site / route).parent.mkdir(parents=True, exist_ok=True)
            (site / route).write_text(html, encoding="utf-8")
        return site

    def test_one_desk_can_be_checked_without_judging_another(self):
        """publish_site.py holds only the desk whose own check fails."""
        site = self.site_dir()  # Vietnam pages only
        receipt = verify(self.db, site, only_desk="vietnam")
        self.assertEqual({f["desk"] for f in receipt["source_families"].values()},
                         {"vietnam"})
        with self.assertRaises((ReadbackHold, OSError)):
            verify(self.db, site, only_desk="indonesia")

    def test_bounded_tree_moves_the_binding_and_still_checks_it(self):
        self.assertTrue(self.bounded)
        self.assertEqual([r["source_identity"] for r in self.desk_rows],
                         [r["source_identity"] for r in
                          link_index.latest("vietnam", self.all_rows)])
        on_desk = any(r["source_identity"] == self.sid for r in self.desk_rows)
        self.assertEqual(self.binding_page == self.page, on_desk)
        self.assertEqual(self.root, "" if on_desk else "../")
        if not on_desk:
            # The desk must not carry the moved explanation link at all.
            self.assertNotIn('href="' + self.route + '"', self.desk_html)
            self.assertNotIn(self.sid, self.desk_html)

if __name__ == "__main__":
    unittest.main()
