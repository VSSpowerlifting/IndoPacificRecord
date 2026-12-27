"""What a desk has published is counted from the Archive, never from its status.

The registry status says whether originals enter the article corpus. Until
December 2026 the site also used it to say what a reader could open, so Home
called four desks empty while their pages linked published Records, and one
publisher's refusal was printed as the state of the whole U.S. desk.
"""
from __future__ import annotations

import calendar
import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
from collections import Counter
from datetime import date
from pathlib import Path

from core.desk_availability import PUBLISHING, desk_availability
from core.desk_registry import RegistryError, load_registry
from core.viewmodel import PublicView
from tests.test_desk_rollout_contract import REPO_ROOT, TRACKED_DB, DeskCase

sys.path.insert(0, str(REPO_ROOT / "site" / "preview"))
from generate_preview import LIVE_BASE, desk_front_rows          # noqa: E402


def record(kind, desk, date, ident, **extra):
    return dict({"id": ident, "record_type": kind, "desks": [desk] if desk else [],
                 "date": date}, **extra)


class Counting(unittest.TestCase):
    def test_each_component_is_counted_apart_and_the_newest_is_kept(self):
        got = desk_availability([
            record("official_link", "japan", "2026-12-17", "l2"),
            record("official_link", "japan", "2026-12-01", "l1"),
            record("machine_explanation", "japan", "2026-10-15", "m1"),
        ], ["japan"])["japan"]
        self.assertEqual(got.counts, {"official_link": 2, "machine_explanation": 1})
        self.assertEqual(got.total, 3)
        self.assertEqual(got.newest["official_link"]["id"], "l2")
        self.assertEqual(got.newest_date, "2026-12-17")
        self.assertEqual([(c["count"], c["label"]) for c in got.components],
                         [(1, "machine explanation"), (2, "official links")])
        self.assertEqual(got.state_label,
                         "Publishing official links and machine explanations")

    def test_the_label_names_only_what_exists(self):
        got = desk_availability([record("official_link", "japan", "2026-12-17", "l")],
                                ["japan"])["japan"]
        self.assertEqual(got.state_label, "Publishing official links")

    def test_an_undated_item_counts_but_is_never_the_newest(self):
        got = desk_availability([record("official_link", "vietnam", None, "l")],
                                ["vietnam"])["vietnam"]
        self.assertEqual(got.total, 1)
        self.assertIsNone(got.newest_date)

    def test_briefs_and_unattributed_items_are_not_a_desks_material(self):
        got = desk_availability([
            record("brief", "japan", "2026-12-17", "b"),
            record("official_link", None, "2026-12-17", "l"),
        ], ["japan"])["japan"]
        self.assertEqual(got.total, 0)
        with self.assertRaises(ValueError):
            got.state_label


class SourceRestrictions(unittest.TestCase):
    def test_a_refusal_belongs_to_its_publisher(self):
        desk = load_registry().get("us-indopacific")
        states = {r["source"]: r["state"] for r in desk.source_restrictions}
        self.assertEqual(states, {"U.S. Pacific Command (pacom.mil)": "access_blocked",
                                  "DVIDS": "paused"})
        self.assertNotEqual(desk.status, "access_blocked")
        self.assertFalse(desk.is_collecting)
        self.assertFalse(desk.has_production_records)

    def test_a_malformed_restriction_is_refused(self):
        raw = (REPO_ROOT / "desks" / "registry.json").read_text("utf-8")
        for bad in ({"source": "X", "state": "blocked", "note": "n"},
                    {"source": "X", "state": "paused"},
                    {"source": " ", "state": "paused", "note": "n"}):
            data = json.loads(raw)
            next(d for d in data["desks"]
                 if d["slug"] == "us-indopacific")["source_restrictions"] = [bad]
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "registry.json"
                path.write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaises(RegistryError):
                    load_registry(path)


class ReaderState(unittest.TestCase):
    def setUp(self):
        self.desks = PublicView(TRACKED_DB).desk_directory()
        self.slugs = [d.slug for d in self.desks]

    def view(self, records):
        return self.desks.with_availability(desk_availability(records, self.slugs))

    def test_published_links_make_a_non_collecting_desk_publishing(self):
        desk = self.view([record("official_link", "us-indopacific", "2026-12-16", "l")]
                         ).get("us-indopacific")
        self.assertEqual(desk.state, PUBLISHING)
        self.assertEqual(desk.status_label, "Publishing official links")
        # Publishing links is not corpus admission.
        self.assertFalse(desk.is_collecting)
        self.assertIsNone(desk.record_count)

    def test_a_desk_with_nothing_published_keeps_its_registry_state(self):
        for desk in self.view([]):
            with self.subTest(desk=desk.slug):
                self.assertEqual(desk.state, desk.status)
                self.assertEqual(desk.status_label, desk.entry.status_label)

    def test_a_collecting_desk_stays_live_whatever_else_it_publishes(self):
        desk = self.view([record("official_link", "korea", "2026-12-17", "l")]).get("korea")
        self.assertEqual(desk.state, "live")


class LeadingItem(unittest.TestCase):
    def front(self, kind):
        desks = PublicView(TRACKED_DB).desk_directory()
        row = record(kind, "japan", "2026-12-17", "x:1", ipr_url=LIVE_BASE.rstrip("/") + "/record/x.html",
                     title="A title", original_title=None, issuer="I", source="S")
        held = desk_availability([row], [d.slug for d in desks])
        return desk_front_rows(desks.with_availability(held), {}, [])["rows"]

    def test_a_selected_record_leads_only_while_nothing_newer_is_held(self):
        """China's rows are a selection, so a newer record can be missing from it."""
        desks = PublicView(TRACKED_DB).desk_directory()
        held = desks.with_availability(desk_availability(
            [record("archive_record", "china", "2026-12-20", "3")], [d.slug for d in desks]))
        older, same, newer = ({"id": i, "desk_id": "china", "published_date": day}
                              for i, day in ((1, "2026-12-19"), (2, "2026-12-19"),
                                             (3, "2026-12-20")))
        for corpus, leads in (([newer, same, older], 3), ([same, older], 1)):
            with self.subTest(newest=corpus[0]["id"]):
                front = desk_front_rows(held, {"china": [older]}, corpus)["rows"]
                self.assertEqual([r["record"]["id"] for r in front], [leads])

    def test_a_kind_without_a_reader_mark_never_leads_a_desk(self):
        self.assertEqual(self.front("preserved_original")[0]["item"]["kind_label"],
                         "Licensed original text")
        # A link has no text to lead with: it is offered as a link only.
        link = self.front("official_link")[0]
        self.assertIsNone(link["item"])
        self.assertEqual(link["link"]["route"], "record/x.html")
        self.assertEqual(self.front("reviewed_translation"), [])

    def test_cards_and_archive_rows_say_when_only_selected_points_are_covered(self):
        import jinja2
        from core.daily_machine_records import SELECTED_POINTS_FAMILIES, archive_rows
        self.assertEqual(SELECTED_POINTS_FAMILIES, {
            "sg_mindef_releases", "jp_jcg_press_en", "us_uscc_press_en", "ph_afp_articles",
            "ph_nsc_official_statements", "id_kemhan_news", "kr_policy_dapa_releases"})
        templates = jinja2.Environment(autoescape=True, loader=jinja2.FileSystemLoader(
            str(REPO_ROOT / "site/preview/templates")))
        card = templates.from_string(
            '{% from "_records.html" import front_item %}{{ front_item(i, lead=true) }}')
        desks = PublicView(TRACKED_DB).desk_directory()
        held = desks.with_availability(desk_availability(
            [record("machine_explanation", "japan", "2026-12-17", "x:1", title="T", issuer="I",
                    ipr_url=LIVE_BASE.rstrip("/") + "/record/x.html", original_title=None,
                    source="S")], [d.slug for d in desks]))
        for family, label, row_says in (
                ("ph_afp_articles", "Machine explanation, not human-reviewed · Selected points", True),
                ("kr_policy_dapa_releases",
                 "Machine explanation, not human-reviewed · Selected points", True),
                ("unlisted_family", "Machine explanation, not human-reviewed", False)):
            with self.subTest(family=family):
                machine = {"record_path": "record/x.html", "source_family": family,
                           "source_identity": "synthetic", "summary": "One point. Another point.",
                           "published_date": "2026-12-17", "desk_id": "japan", "publisher": "P",
                           "source_label": "S", "url": "https://example.invalid/x"}
                item = desk_front_rows(held, {}, [], [machine])["rows"][0]["item"]
                self.assertIn(label, card.render(i=item))
                row, = archive_rows([machine])
                self.assertEqual("Covers selected points only." in row["processing"], row_says)


class KoreaCountsNote(unittest.TestCase):
    def test_the_note_agrees_in_number(self):
        import jinja2
        templates = jinja2.Environment(autoescape=True, loader=jinja2.FileSystemLoader(
            str(REPO_ROOT / "site/preview/templates")))
        templates.filters["reader_date"] = str  # used by the other notes in the file
        note = templates.from_string('{% from "_source_notes.html" import korea_counts_note %}'
                                     '{{ korea_counts_note(shown, on_records) }}')
        one = note.render(shown=2, on_records=1)
        self.assertIn("1 of them is an archive record, counted only as that.", one)
        self.assertIn("The other 1 is counted as a licensed original text and is also "
                      "among the official links.", one)
        many = note.render(shown=5, on_records=2)
        self.assertIn("2 of them are archive records, counted only as that.", many)
        self.assertIn("The other 3 are counted as licensed original texts and are also "
                      "among the official links.", many)
        self.assertNotIn("The other", note.render(shown=2, on_records=2))


class LastCollected(unittest.TestCase):
    def test_the_run_supplies_the_date_when_a_result_has_none(self):
        """Shared-Daily results carry no start time of their own. Reading only
        that column froze Singapore at 29 October while it ran every day."""
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "pla_watch.db"
            shutil.copyfile(TRACKED_DB, db)
            con = sqlite3.connect(str(db))
            try:
                con.execute("UPDATE source_run_results SET started_at=NULL")
                taiwan = con.execute(
                    "SELECT MAX(substr(started_at,1,10)) FROM scrape_runs WHERE id IN "
                    "(SELECT scrape_run_id FROM source_run_results WHERE source_slug='tw_mofa_en' "
                    "AND is_failure=0 AND status NOT IN ('not_implemented','skipped_disabled'))"
                ).fetchone()[0]
                con.commit()
                last = con.execute("SELECT MAX(substr(started_at,1,10)) FROM scrape_runs "
                                   "WHERE id IN (SELECT scrape_run_id FROM source_run_results)"
                                   ).fetchone()[0]
            finally:
                con.close()
            dates = {d.slug: d.last_successful_run for d in PublicView(db).desk_directory()}
        # A release alone is not evidence of an unattended run.
        self.assertEqual(set(dates), {d.slug for d in load_registry() if d.sources})
        self.assertEqual(dates["taiwan"], taiwan)
        if taiwan is None:
            dates.pop("taiwan")
        self.assertTrue(all(dates.values()), dates)
        self.assertLessEqual(max(dates.values()), last)


class RenderedSurfaces(DeskCase):
    """Home, Desks and Coverage agree with the Archive this build wrote."""

    def setUp(self):
        from bs4 import BeautifulSoup
        self.soup = lambda name: BeautifulSoup(self.page(name), "html.parser")
        kinds = {"archive_record", "preserved_original", "machine_explanation", "official_link"}
        self.held = {e.slug: Counter() for e in load_registry().public_entries}
        self.newest = {}
        for row in json.loads(self.page("archive-research-index.json"))["records"]:
            if row["record_type"] in kinds:
                for slug in row["desks"]:
                    if slug in self.held:
                        self.held[slug][row["record_type"]] += 1
                        if row["date"]:
                            self.newest[slug] = max(self.newest.get(slug, ""), row["date"])

    def test_home_lists_every_desk_the_archive_holds_material_for(self):
        home = self.soup("index.html")
        shown = {a["href"] for a in home.select(".home-newest .desk-cell > a")}
        self.assertEqual(shown, {e.route for e in load_registry().public_entries
                                 if self.held[e.slug]})
        empty = home.select_one(".home-desks-empty")
        for entry in load_registry().public_entries:
            if self.held[entry.slug]:
                with self.subTest(desk=entry.slug):
                    self.assertNotIn(entry.name, empty.get_text() if empty else "")

    def test_home_shows_each_desks_newest_date_and_its_links_resolve(self):
        home = self.soup("index.html")
        for cell in home.select(".home-newest .records-desks > .records-day"):
            slug = cell.select_one(".desk-cell > a")["href"].removesuffix(".html")
            with self.subTest(desk=slug):
                self.assertEqual(max(t["datetime"] for t in cell.select("time")),
                                 self.newest[slug])
                for a in cell.select("a[href]"):
                    if "://" not in a["href"]:
                        self.assertTrue((self.out / a["href"]).is_file(), a["href"])

    def test_a_leading_item_is_marked_as_the_kind_the_archive_gives_it(self):
        """Rows that are not archive records: the mark, the date and the page
        each come from the one Archive entry the row stands for."""
        marks = {"machine_explanation": "Machine explanation, not human-reviewed",
                 "preserved_original": "Licensed original text"}
        index = {(r["ipr_url"] or "").split("indopacificrecord.org/", 1)[-1]: r for r in
                 json.loads(self.page("archive-research-index.json"))["records"]}
        checked = 0
        for row in self.soup("index.html").select(".home-newest .record-row"):
            entry = index[row.select_one("h3 a")["href"]]
            if entry["record_type"] == "archive_record":
                continue
            checked += 1
            with self.subTest(entry=entry["id"]):
                self.assertEqual(row.select_one(".row-via").get_text(strip=True).split(" · ")[0],
                                 marks[entry["record_type"]])
                stamp = row.select_one("time")
                self.assertEqual(stamp["datetime"], entry["date"])
                day = date.fromisoformat(entry["date"])
                self.assertEqual(stamp.get_text(strip=True),
                                 "%d %s %d" % (day.day, calendar.month_name[day.month], day.year))
        self.assertTrue(checked, "no desk leads with an explanation or original")
        headings = {"human_analysis": "Related Brief",
                    "machine_explanation": "Newest machine explanation",
                    "preserved_original": "Newest licensed original text",
                    "archive_record": "Newest record"}
        plates = self.soup("desks.html").select("section[data-desk] .desks-latest")
        for plate in plates:
            link = plate.select_one(".desks-title a")
            if link:
                entry = index[link["href"]]
                with self.subTest(plate=entry["id"]):
                    self.assertEqual(plate.select_one(".desks-label").get_text().split(",")[0].strip(),
                                     headings[entry["record_type"]])

    def test_every_link_a_month_page_lists_is_in_the_archive(self):
        """Three Vietnamese ministry links sat on their month page for two
        months and were never in the Archive: nothing passed them to it."""
        from bs4 import BeautifulSoup
        held = {r["source_url"] for r in
                json.loads(self.page("archive-research-index.json"))["records"]}
        listed = 0
        for page in sorted(self.out.glob("*-official-links/*.html")):
            for a in BeautifulSoup(page.read_text("utf-8"), "html.parser").select(
                    'main li a[href^="https://"]'):
                listed += 1
                with self.subTest(page=page.name, url=a["href"]):
                    self.assertIn(a["href"], held)
        self.assertGreater(listed, 400)

    def test_desks_page_counts_each_component_from_the_archive(self):
        desks = self.soup("desks.html")
        labels = {"archive_record": "Archive record", "machine_explanation": "Machine explanation",
                  "preserved_original": "Licensed original text", "official_link": "Official link"}
        for slug, held in self.held.items():
            stats = {d.dt.get_text(strip=True): d.dd.get_text(strip=True) for d in
                     desks.select('section[data-desk="%s"] .deskmap-stats div' % slug)}
            for kind, label in labels.items():
                with self.subTest(desk=slug, kind=kind):
                    shown = stats.get(label if held[kind] == 1 else label + "s")
                    self.assertEqual(shown, "{:,}".format(held[kind]) if held[kind] else None)

    def test_a_publishers_refusal_is_not_the_desks_state(self):
        for name in ("desks.html", "coverage.html"):
            with self.subTest(page=name):
                page = self.page(name)
                self.assertIn("U.S. Pacific Command (pacom.mil)", page)
                self.assertIn("access refused by the publisher", page)
        plate = self.soup("desks.html").select_one('section[data-desk="us-indopacific"]')
        state = plate.select_one(".desk-state").get_text(strip=True)
        self.assertTrue(state.startswith("Publishing official links"), state)
        self.assertNotIn("Access blocked", state)

    def test_korea_counts_are_reconciled_with_the_korea_desk_page(self):
        """Archive entries list a release with a record once; the desk page
        counts releases. Both pages say so, with figures that add up."""
        originals = len(self.soup("korea.html").select("[data-korea-original-text]"))
        held = self.held["korea"]
        on_records = originals - held["preserved_original"]
        self.assertGreater(on_records, 0)
        self.assertLessEqual(on_records, held["archive_record"])
        for name in ("coverage.html", "desks.html"):
            with self.subTest(page=name):
                notes = self.soup(name).select("[data-korea-counts]")
                self.assertEqual(len(notes), 1)
                text = notes[0].get_text()
                self.assertIn("original text for %d releases; %d of them %s"
                              % (originals, on_records, "is an archive record"
                                 if on_records == 1 else "are archive records"), text)
                # The rest are listed twice: as a text and as an official link.
                rest = originals - on_records
                self.assertIn("The other %d %s also among the official links." % (
                    rest, "is counted as a licensed original text and is" if rest == 1
                    else "are counted as licensed original texts and are"), text)
        index = json.loads(self.page("archive-research-index.json"))["records"]
        urls = {kind: {r["source_url"] for r in index
                       if "korea" in r["desks"] and r["record_type"] == kind}
                for kind in ("preserved_original", "official_link")}
        self.assertEqual(len(urls["preserved_original"]), originals - on_records)
        self.assertLessEqual(urls["preserved_original"], urls["official_link"])

    def test_links_and_explanations_never_inflate_the_archive_total(self):
        records = sum(held["archive_record"] for held in self.held.values())
        self.assertIn("{:,} archive records".format(records), self.page("desks.html"))


if __name__ == "__main__":
    unittest.main()
