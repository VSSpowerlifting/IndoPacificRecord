"""Public early warning for the private Vietnam collector's pin guard.

Offline: parses source with ``ast`` and never imports the walked modules.
See ``scripts/vietnam_collector_closure.py`` for the failure this prevents.
"""
import ast
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import vietnam_collector_closure as vcc

ROOT = Path(__file__).resolve().parents[1]

PRIVATE_FOLLOW_UP = (
    "The static import closure of the private Vietnam collector changed.\n"
    "{detail}\n"
    "1. Refresh the manifest: python scripts/vietnam_collector_closure.py --write\n"
    "2. For every ADDED path, confirm the private repository's COLLECTOR_PATHS\n"
    "   (scripts/vietnam_public_pin_check.py) or its OTHER_DESK_PATHS exemption\n"
    "   already matches it. If one does not, open the matching private PR and\n"
    "   merge it BEFORE this one; otherwise the private test\n"
    "   test_guard_covers_the_real_collector_import_closure fails and scheduled\n"
    "   Vietnam collection stops. REMOVED paths need no private change.\n"
    "3. Prefer not to widen the closure at all: a function-local import of a\n"
    "   shared hub still counts, because the private guard counts it.")


class CommittedClosureManifest(unittest.TestCase):

    def test_manifest_matches_the_current_collector_closure(self):
        current, recorded = vcc.closure(ROOT), vcc.read_manifest()
        added, removed = sorted(current - recorded), sorted(recorded - current)
        detail = "".join(["\n  added:   " + p for p in added] + ["\n  removed: " + p for p in removed])
        self.assertFalse(added or removed, PRIVATE_FOLLOW_UP.format(detail=detail))

    def test_closure_stays_above_the_private_guards_sanity_floor(self):
        # The private test also asserts len(closure) > 40 so that a broken
        # walk cannot pass vacuously. Shrinking the closure below that floor
        # (further decoupling) needs the private floor lowered first, or the
        # private test fails and Vietnam collection stops just the same.
        size = len(vcc.closure(ROOT))
        self.assertGreater(size, vcc.PRIVATE_MINIMUM_CLOSURE_SIZE,
                           "closure has %d files; the private pin-guard test requires more than %d. "
                           "Lower its floor in a private PR before merging this."
                           % (size, vcc.PRIVATE_MINIMUM_CLOSURE_SIZE))

    def test_manifest_file_is_the_generated_form(self):
        text = vcc.MANIFEST.read_text(encoding="utf-8")
        self.assertEqual(text, vcc.render_manifest(vcc.read_manifest()),
                         "regenerate with: python scripts/vietnam_collector_closure.py --write")

    def test_the_collector_stays_decoupled_from_the_daily_bridge(self):
        # processing/vpcp_policy once imported BridgeError from the bridge,
        # which drags in the shared Analyzer, screening and every desk's
        # processing (121 files instead of 44). The bridge runs separately
        # in the public Daily; the collector must not reach it statically.
        closure = vcc.closure(ROOT)
        for hub in ("core/vietnam_corpus_bridge.py", "core/vietnam_daily_handoff.py",
                    "analysis/analyzer.py", "processing/screening.py",
                    "core/daily_sources.py", "processing/daily_intake.py"):
            with self.subTest(hub=hub):
                self.assertNotIn(hub, closure)
        # The collector's own sources are still walked.
        for path in ("core/shadow_schedule.py", "scraper/sources/vn_ministries.py",
                     "scripts/review_shadow_state.py", "processing/vpcp_policy.py",
                     "core/vietnam_bridge_errors.py"):
            with self.subTest(path=path):
                self.assertIn(path, closure)


class BridgeErrorIdentity(unittest.TestCase):

    def test_bridge_reexports_the_leaf_class(self):
        from core import vietnam_bridge_errors as leaf
        from core import vietnam_corpus_bridge as bridge
        from core import vietnam_daily_handoff as handoff
        self.assertIs(bridge.BridgeError, leaf.BridgeError)
        self.assertTrue(issubclass(handoff.HandoffError, bridge.BridgeError))
        self.assertEqual(bridge.BridgeError.__name__, "BridgeError")

    def test_vpcp_policy_raises_the_bridge_class(self):
        from core import vietnam_corpus_bridge as bridge
        from processing import vpcp_policy
        # Fails on its first, offline precondition: no network is reached.
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "example/public"}), \
                self.assertRaises(bridge.BridgeError) as caught:
            vpcp_policy.reserve_cost("not-this-run", 0.01, {}, document_sha="a" * 64, route="summary:1000")
        self.assertEqual(str(caught.exception), "vpcp_private_spend_context_required")

    def test_leaf_module_imports_nothing(self):
        tree = ast.parse((ROOT / "core/vietnam_bridge_errors.py").read_text(encoding="utf-8"))
        self.assertFalse([n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))])


class ResolutionRuleMatchesThePrivateGuard(unittest.TestCase):
    """The rule must equal the private test's, or this check disagrees with it."""

    def tree(self, files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)
        return root

    def test_function_local_submodule_and_package_imports_count(self):
        root = self.tree({
            "seed.py": "import os\ndef f():\n    from pkg import sub\n",
            "pkg/__init__.py": "",
            "pkg/sub.py": "if False:\n    import deep.mod\n",
            "deep/__init__.py": "",
            "deep/mod.py": "",
            "unreached.py": "",
        })
        self.assertEqual(vcc.closure(root, seeds=("seed.py",)),
                         {"seed.py", "pkg/__init__.py", "pkg/sub.py",
                          "deep/__init__.py", "deep/mod.py"})

    def test_relative_and_missing_imports_are_ignored(self):
        root = self.tree({
            "seed.py": "from . import sibling\nimport absent\n",
            "sibling.py": "",
        })
        self.assertEqual(vcc.closure(root, seeds=("seed.py", "gone.py")), {"seed.py"})


if __name__ == "__main__":
    unittest.main()
