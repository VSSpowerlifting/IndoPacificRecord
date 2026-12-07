"""
Dormancy of the retired document extraction interface.

`processing/extraction.py` (an HTML/PDF extraction wrapper that no collector
ever adopted) was retired on 6 December 2026. What remains is the mechanical
guard that no collector, workflow or adapter enables a source through it, plus
the source-custody boundary scans below, all over the real tree.

No network. No database. No writes.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


class TestThisEnablesNothing(unittest.TestCase):
    """
    Adding an interface is not switching a collector on. Asserted mechanically,
    because "dormant" is a claim that decays the moment someone imports it.
    """

    def source_files(self):
        skip = {"tests", ".git", "output", "preview", ".venv", "__pycache__"}
        for path in REPO_ROOT.rglob("*.py"):
            if any(part in skip for part in path.parts):
                continue
            yield path
        for path in (REPO_ROOT / ".github" / "workflows").glob("*.yml"):
            yield path

    def test_no_collector_workflow_or_adapter_imports_the_interface(self):
        for path in self.source_files():
            if path.name == "extraction.py":
                continue
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=str(path.relative_to(REPO_ROOT))):
                self.assertNotIn("processing.extraction", text)
                self.assertNotIn("from processing import extraction", text)

    #: `processing/pdf_text.py` was written for the Japan Joint Staff releases
    #: and sat dormant until a Japan source could actually be reached. It is now
    #: used by exactly one caller: the Japan **shadow** adapter, which writes to
    #: an isolated state branch and cannot touch production.
    #:
    #: The invariant this guard protects was never "nothing may import it" for
    #: its own sake — it was "importing it must not quietly put PDF bodies into
    #: the production corpus". So the allowance is a named file, not a relaxed
    #: assertion, and the production path below is still checked.
    PDF_CALLERS_ALLOWED = {"jp_mod.py"}
    # Source-specific exact-byte verifier is read-only, manually invoked and
    # writes neither public originals nor production Records. It is not an
    # additional collector or permission to import PDF bodies into Daily.
    PDF_OFFLINE_REPLAY_ALLOWED = {"core/japan_mod_original_replay.py"}

    def test_the_pdf_extractor_reaches_no_unexpected_caller(self):
        for path in self.source_files():
            if path.parent.name == "processing":
                continue
            if path.name in self.PDF_CALLERS_ALLOWED:
                continue
            if path.relative_to(REPO_ROOT).as_posix() in self.PDF_OFFLINE_REPLAY_ALLOWED:
                continue
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=str(path.relative_to(REPO_ROOT))):
                self.assertNotIn("pdf_text", text)

    def test_the_offline_original_replay_is_not_a_production_entrypoint(self):
        module = REPO_ROOT / "core" / "japan_mod_original_replay.py"
        self.assertTrue(module.is_file())
        source = module.read_text(encoding="utf-8")
        self.assertIn("from processing import pdf_text", source)
        for forbidden in ("from pipeline", "import pipeline", "from analysis",
                          "from storage", "requests.get", "urlopen(",
                          "pla_watch.db", "output/"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)
        for path in (REPO_ROOT / "pipeline.py",
                     REPO_ROOT / "processing" / "daily_intake.py",
                     REPO_ROOT / "desks" / "japan" / "manifest.json",
                     REPO_ROOT / ".github" / "workflows" / "daily_update.yml"):
            with self.subTest(path=str(path.relative_to(REPO_ROOT))):
                self.assertNotIn("japan_mod_original_replay",
                                 path.read_text(encoding="utf-8"))

    def test_the_pdf_extractor_stays_off_the_production_collection_path(self):
        """
        The allowance above is for one shadow adapter. Production collection —
        the pipeline, the China adapters and the daily workflow — must still
        never reach it, because a PDF body arriving there would enter the
        tracked corpus and the public counts.
        """
        production = [REPO_ROOT / "pipeline.py",
                      REPO_ROOT / ".github" / "workflows" / "daily_update.yml"]
        production += list((REPO_ROOT / "adapters").rglob("*.py"))
        production += [p for p in (REPO_ROOT / "scraper").rglob("*.py")
                       if p.name not in self.PDF_CALLERS_ALLOWED]
        for path in production:
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=str(path.relative_to(REPO_ROOT))):
                self.assertNotIn("pdf_text", text)

    def test_the_only_allowed_pdf_caller_is_a_shadow_adapter(self):
        """The allowance must not silently come to cover a production file."""
        for name in self.PDF_CALLERS_ALLOWED:
            matches = [p for p in REPO_ROOT.rglob(name)
                       if "__pycache__" not in p.parts]
            self.assertTrue(matches, "allowed caller %s no longer exists" % name)
            for path in matches:
                manifest = REPO_ROOT / "shadow" / "jp_mod" / "manifest.json"
                with self.subTest(file=str(path.relative_to(REPO_ROOT))):
                    self.assertTrue(
                        manifest.is_file(),
                        "the allowed PDF caller must belong to a shadow source")
                    # The production Japan manifest registers a manual source
                    # for governed link admission. It must never name this
                    # adapter, or any adapter: nothing in desks/ may fetch it.
                    production = REPO_ROOT / "desks" / "japan" / "manifest.json"
                    text = production.read_text(encoding="utf-8")
                    self.assertNotIn("scraper.sources.jp_mod", text)
                    self.assertNotIn('"adapter"', text)
                    for src in json.loads(text)["sources"]:
                        self.assertEqual(src["access_method"], "manual")

    def test_the_view_layer_is_not_on_the_collection_path(self):
        """
        `core.viewmodel` and `core.desk_registry` are read-only rendering
        support. If the pipeline or a workflow ever imports one, a rendering
        concern has reached collection.
        """
        collection = [REPO_ROOT / "pipeline.py"]
        collection += list((REPO_ROOT / "scraper").rglob("*.py"))
        collection += list((REPO_ROOT / ".github" / "workflows").glob("*.yml"))
        for path in collection:
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=str(path.relative_to(REPO_ROOT))):
                self.assertNotIn("core.viewmodel", text)
                # No workflow may name the registry at all: not as an import,
                # a `run:` body, an env value or a path filter. (The two
                # named exemptions, a one-time Indonesia link release and the
                # legacy Friday editorial preview, retired on 6 December 2026.)
                self.assertNotIn("core.desk_registry", text)
                self.assertNotIn("desk_registry", text)

    def test_the_desk_registry_cannot_be_discovered_as_a_manifest(self):
        """
        `load_all_desks()` globs `desks/*/manifest.json`. The registry sits one
        level above that glob on purpose: declaring a desk in it must not make
        `sync_desk_config()` write a row into the tracked database.
        """
        from core.manifests import load_all_desks
        self.assertEqual(sorted(load_all_desks()), ["china", "indonesia", "japan", "korea", "philippines", "singapore", "us-indopacific", "vietnam"])
        self.assertTrue((REPO_ROOT / "desks" / "registry.json").is_file())
        self.assertFalse((REPO_ROOT / "desks" / "registry"
                          / "manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
