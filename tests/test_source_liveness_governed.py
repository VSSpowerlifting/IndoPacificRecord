"""
Source-liveness expectations must be derived, not hand-maintained.

The defect (2026-09-20). Xinhua Military was rewritten from a stub into a
working adapter on 2026-09-16 and delivered four new articles in the
2026-09-20 daily run. `scripts/check_source_liveness.py` still listed it in a
hand-maintained `KNOWN_INERT` dictionary whose stated reason — "returns [] by
design" — had been false for four days. INERT sources are exempt from every
recency threshold, so the one gate that exists to notice a source dying was
structurally blind to this one. Nothing failed; that is the point.

The repair is not a corrected list. It is the removal of the list: whether a
source may be silent now comes from the adapter's own offline `healthcheck()`
(NOT_IMPLEMENTED for a class declaring `IS_STUB`, SKIPPED_DISABLED for one the
manifest disables) and how long it may be silent comes from the manifest's
`silence_threshold_days`. Both already existed and were already correct about
Xinhua while the script's copy was wrong.

Offline: no network, no model calls. The live-corpus tests open the tracked
database read-only through `scripts.reconcile_db.read_only`, which copies.
"""

from __future__ import annotations

import ast
import json
import sys
import unittest
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.collection import status as st                        # noqa: E402
from core.collection.contract import SourceHealthResult         # noqa: E402
from core.registry import get_registry                          # noqa: E402
import scripts.check_source_liveness as liveness                # noqa: E402

TODAY = date(2026, 9, 20)


class FakeSource:
    def __init__(self, slug, silence_threshold_days=None, enabled=True):
        self.slug = slug
        self.silence_threshold_days = silence_threshold_days
        self.enabled = enabled


class FakeRegistry:
    """Just enough registry to drive `expectations()` without importing
    adapters or reading manifests."""

    def __init__(self, results, sources):
        self._results = results
        self._sources = {s.slug: s for s in sources}

    def healthcheck_all(self):
        return self._results

    def get_source(self, slug):
        return self._sources.get(slug)


def expectation_for(slug, status, detail=None, threshold=None):
    reg = FakeRegistry(
        [SourceHealthResult(slug, status, detail)],
        [FakeSource(slug, silence_threshold_days=threshold)],
    )
    return liveness.expectations(reg)[slug]


# ── The list is gone ──────────────────────────────────────────────────────────

class TheHandMaintainedListsAreGone(unittest.TestCase):

    def test_known_inert_no_longer_exists(self):
        """A second copy of a fact is a second chance to be wrong about it."""
        self.assertFalse(
            hasattr(liveness, "KNOWN_INERT"),
            "KNOWN_INERT is back. Inertness is declared by IS_STUB on the "
            "adapter and by `enabled` in the desk manifest; a source must not "
            "be exemptable by being named in this script.",
        )

    def test_hardcoded_threshold_table_no_longer_exists(self):
        self.assertFalse(
            hasattr(liveness, "SILENCE_THRESHOLD_DAYS"),
            "SILENCE_THRESHOLD_DAYS is back. Thresholds belong to the desk "
            "manifest, which core.collection.health already reads.",
        )

    def test_the_script_names_no_source_slug(self):
        """No per-source special case may be reintroduced as a literal."""
        source = (REPO_ROOT / "scripts" / "check_source_liveness.py").read_text(
            encoding="utf-8"
        )
        tree = ast.parse(source)
        slugs = set(get_registry().slugs)
        literals = {
            node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        }
        # Docstrings explain the history, so only executable code is scanned.
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)):
                doc = ast.get_docstring(node, clean=False)
                if doc:
                    docstrings.add(doc)
        offenders = sorted((literals - docstrings) & slugs)
        self.assertEqual(
            [], offenders,
            "check_source_liveness.py special-cases %s by name" % offenders,
        )


# ── Xinhua specifically ───────────────────────────────────────────────────────

class XinhuaIsAWorkingSource(unittest.TestCase):

    def test_the_adapter_does_not_declare_itself_a_stub(self):
        from scraper.sources.xinhua_mil import XinhuaMilScraper
        self.assertFalse(getattr(XinhuaMilScraper, "IS_STUB", False))

    def test_the_registry_healthcheck_reports_it_collectible(self):
        result = next(
            r for r in get_registry().healthcheck_all()
            if r.source_slug == "xinhua_mil"
        )
        self.assertNotEqual(st.NOT_IMPLEMENTED, result.status)
        self.assertFalse(st.is_failure(result.status))

    def test_derived_expectation_is_not_inert(self):
        expected = liveness.expectations()["xinhua_mil"]
        self.assertFalse(expected.inert)
        self.assertFalse(expected.broken)

    def test_a_recent_result_passes(self):
        """The 2026-09-20 shape: collected on the day the run covers."""
        state, days, detail = liveness.classify(
            "xinhua_mil", 1, TODAY.isoformat(), TODAY, 7,
            liveness.expectations()["xinhua_mil"],
        )
        self.assertEqual("HEALTHY", state)
        self.assertEqual(0, days)
        self.assertIn("threshold", detail)

    def test_unexplained_silence_is_now_unhealthy(self):
        """Before the repair this returned INERT for any date at all."""
        silent_for = liveness.expectations()["xinhua_mil"].threshold + 1
        last_seen = date.fromordinal(TODAY.toordinal() - silent_for)
        state, days, _ = liveness.classify(
            "xinhua_mil", 1, last_seen.isoformat(), TODAY, 7,
            liveness.expectations()["xinhua_mil"],
        )
        self.assertEqual("UNHEALTHY", state)
        self.assertEqual(silent_for, days)

    def test_it_is_judged_by_the_same_standard_as_its_peers(self):
        """Same corpus shape, same verdict, for every implemented China source."""
        expected = liveness.expectations()
        peers = [s for s in get_registry().slugs_for_desk("china")
                 if not expected[s].inert and not expected[s].broken]
        self.assertIn("xinhua_mil", peers)

        verdicts = set()
        for slug in peers:
            silent_for = (expected[slug].threshold or 7) + 1
            last_seen = date.fromordinal(TODAY.toordinal() - silent_for)
            state, days, _ = liveness.classify(
                slug, 1, last_seen.isoformat(), TODAY, 7, expected[slug],
            )
            self.assertEqual(silent_for, days)
            verdicts.add(state)
        self.assertEqual({"UNHEALTHY"}, verdicts)


# ── Declared stubs still work ─────────────────────────────────────────────────

class DeclaredStubsAreStillExempt(unittest.TestCase):

    def test_a_not_implemented_adapter_is_inert(self):
        expected = expectation_for("someday_mil", st.NOT_IMPLEMENTED,
                                   "documented stub — no working path")
        self.assertTrue(expected.inert)
        state, days, detail = liveness.classify(
            "someday_mil", 0, None, TODAY, 7, expected)
        self.assertEqual("INERT", state)
        self.assertIsNone(days)
        self.assertIn("stub", detail)

    def test_a_manifest_disabled_source_is_inert(self):
        expected = expectation_for("paused_mil", st.SKIPPED_DISABLED,
                                   "disabled in desk manifest")
        self.assertTrue(expected.inert)
        state, _, detail = liveness.classify(
            "paused_mil", 0, None, TODAY, 7, expected)
        self.assertEqual("INERT", state)
        self.assertIn("disabled", detail)

    def test_an_inert_source_never_fails_the_gate(self):
        expected = expectation_for("someday_mil", st.NOT_IMPLEMENTED)
        state, _, _ = liveness.classify(
            "someday_mil", 0, None, TODAY, 7, expected)
        self.assertNotEqual("UNHEALTHY", state)

    def test_an_unimportable_adapter_is_unhealthy_not_inert(self):
        """The dangerous middle case: broken looks exactly like quiet."""
        expected = expectation_for("broken_mil", st.ADAPTER_ERROR,
                                   "No module named 'scraper.sources.gone'")
        self.assertFalse(expected.inert)
        self.assertTrue(expected.broken)
        state, _, detail = liveness.classify(
            "broken_mil", 900, TODAY.isoformat(), TODAY, 7, expected)
        self.assertEqual(
            "UNHEALTHY", state,
            "a source whose adapter will not import reported HEALTHY because "
            "yesterday's corpus was still warm",
        )
        self.assertIn("adapter unusable", detail)

    def test_a_manual_source_is_inert_only_until_its_first_admission(self):
        expected = liveness.Expectation(manual=True)
        state, _, detail = liveness.classify(
            "manual_mil", 0, None, TODAY, 7, expected)
        self.assertEqual("INERT", state)
        self.assertIn("nothing admitted yet", detail)
        state, _, _ = liveness.classify(
            "manual_mil", 3, "2026-09-05", TODAY, 7, expected)
        self.assertEqual("UNHEALTHY", state)        # 15d > 7d

    def test_a_policy_pause_is_reported_but_never_fails_the_gate(self):
        source = FakeSource("manual_mil", silence_threshold_days=7)
        source.access_method = "manual"
        reg = FakeRegistry([SourceHealthResult("manual_mil", st.OK, None)], [source])
        paused = liveness.expectations(reg, paused={"manual_mil": "switched off"})["manual_mil"]
        state, days, detail = liveness.classify(
            "manual_mil", 3, "2026-09-05", TODAY, 7, paused)
        self.assertEqual(("PAUSED", 15), (state, days))
        self.assertIn("switched off", detail)
        # Recent records are still simply healthy; the pause hides nothing.
        self.assertEqual("HEALTHY", liveness.classify(
            "manual_mil", 3, "2026-09-19", TODAY, 7, paused)[0])
        # Switch on again and the ordinary threshold applies at once.
        active = liveness.expectations(reg, paused={})["manual_mil"]
        self.assertEqual("UNHEALTHY", liveness.classify(
            "manual_mil", 3, "2026-09-05", TODAY, 7, active)[0])

    def test_a_pause_never_covers_a_fetched_or_broken_source(self):
        fetched = FakeSource("fetched_mil", silence_threshold_days=7)
        reg = FakeRegistry([SourceHealthResult("fetched_mil", st.OK, None)], [fetched])
        expected = liveness.expectations(reg, paused={"fetched_mil": "switched off"})
        self.assertIsNone(expected["fetched_mil"].paused)
        broken = liveness.Expectation(broken=True, reason="adapter unusable", paused="off")
        self.assertEqual("UNHEALTHY", liveness.classify(
            "manual_mil", 3, "2026-09-05", TODAY, 7, broken)[0])

    def test_the_pause_list_is_read_from_the_daily_policy(self):
        from core.daily_sources import attended_only
        from processing.daily_intake import load_policy
        off = {f for f, p in load_policy()["sources"].items()
               if not p["unattended_release"] or attended_only(f)}
        self.assertEqual(off, set(liveness.paused_by_policy()))

    def test_the_attended_pilot_gate_pauses_a_family_with_its_switches_on(self):
        """Switches on, gate still closed: no scheduled run may handle the
        family, so its silence is a pause, not a failure. A family with its
        switches on and no gate is judged by the ordinary threshold."""
        from unittest.mock import patch
        from processing import daily_intake
        policy = {"sources": {
            "gated_family": {"unattended_release": True},
            "open_family": {"unattended_release": True},
            "off_family": {"unattended_release": False}}}
        with patch.object(daily_intake, "load_policy", return_value=policy), \
                patch("core.daily_sources.ATTENDED_PILOT_ENV", {"gated_family": "X"}):
            paused = liveness.paused_by_policy()
        self.assertEqual(set(paused), {"gated_family", "off_family"})
        self.assertEqual(paused["gated_family"], "attended-pilot gate: no scheduled runs")

    def test_an_undeclared_slug_is_not_exempt(self):
        """A source configuration has forgotten is still expected to produce."""
        self.assertFalse(liveness.UNDECLARED.inert)
        state, _, _ = liveness.classify(
            "orphan_mil", 0, None, TODAY, 7, liveness.UNDECLARED)
        self.assertEqual("UNHEALTHY", state)


# ── Thresholds come from the manifest ─────────────────────────────────────────

class ThresholdsComeFromTheManifest(unittest.TestCase):

    def manifest_sources(self):
        data = json.loads(
            (REPO_ROOT / "desks" / "china" / "manifest.json").read_text(
                encoding="utf-8")
        )
        return {s["slug"]: s for s in data["sources"]}

    def test_every_derived_threshold_matches_its_manifest(self):
        declared = self.manifest_sources()
        expected = liveness.expectations()
        checked = 0
        for slug, entry in declared.items():
            self.assertEqual(
                entry.get("silence_threshold_days"), expected[slug].threshold,
                "threshold for %s diverged from its manifest" % slug,
            )
            checked += 1
        self.assertEqual(len(declared), checked)

    def test_a_manifest_threshold_is_honoured_over_the_flag(self):
        expected = expectation_for("slow_mil", st.OK, threshold=21)
        state, _, detail = liveness.classify(
            "slow_mil", 10, "2026-09-05", TODAY, 7, expected)
        self.assertEqual("HEALTHY", state)          # 15d < 21d
        self.assertIn("threshold 21d", detail)

    def test_no_manifest_threshold_falls_back_to_the_flag(self):
        expected = expectation_for("plain_mil", st.OK, threshold=None)
        state, _, detail = liveness.classify(
            "plain_mil", 10, "2026-09-05", TODAY, 7, expected)
        self.assertEqual("UNHEALTHY", state)        # 15d > 7d
        self.assertIn("threshold 7d", detail)


# ── Governed sources are judged by their recorded runs (2026-11-21) ──────────

def run_db(path, runs, with_run_tables=True):
    """A minimal database: one row per (slug, day, status, is_failure, detail),
    with an optional sixth value for `new_documents`.

    Governed rows leave `source_run_results.started_at` NULL, as the pipeline
    does; the date lives on `scrape_runs`.
    """
    import sqlite3
    conn = sqlite3.connect(str(path))
    conn.executescript(
        "CREATE TABLE sources (id INTEGER PRIMARY KEY, slug TEXT, "
        "display_name TEXT, is_active INTEGER);"
        "CREATE TABLE articles (id INTEGER PRIMARY KEY, source_id INTEGER, "
        "scraped_at TEXT);")
    if with_run_tables:
        conn.executescript(
            "CREATE TABLE scrape_runs (id INTEGER PRIMARY KEY, started_at TEXT NOT NULL);"
            "CREATE TABLE source_run_results (id INTEGER PRIMARY KEY, "
            "scrape_run_id INTEGER NOT NULL, source_slug TEXT NOT NULL, "
            "status TEXT NOT NULL, is_failure INTEGER NOT NULL DEFAULT 0, "
            "started_at TEXT, error_detail TEXT, "
            "new_documents INTEGER NOT NULL DEFAULT 0);")
        for n, (slug, started, status, failed, detail, *new) in enumerate(runs, start=1):
            conn.execute("INSERT INTO scrape_runs (id, started_at) VALUES (?, ?)",
                         (n, started))
            conn.execute(
                "INSERT INTO source_run_results (scrape_run_id, source_slug, status, "
                "is_failure, started_at, error_detail, new_documents) "
                "VALUES (?, ?, ?, ?, NULL, ?, ?)",
                (n, slug, status, failed, detail, new[0] if new else 0))
    conn.commit()
    conn.close()
    return path


class GovernedSourcesAreJudgedByTheirRuns(unittest.TestCase):
    """Governed families keep their records out of `articles`, so article
    count alone left every one INERT and exempt from every threshold."""

    MANUAL = liveness.Expectation(manual=True)

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def history(self, *runs):
        import tempfile
        db = run_db(Path(tempfile.mkdtemp(dir=self.tmp.name)) / "runs.db", runs)
        return liveness.governed_runs(db)

    def judge(self, runs, total=0, last_seen=None, expectation=None):
        return liveness.classify("gov_mil", total, last_seen, TODAY, 7,
                                 expectation or self.MANUAL, runs=runs)

    def test_recent_healthy_runs_are_healthy_not_inert(self):
        runs = self.history(
            ("gov_mil", "2026-09-18 23:00:00", st.OK, 0, None),
            ("gov_mil", "2026-09-19 23:00:00", st.OK_ALL_DUPLICATES, 0, None))
        state, days, detail = self.judge(runs["gov_mil"])
        self.assertEqual(("HEALTHY", 1), (state, days))
        self.assertIn("governed: last healthy run 2026-09-19 (1d ago, threshold 7d)", detail)
        self.assertIn("latest 2026-09-19 ok_all_duplicates", detail)

    def test_only_failures_in_the_window_are_unhealthy_with_the_error_shown(self):
        runs = self.history(
            ("gov_mil", "2026-09-05 23:00:00", st.OK, 0, None),
            ("gov_mil", "2026-09-17 23:00:00", st.FETCH_FAILURE, 1, "no signed envelope"),
            ("gov_mil", "2026-09-19 23:00:00", st.ACCESS_CHALLENGED, 1,
             "collection access_challenged (target 2026-09-18)"))
        state, days, detail = self.judge(runs["gov_mil"])
        self.assertEqual(("UNHEALTHY", 15), (state, days))
        self.assertIn("last healthy run 2026-09-05", detail)
        self.assertIn("latest 2026-09-19 access_challenged: collection access_challenged", detail)

    def test_a_source_that_has_only_ever_failed_is_unhealthy(self):
        runs = self.history(
            ("gov_mil", "2026-09-19 23:00:00", st.ADAPTER_ERROR, 1, "daily_intake: mac_invalid"))
        state, days, detail = self.judge(runs["gov_mil"])
        self.assertEqual(("UNHEALTHY", None), (state, days))
        self.assertIn("no healthy run recorded", detail)
        self.assertIn("mac_invalid", detail)

    def test_no_runs_and_no_articles_is_inert(self):
        runs = self.history(("other_mil", "2026-09-19 23:00:00", st.OK, 0, None))
        self.assertNotIn("gov_mil", runs)
        state, days, detail = self.judge(runs.get("gov_mil", liveness.NO_GOVERNED_RUNS))
        self.assertEqual(("INERT", None), (state, days))
        self.assertIn("manual source", detail)
        self.assertIn("nothing admitted yet", detail)
        self.assertIn("no governed run recorded", detail)

    def test_skips_awaiting_activation_are_not_collection(self):
        """skipped_disabled is stored with is_failure 0 but collected nothing."""
        runs = self.history(
            ("gov_mil", "2026-09-19 23:00:00", st.SKIPPED_DISABLED, 0,
             "governed admission awaiting owner activation"))
        self.assertFalse(runs["gov_mil"].collected)
        self.assertIsNone(runs["gov_mil"].last_healthy)
        state, _, detail = self.judge(runs["gov_mil"])
        self.assertEqual("INERT", state)
        self.assertIn("latest 2026-09-19 skipped_disabled", detail)

    def test_a_skip_never_counts_as_a_healthy_run(self):
        runs = self.history(
            ("gov_mil", "2026-09-05 23:00:00", st.OK, 0, None),
            ("gov_mil", "2026-09-19 23:00:00", st.SKIPPED_DISABLED, 0, "gate closed"),
            ("gov_mil", "2026-09-19 23:30:00", st.NOT_IMPLEMENTED, 0, None))
        self.assertEqual("2026-09-05", runs["gov_mil"].last_healthy)
        self.assertEqual("UNHEALTHY", self.judge(runs["gov_mil"])[0])

    def test_a_held_admission_still_reached_its_source(self):
        runs = self.history(
            ("gov_mil", "2026-09-19 23:00:00", st.OK_ALL_FILTERED, 0, "held: review"))
        self.assertEqual("HEALTHY", self.judge(runs["gov_mil"])[0])

    def test_signed_holds_on_a_healthy_run_are_visible_without_changing_it(self):
        runs = self.history(
            ("gov_mil", "2026-09-19 23:00:00", st.OK_ALL_DUPLICATES, 0,
             "duplicates only; signed_held: 2"))
        state, days, detail = self.judge(runs["gov_mil"])
        self.assertEqual(("HEALTHY", 1), (state, days))
        self.assertIn("latest 2026-09-19 ok_all_duplicates: duplicates only; "
                      "signed_held: 2", detail)

    def held(self, *rows, admitted="2026-09-10"):
        """A record admitted on `admitted`, then (day, signed_held, new, links)."""
        runs = self.history(
            ("gov_mil", admitted + " 14:00:00", st.OK, 0, "signed_held: 2", 1),
            *(("gov_mil", "2026-09-%d 14:00:00" % day, st.OK, 0, "; ".join(
                filter(None, ("signed_held: %s" % count if count else None, links))), new)
              for day, count, new, links in rows))["gov_mil"]
        return liveness.assess("gov_mil", 0, None, TODAY, 7, self.CLOSED, runs=runs)

    def test_holds_that_grew_with_nothing_admitted_are_reported(self):
        v = self.held((15, 3, 0, None), (20, 5, 0, None))
        self.assertEqual("UNHEALTHY[processing]", v.label)
        self.assertIn("explanations are held: the signer holds 5, up from 2, and no record "
                      "has been admitted since 2026-09-10 (10d ago, threshold 7d)", v.detail)
        # New links are not records, so they do not restart the clock.
        v = self.held((19, 5, 3, "official_links: 3 new"), (20, 5, 0, None))
        self.assertEqual("UNHEALTHY[processing]", v.label)

    def test_steady_recent_or_unreadable_holds_are_not_judged(self):
        for name, rows in {
                "no growth": ((20, 2, 0, None),),
                "fell back": ((15, 5, 0, None), (20, 2, 0, None)),
                "unreadable": ((15, 5, 0, None), (20, "many", 0, None)),
                "no count": ((20, None, 0, None),),
                "record since": ((19, 5, 1, None), (20, 5, 0, None)),
                "explained link": ((19, 5, 3, "official_links: 3 new, 3 explained"),
                                   (20, 5, 0, None)),
                "record beside links": ((19, 5, 4, "official_links: 3 new"),
                                        (20, 5, 0, None))}.items():
            with self.subTest(name):
                self.assertEqual("HEALTHY", self.held(*rows).label)
        self.assertEqual("HEALTHY", self.held((20, 5, 0, None), admitted="2026-09-13").label)

    def test_a_healthy_run_without_detail_quotes_nothing(self):
        runs = self.history(("gov_mil", "2026-09-19 23:00:00", st.OK, 0, None))
        self.assertTrue(self.judge(runs["gov_mil"])[2].endswith("latest 2026-09-19 ok"))

    def test_a_paused_source_is_paused_not_failed(self):
        runs = self.history(
            ("gov_mil", "2026-09-05 23:00:00", st.OK, 0, None),
            ("gov_mil", "2026-09-19 23:00:00", st.SKIPPED_DISABLED, 0, "gate closed"))
        paused = liveness.Expectation(manual=True, paused="switched off")
        state, days, detail = self.judge(runs["gov_mil"], total=3,
                                         last_seen="2026-09-05", expectation=paused)
        self.assertEqual(("PAUSED", 15), (state, days))
        self.assertTrue(detail.endswith("switched off"))

    def test_a_recent_run_never_rescues_stale_articles(self):
        """The invariant: a source UNHEALTHY before this signal stays UNHEALTHY."""
        runs = self.history(
            ("gov_mil", "2026-09-19 23:00:00", st.OK_NO_PUBLICATIONS, 0, None))
        before = liveness.classify("gov_mil", 3, "2026-09-05", TODAY, 7, self.MANUAL)
        state, days, detail = self.judge(runs["gov_mil"], total=3, last_seen="2026-09-05")
        self.assertEqual("UNHEALTHY", before[0])
        self.assertEqual(("UNHEALTHY", 15), (state, days))
        self.assertIn("last delivery 2026-09-05 (15d ago, threshold 7d)", detail)
        self.assertIn("governed: last healthy run 2026-09-19", detail)

    # -- Several failed Daily runs in a row (2026-12-24) --------------------------

    def failing(self, *days, status=st.FETCH_FAILURE):
        return self.history(
            ("gov_mil", "2026-09-16 14:00:00", st.OK, 0, None),
            *(("gov_mil", "2026-09-%s 14:00:00" % d, status, 1,
               "collection fetch_failure (run 7-1, target 2026-09-16)") for d in days))["gov_mil"]

    def test_three_failed_days_in_a_row_are_reported_before_the_silence_limit(self):
        runs = self.failing(18, 19, 20)
        # The last healthy run is 4 days old, well inside the 7-day limit, and
        # a link released yesterday does not hide the failures.
        for total, last_seen in ((0, None), (3, "2026-09-19")):
            with self.subTest(total=total):
                state, days, detail = self.judge(runs, total=total, last_seen=last_seen)
                self.assertEqual("UNHEALTHY", state)
                self.assertIn("every daily run failed on 3 days in a row, "
                              "since 2026-09-18", detail)
        verdict = liveness.assess("gov_mil", 0, None, TODAY, 7, self.MANUAL, runs=runs)
        self.assertEqual("UNHEALTHY[collection]", verdict.label)

    def test_one_or_two_failed_days_or_a_recovery_are_not_a_streak(self):
        self.assertEqual("HEALTHY", self.judge(self.failing(19, 20))[0])
        # Reruns of one Daily are one day, and a good rerun settles its day.
        self.assertEqual("HEALTHY", self.judge(self.failing(19, 20, 20, 20))[0])
        runs = self.history(
            *(("gov_mil", "2026-09-%d 14:00:00" % d, st.FETCH_FAILURE, 1, "x")
              for d in (17, 18, 19)),
            ("gov_mil", "2026-09-20 14:00:00", st.OK_ALL_DUPLICATES, 0, None))["gov_mil"]
        self.assertEqual("HEALTHY", self.judge(runs)[0])

    def test_a_refused_private_repository_is_reported_on_its_first_day(self):
        # 2026-12-20/21: the read token had expired, links two days old kept the
        # source inside every limit, and only the refusal showed the fault.
        def runs(detail, *later):
            return self.history(
                ("gov_mil", "2026-09-19 14:00:00", st.OK, 0, None),
                ("gov_mil", "2026-09-20 14:00:00", st.ADAPTER_ERROR, 1, detail),
                *later)["gov_mil"]
        refused = "vietnam_daily_handoff: private_repository_unreadable"
        state, _days, detail = self.judge(runs(refused), total=3, last_seen="2026-09-19")
        self.assertEqual("UNHEALTHY", state)
        self.assertIn("every daily run failed on 1 day, since 2026-09-20", detail)
        self.assertEqual("UNHEALTHY[publication]", liveness.assess(
            "gov_mil", 3, "2026-09-19", TODAY, 7, self.MANUAL, runs=runs(refused)).label)
        # Another first-day failure still waits, and a good rerun settles the day.
        self.assertEqual("HEALTHY", self.judge(runs("vietnam_daily_handoff: timeout"))[0])
        self.assertEqual("HEALTHY", self.judge(runs(
            refused, ("gov_mil", "2026-09-20 18:00:00", st.OK, 0, None)))[0])

    def test_a_paused_source_that_fails_for_days_stays_paused(self):
        paused = liveness.Expectation(manual=True, paused="switched off")
        self.assertEqual("PAUSED", self.judge(self.failing(18, 19, 20), expectation=paused)[0])

    # -- A replayed capture that stopped arriving (2026-12-24) --------------------

    def replayed(self, *details, status=st.OK_ALL_DUPLICATES):
        first = 21 - len(details)
        return self.history(*(("gov_mil", "2026-09-%02d 14:00:00" % (first + n), status, 0, d)
                              for n, d in enumerate(details)))["gov_mil"]

    def test_replaying_an_old_capture_is_not_health(self):
        for detail in ("capture as of 2026-09-15",
                       "held: admitted_source_identity_changed (1); capture as of 2026-09-15",
                       "not_retrieved: 4 blocked, newest 2026-09-14, 1 other, "
                       "as of 2026-09-15, stale"):
            with self.subTest(detail=detail):
                runs = self.replayed(detail)
                self.assertEqual("2026-09-15", runs.captured)
                v = liveness.assess("gov_mil", 0, None, TODAY, 7, self.MANUAL, runs=runs)
                self.assertEqual("UNHEALTHY[collection]", v.label)
                self.assertIn("newest capture 2026-09-15 (5d ago, limit 3d)", v.detail)

    def test_a_weekend_or_a_quiet_publisher_is_within_the_capture_limit(self):
        for day in ("2026-09-17", "2026-09-19", "2026-09-20"):
            with self.subTest(day=day):
                self.assertEqual("HEALTHY", self.judge(self.replayed("capture as of " + day))[0])

    def test_a_run_that_names_no_capture_does_not_make_the_last_one_younger(self):
        runs = self.replayed("not_retrieved: 4 blocked, 1 other, as of 2026-09-14",
                             "not_retrieved: unknown", None)
        self.assertEqual("2026-09-14", runs.captured)
        self.assertEqual("UNHEALTHY", self.judge(runs)[0])

    def test_a_source_that_names_no_capture_is_judged_as_before(self):
        # Rows stored before 24 December carry neither a date nor a marker.
        for detail in (None, "signed_held: 2", "quoted as of 2026-09-01 in passing",
                       "held: admitted_source_identity_changed (1)"):
            with self.subTest(detail=detail):
                runs = self.replayed(detail)
                self.assertIsNone(runs.captured)
                self.assertEqual("HEALTHY", self.judge(runs)[0])

    def test_a_capture_date_that_cannot_be_read_is_not_health(self):
        for detail in ("capture date unknown", "capture as of 2026-19-41",
                       "capture as of 2026-10-30", "not_retrieved: unknown",
                       "not_retrieved: 0 blocked, 0 other, as of soon"):
            with self.subTest(detail=detail):
                runs = self.replayed("capture as of 2026-09-18", detail)
                self.assertEqual("2026-09-18", runs.captured)
                v = liveness.assess("gov_mil", 0, None, TODAY, 7, self.MANUAL, runs=runs)
                self.assertEqual("UNHEALTHY[collection]", v.label)
                self.assertIn("capture date unreadable", v.detail)
        # The next readable run settles it.
        self.assertEqual("HEALTHY", self.judge(
            self.replayed("capture date unknown", "capture as of 2026-09-19"))[0])

    def test_outcomes_that_cannot_be_read_are_not_health(self):
        for detail in ("private bridge: dispositions_invalid",
                       "held: x; private bridge: dispositions_missing"):
            with self.subTest(detail=detail):
                runs = self.replayed(*[detail] * 9)
                state, _days, text = self.judge(runs, total=3, last_seen="2026-09-19")
                self.assertEqual("UNHEALTHY", state)
                self.assertIn("private bridge outcomes unreadable", text)
        self.assertEqual("HEALTHY", self.judge(self.replayed(
            "private bridge: dispositions_invalid", None))[0])

    def test_a_refused_rerun_after_a_good_run_is_reported(self):
        refused = "vietnam_daily_handoff: private_repository_unreadable"
        runs = self.history(
            ("gov_mil", "2026-09-20 14:00:00", st.OK, 0, None),
            ("gov_mil", "2026-09-20 18:00:00", st.ADAPTER_ERROR, 1, refused))["gov_mil"]
        v = liveness.assess("gov_mil", 3, "2026-09-19", TODAY, 7, self.MANUAL, runs=runs)
        self.assertEqual("UNHEALTHY[publication]", v.label)
        self.assertIn("latest read of the private repository was refused", v.detail)

    # -- A shared-Daily family never writes articles (Singapore MINDEF) ----------

    CLOSED = liveness.Expectation(manual=True, articles_closed=True)

    def test_a_shared_daily_family_is_judged_on_governed_runs_not_its_closed_articles(self):
        runs = self.history(
            ("gov_mil", "2026-09-19 23:00:00", st.OK, 0, None))
        state, days, detail = self.judge(runs["gov_mil"], total=40, last_seen="2026-07-01",
                                         expectation=self.CLOSED)
        self.assertEqual(("HEALTHY", 1), (state, days))
        self.assertIn("governed: last healthy run 2026-09-19", detail)
        self.assertNotIn("last delivery", detail)

    def test_a_shared_daily_family_with_a_stale_governed_run_is_unhealthy_on_the_run(self):
        runs = self.history(
            ("gov_mil", "2026-09-05 23:00:00", st.OK, 0, None),
            ("gov_mil", "2026-09-19 23:00:00", st.FETCH_FAILURE, 1, "handoff stale"))
        # Even with fresh articles the run decides; and stale articles are not blamed.
        for last_seen in ("2026-09-19", "2026-07-01"):
            with self.subTest(last_seen=last_seen):
                state, days, detail = self.judge(runs["gov_mil"], total=40, last_seen=last_seen,
                                                 expectation=self.CLOSED)
                self.assertEqual(("UNHEALTHY", 15), (state, days))
                self.assertIn("governed: last healthy run 2026-09-05", detail)
                self.assertIn("latest 2026-09-19 fetch_failure: handoff stale", detail)
                self.assertNotIn("last delivery", detail)

    def test_a_shared_daily_family_with_no_collection_run_still_falls_back_to_articles(self):
        runs = self.history(
            ("gov_mil", "2026-09-19 23:00:00", st.SKIPPED_DISABLED, 0, "gate closed"))
        state, _, detail = self.judge(runs["gov_mil"], total=40, last_seen="2026-07-01",
                                      expectation=self.CLOSED)
        self.assertEqual("UNHEALTHY", state)
        self.assertIn("last delivery 2026-07-01", detail)

    def test_a_non_daily_manual_source_is_still_judged_on_the_worse_of_both(self):
        self.assertFalse(self.MANUAL.articles_closed)
        runs = self.history(
            ("gov_mil", "2026-09-19 23:00:00", st.OK, 0, None))
        state, days, detail = self.judge(runs["gov_mil"], total=40, last_seen="2026-07-01")
        self.assertEqual(("UNHEALTHY", 81), (state, days))
        self.assertIn("last delivery 2026-07-01", detail)
        self.assertIn("governed: last healthy run 2026-09-19", detail)

    def test_articles_closed_is_derived_only_for_manual_shared_daily_families(self):
        from core.daily_sources import SOURCES

        class Source(FakeSource):
            def __init__(self, slug, access_method):
                super().__init__(slug)
                self.access_method = access_method

        daily = "sg_mindef_releases"
        self.assertIn(daily, SOURCES)
        reg = FakeRegistry(
            [SourceHealthResult(daily, st.OK, None),
             SourceHealthResult("other_manual", st.OK, None),
             SourceHealthResult("scraped_daily_like", st.OK, None)],
            [Source(daily, "manual"), Source("other_manual", "manual"),
             Source("scraped_daily_like", "scrape")])
        got = liveness.expectations(reg, paused={})
        self.assertTrue(got[daily].articles_closed)
        self.assertFalse(got["other_manual"].articles_closed)
        self.assertFalse(got["scraped_daily_like"].articles_closed)
        # A scraped source of the same slug set is never closed by this route.
        from unittest import mock
        with mock.patch("core.daily_sources.SOURCES", {"scraped_daily_like": object()}):
            got = liveness.expectations(reg, paused={})
        self.assertFalse(got["scraped_daily_like"].articles_closed)

    def test_singapore_mindef_is_derived_as_recurring_not_paused_and_articles_closed(self):
        got = liveness.expectations()["sg_mindef_releases"]
        self.assertEqual((got.manual, got.articles_closed, got.paused, got.inert, got.broken),
                         (True, True, None, False, False))

    def test_the_threshold_day_itself_is_still_healthy(self):
        runs = self.history(
            ("at_threshold", "2026-09-13 23:00:00", st.OK, 0, None),
            ("past_threshold", "2026-09-12 23:00:00", st.OK, 0, None))
        state, days, _ = self.judge(runs["at_threshold"])
        self.assertEqual(("HEALTHY", 7), (state, days))
        state, days, _ = self.judge(runs["past_threshold"])
        self.assertEqual(("UNHEALTHY", 7 + 1), (state, days))

    def test_an_undated_run_is_not_judged(self):
        runs = self.history(
            ("gov_mil", "2026-09-19 23:00:00", st.OK, 0, None),
            ("gov_mil", "not a date", st.FETCH_FAILURE, 1, "undated"))
        self.assertEqual(("2026-09-19", st.OK),
                         (runs["gov_mil"].latest_date, runs["gov_mil"].latest_status))

    def test_a_stale_run_turns_fresh_articles_unhealthy(self):
        runs = self.history(
            ("gov_mil", "2026-09-05 23:00:00", st.OK, 0, None),
            ("gov_mil", "2026-09-19 23:00:00", st.FETCH_FAILURE, 1, "handoff stale"))
        self.assertEqual("HEALTHY", liveness.classify(
            "gov_mil", 3, "2026-09-19", TODAY, 7, self.MANUAL)[0])
        self.assertEqual("UNHEALTHY", self.judge(
            runs["gov_mil"], total=3, last_seen="2026-09-19")[0])

    def test_a_latest_failure_is_visible_while_healthy(self):
        runs = self.history(
            ("gov_mil", "2026-09-17 23:00:00", st.OK_ALL_DUPLICATES, 0, None),
            ("gov_mil", "2026-09-19 23:00:00", st.ACCESS_CHALLENGED, 1, "x" * (liveness.DETAIL_LIMIT + 1)))
        state, _, detail = self.judge(runs["gov_mil"])
        self.assertEqual("HEALTHY", state)
        self.assertIn("latest 2026-09-19 access_challenged: ", detail)
        quoted = detail.split("access_challenged: ", 1)[1]
        self.assertEqual(liveness.DETAIL_LIMIT, len(quoted))
        self.assertTrue(quoted.endswith("…"))

    def test_latest_is_ordered_by_the_daily_not_by_row_id(self):
        runs = self.history(
            ("gov_mil", "2026-09-19 23:00:00", st.OK, 0, None),
            ("gov_mil", "2026-09-18 23:00:00", st.FETCH_FAILURE, 1, "older"))
        self.assertEqual(("2026-09-19", st.OK),
                         (runs["gov_mil"].latest_date, runs["gov_mil"].latest_status))

    def test_a_database_without_run_tables_keeps_the_old_judgement(self):
        db = run_db(Path(self.tmp.name) / "old.db", (), with_run_tables=False)
        self.assertIsNone(liveness.governed_runs(db))
        self.assertEqual(
            liveness.classify("gov_mil", 0, None, TODAY, 7, self.MANUAL),
            ("INERT", None, "manual source — nothing admitted yet"))

    def test_the_gate_reads_the_runs_and_fails_on_them(self):
        """main() wires the run table into the verdict and the exit code."""
        import contextlib
        import io
        import os
        import sqlite3
        from unittest import mock
        db = run_db(Path(self.tmp.name) / "cli.db", (
            ("gov_mil", "2026-09-19 23:00:00", st.FETCH_FAILURE, 1, "handoff stale"),))
        conn = sqlite3.connect(str(db))
        conn.execute("INSERT INTO sources (slug, display_name, is_active) "
                     "VALUES ('gov_mil', 'Governed family', 1)")
        conn.commit()
        conn.close()
        argv = ["check_source_liveness.py", "--db", str(db), "--today", "2026-09-20"]
        env = {k: v for k, v in os.environ.items() if k != "GITHUB_STEP_SUMMARY"}
        out = io.StringIO()
        with mock.patch.object(sys, "argv", argv), \
                mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(liveness, "expectations",
                                  return_value={"gov_mil": self.MANUAL}), \
                contextlib.redirect_stdout(out):
            code = liveness.main()
        self.assertEqual(1, code)
        self.assertIn("UNHEALTHY", out.getvalue())
        self.assertIn("governed: no healthy run recorded; latest 2026-09-19 "
                      "fetch_failure: handoff stale", out.getvalue())

    def test_a_scraped_source_ignores_run_evidence(self):
        runs = self.history(
            ("fetched_mil", "2026-09-19 23:00:00", st.FETCH_FAILURE, 1, "down"))
        for expectation in (liveness.UNDECLARED, liveness.Expectation(threshold=21)):
            for total, seen in ((0, None), (3, "2026-09-19"), (3, "2026-09-05")):
                with self.subTest(expectation=expectation, seen=seen):
                    self.assertEqual(
                        liveness.classify("fetched_mil", total, seen, TODAY, 7, expectation),
                        liveness.classify("fetched_mil", total, seen, TODAY, 7, expectation,
                                          runs=runs["fetched_mil"]))

    def test_the_live_corpus_never_gets_more_lenient(self):
        """Over the tracked database: run evidence only ever adds a verdict.

        The one deliberate exception is a shared-Daily family
        (``articles_closed``) with runs that attempted collection. #1093 stops
        judging its closed pre-cutover article rows (see
        test_a_shared_daily_family_is_judged_on_governed_runs_not_its_closed_articles),
        so for it the property is the stronger one: its article rows have no
        influence at all, and its verdict equals the article-free verdict on
        the same runs. Every other source, including every manual source that
        still writes articles, keeps the original property: stale articles
        are never rescued by a recent run.
        """
        if not liveness.DEFAULT_DB.exists():
            self.skipTest("tracked database not present")
        runs = liveness.governed_runs(liveness.DEFAULT_DB)
        if runs is None:
            self.skipTest("tracked database predates run tables")
        expected = liveness.expectations()
        today = date.today()
        for slug, name, total, last_seen in liveness.rows(liveness.DEFAULT_DB, today):
            exp = expected.get(slug, liveness.UNDECLARED)
            source_runs = runs.get(slug, liveness.NO_GOVERNED_RUNS)
            new = liveness.classify(slug, total, last_seen, today, 7, exp,
                                    runs=source_runs)
            with self.subTest(source=slug):
                if exp.articles_closed and source_runs.collected:
                    self.assertEqual(
                        liveness.classify(slug, 0, None, today, 7, exp,
                                          runs=source_runs),
                        new)
                    continue
                old = liveness.classify(slug, total, last_seen, today, 7, exp)
                if old[0] in {"UNHEALTHY", "PAUSED"}:
                    self.assertEqual(old[0], new[0])
                if not exp.manual:
                    self.assertEqual(old, new)

    def test_closed_articles_are_ignored_only_once_a_run_attempted_collection(self):
        closed = liveness.Expectation(manual=True, articles_closed=True)
        stale = ("gov_mil", 3, "2026-09-05")
        both = self.history(
            ("gov_mil", "2026-09-19 23:00:00", st.OK, 0, None),
            ("idle_mil", "2026-09-19 23:00:00", st.SKIPPED_DISABLED, 0, None))
        healthy, skipped = both["gov_mil"], both["idle_mil"]
        self.assertTrue(healthy.collected)
        self.assertFalse(skipped.collected)
        # A closed family with a collecting run: articles have no influence.
        self.assertEqual(
            liveness.classify("gov_mil", 0, None, TODAY, 7, closed, runs=healthy),
            liveness.classify(*stale, TODAY, 7, closed, runs=healthy))
        # Skipped rows only (awaiting activation): the stale articles still decide.
        self.assertEqual(
            "UNHEALTHY",
            liveness.classify(*stale, TODAY, 7, closed, runs=skipped)[0])
        self.assertEqual(
            "UNHEALTHY",
            liveness.classify(*stale, TODAY, 7, closed)[0])
        # Without the closed flag, a recent run never rescues stale articles.
        for exp in (self.MANUAL, liveness.UNDECLARED):
            with self.subTest(exp=exp):
                self.assertEqual(
                    liveness.classify(*stale, TODAY, 7, exp)[0],
                    liveness.classify(*stale, TODAY, 7, exp, runs=healthy)[0])
        self.assertEqual(
            "UNHEALTHY",
            liveness.classify(*stale, TODAY, 7, self.MANUAL, runs=healthy)[0])


# ── Against the live corpus ───────────────────────────────────────────────────

class TheLiveCorpusAgrees(unittest.TestCase):
    """Properties over the tracked database. Nothing here pins a count."""

    @classmethod
    def setUpClass(cls):
        cls.db = liveness.DEFAULT_DB
        if not cls.db.exists():
            raise unittest.SkipTest("tracked database not present")
        cls.rows = liveness.rows(cls.db, date.today())
        cls.expected = liveness.expectations()

    def test_no_producing_source_is_classified_inert(self):
        """The invariant the Xinhua defect violated for four days."""
        for slug, name, total, last_seen in self.rows:
            state, _, _ = liveness.classify(
                slug, total, last_seen, date.today(), 7,
                self.expected.get(slug, liveness.UNDECLARED),
            )
            if state == "INERT":
                self.assertEqual(
                    0, total,
                    "%s is classified INERT while holding articles" % name,
                )

    def test_every_live_source_is_judged(self):
        for slug, name, total, last_seen in self.rows:
            state, _, _ = liveness.classify(
                slug, total, last_seen, date.today(), 7,
                self.expected.get(slug, liveness.UNDECLARED),
            )
            self.assertIn(state, {"HEALTHY", "UNHEALTHY", "INERT", "PAUSED"})

    def test_no_moving_corpus_count_is_frozen_in_this_file(self):
        """Guard against pinning a total that grows every day.

        A literal is suspicious when it equals a live per-source total or the
        grand total AND is not a value configuration declares (a threshold or a
        cadence), which is how 7 and 21 stay legal.

        Only code that reads the live database can freeze a live total, so
        only this class and the tests naming DEFAULT_DB are judged. Judging the whole file made Daily depend on a
        fixture's number: 14 and 15 appear elsewhere here, and a source
        holding 11 on 19 Dec 2026 would soon have reached them.
        """
        # Zero is a stable empty-source sentinel, not a moving corpus total.
        totals = {total for _slug, _name, total, _seen in self.rows if total > 0}
        grand_total = sum(total for _s, _n, total, _x in self.rows)
        if grand_total > 0:
            totals.add(grand_total)
        configured = set()
        for slug in get_registry().slugs:
            src = get_registry().get_source(slug)
            for attr in ("silence_threshold_days", "expected_cadence_days"):
                value = getattr(src, attr, None)
                if value is not None:
                    configured.add(value)

        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        live = [node for node in ast.walk(tree)
                if (isinstance(node, ast.ClassDef) and node.name == type(self).__name__)
                or (isinstance(node, ast.FunctionDef) and any(
                    getattr(n, "attr", None) == "DEFAULT_DB" for n in ast.walk(node)))]
        # No number here: this method is judged too.
        self.assertIn("test_the_live_corpus_never_gets_more_lenient", {n.name for n in live})
        tree = ast.Module(body=live, type_ignores=[])
        # Calendar components (date(2026, 9, 20)) are fixed dates, not
        # counts; a source total reaching 9 must not fail Daily (2026-12-06).
        calendar = {
            id(arg) for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and getattr(node.func, "id", getattr(node.func, "attr", None))
            in {"date", "datetime"}
            for arg in node.args
        }
        # So are positions such as old[1].
        position = {id(node.slice) for node in ast.walk(tree)
                    if isinstance(node, ast.Subscript)}
        literals = {
            node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, int)
            and not isinstance(node.value, bool) and id(node) not in calendar | position
        }
        frozen = sorted((literals & totals) - configured)
        self.assertEqual(
            [], frozen,
            "these test literals equal a live corpus total and will rot: %s"
            % frozen,
        )


if __name__ == "__main__":
    unittest.main()


class VersionedOfficialDocumentsCountAsObservation(unittest.TestCase):
    """A family that preserves versioned documents is judged on them too."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def db(self, versions, with_table=True):
        import sqlite3
        path = run_db(Path(self.tmp.name) / "v.db", [])
        conn = sqlite3.connect(str(path))
        conn.execute("INSERT INTO sources VALUES (1, 'gov_docs', 'Gov Docs', 1)")
        conn.execute("INSERT INTO sources VALUES (2, 'gov_mil', 'Gov Mil', 1)")
        conn.execute("INSERT INTO articles (source_id, scraped_at) VALUES (1, '2026-09-01 08:00:00')")
        conn.execute("INSERT INTO articles (source_id, scraped_at) VALUES (2, '2026-09-18 08:00:00')")
        if with_table:
            conn.execute("CREATE TABLE official_document_versions "
                         "(source_family TEXT, source_identity TEXT, first_observed_utc TEXT)")
            conn.executemany("INSERT INTO official_document_versions VALUES ('gov_docs', ?, ?)",
                             versions)
        conn.commit()
        conn.close()
        return {slug: (total, seen) for slug, _n, total, seen in liveness.rows(path, TODAY)}

    def judge(self, total, last_seen):
        return liveness.classify("gov_docs", total, last_seen, TODAY, 7)[0]

    def test_a_recent_version_keeps_an_old_article_family_healthy(self):
        got = self.db([("doc-1", "2026-08-01T00:00:00Z"), ("doc-2", "2026-09-17T21:04:35Z")])
        self.assertEqual((1, "2026-09-17"), got["gov_docs"])
        self.assertEqual("HEALTHY", self.judge(*got["gov_docs"]))

    def test_a_stale_version_is_still_unhealthy(self):
        got = self.db([("doc-1", "2026-09-05T00:00:00Z")])
        self.assertEqual((1, "2026-09-05"), got["gov_docs"])
        self.assertEqual("UNHEALTHY", self.judge(*got["gov_docs"]))

    def test_versions_never_credit_another_family(self):
        got = self.db([("doc-1", "2026-09-19T00:00:00Z")])
        self.assertEqual((1, "2026-09-18"), got["gov_mil"])

    def test_a_database_without_the_table_reads_articles_only(self):
        got = self.db([], with_table=False)
        self.assertEqual((1, "2026-09-01"), got["gov_docs"])


class EveryReleasedComponentDatesDelivery(unittest.TestCase):
    """2026-12-24: MPS and Korea MND read as silent while links went out."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = run_db(Path(self.tmp.name) / "c.db", [])

    def rows(self, slug, *statements):
        import sqlite3
        conn = sqlite3.connect(str(self.path))
        conn.execute("INSERT INTO sources VALUES (1, ?, 'Source', 1)", (slug,))
        conn.execute("INSERT INTO sources VALUES (2, 'gov_other', 'Other', 1)")
        conn.executemany("INSERT INTO articles (source_id, scraped_at) VALUES (?, ?)",
                         [(1, "2026-09-01 08:00:00"), (2, "2026-09-02 08:00:00")])
        for sql in statements:
            conn.execute(sql)
        conn.commit()
        conn.close()
        return {s: (total, seen) for s, _n, total, seen in liveness.rows(self.path, TODAY)}

    def test_an_official_link_is_a_delivery_of_its_own_source_only(self):
        got = self.rows(
            "gov_links",
            "CREATE TABLE regional_official_source_links (source_family TEXT, released_at_utc TEXT)",
            "INSERT INTO regional_official_source_links VALUES "
            "('gov_links', '2026-09-19T19:12:33Z'), ('gov_links', '2026-08-30T00:00:00Z')")
        self.assertEqual({"gov_links": (1, "2026-09-19"), "gov_other": (1, "2026-09-02")}, got)
        self.assertEqual("HEALTHY", liveness.classify(
            "gov_links", *got["gov_links"], TODAY, 7, liveness.Expectation(manual=True),
            runs=liveness.NO_GOVERNED_RUNS)[0])

    def test_links_that_stopped_are_still_reported(self):
        got = self.rows(
            "gov_links",
            "CREATE TABLE regional_official_source_links (source_family TEXT, released_at_utc TEXT)",
            "INSERT INTO regional_official_source_links VALUES ('gov_links', '2026-09-10T00:00:00Z')")
        self.assertEqual("UNHEALTHY", liveness.classify(
            "gov_links", *got["gov_links"], TODAY, 7, liveness.Expectation(manual=True),
            runs=liveness.NO_GOVERNED_RUNS)[0])

    def test_korea_mnd_records_date_the_mnd_source_and_no_other_ministry(self):
        from core.korea_corpus_bridge import SOURCE_SLUG
        create = ("CREATE TABLE korea_official_source_records "
                  "(official_issuer TEXT, released_at_utc TEXT)")
        got = self.rows(SOURCE_SLUG, create,
                        "INSERT INTO korea_official_source_records VALUES "
                        "('kr_mnd', '2026-09-18T01:00:00Z'), ('kr_mofa', '2026-09-20T01:00:00Z')")
        self.assertEqual((1, "2026-09-18"), got[SOURCE_SLUG])
        self.assertEqual((1, "2026-09-02"), got["gov_other"])

    def test_each_shared_daily_record_table_dates_its_source(self):
        from core.daily_machine_records import _PARENT_TABLES
        slug, table = sorted(_PARENT_TABLES.items())[0]
        got = self.rows(slug, "CREATE TABLE %s (admitted_at_utc TEXT)" % table,
                        "INSERT INTO %s VALUES ('2026-09-17T12:00:00Z')" % table)
        self.assertEqual((1, "2026-09-17"), got[slug])

    def test_the_gate_includes_bis_and_never_loses_it(self):
        import sqlite3
        from core.us_bis_authenticated_metadata import OBS

        def bis():
            found, _ = liveness.evaluate(self.path, TODAY)
            return [f.verdict.label for f in found if f.slug == "us_bis_official_links"]

        conn = sqlite3.connect(str(self.path))
        conn.execute("CREATE TABLE %s (observed_on_utc TEXT)" % OBS)
        conn.commit()
        # An emptied table is not a source that went away.
        self.assertEqual(["UNHEALTHY[collection]"], bis())
        for stored, label in (("2026-09-01T00:00:00Z", "UNHEALTHY[collection]"),
                              ("2026-09-19T00:00:00Z", "HEALTHY"),
                              ("2026-10-19T00:00:00Z", "UNHEALTHY[collection]"),
                              ("not a date", "UNHEALTHY[collection]")):
            with self.subTest(stored=stored):
                conn.execute("DELETE FROM %s" % OBS)
                conn.execute("INSERT INTO %s VALUES (?)" % OBS, (stored,))
                conn.commit()
                self.assertEqual([label], bis())
        conn.close()

    def test_bis_is_judged_by_its_newest_stored_capture(self):
        import sqlite3
        from core.us_bis_authenticated_metadata import OBS
        self.assertEqual([], liveness._bis_capture(self.path, TODAY))
        conn = sqlite3.connect(str(self.path))
        conn.execute("CREATE TABLE %s (observed_on_utc TEXT)" % OBS)
        conn.commit()
        conn.execute("INSERT INTO %s VALUES ('2026-09-13T12:40:00Z')" % OBS)
        conn.commit()
        conn.close()
        [week] = liveness._bis_capture(self.path, TODAY)
        self.assertEqual("HEALTHY", week.verdict.label)
        [late] = liveness._bis_capture(self.path, date(2026, 9, 21))
        self.assertEqual("UNHEALTHY[collection]", late.verdict.label)
        self.assertIn("newest capture 2026-09-13 (8d ago, limit 7d)", late.verdict.detail)

    def test_dapa_links_are_judged_by_their_newest_release(self):
        """No `sources` row or run exists for them, so nothing else would notice."""
        import sqlite3
        from core.korea_official_metadata_admission import TABLE

        def dapa(day):
            found, _problem = liveness.evaluate(self.path, day)
            return [(f.verdict.label, f.verdict.detail) for f in found
                    if f.slug == "kr_policy_dapa_releases"]

        self.assertEqual([], dapa(TODAY))
        conn = sqlite3.connect(str(self.path))
        conn.execute("CREATE TABLE %s (official_issuer TEXT, released_at_utc TEXT)" % TABLE)
        conn.execute("INSERT INTO %s VALUES ('kr_mnd', '2026-09-20T01:00:00Z')" % TABLE)
        conn.commit()
        self.assertEqual([], dapa(TODAY), "another ministry's links are not DAPA's")
        conn.execute("INSERT INTO %s VALUES ('kr_dapa', '2026-09-10T01:00:00Z')" % TABLE)
        conn.commit()
        conn.close()
        self.assertEqual(
            [("HEALTHY", "newest official link released 2026-09-10 (10d ago, limit 10d)")],
            dapa(date(2026, 9, 20)))
        self.assertEqual(
            [("UNHEALTHY", "newest official link released 2026-09-10 (11d ago, limit 10d)")],
            dapa(date(2026, 9, 21)))
        self.assertEqual("UNHEALTHY", dapa(date(2026, 9, 8))[0][0],
                         "a release dated in the future is not evidence of health")

    def test_a_source_outside_the_desk_manifests_still_names_its_desk(self):
        from core.desk_registry import load_registry
        from scripts.weekend_source_liveness import desks_by_source
        desks = desks_by_source()
        self.assertEqual(["korea"], desks["kr_policy_dapa_releases"])
        self.assertEqual(["us-indopacific"], desks["us_bis_official_links"])
        self.assertLessEqual(set(liveness.UNLISTED_SOURCE_DESKS.values()),
                             {desk.slug for desk in load_registry()})


class OfficialLinksDoNotHideHeldExplanations(unittest.TestCase):
    """Vietnam public security: a held explanation still goes out as an official
    link, so the links alone keep the delivery date fresh."""

    SLUG = "vn_mps_foreign_affairs_vi"

    def judge(self, details, article="2026-08-20"):
        """One healthy run a day ending 19 September, a link released each day."""
        import sqlite3
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            first = date(2026, 9, 20).toordinal() - len(details)
            path = run_db(Path(tmp) / "c.db", [
                (self.SLUG, "%s 14:00:00" % date.fromordinal(first + n), st.OK, 0, d)
                for n, d in enumerate(details)])
            conn = sqlite3.connect(str(path))
            conn.execute("INSERT INTO sources VALUES (1, ?, 'MPS', 1)", (self.SLUG,))
            conn.execute("INSERT INTO articles (source_id, scraped_at) VALUES (1, ?)",
                         (article + " 08:00:00",))
            conn.execute("CREATE TABLE regional_official_source_links "
                         "(source_family TEXT, released_at_utc TEXT)")
            conn.execute("INSERT INTO regional_official_source_links VALUES (?, ?)",
                         (self.SLUG, "2026-09-19T19:00:00Z"))
            conn.commit()
            conn.close()
            found, _ = liveness.evaluate(path, TODAY)
        [finding] = [f for f in found if f.slug == self.SLUG]
        return finding.verdict

    def test_held_for_review_once_then_settled_is_still_reported(self):
        for code in ("held_review", "held_retryable"):
            with self.subTest(code=code):
                v = self.judge(["private bridge: 5 %s" % code] * 3
                               + ["private bridge: 5 settled"] * 17)
                self.assertEqual("UNHEALTHY[processing]", v.label)
                self.assertIn("official links are current, explanations are held: "
                              "no article since 2026-08-20", v.detail)
        # An older stored count of withheld or deferred items does not rename it.
        v = self.judge(["private bridge: 1 held_review",
                        "private bridge: 3 published not delivered (owner-withheld "
                        "or deferred)"])
        self.assertEqual("UNHEALTHY[processing]", v.label)

    def test_withheld_items_or_a_recent_article_are_not_held_explanations(self):
        for details, article in (
                (["private bridge: 3 owner_withheld"] * 20, "2026-08-30"),
                (["private bridge: 5 settled, 2 screened_out"] * 20, "2026-08-30"),
                (["private bridge: 5 held_review"] * 20, "2026-09-15"),
                # Held before the newest article, which has since arrived.
                (["private bridge: 5 held_review", "private bridge: 5 settled"], "2026-09-19")):
            with self.subTest(details=details[0], article=article):
                self.assertEqual("HEALTHY", self.judge(details, article).label)

    def test_current_links_cannot_hide_articles_that_stopped_for_good(self):
        v = self.judge(["private bridge: 68 settled, 11 duplicate"] * 20, "2026-08-29")
        self.assertEqual("UNHEALTHY[processing]", v.label)
        self.assertIn("links are current, but no new explanation or article has been "
                      "published since 2026-08-29 (22d ago, limit 21d)", v.detail)
        # Three thresholds to the day is still within the limit.
        self.assertEqual("HEALTHY", self.judge(
            ["private bridge: 68 settled"] * 20, "2026-08-30").label)

    def test_the_article_limit_needs_an_article_current_links_and_no_acceptance(self):
        expectation = liveness.Expectation(manual=True)
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            runs = liveness.governed_runs(run_db(Path(tmp) / "a.db", [
                ("gov_mil", "2026-09-19 14:00:00", st.OK, 0, None)]))["gov_mil"]

        def judge(total=3, last_seen="2026-09-19", article="2026-08-01", **kw):
            return liveness.assess("gov_mil", total, last_seen, TODAY, 7, expectation,
                                   runs=runs, article_day=article, **kw)

        self.assertEqual("UNHEALTHY[processing]", judge().label)
        self.assertEqual("HEALTHY", judge(acceptance=ACCEPTED).label)
        self.assertEqual("HEALTHY", judge(total=0, article=None).label)
        # Links that stopped too are the ordinary silence, not this rule.
        v = judge(last_seen="2026-08-01")
        self.assertEqual("UNHEALTHY", v.label)
        self.assertNotIn("links are current", v.detail)


# ── Failure classes, accepted access gaps and verified quiet (2026-12-01) ─────

DEC1 = date(2026, 12, 1)
NSC_LIKE = liveness.Expectation(manual=True, articles_closed=True,
                                collection=("10:10", 14))
ACCEPTED = liveness.Acceptance(frozenset({st.ACCESS_CHALLENGED}),
                               "Founder 2026-12-01: accept current NSC access gap; "
                               "no bypass of publisher controls", "2026-12-01")
HEALTHY_RUN = ("gov_mil", "2026-11-17 12:00:00", st.OK_ALL_DUPLICATES, 0, None)


def gap(target, started="2026-12-01 15:25:55", status=st.ACCESS_CHALLENGED,
        detail=None):
    return ("gov_mil", started, status, 1,
            detail or "collection %s (run 46296575187-1, target %s)" % (status, target))


class FailureClassesAndAcceptedGaps(unittest.TestCase):
    """Founder direction of 1 December: verified upstream silence is told apart
    from collection, processing and publication failures, and the accepted NSC
    access gap stops failing the gate only while it is exactly that."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.n = 0

    def history(self, *runs):
        self.n += 1
        db = run_db(Path(self.tmp.name) / ("runs%d.db" % self.n), runs)
        return liveness.governed_runs(db)["gov_mil"]

    def assess(self, runs, expectation=NSC_LIKE, acceptance=ACCEPTED, total=0,
               last_seen=None, today=DEC1):
        return liveness.assess("gov_mil", total, last_seen, today, 7, expectation,
                               runs=runs, acceptance=acceptance)

    # -- accepted access gap ------------------------------------------------

    def test_a_fresh_attested_accepted_gap_is_a_notice_not_a_failure(self):
        v = self.assess(self.history(HEALTHY_RUN, gap("2026-11-30")))
        self.assertEqual("ACCEPTED_ACCESS_GAP", v.state)
        self.assertIsNone(v.failure_class)
        self.assertIn("accepted access gap (2026-12-01: Founder 2026-12-01", v.detail)
        self.assertIn("collection access_challenged (run 46296575187-1, "
                      "target 2026-11-30)", v.detail)

    def test_todays_nsc_target_is_one_slot_stale_and_stays_unhealthy(self):
        """1 Dec 15:25Z, cron 10:10, grace 14h: expected slot 30 Nov; target 29 Nov."""
        v = self.assess(self.history(HEALTHY_RUN, gap("2026-11-29")))
        self.assertEqual(("UNHEALTHY", "collection"), (v.state, v.failure_class))
        self.assertEqual("UNHEALTHY[collection]", v.label)
        self.assertTrue(v.detail.endswith("acceptance not applied: attempt target "
                                          "2026-11-29 before expected slot 2026-11-30"))

    def test_an_accepted_slug_with_a_different_failure_code_stays_unhealthy(self):
        for status in (st.LISTING_FAILURE, st.FETCH_FAILURE, st.AUTH_FAILURE, st.TIMEOUT):
            with self.subTest(status=status):
                v = self.assess(self.history(HEALTHY_RUN, gap("2026-11-30", status=status)))
                self.assertEqual(("UNHEALTHY", "collection"), (v.state, v.failure_class))
                self.assertNotIn("acceptance", v.detail)

    def test_unattested_or_unrecognised_facts_are_never_accepted(self):
        for detail in ("collection_not_attested: no_ledger",
                       "collection_not_attested",
                       "collection access_challenged (run 46296575187-1)",
                       "collection listing_failure (run 46296575187-1, target 2026-11-30)",
                       "signed_held: 2; collection access_challenged "
                       "(run 46296575187-1, target 2026-11-30)",
                       "access challenged by publisher"):
            with self.subTest(detail=detail):
                v = self.assess(self.history(HEALTHY_RUN, gap(None, detail=detail)))
                self.assertEqual("UNHEALTHY", v.state)
                self.assertIn("acceptance not applied: attempt not attested", v.detail)

    def test_a_collector_crash_is_never_covered_by_the_accepted_gap(self):
        v = self.assess(self.history(HEALTHY_RUN, gap(
            None, status=st.FETCH_FAILURE,
            detail="collector exited 1 without a ledger (run 46296575187-1)")))
        self.assertEqual(("UNHEALTHY", "collection"), (v.state, v.failure_class))

    def test_a_gap_that_lasts_for_weeks_stays_accepted_while_it_is_that_gap(self):
        week = [gap("2026-11-%d" % (d - 1), started="2026-11-%d 15:00:00" % d)
                for d in range(24, 31)]
        v = self.assess(self.history(HEALTHY_RUN, *week, gap("2026-11-30")))
        self.assertEqual("ACCEPTED_ACCESS_GAP", v.state)
        v = self.assess(self.history(HEALTHY_RUN, *week, gap("2026-11-30")), acceptance=None)
        self.assertEqual("UNHEALTHY[collection]", v.label)

    def test_a_fresh_gap_on_an_old_daily_is_not_accepted(self):
        v = self.assess(self.history(HEALTHY_RUN, gap("2026-11-19",
                                                       started="2026-11-20 15:00:00")))
        self.assertEqual(("UNHEALTHY", "collection"), (v.state, v.failure_class))
        self.assertIn("acceptance not applied: run 11d old", v.detail)

    def test_a_gap_that_begins_after_the_acceptance_is_not_covered(self):
        """Review finding on #1131: NSC recovers (healthy 2027-02-20), then is
        challenged again; the 2026-12-01 decision must not cover the new gap."""
        recovered = ("gov_mil", "2027-02-20 15:00:00", st.OK_NO_PUBLICATIONS, 0, None)
        v = self.assess(self.history(HEALTHY_RUN, gap("2026-11-30"), recovered,
                                     gap("2027-03-09", started="2027-03-10 15:00:00")),
                        today=date(2027, 3, 10))
        self.assertEqual(("UNHEALTHY", "collection"), (v.state, v.failure_class))
        self.assertTrue(v.detail.endswith(
            "acceptance not applied: gap began after acceptance "
            "(last healthy 2027-02-20, accepted 2026-12-01)"))

    def test_a_source_healthy_on_the_acceptance_date_is_not_covered(self):
        healthy_that_day = ("gov_mil", "2026-12-01 09:00:00", st.OK_ALL_DUPLICATES, 0, None)
        v = self.assess(self.history(healthy_that_day,
                                     gap("2026-12-09", started="2026-12-10 15:00:00")),
                        today=date(2026, 12, 10))
        self.assertEqual(("UNHEALTHY", "collection"), (v.state, v.failure_class))
        self.assertIn("acceptance not applied: gap began after acceptance", v.detail)

    def test_a_source_never_seen_healthy_has_no_provable_gap_start(self):
        v = self.assess(self.history(gap("2026-11-30")))
        self.assertEqual(("UNHEALTHY", "collection"), (v.state, v.failure_class))
        self.assertIn("acceptance not applied: gap start unknown "
                      "(no healthy run recorded)", v.detail)

    def test_the_gate_fails_a_recurring_gap_after_recovery(self):
        recovered = ("gov_mil", "2026-12-02 15:00:00", st.OK_NO_PUBLICATIONS, 0, None)
        code, out, summary = self.run_main(
            (HEALTHY_RUN, recovered, gap("2026-12-09", started="2026-12-10 15:00:00")),
            ({"gov_mil": ACCEPTED}, None), NSC_LIKE, today="2026-12-10")
        self.assertEqual(1, code)
        self.assertIn("UNHEALTHY[collection] Governed family", out)
        self.assertNotIn("ACCEPTED_ACCESS_GAP", out + summary)

    def test_no_declared_collector_slot_means_no_acceptance(self):
        no_slot = liveness.Expectation(manual=True, articles_closed=True)
        v = self.assess(self.history(HEALTHY_RUN, gap("2026-11-30")), expectation=no_slot)
        self.assertEqual("UNHEALTHY", v.state)
        self.assertIn("acceptance not applied: collector slot unknown", v.detail)

    def test_no_acceptance_record_keeps_todays_verdict(self):
        runs = self.history(HEALTHY_RUN, gap("2026-11-30"))
        v = self.assess(runs, acceptance=None)
        self.assertEqual(("UNHEALTHY", "collection"), (v.state, v.failure_class))
        self.assertEqual(liveness.classify("gov_mil", 0, None, DEC1, 7, NSC_LIKE,
                                           runs=runs)[2], v.detail)

    def test_acceptance_never_reaches_inert_paused_or_broken_sources(self):
        runs = self.history(HEALTHY_RUN, gap("2026-11-30"))
        for exp, state in ((liveness.Expectation(broken=True, reason="adapter unusable"),
                            "UNHEALTHY"),
                           (liveness.Expectation(inert=True, reason="stub"), "INERT"),
                           (liveness.Expectation(manual=True, paused="switched off",
                                                 collection=("10:10", 14)), "PAUSED")):
            with self.subTest(state=state):
                v = self.assess(runs, expectation=exp)
                self.assertEqual((state, None), (v.state, v.failure_class))

    # -- the acceptance file --------------------------------------------------

    def write(self, obj):
        path = Path(self.tmp.name) / "acceptances.json"
        path.write_text(obj if isinstance(obj, str) else json.dumps(obj), encoding="utf-8")
        return path

    def entry(self, **over):
        e = {"source_slug": "gov_mil", "accepted_statuses": [st.ACCESS_CHALLENGED],
             "decision": "Founder: accept gap", "accepted_on": "2026-12-01"}
        e.update(over)
        return e

    def test_the_tracked_acceptance_is_exactly_the_founders_nsc_decision(self):
        accepted, problem = liveness.load_acceptances()
        self.assertIsNone(problem)
        self.assertEqual(1, len(accepted))
        [(slug, acceptance)] = accepted.items()
        self.assertIn(slug, set(get_registry().slugs))
        self.assertEqual(frozenset({st.ACCESS_CHALLENGED}), acceptance.statuses)
        self.assertEqual("2026-12-01", acceptance.accepted_on)
        self.assertIn("no bypass of publisher controls", acceptance.decision)

    def test_a_missing_file_accepts_nothing(self):
        self.assertEqual(({}, None),
                         liveness.load_acceptances(Path(self.tmp.name) / "absent.json"))

    def test_a_malformed_file_accepts_nothing_and_says_so(self):
        schema = liveness.ACCEPTANCES_SCHEMA
        for bad in ("{not json",
                    [],
                    {"schema": "ipr-source-health-acceptances/2", "acceptances": [self.entry()]},
                    {"schema": schema},
                    {"schema": schema, "acceptances": [self.entry()], "extra": True},
                    {"schema": schema, "acceptances": [self.entry(accepted_statuses=[])]},
                    {"schema": schema, "acceptances": [
                        self.entry(accepted_statuses=[st.FETCH_FAILURE])]},
                    {"schema": schema, "acceptances": [
                        self.entry(accepted_statuses=[st.ACCESS_CHALLENGED, st.TIMEOUT])]},
                    {"schema": schema, "acceptances": [self.entry(accepted_on="2026-13-01")]},
                    {"schema": schema, "acceptances": [self.entry(decision=" ")]},
                    {"schema": schema, "acceptances": [self.entry(source_slug="NSC site")]},
                    {"schema": schema, "acceptances": [dict(self.entry(), scope="all")]},
                    {"schema": schema, "acceptances": [self.entry(), self.entry()]},
                    {"schema": schema, "acceptances": [self.entry(), "gov_mil"]}):
            with self.subTest(bad=bad):
                accepted, problem = liveness.load_acceptances(self.write(bad))
                self.assertEqual({}, accepted)
                self.assertIsNotNone(problem)
        good = {"schema": schema, "acceptances": [self.entry()]}
        self.assertEqual(["gov_mil"], list(liveness.load_acceptances(self.write(good))[0]))

    # -- classes for a failed latest run --------------------------------------

    def test_each_failed_stage_is_named_from_the_fixed_detail(self):
        cases = (
            ("collection stale: last healthy target 2026-11-29 (latest run 1-1); "
             "expected slot 2026-11-30", "collection"),
            ("collector exited 2 without a ledger (run 1-1)", "collection"),
            ("collection health_fail (result ok) (run 1-1, target 2026-11-30)", "collection"),
            ("Vietnam bridge: private_source_unavailable (run 1-1)", "collection"),
            ("Vietnam bridge: bridge_failed (run 1-1)", "processing"),
            ("Vietnam bridge: held_source (run 1-1)", "processing"),
            ("Vietnam bridge: bridge_result_invalid (run 1-1)", "processing"),
            ("no handoff receipt recorded this run", "publication"),
            ("no Vietnam handoff receipt path configured", "publication"),
            ("vietnam_daily_handoff: receipt_unreadable", "publication"),
            ("vietnam_daily_handoff: mac_invalid", "publication"),
            ("signed handoff not refreshed since 2026-11-08T23:45Z (run 1-1)", "publication"),
            ("signed handoff (run 1-1) carried no report for this family", "publication"),
            ("vietnam_daily_handoff: signed handoff not refreshed since "
             "2026-11-08T23:45Z (run 1-1)", "publication"),
            ("no signed envelope delivered this run", "publication"),
            # 21 November MPS row: the collection verdict set the status.
            ("collection stale: last healthy target 2026-11-19 (latest run 1-1); "
             "expected slot 2026-11-20; Vietnam bridge: bridge_failed (run 2-1)", "collection"),
            ("daily_intake: mac_invalid", None),
            ("held: collection_all_filtered", None),
            (None, None),
        )
        for detail, cls in cases:
            with self.subTest(detail=detail):
                self.assertEqual(cls, liveness.failure_class(detail))
                runs = self.history(HEALTHY_RUN, ("gov_mil", "2026-12-01 15:00:00",
                                                  st.FETCH_FAILURE, 1, detail))
                v = self.assess(runs, acceptance=None)
                self.assertEqual(("UNHEALTHY", cls), (v.state, v.failure_class))

    # -- upstream active, undelivered -----------------------------------------

    VN = liveness.Expectation(manual=True)

    def mps(self, detail):
        """MPS shape: articles stop on 9 Nov, the Daily keeps running healthy."""
        runs = self.history(("gov_mil", "2026-12-01 15:00:00", st.OK_NO_PUBLICATIONS, 0,
                             detail))
        return self.assess(runs, expectation=self.VN, acceptance=None, total=3,
                           last_seen="2026-11-09"), runs

    def test_held_and_screened_items_after_the_last_delivery_are_processing(self):
        v, _ = self.mps("private bridge: 9 held_review, 13 screened_out, 6 duplicate")
        self.assertEqual("UNHEALTHY[processing]", v.label)
        self.assertTrue(v.detail.endswith(
            "; upstream active, undelivered: 9 held_review, 13 screened_out"))

    def test_signed_published_beyond_delivered_without_holds_is_publication(self):
        v, _ = self.mps("private bridge: 59 settled, 6 duplicate, "
                        "4 published not delivered (owner-withheld or deferred)")
        self.assertEqual("UNHEALTHY[publication]", v.label)
        self.assertTrue(v.detail.endswith("; upstream active, 4 published not delivered"))
        v, _ = self.mps("private bridge: 2 held_rights, "
                        "4 published not delivered (owner-withheld or deferred)")
        self.assertEqual("UNHEALTHY[processing]", v.label)
        v, _ = self.mps("private bridge: 2 owner_withheld, 1 published not delivered")
        self.assertEqual("UNHEALTHY[publication]", v.label)
        self.assertTrue(v.detail.endswith("; upstream active, 1 published not delivered"))

    def bridged(self, *parts, last_seen="2026-11-30"):
        """One healthy daily run per part, the last on 1 December, while official
        links keep the source's last delivery fresh."""
        first = date(2026, 12, 2).toordinal() - len(parts)
        runs = self.history(*(
            ("gov_mil", "%s 15:00:00" % date.fromordinal(first + n), st.OK, 0,
             part and "private bridge: 40 settled, %s; official_links: 1 new" % part)
            for n, part in enumerate(parts)))
        return self.assess(runs, expectation=self.VN, acceptance=None, total=3,
                           last_seen=last_seen)

    def test_owner_withheld_items_never_raise_an_alarm(self):
        for part in ("3 owner_withheld", "11 duplicate, 3 owner_withheld"):
            with self.subTest(part=part):
                v = self.bridged(*[part] * 10)
                self.assertEqual("HEALTHY", v.label)
                self.assertIn("3 owner_withheld", v.detail)
        # Nor do they name a class once the source is silent for other reasons.
        v = self.bridged(*["3 owner_withheld"] * 10, last_seen="2026-11-09")
        self.assertEqual("UNHEALTHY", v.label)

    def test_items_that_wait_run_after_run_alarm_behind_fresh_links(self):
        waits = "3 owner_withheld, 1 published not delivered"
        v = self.bridged(waits, waits, waits)
        self.assertEqual("UNHEALTHY[publication]", v.label)
        self.assertIn("finished items undelivered by 3 daily runs in a row, "
                      "since 2026-11-29", v.detail)
        self.assertTrue(v.detail.endswith("; upstream active, 1 published not delivered"))
        # Held items beside them do not rename the stage that is stuck.
        self.assertEqual("UNHEALTHY[publication]",
                         self.bridged(*["2 held_review, 1 published not delivered"] * 3).label)

    def korea(self, *details, last_seen="2026-11-30", total=3):
        """Fresh link metadata; the last run, on 30 November, replays duplicates."""
        first = date(2026, 12, 1).toordinal() - len(details)
        runs = self.history(*(
            ("gov_mil", "%s 15:00:00" % date.fromordinal(first + n),
             st.ADAPTER_ERROR if detail == "bridge: failed" else st.OK_ALL_DUPLICATES,
             int(detail == "bridge: failed"), detail) for n, detail in enumerate(details)))
        return self.assess(runs, expectation=self.VN, acceptance=None, total=total,
                           last_seen=last_seen)

    def test_verified_originals_that_no_release_picks_up_alarm_with_their_number(self):
        waits = "originals_waiting: 5, oldest waiting since 2026-11-20"
        v = self.korea(waits)
        self.assertEqual("UNHEALTHY[publication]", v.label)
        self.assertIn("5 verified originals wait for release, the oldest since "
                      "2026-11-20 (11d ago, limit 7d)", v.detail)
        # A failed run after it releases nothing, so the alarm stays.
        self.assertEqual("UNHEALTHY", self.korea(waits, "bridge: failed").state)

    def test_originals_within_the_limit_or_held_upstream_are_shown_not_alarmed(self):
        v = self.korea("originals_waiting: 2, oldest waiting since 2026-11-24")
        self.assertEqual("HEALTHY", v.label)
        self.assertIn("2 verified originals wait for release", v.detail)
        # A later release passed it over: held there, shown, no alarm by itself.
        v = self.korea("originals_waiting: 1")
        self.assertEqual("HEALTHY", v.label)
        self.assertIn("originals_waiting: 1", v.detail)
        # A run that names none clears the earlier count.
        self.assertEqual("HEALTHY", self.korea(
            "originals_waiting: 5, oldest waiting since 2026-11-20", None).label)

    def test_a_wait_of_one_or_two_runs_or_a_delivery_between_is_ordinary(self):
        waits = "1 published not delivered"
        for parts in ((waits,), (waits, waits), (waits, waits, "11 duplicate"),
                      (waits, waits, None, waits, waits)):
            with self.subTest(parts=parts):
                self.assertEqual("HEALTHY", self.bridged(*parts).label)
        # The older stored form cannot say that anything waits.
        self.assertEqual("HEALTHY", self.bridged(
            *["3 published not delivered (owner-withheld or deferred)"] * 9).label)

    def test_settled_and_duplicate_dispositions_prove_nothing(self):
        """Today's MPS row: a settled bridge is neither silence nor a class."""
        for detail in ("private bridge: 59 settled, 6 duplicate", None,
                       "private bridge: dispositions_invalid",
                       "private bridge: 0 held_review, 59 settled",
                       "private bridge: 9 held_review, 9 held_review"):
            with self.subTest(detail=detail):
                v, runs = self.mps(detail)
                self.assertEqual(("UNHEALTHY", None), (v.state, v.failure_class))
                self.assertEqual(liveness.classify("gov_mil", 3, "2026-11-09", DEC1, 7,
                                                   self.VN, runs=runs)[2], v.detail)

    def test_undelivered_counts_need_a_fresh_healthy_latest_run(self):
        runs = self.history(("gov_mil", "2026-11-20 15:00:00", st.OK_NO_PUBLICATIONS, 0,
                             "private bridge: 9 held_review"))
        v = self.assess(runs, expectation=self.VN, acceptance=None, total=3,
                        last_seen="2026-11-09")
        self.assertEqual(("UNHEALTHY", None), (v.state, v.failure_class))

    # -- verified quiet ---------------------------------------------------------

    QUIET = liveness.Expectation(manual=True, collection=("10:10", 14))
    LISTING = "listing: newest %s, coverage complete (run 7-1, target %s)"

    def quiet(self, detail, last_seen="2026-11-20", status=st.OK_NO_PUBLICATIONS,
              failed=0, expectation=None):
        runs = self.history(("gov_mil", "2026-12-01 15:00:00", status, failed, detail))
        return self.assess(runs, expectation=expectation or self.QUIET, acceptance=None,
                           total=3 if last_seen else 0, last_seen=last_seen)

    def test_listing_evidence_older_than_the_threshold_is_verified_quiet(self):
        v = self.quiet(self.LISTING % ("2026-11-15", "2026-11-30"))
        self.assertEqual(("QUIET_VERIFIED", None), (v.state, v.failure_class))
        self.assertTrue(v.detail.endswith(
            "quiet verified: newest listed 2026-11-15, coverage complete"))

    def test_quiet_is_never_inferred_without_complete_fresh_listing_evidence(self):
        L = self.LISTING
        cases = {
            "newer than delivered": (L % ("2026-11-22", "2026-11-30"), "2026-11-20"),
            "listing within threshold": (L % ("2026-11-28", "2026-11-30"), "2026-11-20"),
            "stale attestation": (L % ("2026-11-15", "2026-11-29"), "2026-11-20"),
            "coverage unproven": ("listing: newest 2026-11-15, coverage partial "
                                  "(run 7-1, target 2026-11-30)", "2026-11-20"),
            "settled bridge only": ("private bridge: 59 settled, 6 duplicate", "2026-11-20"),
            "listing with held items": (L % ("2026-11-15", "2026-11-30")
                                        + "; private bridge: 2 held_review", "2026-11-20"),
            "two listings": ("%s; %s" % (L % ("2026-11-15", "2026-11-30"),
                                         L % ("2026-11-10", "2026-11-30")), "2026-11-20"),
            "nothing delivered": (L % ("2026-11-15", "2026-11-30"), None),
        }
        for name, (detail, seen) in cases.items():
            with self.subTest(case=name):
                v = self.quiet(detail, last_seen=seen)
                # Nothing delivered keeps today's verdict; it is never quiet.
                self.assertEqual("UNHEALTHY" if seen else "HEALTHY", v.state)
        for name, kw in (("failed latest run", dict(status=st.FETCH_FAILURE, failed=True)),
                         ("no collector slot",
                          dict(expectation=liveness.Expectation(manual=True)))):
            with self.subTest(case=name):
                v = self.quiet(L % ("2026-11-15", "2026-11-30"), **kw)
                self.assertEqual("UNHEALTHY", v.state)

    # -- unchanged where the new evidence is absent -----------------------------

    def test_verdicts_without_new_evidence_are_identical_to_classify(self):
        db = run_db(Path(self.tmp.name) / "old.db", (), with_run_tables=False)
        self.assertIsNone(liveness.governed_runs(db))
        for exp in (liveness.UNDECLARED, liveness.Expectation(threshold=21),
                    liveness.Expectation(manual=True), NSC_LIKE):
            for total, seen in ((0, None), (3, "2026-11-30"), (3, "2026-11-09")):
                with self.subTest(exp=exp, seen=seen):
                    state, days, detail = liveness.classify("gov_mil", total, seen, DEC1, 7, exp)
                    self.assertEqual(liveness.Verdict(state, days, detail),
                                     liveness.assess("gov_mil", total, seen, DEC1, 7, exp,
                                                     acceptance=ACCEPTED))

    def test_the_live_corpus_only_gains_labels_and_founder_notices(self):
        if not liveness.DEFAULT_DB.exists():
            self.skipTest("tracked database not present")
        runs = liveness.governed_runs(liveness.DEFAULT_DB)
        expected = liveness.expectations()
        accepted, problem = liveness.load_acceptances()
        self.assertIsNone(problem)
        today = date.today()
        for slug, _name, total, last_seen in liveness.rows(liveness.DEFAULT_DB, today):
            exp = expected.get(slug, liveness.UNDECLARED)
            source_runs = None if runs is None else runs.get(slug, liveness.NO_GOVERNED_RUNS)
            old = liveness.classify(slug, total, last_seen, today, 7, exp, runs=source_runs)
            new = liveness.assess(slug, total, last_seen, today, 7, exp, runs=source_runs,
                                  acceptance=accepted.get(slug))
            with self.subTest(source=slug):
                if (not exp.manual and new.state == "UNHEALTHY" and new.failure_class):
                    # A scraped source in an outage today: its runs say so.
                    self.assertGreaterEqual(max(u[1] for u in source_runs.unread),
                                            liveness.UNREAD_RUNS)
                    self.assertTrue(new.detail.startswith(old[2]))
                elif old[0] != "UNHEALTHY" or not exp.manual:
                    self.assertEqual(liveness.Verdict(*old), new)
                elif new.state in liveness.NOTICE_STATES:
                    self.assertTrue(new.state == "ACCEPTED_ACCESS_GAP"
                                    and slug in accepted)
                else:
                    self.assertEqual(("UNHEALTHY", old[1]), (new.state, new.days))
                    self.assertTrue(new.detail.startswith(old[2]))

    # -- the gate -----------------------------------------------------------------

    def run_main(self, runs, acceptances, expectation, total=0, last_seen=None,
                 today="2026-12-01"):
        import contextlib
        import io
        import os
        import sqlite3
        from unittest import mock
        db = run_db(Path(self.tmp.name) / "cli.db", runs)
        conn = sqlite3.connect(str(db))
        conn.execute("INSERT INTO sources (id, slug, display_name, is_active) "
                     "VALUES (1, 'gov_mil', 'Governed family', 1)")
        for _ in range(total):
            conn.execute("INSERT INTO articles (source_id, scraped_at) VALUES (1, ?)",
                         (last_seen + " 08:00:00",))
        conn.commit()
        conn.close()
        summary = Path(self.tmp.name) / "summary.md"
        argv = ["check_source_liveness.py", "--db", str(db), "--today", today]
        env = {k: v for k, v in os.environ.items()
               if k not in ("GITHUB_STEP_SUMMARY", "GITHUB_ACTIONS")}
        self.names = Path(self.tmp.name) / "names"
        env.update(GITHUB_ACTIONS="true", GITHUB_STEP_SUMMARY=str(summary),
                   UNHEALTHY_SOURCES_FILE=str(self.names))
        out = io.StringIO()
        with mock.patch.object(sys, "argv", argv), \
                mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(liveness, "expectations",
                                  return_value={"gov_mil": expectation}), \
                mock.patch.object(liveness, "load_acceptances", return_value=acceptances), \
                contextlib.redirect_stdout(out):
            code = liveness.main()
        return code, out.getvalue(), summary.read_text(encoding="utf-8")

    def test_the_gate_passes_an_accepted_gap_with_a_notice(self):
        code, out, summary = self.run_main((HEALTHY_RUN, gap("2026-11-30")),
                                           ({"gov_mil": ACCEPTED}, None), NSC_LIKE)
        self.assertEqual(0, code)
        self.assertIn("::notice title=Source access gap accepted by owner decision::"
                      "Governed family:", out)
        self.assertNotIn("::warning", out)
        self.assertIn("ACCEPTED_ACCESS_GAP Governed family", summary)
        self.assertEqual("", self.names.read_text(encoding="utf-8"))

    def test_the_gate_fails_a_stale_gap_and_names_the_class(self):
        code, out, summary = self.run_main((HEALTHY_RUN, gap("2026-11-29")),
                                           ({"gov_mil": ACCEPTED}, None), NSC_LIKE)
        self.assertEqual(1, code)
        self.assertIn("UNHEALTHY[collection] Governed family", out)
        self.assertIn("::warning title=Source liveness (collection failure)::", out)
        self.assertIn("Unhealthy by failure class: collection 1", summary)
        self.assertEqual("Governed family", self.names.read_text(encoding="utf-8"))

    def test_the_gate_names_processing_and_reports_a_broken_acceptance_file(self):
        code, out, summary = self.run_main(
            (("gov_mil", "2026-12-01 15:00:00", st.OK_NO_PUBLICATIONS, 0,
              "private bridge: 9 held_review, 13 screened_out"),),
            ({}, "acceptances malformed; nothing accepted"), self.VN,
            total=3, last_seen="2026-11-09")
        self.assertEqual(1, code)
        self.assertIn("UNHEALTHY[processing] Governed family", out)
        self.assertIn("::warning title=Source liveness (processing failure)::", out)
        self.assertIn("Note: acceptances malformed; nothing accepted", out)
        self.assertIn("Unhealthy by failure class: processing 1", summary)
