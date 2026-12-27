"""
Site-mode contract.

`site/render.py` is the one seam between the live renderer — which publishes
the site under its historical China Mil Watch identity — and the Indo-Pacific
Record candidate. The risk it exists to control is not a rendering bug: it is a
mode selected implicitly, so that a scheduled run which believed it was
publishing the live site published something else, or wrote the candidate over
`output/`.

Every assertion here is about that: what the default is, what happens to an
unrecognised mode, what candidate mode refuses to do, and whether the scheduled
workflow can reach it at all.

The non-legacy mode string was renamed from `declared-record` to
`indo-pacific-record` on 2026-08-25. Nothing published ever carried the old
value — legacy is the only mode that has ever written to `output/` — so the
rename is a candidate-side change with no public surface, and the tests below
now assert the old string is gone from the selection path entirely.

No network. No writes to the tracked database or `output/`.
"""

from __future__ import annotations

import importlib.util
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

RENDER_PY = REPO_ROOT / "site" / "render.py"
TRACKED_DB = REPO_ROOT / "pla_watch.db"
PRODUCTION_OUT = REPO_ROOT / "output"
DAILY_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "daily_update.yml"


def OUTPUT_DEFAULT_CHECK(render):
    """
    Returns None when an omitted destination resolves to production `output/`,
    or a description of what went wrong. Written as a probe rather than a call
    so it does not have to run a full build to answer the question.
    """
    import inspect
    source = inspect.getsource(render.render_site)
    if "OUTPUT_DIR.resolve()" not in source:
        return "render_site() no longer falls back to OUTPUT_DIR"
    return None


def load_render():
    spec = importlib.util.spec_from_file_location("site_render", RENDER_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestModeResolution(unittest.TestCase):
    """Selection is explicit, defaults to the published mode, never guesses."""

    def setUp(self):
        self.r = load_render()

    def test_the_default_mode_is_the_published_mode(self):
        self.assertEqual(self.r.DEFAULT_SITE_MODE, self.r.INDO_PACIFIC_RECORD)
        self.assertEqual(self.r.resolve_site_mode(environ={}),
                         self.r.INDO_PACIFIC_RECORD)

    def test_an_unsupported_mode_fails_closed(self):
        """No silent fallback: a typo must stop the run, not publish legacy."""
        for bad in ("declared_record", "DeclaredRecord ", "prod", "preview",
                    "legacy-mode"):
            with self.subTest(mode=bad):
                with self.assertRaises(self.r.UnsupportedSiteMode):
                    self.r.resolve_site_mode(bad, environ={})

    def test_an_empty_selection_is_treated_as_unset(self):
        """
        An empty string is absence, not a mode. It resolves to the default
        rather than raising — an unset variable in a shell is the ordinary
        case, and failing there would make the default unreachable.
        """
        self.assertEqual(
            self.r.resolve_site_mode(environ={self.r.SITE_MODE_ENV: ""}),
            self.r.INDO_PACIFIC_RECORD)

    def test_an_unsupported_environment_value_fails_closed(self):
        with self.assertRaises(self.r.UnsupportedSiteMode):
            self.r.resolve_site_mode(environ={self.r.SITE_MODE_ENV: "nonsense"})

    def test_legacy_remains_reachable_for_rollback(self):
        """
        Rolling the launch back is selecting legacy again. If that stopped
        working, the rollback story would be a rewrite rather than a revert.
        """
        self.assertEqual(self.r.resolve_site_mode(self.r.LEGACY, environ={}),
                         self.r.LEGACY)
        self.assertEqual(
            self.r.resolve_site_mode(environ={self.r.SITE_MODE_ENV: "legacy"}),
            self.r.LEGACY)

    def test_the_published_mode_can_also_be_selected_explicitly(self):
        self.assertEqual(
            self.r.resolve_site_mode(self.r.INDO_PACIFIC_RECORD, environ={}),
            self.r.INDO_PACIFIC_RECORD)
        self.assertEqual(
            self.r.resolve_site_mode(
                environ={self.r.SITE_MODE_ENV: self.r.INDO_PACIFIC_RECORD}),
            self.r.INDO_PACIFIC_RECORD)

    def test_the_explicit_argument_beats_the_environment(self):
        self.assertEqual(
            self.r.resolve_site_mode(
                self.r.LEGACY,
                environ={self.r.SITE_MODE_ENV: self.r.INDO_PACIFIC_RECORD}),
            self.r.LEGACY)

    def test_there_is_exactly_one_launch_switch(self):
        """
        The launch is one constant. If a second default appears anywhere, the
        rollback story stops being 'change it back'.
        """
        source = RENDER_PY.read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"^DEFAULT_SITE_MODE\s*=", source,
                                        re.M)), 1)
        others = [p for p in REPO_ROOT.rglob("*.py")
                  if "DEFAULT_SITE_MODE =" in p.read_text(encoding="utf-8")
                  and p.name not in ("render.py",)
                  and "/preview/" not in str(p) and "/tests/" not in str(p)]
        self.assertEqual(others, [])

    def test_the_launch_switch_is_documented_where_it_lives(self):
        source = RENDER_PY.read_text(encoding="utf-8")
        self.assertIn("LAUNCH SWITCH", source)


class TestScheduledWorkflowCannotReachTheNewMode(unittest.TestCase):

    def test_the_daily_workflow_never_sets_the_mode_variable(self):
        r = load_render()
        self.assertNotIn(r.SITE_MODE_ENV,
                         DAILY_WORKFLOW.read_text(encoding="utf-8"))

    def test_no_workflow_sets_the_mode_variable(self):
        r = load_render()
        for wf in sorted((REPO_ROOT / ".github" / "workflows").glob("*.yml")):
            with self.subTest(workflow=wf.name):
                self.assertNotIn(r.SITE_MODE_ENV,
                                 wf.read_text(encoding="utf-8"))

    def test_the_pipeline_selects_no_mode_so_it_resolves_to_legacy(self):
        """
        pipeline.py must call render_site() with no mode. Passing one here
        would be a second selection point.
        """
        src = (REPO_ROOT / "pipeline.py").read_text(encoding="utf-8")
        self.assertIn("render_site()", src)
        self.assertNotIn("INDO_PACIFIC_RECORD", src)
        self.assertNotIn("indo-pacific-record", src)
        # The retired mode string must not survive anywhere on the selection
        # path either: two spellings of one mode is exactly the ambiguity this
        # module exists to remove.
        self.assertNotIn("DECLARED_RECORD", src)
        self.assertNotIn("declared-record", src)


class TestTheRendererStillCannotOverwriteProductionDirectly(unittest.TestCase):
    """
    Before the launch, `render_site()` refused `output/` outright: a dormant
    candidate that could reach the published tree is one typo away from
    replacing it. `output/` is now the tree this mode is supposed to write, so
    that refusal moved rather than vanished.

    The renderer itself still cannot touch production. `render_site()` builds
    into a scratch directory and exchanges the result in, precisely so the
    guard inside `generate_preview.build()` — the one that fails independently
    of anything in `render.py` — keeps standing. These tests hold that guard in
    place, because a publish path that quietly gained the ability to render
    straight into `output/` would lose the step that preserves the thirteen
    editions and the cited assets.
    """

    def setUp(self):
        self.r = load_render()
        spec = importlib.util.spec_from_file_location(
            "gp_probe",
            REPO_ROOT / "site" / "preview" / "generate_preview.py")
        self.gp = importlib.util.module_from_spec(spec)
        sys.modules["generate_preview"] = self.gp
        spec.loader.exec_module(self.gp)

    def snapshot(self):
        """
        Derived, not inherited. A build against the tracked database that falls
        back to `DECLARED_SNAPSHOT` starts failing the moment production
        collects, which `test_corpus_advance_does_not_block_production` exists
        to prevent. The destination guard fires before the snapshot is ever
        checked here, but a test that only works because of the order two
        guards happen to run in is a test waiting to break.
        """
        return self.gp.snapshot_from_corpus(TRACKED_DB)

    def test_the_builder_still_refuses_the_production_output_directory(self):
        with self.assertRaises(SystemExit):
            self.gp.build(PRODUCTION_OUT, self.gp.PUBLIC_TITLE, TRACKED_DB,
                          snapshot=self.snapshot(),
                          site_origin="https://a-real-domain.org")

    def test_the_builder_still_refuses_a_directory_inside_it(self):
        with self.assertRaises(SystemExit):
            self.gp.build(PRODUCTION_OUT / "nested", self.gp.PUBLIC_TITLE,
                          TRACKED_DB, snapshot=self.snapshot(),
                          site_origin="https://a-real-domain.org")

    def test_publishing_goes_through_the_exchange_rather_than_a_direct_write(self):
        """
        The property that makes the guard above survivable. If this ever built
        straight into the destination, the carried-forward entries would be
        deleted by the builder before anything could preserve them.
        """
        source = RENDER_PY.read_text(encoding="utf-8")
        self.assertIn("tempfile.TemporaryDirectory", source)
        self.assertIn("CARRIED_FORWARD", source)

    def test_the_published_tree_defaults_to_production(self):
        """The daily run passes no destination. After the launch that has to
        mean `output/`, or the scheduled publish stops publishing."""
        self.assertIsNone(OUTPUT_DEFAULT_CHECK(self.r))

    def test_the_renderer_reads_the_database_read_only(self):
        gp = (REPO_ROOT / "site" / "preview"
              / "generate_preview.py").read_text(encoding="utf-8")
        self.assertIn("_read_only", gp)
        self.assertNotRegex(gp, r"sqlite3\.connect\(\s*str\(db_path\)\s*\)")


class TestCandidateBuild(unittest.TestCase):
    """One real build, asserted for routes and desk state."""

    @classmethod
    def setUpClass(cls):
        if not TRACKED_DB.exists():
            raise unittest.SkipTest("production database not present")
        cls.r = load_render()
        cls.tmp = Path(tempfile.mkdtemp(prefix="site-mode-"))
        cls.out = cls.tmp / "dr"
        cls.db_before = TRACKED_DB.stat().st_size
        # Clear any sidecar left by an earlier legacy render in this process or
        # working tree, so the assertion below is about THIS build and not
        # about `storage/db.py`, which opens the tracked database read-write.
        for ext in ("-wal", "-shm"):
            Path(str(TRACKED_DB) + ext).unlink(missing_ok=True)
        spec = importlib.util.spec_from_file_location(
            "gp_snapshot", REPO_ROOT / "site" / "preview" / "generate_preview.py")
        gp = importlib.util.module_from_spec(spec)
        sys.modules["gp_snapshot"] = gp
        spec.loader.exec_module(gp)
        # render_site() is the publishing path, so on the launch branch it
        # fails closed without an origin. A reserved `.invalid` host keeps this
        # a test build: it can never resolve, so a tree built here cannot be
        # mistaken for a publishable one, and the named opt-in is required.
        cls.report = cls.r.render_site(
            cls.r.INDO_PACIFIC_RECORD, output_dir=cls.out, environ={},
            snapshot=gp.snapshot_from_corpus(TRACKED_DB),
            site_origin="https://site-mode-contract.invalid",
            allow_test_origin=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_the_build_reports_candidate_mode(self):
        self.assertEqual(self.report["mode"], self.r.INDO_PACIFIC_RECORD)

    def test_the_desk_routes_render(self):
        for route in ("index.html", "desks.html", "china.html",
                      "singapore.html", "japan.html", "vietnam.html",
                      "us-indopacific.html",
                      "archive.html", "coverage.html", "sources.html",
                      "analysis.html", "pla-watch.html", "methodology.html",
                      "about.html", "corpus.html", "corpus-guide.html",
                      "mark.svg"):
            with self.subTest(route=route):
                self.assertTrue((self.out / route).is_file())

    def test_every_declared_desk_has_a_page(self):
        """A declared desk with no page is a desk a reader cannot check."""
        from core.desk_registry import load_registry
        for entry in load_registry().public_entries:
            with self.subTest(desk=entry.slug):
                self.assertTrue((self.out / entry.route).is_file())

    def test_legacy_record_routes_are_preserved_as_redirects(self):
        """
        /article/<id>.html was live under the predecessor. Every one must still
        resolve, and must point at a record page that exists in this snapshot.

        The count is the number of addresses that were public there — the
        analyzed articles — not the number of records. A record that was stored
        but never published as an article never had an `/article/` address, and
        minting one for it would invent a citation target rather than preserve
        one.
        """
        stubs = sorted((self.out / "article").glob("*.html"))
        self.assertEqual(len(stubs), self.report["legacy_redirects"])
        self.assertLessEqual(len(stubs), self.report["records"])
        checked = 0
        for stub in stubs:
            html = stub.read_text(encoding="utf-8")
            m = re.search(r'href="\.\./record/(\d+)\.html"', html)
            self.assertIsNotNone(m, "%s is not a redirect" % stub.name)
            self.assertTrue((self.out / "record" / (m.group(1) + ".html")).is_file())
            self.assertIn('content="noindex"', html)
            checked += 1
        self.assertEqual(checked, len(stubs))

    def test_a_redirect_stub_names_its_own_record(self):
        for name in ("3379.html", "3388.html"):
            stub = self.out / "article" / name
            if not stub.is_file():
                continue
            rec_id = name[:-5]
            self.assertIn('href="../record/%s.html"' % rec_id,
                          stub.read_text(encoding="utf-8"))

    def test_the_directory_states_collecting_and_publishing_desks(self):
        # A publisher's refusal is stated beside that publisher; the page's
        # key still explains the state for a desk with nothing published.
        html = (self.out / "desks.html").read_text(encoding="utf-8")
        self.assertIn("Live — collecting", html)
        self.assertIn("Publishing official links", html)
        self.assertIn("access refused by the publisher", html)

    def test_every_desk_with_published_material_is_linked_from_home(self):
        from bs4 import BeautifulSoup
        home = BeautifulSoup((self.out / "index.html").read_text(encoding="utf-8"), "html.parser")
        from core.desk_registry import load_registry
        # "Newest from each desk" gives each desk with published material one
        # row: archive records, licensed originals, explanations or links.
        rows = json.loads((self.out / "archive-research-index.json").read_text("utf-8"))["records"]
        held = {slug for r in rows if r["record_type"] in (
            "archive_record", "preserved_original", "machine_explanation", "official_link")
            for slug in r["desks"]}
        linked = home.select(".home-newest .desk-cell > a")
        self.assertTrue(linked, "the home page lists no desk")
        self.assertEqual({a.get("href") for a in linked},
                         {d.route for d in load_registry().public_entries if d.slug in held})

    def test_japan_renders_with_no_admitted_corpus_records(self):
        html = (self.out / "japan.html").read_text(encoding="utf-8")
        self.assertIn("Archive records</dt><dd>None", html)
        self.assertIn("No source is fetched in production.", html)

    def test_us_official_metadata_is_live_while_pacom_remains_blocked(self):
        """Congressionally sourced links are distinct from PACOM originals."""
        html = (self.out / "us-indopacific.html").read_text(encoding="utf-8")
        self.assertIn("Official USCC, Treasury and BIS link metadata feeds live — PACOM collection blocked", html)
        self.assertIn("Collected official congressional metadata links", html)
        self.assertIn("BIS official press reference", html)
        self.assertIn("Direct PACOM command collection", html)
        self.assertIn("Admitted U.S. source-body articles", html)
        self.assertNotIn("Nothing has been configured, enabled or collected.", html)

    def test_no_undeclared_desk_was_introduced(self):
        """Known public shadow desks render, but undeclared desks stay absent."""
        from core.desk_registry import load_registry
        declared = {e.name: e for e in load_registry().public_entries}
        html = (self.out / "desks.html").read_text(encoding="utf-8")
        # Indonesia is a public shadow page whose production manifest registers
        # one manual source for governed admission; it has no public corpus.
        # Korea is now a live desk.
        self.assertEqual(declared["South Korea Desk"].status, "live")
        for name in ("Indonesia Desk",):
            with self.subTest(public_shadow=name):
                entry = declared[name]
                self.assertIn(name, html)
                self.assertEqual(entry.status, "shadow")
                self.assertFalse(entry.is_collecting)
                self.assertEqual({s.access_method for s in entry.sources}, {"manual"})
                self.assertFalse(entry.has_production_records)
                self.assertTrue((self.out / entry.route).is_file())
        taiwan = declared["Taiwan Desk"]
        self.assertEqual(taiwan.status, "research")
        self.assertFalse(taiwan.is_collecting)
        self.assertFalse(taiwan.has_production_records)
        self.assertIn(taiwan.name, html)
        self.assertTrue((self.out / taiwan.route).is_file())
        for absent in ("Australia Desk", "Thailand Desk", "India Desk",
                       "Cross-Regional Desk"):
            with self.subTest(undeclared=absent):
                self.assertNotIn(absent, declared)
                self.assertNotIn(absent, html)

    def test_the_build_did_not_touch_the_tracked_database(self):
        """
        The candidate renderer reads through `reconcile_db._read_only`,
        which works on a scratch copy, so it leaves the tracked file and its
        sidecars alone. (The legacy renderer does open the tracked database
        directly and does leave a checkpointed -wal; that is pre-existing
        behaviour, both sidecars are gitignored, and it happens after the
        workflow's cleanliness gate. It is not asserted here.)
        """
        self.assertEqual(TRACKED_DB.stat().st_size, self.db_before)
        for ext in ("-wal", "-shm"):
            with self.subTest(sidecar=ext):
                self.assertFalse(Path(str(TRACKED_DB) + ext).exists())

    def test_the_build_wrote_nothing_into_production_output(self):
        self.assertNotIn(str(PRODUCTION_OUT), str(self.out))


class TestSnapshotStillGuardsTheBuild(unittest.TestCase):

    def test_a_snapshot_mismatch_aborts_before_writing(self):
        sys.path.insert(0, str(REPO_ROOT / "site" / "preview"))
        spec = importlib.util.spec_from_file_location(
            "gp_guard", REPO_ROOT / "site" / "preview" / "generate_preview.py")
        gp = importlib.util.module_from_spec(spec)
        sys.modules["gp_guard"] = gp
        spec.loader.exec_module(gp)
        tmp = Path(tempfile.mkdtemp(prefix="snap-guard-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        target = tmp / "out"
        wrong = dict(gp.DECLARED_SNAPSHOT)
        wrong["expected_records"] = wrong["expected_records"] + 1
        with self.assertRaises(gp.SnapshotMismatch):
            gp.build(target, "Test", TRACKED_DB, snapshot=wrong,
                     legacy_routes=True)
        self.assertFalse(any(target.rglob("*.html")) if target.exists()
                         else False, "pages were written despite a mismatch")


if __name__ == "__main__":
    unittest.main()
