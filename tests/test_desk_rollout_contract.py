"""
Desk roster contract for the release candidate.

The desk directory is the surface where this project is most able to overstate
itself: a planned desk rendered like a live one, a reference desk quietly
promoted, or an invented count under an empty desk would each be a claim the
corpus cannot support. These tests fix the roster and its states against the
data and configuration they must be derived from, and pin the legacy China
routes the transition must not break.

Nothing here collects, enables a source, or writes to the tracked database.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "site" / "preview"))
import generate_preview as gp                                    # noqa: E402
from core.desk_registry import load_registry                      # noqa: E402
from scripts.reconcile_db import _read_only                      # noqa: E402

TRACKED_DB = REPO_ROOT / "pla_watch.db"
PRODUCTION_OUT = REPO_ROOT / "output"
MANIFESTS = REPO_ROOT / "desks"


class DeskCase(unittest.TestCase):
    """Builds once into a throwaway directory."""

    @classmethod
    def setUpClass(cls):
        if not TRACKED_DB.exists():
            raise unittest.SkipTest("production database not present")
        cls.tmp = Path(tempfile.mkdtemp(prefix="desk-rollout-"))
        cls.out = cls.tmp / "build"
        gp.build(cls.out, "Test Title", TRACKED_DB,
                 snapshot=gp.snapshot_from_corpus(TRACKED_DB))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def page(self, name: str) -> str:
        return (self.out / name).read_text(encoding="utf-8")

    def assertPhilippinesLinksReachableOnce(self, page, links, desk="philippines"):
        """The bounded desk lists exactly the newest desk_limit(desk)
        admitted links (Philippines grouped AFP then NSC), each once; its
        single full-index link leads to a hub and month pages that together
        carry every admitted link exactly once, with no orphan or missing
        month page."""
        from core import official_link_index as oli
        marker = r'data-regional-official-source-id="([^"]+)"'
        shown = [r["source_identity"]
                 for r in oli.desk_listing(desk, links)]
        self.assertEqual(len(shown), min(len(links), oli.desk_limit(desk)))
        self.assertEqual(re.findall(marker, page), shown)
        hub = oli.hub_route(desk)
        self.assertEqual(page.count('href="%s"' % hub), 1)
        routes = oli.index_routes(desk, links)
        self.assertEqual(routes[0], hub)
        self.assertTrue((self.out / hub).is_file())
        self.assertEqual(sorted(p.relative_to(self.out).as_posix() for p in
                                (self.out / oli.month_dir(desk)).glob("*.html")),
                         sorted(routes[1:]))
        indexed = []
        for route in routes[1:]:
            indexed += re.findall(marker, self.page(route))
        self.assertEqual(len(indexed), len(set(indexed)))
        self.assertEqual(indexed, [r["source_identity"] for r in links])
        return shown

    @staticmethod
    def db():
        """
        Read the tracked database through the scratch-copy helper.

        Never `sqlite3.connect()` on the tracked file, even read-only: it is in
        WAL mode, so an open can leave a -wal/-shm beside it. That is the run-475
        defect, and `test_workflow_failure_paths` enforces the rule.
        """
        return _read_only(str(TRACKED_DB))


class TestRosterMatchesConfiguration(DeskCase):

    def test_the_registry_is_the_only_desk_roster(self):
        """
        There is no second list. The renderer used to carry a `DESKS`
        presentation constant beside `desks/*/manifest.json`, and two lists of
        desks with no relationship between them is exactly the configuration
        that lets a page promote a desk no source supports.
        """
        source = (REPO_ROOT / "site" / "preview"
                  / "generate_preview.py").read_text(encoding="utf-8")
        self.assertNotRegex(source, r"^DESKS\s*=", "a second desk roster returned")
        self.assertIn("PublicView", source)
        self.assertTrue((REPO_ROOT / "desks" / "registry.json").is_file())

    def test_china_singapore_korea_vietnam_are_the_collecting_desks(self):
        live = [e for e in load_registry() if e.is_collecting]
        self.assertEqual(sorted(e.slug for e in live), ["china", "korea", "singapore", "vietnam"])

    def test_taiwan_shares_daily_for_mofa_metadata_only(self):
        from bs4 import BeautifulSoup
        from core.manifests import load_all_desks
        desk = load_registry().get("taiwan")
        self.assertEqual(desk.status, "shadow")
        self.assertEqual(desk.manifest_path, "desks/taiwan/manifest.json")
        self.assertEqual([(s.slug, s.enabled, s.access_method) for s in desk.sources],
                         [("tw_mofa_en", True, "manual")])
        self.assertFalse(load_all_desks()[desk.slug].desk.active)
        self.assertFalse(desk.may_show_record_count)
        for route in ("index.html", "desks.html", "coverage.html"):
            self.assertIn('href="taiwan.html"', self.page(route))
        page = BeautifulSoup(self.page(desk.route), "html.parser")
        self.assertIn("Taipei", page.select_one(".locator").get_text())
        self.assertIn("Foreign ministry releases and statements", page.select_one(".status-panel").get_text())
        self.assertEqual([td.contents[0].strip() for td in page.select('td[data-label="Source"]') if td.find_parent('tr').select_one('td[data-label="Note"]')],
                         ["Coast Guard Administration", "Maritime and Port Bureau",
                          "Ministry of National Defense", "Ministry of Foreign Affairs",
                          "Legislative Yuan"])
        self.assertFalse(page.select('a[href*="mnd.gov.tw"]'))
        self.assertTrue(page.select_one("#source-guide"))
        self.assertIn('source/tw_mofa_en.html', {a["href"] for a in page.select("main a[href]")})

    def test_taiwan_reading_links_only_to_existing_public_material(self):
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(self.page("taiwan.html"), "html.parser")
        slugs = {"taiwan-f16-deliveries-costs-of-delay",
                 "china-western-pacific-deployment-coordination-2026"}
        rows = json.loads(self.page("archive-research-index.json"))["records"]
        associated = [r for r in rows if "taiwan" in r["desks"]]
        self.assertLessEqual({r["record_type"] for r in associated}, {"human_analysis", "official_link"})
        releases = [r for r in associated if r["record_type"] == "official_link"]
        for item in releases:
            self.assertRegex(item["source_url"], r"^https://en\.mofa\.gov\.tw/News_Content\.aspx\?n=13(?:29|30)&s=\d+$")
            self.assertIn("OGDL-Taiwan", item["processing"])
            self.assertFalse(item["text"] or item["summary"])
        self.assertEqual(len(soup.select('[aria-labelledby="tw-releases"] li')), min(len(releases), 5))
        self.assertLessEqual({"analysis:" + s for s in slugs}, {r["id"] for r in associated})
        paths = {a["href"] for a in soup.select("main h3 a")}
        for slug in slugs:
            route = "briefs/" + slug + ".html"
            self.assertIn(route, paths)
            self.assertIn('id="s-publishers"', self.page(route))
        cited = [a["href"] for a in soup.select("#cited-publications li a")]
        self.assertTrue(cited)
        self.assertEqual(len(cited), len(set(cited)))
        by_url = {r["ipr_url"]: r for r in rows if r["id"].startswith("cited:")}
        for path in cited:
            self.assertTrue((self.out / path).is_file())
            record = by_url["https://indopacificrecord.org/" + path]
            self.assertEqual(record["record_type"], "official_link")
            self.assertNotIn("taiwan", record["desks"])
        self.assertIn('value="taiwan"', self.page("archive.html"))
        self.assertIn('archive.html?scope=published&desk=taiwan&record_type=human_analysis',
                      {a["href"] for a in soup.select("main a[href]")})

    def test_desk_reading_excludes_unpublished_items_and_unrelated_hosts(self):
        from types import SimpleNamespace
        desk = SimpleNamespace(slug="test", research={
            "related_briefs": ["released", "review", "fixture", "absent"],
            "citation_hosts": ["official.example"]})
        def brief(slug, **kw):
            return dict(slug=slug, source_linked=True, **kw)
        released = brief("released")
        collection = SimpleNamespace(briefs=[released, brief("review", is_review=True),
                                              brief("fixture", synthetic=True), brief("other")])
        item = dict(independence="official", url="https://official.example/a",
                    cited_in=[{"slug": "released"}])
        linked = gp.desk_reading([desk], collection, [
            item, dict(item, url="https://official.example.invalid/a"),
            dict(item, independence="independent"), dict(item, cited_in=[{"slug": "review"}])])
        self.assertEqual(linked, {"test": {"briefs": [released], "citations": [item]}})
        collection.briefs.remove(released)
        self.assertEqual(gp.desk_reading([desk], collection, [item]), {})

    def test_a_collecting_desk_must_have_an_enabled_source(self):
        """Derived, not declared: the count comes from the desk's manifest."""
        for entry in load_registry():
            with self.subTest(desk=entry.slug):
                if entry.is_collecting:
                    self.assertGreater(entry.enabled_source_count, 0)
                else:
                    self.assertFalse(entry.may_show_record_count)

    def test_a_non_collecting_desk_declares_no_production_records(self):
        for entry in load_registry():
            with self.subTest(desk=entry.slug):
                if not entry.is_collecting:
                    self.assertFalse(entry.has_production_records)

    def test_the_database_contains_only_desks_with_production_manifests(self):
        """Every desk row was synced from a production manifest, and every
        collecting desk has its row. The tracked database may lag a newly
        registered manifest until Daily's migration step syncs it; it may
        never lead configuration."""
        with self.db() as con:
            desks = {r[0] for r in con.execute("SELECT desk_id FROM desks")}
        registry = load_registry()
        declared = {e.slug for e in registry if e.manifest_path is not None}
        collecting = {e.slug for e in registry if e.is_collecting}
        self.assertLessEqual(desks, declared)
        self.assertLessEqual(collecting, desks)

    def test_every_enabled_source_belongs_to_a_collecting_desk_or_is_manual(self):
        """A fetched source enabled under any other desk would be collection
        this product has not declared. A manual source is never fetched: it
        is enabled only for its governed admission, and may sit under a
        non-collecting desk because admitting link metadata or signed machine
        output is not collection."""
        with self.db() as con:
            rows = con.execute(
                "SELECT slug, desk_id, is_active, access_method FROM sources").fetchall()
        self.assertTrue(rows, "no sources configured")
        collecting = {e.slug for e in load_registry() if e.is_collecting}
        for slug, desk_id, active, access_method in rows:
            with self.subTest(source=slug):
                if active and access_method != "manual":
                    self.assertIn(desk_id, collecting)

    # The two Japan sources production is authorized to know: the MOD news-feed
    # registration and the Japan Coast Guard English releases (#1045,
    # migration m0023). Any other Japan source still fails this contract.
    AUTHORIZED_JAPAN_SOURCES = frozenset({"jp_mod_news_ja", "jp_jcg_press_en"})

    def test_japan_has_no_fetched_source_and_no_articles(self):
        """Production may know only the authorized Japan sources, each a manual
        registration for governed link admission. Nothing fetches them and no
        Japan article row may exist."""
        with self.db() as con:
            japan = con.execute(
                "SELECT slug, access_method FROM sources WHERE desk_id = 'japan' "
                "OR slug LIKE '%japan%' OR slug LIKE '%mod_jp%'").fetchall()
            articles = con.execute(
                "SELECT COUNT(*) FROM articles a JOIN sources s ON s.id = a.source_id "
                "WHERE s.desk_id IN ('japan', 'philippines', 'indonesia')").fetchone()[0]
        self.assertLessEqual({slug for slug, _ in japan}, self.AUTHORIZED_JAPAN_SOURCES)
        self.assertTrue(all(method == "manual" for _, method in japan))
        self.assertEqual(articles, 0)

    def test_only_reviewed_production_manifests_are_discoverable(self):
        """The loader globs desks/*/manifest.json, so a manifest landing there
        is a reviewed act (docs/desks/MIGRATION.md). Shadow drafts stay under
        shadow/. The three shadow desks registered on 2026-11-01 declare only
        manual sources, which nothing fetches."""
        discovered = {p.parent.name for p in MANIFESTS.glob("*/manifest.json")}
        self.assertEqual(discovered, {"china", "indonesia", "japan", "korea",
                                      "philippines", "singapore", "taiwan", "us-indopacific", "vietnam"})
        from core.manifests import load_all_desks
        for desk in ("indonesia", "japan", "philippines", "taiwan", "us-indopacific"):
            cfg = load_all_desks()[desk]
            self.assertEqual(cfg.desk.public_status, "shadow")
            self.assertFalse(cfg.desk.active)
            for src in cfg.sources:
                self.assertEqual(src.access_method, "manual")
                self.assertIsNone(src.adapter)

    def test_the_us_is_not_a_live_desk(self):
        """
        U.S. Pacific Command was probed once per endpoint on 2026-08-26: the
        site root, the Press Releases and Readouts listing and robots.txt all
        return 403 at the edge. That is a restriction on one publisher, not the
        desk's status. What this test protects is unchanged — the desk admits
        no originals to the corpus. Since runtime migration 4 its
        first two registered sources are the manual USCC and Treasury listing-metadata
        families admitted through the governed dispatch; the third is the USCC
        press-release narrative family `us_uscc_press_en` (founder activation of
        2026-11-22). Nothing fetches them from public Daily.
        """
        us = load_registry().get("us-indopacific")
        self.assertIsNotNone(us)
        self.assertEqual(us.status, "shadow")
        self.assertFalse(us.is_collecting)
        self.assertEqual(us.manifest_path, "desks/us-indopacific/manifest.json")
        self.assertEqual(us.configured_source_count, 3)
        self.assertEqual(us.enabled_source_count, 3)
        self.assertEqual({s.access_method for s in us.sources}, {"manual"})
        self.assertIn("not in the archive", us.status_label.lower())

    def test_us_desk_limit_uses_owner_approved_neutral_evidence_standard(self):
        us = load_registry().get("us-indopacific")
        self.assertIsNotNone(us)
        expected = (
            "U.S. institutional statements are evaluated under the same "
            "source-verification and editorial standards as every other desk; "
            "they are not treated as independent confirmation of their own claims."
        )
        self.assertTrue(us.limits[-1].endswith(expected), us.limits[-1])
        self.assertNotIn("our side", " ".join(us.limits).lower())
        self.assertEqual(us.status, "shadow")
        self.assertEqual({s.access_method for s in us.sources}, {"manual"})

    def test_singapore_is_live_and_promoted(self):
        """
        Promoted 2026-09-21 (DECISION_LOG owner sign-off). The desk is now
        discoverable through the same production manifest glob as China, and
        may show a record count.
        """
        sg = load_registry().get("singapore")
        self.assertIsNotNone(sg)
        self.assertEqual(sg.status, "live")
        self.assertTrue(sg.is_collecting)
        self.assertEqual(sg.configured_source_count, 1)
        self.assertEqual(sg.enabled_source_count, 1)
        self.assertTrue(sg.has_production_records)
        self.assertTrue(sg.may_show_record_count)

    def test_the_production_manifest_is_discoverable(self):
        """
        `load_all_desks()` globs `desks/*/manifest.json`; the registry now
        points at a manifest under `desks/`, and that is what makes syncing
        configuration write a Singapore desk into the tracked database.
        """
        sg = load_registry().get("singapore")
        self.assertEqual(sg.manifest_path, "desks/singapore/manifest.json")
        self.assertTrue((MANIFESTS / "singapore" / "manifest.json").exists())
        discovered = {p.parent.name for p in MANIFESTS.glob("*/manifest.json")}
        self.assertEqual(discovered, {"china", "indonesia", "japan", "korea",
                                      "philippines", "singapore", "taiwan", "us-indopacific", "vietnam"})

    def test_singapore_shows_no_stale_shadow_language(self):
        """
        A promoted desk's page must not still read as an unqualified shadow
        evaluation under an active gate: no elapsed-day counter, no "still
        gated" framing, no "no verdict reached" disclaimer. The qualification
        record itself (required days, checkpoints) is retained as historical
        evidence of how the desk reached live status — DECISION_LOG
        2026-09-21 — and must still be disclosed, just not as an open gate.
        """
        html = self.page("singapore.html").lower()
        for counter in (r"day\s+\d+\s+of\s+30", r"\d+\s*/\s*30\s*days",
                        r"\d+\s+shadow\s+days?", r"shadow\s+day\s+\d+"):
            with self.subTest(pattern=counter):
                self.assertNotRegex(html, counter)
        for stale in ("not a qualified desk", "no review has been completed",
                      "no verdict has been reached"):
            with self.subTest(claim=stale):
                self.assertNotIn(stale, html)
        # The historical record stays — a promoted desk is not a desk whose
        # qualification history was deleted.
        self.assertIn("consecutive days required</dt><dd>30", html)
        self.assertRegex(re.sub(r"\s+", " ", html), "historical qualification evidence")
        self.assertNotIn("what qualification requires", html)
        self.assertIn("record from before this desk went live", html)
        # The owner promoted the desk without a completed Day 30 review.
        self.assertNotIn("how this desk qualified", html)

    def test_singapore_record_membership_matches_the_promotion(self):
        """
        Pins the exact promotion this activation preserves: 57 promoted
        records (the closed one-off batch, identified by its own
        shadow_promotions ledger rows, each still present as an article with
        no scrape_run_id) under the desk's declared source identity, both
        charset-damaged records held out, and the three named news releases
        present. Records the scheduled daily run has collected since carry a
        run id and grow the desk's total; they neither join nor alter the
        promoted batch, so the total is not pinned. A missing run id alone is
        not the batch: manual or custody admissions also write none.
        """
        with self.db() as con:
            batch = con.execute(
                "SELECT COUNT(*) FROM shadow_promotions "
                "WHERE source_slug = 'sg_mindef_releases' "
                "  AND promoted_at = '2026-09-22T03:29:33+00:00'").fetchone()[0]
            promoted = con.execute(
                "SELECT COUNT(*) FROM articles a "
                "JOIN sources s ON a.source_id = s.id "
                "JOIN shadow_promotions sp ON sp.url = a.url "
                "  AND sp.source_slug = 'sg_mindef_releases' "
                "  AND sp.promoted_at = '2026-09-22T03:29:33+00:00' "
                "WHERE s.slug = 'sg_mindef_releases' "
                "  AND a.scrape_run_id IS NULL").fetchone()[0]
            count = con.execute(
                "SELECT COUNT(*) FROM articles a "
                "JOIN sources s ON a.source_id = s.id "
                "WHERE s.slug = 'sg_mindef_releases'").fetchone()[0]
            desk_ids = {r[0] for r in con.execute(
                "SELECT DISTINCT s.desk_id FROM articles a "
                "JOIN sources s ON a.source_id = s.id "
                "WHERE s.slug = 'sg_mindef_releases'")}
            held = con.execute(
                "SELECT a.url FROM articles a "
                "JOIN sources s ON a.source_id = s.id "
                "WHERE s.slug = 'sg_mindef_releases' "
                "  AND (a.url LIKE '%15aug26-speech%' "
                "       OR a.url LIKE '%16sep26-speech%')").fetchall()
            required = {}
            for token in ("29aug26-nr", "9sep26-nr", "19sep26-nr"):
                required[token] = con.execute(
                    "SELECT COUNT(*) FROM articles a "
                    "JOIN sources s ON a.source_id = s.id "
                    "WHERE s.slug = 'sg_mindef_releases' "
                    "  AND a.url LIKE ?", ("%/" + token + "/",)).fetchone()[0]
        self.assertEqual(batch, 57)
        self.assertEqual(promoted, 57)
        self.assertGreaterEqual(count, promoted)
        self.assertEqual(desk_ids, {"singapore"})
        self.assertEqual(held, [], "a held record reached the tracked database")
        for token, n in required.items():
            with self.subTest(record=token):
                self.assertEqual(n, 1)

    def test_held_records_reach_no_public_page(self):
        """The two charset-damaged records must not be reachable through any
        rendered record page, the desk page, or the source page — held means
        held everywhere public, not merely excluded from the count."""
        checked = ("singapore.html", "source/sg_mindef_releases.html",
                   "archive.html", "corpus-guide.html")
        for held_token in ("15aug26-speech", "16sep26-speech"):
            for page in checked:
                with self.subTest(page=page, token=held_token):
                    self.assertNotIn(held_token, self.page(page))

    def test_counts_are_never_hard_coded_in_a_template(self):
        """Every figure a reader sees must come from the corpus."""
        templates = (REPO_ROOT / "site" / "preview" / "templates")
        for tpl in sorted(templates.glob("*.html")):
            text = tpl.read_text(encoding="utf-8")
            with self.subTest(template=tpl.name):
                self.assertNotRegex(
                    text, r"\b\d[\d,]{2,}\s+(records|articles|sources)\b",
                    "%s hard-codes a corpus figure" % tpl.name)


class IndonesiaPublicStatusWithoutCorpus(DeskCase):
    """Public country page is allowed; the source and archive are not."""

    def test_indonesia_has_a_discoverable_public_route_and_not_live_status(self):
        entry = load_registry().get("indonesia")
        self.assertIsNotNone(entry)
        self.assertEqual(entry.status, "shadow")
        self.assertTrue(entry.public)
        self.assertEqual(str(entry.manifest_path).replace("\\", "/")
                         .rsplit("desks/", 1)[-1], "indonesia/manifest.json")
        self.assertFalse(entry.has_production_records)
        self.assertFalse(entry.is_collecting)
        self.assertEqual([s.access_method for s in entry.sources], ["manual"])
        self.assertIn('href="indonesia.html"', self.page("desks.html"))
        self.assertTrue((self.out / "indonesia.html").is_file())

    def test_indonesia_page_is_nonempty_but_publishes_zero_unapproved_references(self):
        html = self.page("indonesia.html")
        self.assertIn("Indonesia Desk", html)
        self.assertIn("Kemhan", html)
        self.assertIn("https://www.kemhan.go.id/category/berita", html)
        self.assertIn("Official publisher starting point", html)
        self.assertIn("Individually reviewed official-source references", html)
        self.assertIn("No individual source references have completed", html)
        self.assertIn("no archive records", html.lower())
        self.assertNotIn("data-reference-list", html)
        self.assertNotIn("text_original", html)
        self.assertNotIn("body_original", html)
        self.assertNotIn("state/shadow.db", html)
        # Fifteen factual first-party link pointers are not the approved-citation
        # register. They must never carry full articles or corpus admission.
        from core.indonesia_official_index import load
        from bs4 import BeautifulSoup
        links = BeautifulSoup(html, "html.parser").select(
            'ol[aria-label="Fifteen external ministry news links"] a')
        self.assertEqual([a["href"] for a in links],
                         [x["source_url"] for x in load()])
        self.assertIn("publisher references, not independently", html)
        self.assertNotIn("NOT APPROVED FOR PUBLICATION", html)

    def test_public_directory_distinguishes_reference_from_production(self):
        html = self.page("desks.html")
        self.assertIn("Indonesia Desk", html)
        from bs4 import BeautifulSoup
        tally = {dt.get_text(" ", strip=True): dd.get_text(strip=True)
                 for dt, dd in zip(*[iter(BeautifulSoup(html, "html.parser")
                                          .select(".desks-tally dt, .desks-tally dd"))] * 2)}
        # Singapore still collects, but its new items are links and
        # explanations, so it is not counted as adding records.
        adding = sorted(x.slug for x in load_registry() if x.adds_archive_records)
        self.assertEqual(adding, ["china", "korea", "vietnam"])
        rows = json.loads(self.page("archive-research-index.json"))["records"]
        kinds = {"archive_record", "preserved_original", "machine_explanation", "official_link"}
        publishing = {d.slug for d in load_registry().public_entries
                      if any(r["record_type"] in kinds and d.slug in r["desks"] for r in rows)}
        self.assertEqual(publishing, {d.slug for d in load_registry().public_entries})
        self.assertEqual(tally, {"Desks": "9",
                                 "With published material": str(len(publishing)),
                                 "Adding archive records": str(len(adding))})
        self.assertEqual(
            sorted(x.slug for x in load_registry() if x.is_collecting),
            ["china", "korea", "singapore", "vietnam"])


class TestJapanDeskIsPlannedNotCoverage(DeskCase):

    def test_the_japan_desk_page_exists_and_is_linked(self):
        self.assertTrue((self.out / "japan.html").is_file())
        self.assertIn('href="japan.html"', self.page("desks.html"))

    def test_the_japan_page_states_no_production_records_and_its_manual_sources(self):
        html = self.page("japan.html")
        self.assertIn("Archive records</dt><dd>None", html)
        self.assertIn("Sources enabled for governed admission</dt><dd>2", html)
        self.assertIn("No source is fetched in production.", html)
        self.assertIn("The public pipeline never fetches", html)
        self.assertNotIn("Sources enabled in shadow", html)
        self.assertNotIn("participate only in isolated shadow collection", html)
        source = self.page("source/jp_mod_news_ja.html")
        self.assertIn("Enabled for governed admission</th>", source)
        self.assertNotIn("Enabled for collection</th>", source)

    def test_the_japan_page_shows_no_collection_statistic(self):
        """Observed publication volume describes the ministry's output, not
        ours. Nothing may read as a record count for this desk.

        The page now reports *measured*, separate shadow-source evidence:
        30 partial MOD scheduled collection slots and one manual JCG Day 0.
        Neither is a production corpus count or a completed human source
        qualification. Do not present a running desk-activation counter or
        imply that the separate JCG collecting-day clock is authorized."""
        html = self.page("japan.html")
        self.assertNotRegex(
            html, r"\b\d[\d,]*\s+(records|articles)\s+collected\b")
        lower = html.lower()
        for counter in (r"day\s+\d+\s+of\s+30", r"\d+\s*/\s*30\s*days",
                        r"\d+\s+shadow\s+days?", r"shadow\s+day\s+\d+"):
            with self.subTest(pattern=counter):
                self.assertNotRegex(lower, counter)
        for raw_field in ("expected_cadence_days", "silence_threshold_days"):
            with self.subTest(field=raw_field):
                self.assertNotIn(raw_field, lower)
        self.assertIn("30 verified scheduled mod collection slots", lower)
        self.assertIn("human source reviews remain unsigned", lower)
        self.assertIn("no daily continuity", lower)

    def test_the_japan_page_is_not_described_as_coverage(self):
        html = re.sub(r"\s+", " ", self.page("japan.html").lower())
        self.assertIn("it is not coverage", html)
        for claim in ("japan coverage", "covering japan", "japan corpus"):
            with self.subTest(claim=claim):
                self.assertNotIn(claim, html)

    def test_the_access_problem_is_disclosed_without_promising_a_workaround(self):
        html = self.page("japan.html")
        self.assertIn("access", html.lower())
        for evasion in ("bypass", "circumvent", "user agent", "user-agent",
                        "proxy", "captcha", "fingerprint"):
            with self.subTest(term=evasion):
                self.assertNotIn(evasion, html.lower())

    def test_no_planned_desk_is_counted_as_a_live_one(self):
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(self.page("index.html"), "html.parser")
        rows = json.loads(self.page("archive-research-index.json"))["records"]
        official = {"archive_record", "preserved_original", "machine_explanation",
                    "official_link"}
        holding = {slug for r in rows if r["record_type"] in official for slug in r["desks"]}
        public_desks = [d for d in gp.PublicView(TRACKED_DB).desk_directory()
                        if d.slug in holding]
        # One row per desk the Archive holds official material for; a desk
        # without any is never given a row.
        shown = soup.select(".home-newest .desk-cell > a")
        self.assertTrue(shown, "the home page lists no desk")
        self.assertEqual({a.get("href") for a in shown},
                         {d.slug + ".html" for d in public_desks})
        # Japan adds nothing to the article corpus, and its row says so: its
        # links are never counted as archive records or called live.
        japan = next(a for a in shown if a.get("href") == "japan.html").parent.get_text(" ")
        self.assertNotIn("archive record", japan)
        self.assertNotIn("Live", japan)
        # A desk with nothing published is named only in the quiet line.
        empty = soup.select_one(".home-desks-empty")
        self.assertEqual(empty is None,
                         len(public_desks) == len(load_registry().public_entries))

    def test_the_volume_rows_still_name_the_joint_staff(self):
        """The row subject moved from the template into the registry so each
        desk can name what it counted; Japan's rows must read as before."""
        html = self.page("japan.html")
        for label, figure in load_registry().get("japan").research["observed_volume"]:
            with self.subTest(label=label):
                self.assertIn("<dt>Joint Staff press releases — %s</dt><dd>%s</dd>"
                              % (label, figure), html)


class TestVietnamMpsLiveCoverage(DeskCase):
    """
    MPS Foreign Affairs is the sole live, manual/private-backed source.
    Both MOIT families remain held; official-link metadata counts separately
    from any actually admitted MPS article, which may legitimately be zero.
    """

    def test_the_vietnam_desk_page_exists_and_is_linked(self):
        self.assertTrue((self.out / "vietnam.html").is_file())
        self.assertIn('href="vietnam.html"', self.page("desks.html"))

    def test_the_registry_declares_only_one_private_backed_mps_source(self):
        entry = load_registry().get("vietnam")
        self.assertEqual(entry.status, "live")
        self.assertTrue(entry.public)
        self.assertEqual(entry.manifest_path, "desks/vietnam/manifest.json")
        self.assertTrue(entry.has_production_records)
        self.assertTrue(entry.is_collecting)
        self.assertTrue(entry.may_show_record_count)
        self.assertEqual((entry.configured_source_count,
                          entry.enabled_source_count), (2, 2))
        self.assertEqual([s.slug for s in entry.sources],
                         ["vn_mps_foreign_affairs_vi", "vn_vpcp_official_documents_vi"])
        self.assertEqual(entry.sources[0].access_method, "manual")

    def test_only_mps_manual_source_enters_the_production_manifest(self):
        """The private collector is not duplicated inside public Daily.
        MOIT and other Vietnam families cannot inherit its authorization."""
        from core.manifests import load_all_desks
        self.assertTrue((REPO_ROOT / "shadow" / "vietnam" / "manifest.json").is_file())
        self.assertTrue((MANIFESTS / "vietnam" / "manifest.json").is_file())
        cfg = load_all_desks()["vietnam"]
        self.assertEqual([s.slug for s in cfg.sources],
                         ["vn_mps_foreign_affairs_vi", "vn_vpcp_official_documents_vi"])
        self.assertTrue(all(s.access_method == "manual" for s in cfg.sources))
        with self.db() as con:
            rows = con.execute(
                "SELECT slug, desk_id, enabled, access_method FROM sources "
                "WHERE desk_id = 'vietnam' ORDER BY slug").fetchall()
        # The synchronised table may or may not yet carry the bibliographic
        # Government Office row; MOIT and every other family must be absent.
        self.assertEqual(rows[0], ("vn_mps_foreign_affairs_vi", "vietnam", 1, "manual"))
        self.assertLessEqual({r[0] for r in rows},
                             {"vn_mps_foreign_affairs_vi", "vn_vpcp_official_documents_vi"})

    def test_the_vietnam_page_discloses_mps_only_without_invented_article_counts(self):
        html = self.page("vietnam.html")
        self.assertIn("Verified official-source links admitted", html)
        self.assertIn("Sources enabled</dt><dd>2", html)
        self.assertIn("Ministry of Public Security — foreign affairs (Vietnamese)", html)
        self.assertNotIn("Sources enabled in shadow", html)
        self.assertIn("MOIT", html)
        # Public article count is drawn from the real DB, never the 25 private
        # originals or three metadata-only links. Either zero or a later real
        # production count is valid for an unattended desk.
        with self.db() as con:
            actual = con.execute(
                "SELECT COUNT(*) FROM articles a JOIN sources s ON a.source_id=s.id "
                "WHERE s.desk_id='vietnam'").fetchone()[0]
        self.assertNotIn("Archive records</dt><dd>None", html)
        self.assertIn("Source records</dt><dd>%s</dd>" % format(actual, ","), html)

    def test_the_vietnam_page_shows_no_collection_statistic(self):
        """Newsroom-tag listings are not production records or shadow counts."""
        html = self.page("vietnam.html")
        self.assertNotRegex(
            html, r"\b\d[\d,]*\s+(records|articles)\s+collected\b")
        lower = html.lower()
        for counter in (r"day\s+\d+\s+of\s+30", r"\d+\s*/\s*30\s*days",
                        r"\d+\s+shadow\s+days?", r"shadow\s+day\s+\d+"):
            with self.subTest(pattern=counter):
                self.assertNotRegex(lower, counter)
        self.assertIn("thresholds remain unset", lower)
        research = load_registry().get("vietnam").research
        for label, figure in research["observed_volume"]:
            with self.subTest(label=label):
                self.assertIn("<dt>Items the defense tag page listed — %s</dt><dd>%s</dd>"
                              % (label, figure), html)
        self.assertIn("They are not a record count", html)

    def test_the_vietnam_page_is_not_described_as_coverage(self):
        html = re.sub(r"\s+", " ", self.page("vietnam.html").lower())
        self.assertIn("it is not coverage", html)
        self.assertIn("a tag that editors apply, not a complete defense category", html)
        self.assertIn("a tag is not a category", html)
        for claim in ("vietnam coverage", "covering vietnam", "vietnam corpus"):
            with self.subTest(claim=claim):
                self.assertNotIn(claim, html)

    def test_the_unreached_sources_are_disclosed_without_a_workaround(self):
        html = self.page("vietnam.html")
        self.assertIn("Not reached — robots.txt returned a script page, twice", html)
        self.assertIn("Not reached — HTTP 302 back to the same address", html)
        for evasion in ("bypass", "circumvent", "user agent", "user-agent",
                        "proxy", "captcha", "fingerprint"):
            with self.subTest(term=evasion):
                self.assertNotIn(evasion, html.lower())

    def test_the_directory_plate_carries_live_mps_status_without_fabricated_records(self):
        directory = self.page("desks.html")
        block = [b.split("</section>", 1)[0]
                 for b in directory.split('<section class="desk')[1:]
                 if 'data-desk="vietnam"' in b][0]
        # The live state is the registry's own label; the count is the real one.
        self.assertIn(load_registry().get("vietnam").status_label, block)
        self.assertRegex(block, r"Archive records?</dt><dd>[1-9][0-9,]*</dd>")

    def test_directory_rows_span_the_full_width(self):
        """The map's side-hung plates are retired (2026-11-16): every desk is
        one full-width row of the directory, and no plate carries the legacy
        narrow-width class."""
        html = self.page("desks.html")
        self.assertNotIn("is-mid-side", html)
        css = (REPO_ROOT / "site/preview/desk-map.css").read_text(encoding="utf-8")
        self.assertIn(".deskmap-register>.desk{display:grid;", css)


class TestPhilippinesShadowIsNotPublicCoverage(DeskCase):
    """A public Philippines research page does not expose shadow originals."""

    def test_route_map_and_directory_are_generated(self):
        self.assertTrue((self.out / "philippines.html").is_file())
        directory = self.page("desks.html")
        self.assertIn('href="philippines.html"', directory)
        self.assertIn('data-desk="philippines"', directory)
        self.assertIn('id="desk-philippines"', directory)

    def test_shadow_registry_never_claims_production(self):
        entry = load_registry().get("philippines")
        self.assertIsNotNone(entry)
        self.assertTrue(entry.public)
        self.assertEqual(entry.status, "shadow")
        self.assertIsNotNone(entry.manifest_path)
        self.assertFalse(entry.is_collecting)
        self.assertFalse(entry.has_production_records)
        self.assertFalse(entry.may_show_record_count)
        self.assertEqual((entry.configured_source_count,
                          entry.enabled_source_count), (2, 2))
        self.assertEqual({s.access_method for s in entry.sources}, {"manual"})

    def test_production_philippines_sources_are_manual_and_fetch_nothing(self):
        from core.manifests import load_all_desks
        cfg = load_all_desks()["philippines"]
        self.assertEqual(sorted(s.slug for s in cfg.sources),
                         ["ph_afp_articles", "ph_nsc_official_statements"])
        for src in cfg.sources:
            self.assertEqual(src.access_method, "manual")
            self.assertIsNone(src.adapter)
        with self.db() as con:
            self.assertEqual(con.execute(
                "SELECT COUNT(*) FROM sources WHERE desk_id = 'philippines' "
                "AND access_method != 'manual'").fetchone()[0], 0)

    def assertOriginalCount(self, page):
        from core.daily_machine_records import load
        count = sum(bool(r["original_text"]) for r in load(TRACKED_DB) if r["desk_id"] == "philippines")
        self.assertIn("Records with original text</dt><dd>%s</dd>" % (count or "None yet"), page)

    def test_countries_have_honest_empty_public_corpus(self):
        # Admitted AFP and NSC link metadata are not general corpus coverage.
        # The renderer publishes both independently authorized families, so
        # the page must list exactly those identities (not just AFP).
        with self.db() as con:
            philippines_links = {row[0] for row in con.execute(
                "SELECT source_identity FROM regional_official_source_links "
                "WHERE desk = 'philippines' AND source_family IN (?, ?)",
                ("ph_afp_articles", "ph_nsc_official_statements"))}
        for name in ("philippines", "vietnam"):
            with self.subTest(desk=name):
                page = self.page(name + ".html")
                if name == "vietnam":
                    self.assertIn("Verified official-source links admitted", page)
                    with self.db() as con:
                        vietnam_links = {row[0] for row in con.execute(
                            "SELECT source_identity FROM regional_official_source_links "
                            "WHERE desk='vietnam'")}
                    # The desk is bounded; its full index carries every link.
                    from core.regional_official_link_render import load_admitted_links
                    ordered = load_admitted_links(TRACKED_DB, "vietnam")
                    self.assertEqual({r["source_identity"] for r in ordered}, vietnam_links)
                    shown = self.assertPhilippinesLinksReachableOnce(page, ordered, "vietnam")
                    self.assertLessEqual(set(shown), vietnam_links)
                elif philippines_links:
                    self.assertIn("Official links and machine explanations, published automatically", page)
                    # The desk is bounded; its full index carries the rest.
                    from core.regional_official_link_render import load_admitted_links
                    ordered = load_admitted_links(TRACKED_DB, "philippines")
                    self.assertEqual({r["source_identity"] for r in ordered},
                                     philippines_links)
                    shown = self.assertPhilippinesLinksReachableOnce(page, ordered)
                    self.assertLessEqual(set(shown), philippines_links)
                else:
                    self.assertIn("Trial collection — not in the archive", page)
                if name == "philippines":
                    self.assertOriginalCount(page)
                    self.assertNotIn("Sources enabled in production", page)
                    self.assertNotIn('href="archive.html?desk=' + name + '"', page)
                else:
                    with self.db() as con:
                        actual = con.execute(
                            "SELECT COUNT(*) FROM articles a JOIN sources s ON a.source_id=s.id "
                            "WHERE s.desk_id='vietnam'").fetchone()[0]
                    self.assertIn("Source records</dt><dd>%s</dd>" % format(actual, ","), page)
                    self.assertIn("Sources enabled</dt><dd>2", page)
                self.assertNotIn("text_original", page)
                self.assertNotIn("state/shadow.db", page)
        page = self.page("philippines.html")
        self.assertIn("National Security Council", page)
        self.assertIn("AFP", page)

    def test_public_desk_roster_does_not_change_which_desks_are_live(self):
        self.assertEqual({d.slug for d in load_registry().public_entries},
            {"china", "singapore", "japan", "korea", "philippines", "vietnam", "indonesia", "taiwan", "us-indopacific"})
        self.assertEqual(sorted(d.slug for d in load_registry() if d.is_collecting),
                         ["china", "korea", "singapore", "vietnam"])


class TestPendingDeskReferenceBrowser(DeskCase):
    """No publication approvals means a transparent empty public bibliography."""

    def test_metadata_only_reference_lane_is_available_but_empty(self):
        # No Philippines article reference has the separate title-review path;
        # its admitted AFP/NSC links are a different, metadata-only lane, so the
        # page must not also claim that no references exist.
        slug = "philippines"
        html = self.page(slug + ".html")
        self.assertNotIn("Individually reviewed official-source references", html)
        self.assertNotIn("No individual source references have completed", html)
        self.assertNotIn('data-reference-list', html)
        # No link to the default (selected-corpus) archive view, which holds no
        # Philippines record. The only archive link is the published-material
        # scope, where the released machine explanations are listed (as on the
        # Indonesia and Japan desks).
        self.assertNotIn('href="archive.html?desk=' + slug + '"', html)
        self.assertEqual(re.findall(r'archive\.html\?desk=%s[^"]*' % slug, html),
                         ["archive.html?desk=%s&amp;scope=published"
                          "&amp;record_type=machine_explanation" % slug])
        self.assertIn("Individually reviewed official-source references", self.page("indonesia.html"))

    def test_progressive_enhancement_files_are_produced(self):
        for filename in ("desk-references.css", "desk-references.js"):
            self.assertTrue((self.out / filename).is_file())
        self.assertIn('href="desk-references.css"', self.page("philippines.html"))
        self.assertIn('src="desk-references.js"', self.page("vietnam.html"))


class TestLegacyChinaRoutesSurvive(DeskCase):

    EDITIONS = ("2026-05-09", "2026-05-16", "2026-05-23", "2026-05-30",
                "2026-06-06", "2026-06-13", "2026-06-20", "2026-06-27",
                "2026-07-04", "2026-07-11", "2026-07-18", "2026-08-01",
                "2026-08-08")

    def test_all_thirteen_editions_exist_in_production_output(self):
        for edition in self.EDITIONS:
            path = PRODUCTION_OUT / "the-pla-watch" / "posts" / (edition + ".html")
            with self.subTest(edition=edition):
                self.assertTrue(path.is_file())

    def test_the_series_page_links_editions_to_the_live_site_and_copies_none(self):
        """
        Linked, never copied. The sidecars are the canonical edition record and
        a second rendered copy inside this renderer would be a second source of
        truth that drifts.

        The host in those links is `gp.LIVE_BASE` rather than a literal. It was
        the predecessor's domain while the editions were served there; at the
        launch the whole series was carried across at its own paths, so it is
        now the published origin. The path — which is the part a citation
        depends on — is unchanged either way, and that is what this asserts.
        """
        html = self.page("pla-watch.html")
        for edition in self.EDITIONS:
            with self.subTest(edition=edition):
                self.assertIn(
                    "%s/the-pla-watch/posts/%s.html" % (gp.LIVE_BASE, edition),
                    html)
                self.assertFalse(
                    (self.out / "the-pla-watch" / "posts"
                     / (edition + ".html")).exists(),
                    "an edition was copied into the prototype")

    def test_the_pla_watch_remains_a_china_desk_series(self):
        html = self.page("pla-watch.html")
        self.assertIn("China", html)
        self.assertNotIn("Japan Desk", html)

    def test_the_pla_watch_page_preserves_original_citations_without_active_brand(self):
        """The compatibility route keeps citation provenance without competing branding."""
        html = self.page("pla-watch.html")
        head = html.split('<details class="ed-cite')[0]
        self.assertIn("Earlier Briefs", head)
        self.assertIn("Original editions and citations", head)
        self.assertIn("the-pla-watch/archive.html", html)
        self.assertNotIn("China Mil Watch", head)
        self.assertNotIn("The PLA Watch is now part of", head)
        self.assertIn('id="cite-edition-', html)
        self.assertIn("The PLA Watch", html)  # authentic citation text

    def test_the_prototype_never_writes_into_the_production_namespace(self):
        for reserved in ("article", "the-pla-watch"):
            with self.subTest(namespace=reserved):
                self.assertFalse((self.out / reserved).exists())


class TestProductionArtifactsAreUntouched(unittest.TestCase):
    """The release candidate reads production; it never edits it."""

    def test_no_sidecar_sits_beside_the_tracked_database(self):
        for ext in ("-wal", "-shm"):
            with self.subTest(sidecar=ext):
                self.assertFalse(Path(str(TRACKED_DB) + ext).exists())

    def test_the_generator_opens_the_database_read_only(self):
        source = (REPO_ROOT / "site" / "preview"
                  / "generate_preview.py").read_text(encoding="utf-8")
        self.assertIn("_read_only", source)
        self.assertNotRegex(
            source, r"sqlite3\.connect\(\s*str\(db_path\)\s*\)",
            "the generator must not open the tracked database read-write")


class TestPrintAndStateLegibility(unittest.TestCase):
    """
    Two rendering defects found in visual QA, pinned so they cannot return.

    Neither is cosmetic. A state marker that renders as a tofu box removes the
    at-a-glance distinction between a desk that collects and one that does not,
    and a print rule that expands every href buries the record text under its
    own plumbing on exactly the pages a reader would print.
    """

    CSS = (REPO_ROOT / "site" / "preview" / "styles.css")

    #: Glyphs measured against the live font stack (Inter, system-ui, …) in the
    #: browser. Those that resolve draw at ~11px; U+25EB and U+25E7 draw at
    #: 7.22px, the fallback width, because neither font has them.
    RENDERABLE = set("◼◻▣□■◐▪▫")
    MISSING = set("◫◧◨◩◪")

    def css(self):
        return self.CSS.read_text(encoding="utf-8")

    def test_no_desk_state_marker_uses_an_unrenderable_glyph(self):
        markers = re.findall(r'\.desk[-]{1,2}(?:state--)?[a-z_]+[^{]*::before'
                             r'\s*\{\s*content:\s*"([^"]*)"',
                             self.css())
        self.assertTrue(markers, "no desk-state markers found")
        for marker in markers:
            for ch in marker.strip():
                with self.subTest(glyph=ch):
                    self.assertNotIn(ch, self.MISSING,
                                     "U+%04X has no glyph in the font stack "
                                     "and renders as a tofu box" % ord(ch))
                    self.assertIn(ch, self.RENDERABLE)

    def test_every_desk_state_has_one_distinct_marker(self):
        """
        Grouped by STATE, not by selector: a state is legitimately styled twice
        — once for its directory entry (`.desk--scoped .desk-state`) and once
        for its own desk page (`.desk-state--scoped`), where there is no `.desk`
        wrapper to select through. Both must draw the same glyph, and no two
        states may share one.
        """
        pairs = re.findall(
            r'\.desk[-]{1,2}(?:state--)?'
            r'(live|publishing|shadow|access_blocked|research|planned|paused)'
            r'[^{]*::before\s*\{\s*content:\s*"([^"]*)"', self.css())
        self.assertTrue(pairs, "no desk-state markers found")
        by_state = {}
        for state, glyph in pairs:
            by_state.setdefault(state, set()).add(glyph.strip())
        for state, glyphs in by_state.items():
            with self.subTest(state=state):
                self.assertEqual(len(glyphs), 1,
                                 "%s draws inconsistent markers: %s"
                                 % (state, sorted(glyphs)))
        used = [next(iter(g)) for g in by_state.values()]
        self.assertEqual(len(used), len(set(used)),
                         "two desk states share a marker")
        # Every status the registry can hold has a marker, so a desk moving
        # into `paused` or `research` cannot render an unmarked state.
        from core.domain import DESK_STATUSES
        self.assertEqual(set(by_state), set(DESK_STATUSES) | {"publishing"})

    def test_print_expands_only_absolute_urls(self):
        css = self.css()
        print_block = css.split("@media print", 1)[1]
        self.assertNotRegex(
            print_block, r'(?<![\]\w"])\ba::after',
            "an unscoped a::after prints a URL beside every internal link")
        self.assertIn('a[href^="http"]::after', print_block)

    def test_print_suppresses_fragment_and_mailto_urls(self):
        block = self.css().split("@media print", 1)[1]
        for selector in ('a[href^="#"]::after', 'a[href^="mailto:"]::after'):
            with self.subTest(selector=selector):
                self.assertIn(selector, block)

    def test_print_keeps_a_record_whole_across_a_page_break(self):
        # Record rows are `li.record-row` since the 2026-09-27 overhaul (every
        # list — Records, week pages, the client-rendered results — renders
        # the one `_records.html` row); `article.record` no longer exists.
        block = self.css().split("@media print", 1)[1]
        self.assertIn("break-inside: avoid", block)
        rule = re.search(r"([^{}]*)\{[^}]*break-inside:\s*avoid", block)
        self.assertIsNotNone(rule)
        self.assertIn(".record-row", rule.group(1))

    def test_print_keeps_a_column_header_with_its_rows(self):
        """A `thead` stranded at the foot of a page labels nothing."""
        block = self.css().split("@media print", 1)[1]
        self.assertRegex(block, r"thead\s*\{[^}]*break-after:\s*avoid")

    def test_print_does_not_clip_a_scrolling_table(self):
        block = self.css().split("@media print", 1)[1]
        self.assertRegex(block, r"\.table-scroll\s*\{[^}]*overflow:\s*visible")

    def test_print_draws_a_button_as_black_text_on_the_page(self):
        """A primary button's dark fill under a printed grey address was
        unreadable, so in print a button loses its fill and is black text."""
        block = self.css().split("@media print", 1)[1]
        rule = re.search(r"\n\s*\.btn\s*\{([^}]*)\}", block)
        self.assertIsNotNone(rule)
        self.assertRegex(rule.group(1), r"background:\s*none")
        self.assertRegex(rule.group(1), r"color:\s*#000")


if __name__ == "__main__":
    unittest.main()
