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
import re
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
    #: Founder decision 2 of 7 December 2026 (DECISION_LOG): an eligible MND
    #: press release published only as a PDF may be kept in private custody and
    #: its accurately extracted text may stand as the original text. That is one
    #: source family on one lane, so the allowance is these exact paths, each
    #: for a stated reason, never a directory or a relaxed assertion.
    KOREA_MND_PDF_PATHS = {
        # The private, robots-compliant MND collector: extracts the single
        # '[국방부 보도자료]' PDF of a release that has no HWPX, into private
        # custody only. DAPA keeps the PDF path switched off.
        "scraper/sources/kr_policy_briefing.py",
        # Re-extracts the SHA-pinned archived PDF and compares it byte for
        # byte with the custody text before anything is staged.
        "scripts/audit_korea_source_fidelity.py",
        # Imports the rule identifier only, to bind staged rows to it.
        "scripts/stage_korea_production_candidates.py",
        # Imports the rule identifier only, to check private-reader rows.
        "scripts/private_country_desk_reader.py",
    }
    #: What "reaching the extractor" means: importing the module. A field
    #: called ``pdf_text_rule`` or a function called ``pdf_text_hold`` carries
    #: no PDF body, so the guard matches imports, not the bare substring.
    PDF_IMPORT = re.compile(
        r"processing\.pdf_text|from\s+processing\s+import\s+[^\n]*\bpdf_text\b"
        r"|import_module\([^)]*pdf_text")

    def imports_pdf_text(self, text):
        return bool(self.PDF_IMPORT.search(text))

    def test_the_import_matcher_sees_every_import_form(self):
        for text in ("from processing.pdf_text import extract_korean_pdf_text",
                     "import processing.pdf_text as p",
                     "from processing import pdf_text",
                     "from processing import io, pdf_text",
                     "importlib.import_module('processing.pdf_text')"):
            with self.subTest(text=text):
                self.assertTrue(self.imports_pdf_text(text))
        self.assertFalse(self.imports_pdf_text('row.get("pdf_text_rule")'))

    def test_the_pdf_extractor_reaches_no_unexpected_caller(self):
        for path in self.source_files():
            if path.parent.name == "processing":
                continue
            if path.name in self.PDF_CALLERS_ALLOWED:
                continue
            rel = path.relative_to(REPO_ROOT).as_posix()
            if rel in self.PDF_OFFLINE_REPLAY_ALLOWED | self.KOREA_MND_PDF_PATHS:
                continue
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=rel):
                self.assertFalse(self.imports_pdf_text(text))

    def test_every_korea_mnd_pdf_path_exists_and_is_used(self):
        """A stale allowance would quietly cover whatever later takes the path."""
        for rel in self.KOREA_MND_PDF_PATHS:
            path = REPO_ROOT / rel
            with self.subTest(file=rel):
                self.assertTrue(path.is_file())
                self.assertTrue(self.imports_pdf_text(
                    path.read_text(encoding="utf-8")))

    def test_the_korea_pdf_lane_stays_off_daily_and_model_paths(self):
        """
        The MND PDF lane ends in private custody and the source-pinned original
        text release. Neither the shared Daily nor any path that sends Korean
        text to a model or builds English may load it.
        """
        modules = [Path(rel).stem for rel in self.KOREA_MND_PDF_PATHS]
        guarded = [REPO_ROOT / "pipeline.py",
                   REPO_ROOT / "processing" / "daily_intake.py",
                   REPO_ROOT / ".github" / "workflows" / "daily_update.yml",
                   REPO_ROOT / "scripts" / "draft_korea_english_analysis.py",
                   REPO_ROOT / "scripts" / "send_korea_english_owner_drafts.py",
                   REPO_ROOT / "core" / "korea_corpus_bridge.py",
                   REPO_ROOT / "core" / "korea_english_publication.py"]
        guarded += list((REPO_ROOT / "adapters").rglob("*.py"))
        for path in guarded:
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=str(path.relative_to(REPO_ROOT))):
                self.assertFalse(self.imports_pdf_text(text))
                for module in modules:
                    self.assertNotIn(module, text)

    def test_the_korea_pdf_lane_is_mnd_only(self):
        """DAPA shares the collector code; its PDF path must stay off."""
        dapa = (REPO_ROOT / "scraper" / "sources" /
                "kr_dapa_policy_briefing.py").read_text(encoding="utf-8")
        self.assertFalse(self.imports_pdf_text(dapa))
        from scraper.sources import kr_dapa_policy_briefing as dapa_module
        from scraper.sources import kr_policy_briefing as mnd_module
        self.assertIs(mnd_module.KoreaPolicyAdapter.PDF_ORIGINALS, True)
        self.assertIs(dapa_module.KoreaDapaPolicyAdapter.PDF_ORIGINALS, False)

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
                       if p.name not in self.PDF_CALLERS_ALLOWED
                       and p.relative_to(REPO_ROOT).as_posix()
                       not in self.KOREA_MND_PDF_PATHS]
        for path in production:
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=str(path.relative_to(REPO_ROOT))):
                self.assertFalse(self.imports_pdf_text(text))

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
