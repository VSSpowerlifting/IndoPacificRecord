"""Korea desk registry truth contract after limited MND production activation."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class KoreaRegistryTruth(unittest.TestCase):
    def test_existing_publishers_use_private_mnd_archive_after_cutover(self):
        workflows = ROOT / ".github/workflows"
        legacy = (workflows / "indonesia_korea_shadow.yml").read_text()
        self.assertNotIn("  schedule:", legacy)
        self.assertNotIn("scripts/shadow_collect_desk.py", legacy)
        # Retired public writer: manual-only, and it must not regain the
        # ability to collect originals or push them to the public shadow branch.
        self.assertIn("workflow_dispatch:", legacy)
        self.assertNotIn("shadow/korea-policy-briefing", legacy)
        self.assertNotIn("git push", legacy)
        self.assertNotIn("git clone", legacy)
        for name in ("korea_verified_official_link_production.yml",
                     "korea_standing_original_text_production.yml"):
            flow = (workflows / name).read_text()
            self.assertNotIn("  workflow_run:", flow)
            self.assertIn("secrets.IPR_KOREA_PRIVATE_READ_TOKEN", flow)
            self.assertIn("archive/korea-policy-briefing", flow)
            self.assertIn("ipr-source-evidence-private.git", flow)
            self.assertNotIn("ref: shadow/korea-policy-briefing", flow)
            # The public checkout persists its own GitHub token in local Git
            # config. Private source requests must run from neutral scratch so
            # only the vault-scoped read token can reach the archive remote.
            private_ops = flow.count('git -C "$RUNNER_TEMP" -c "http.https://github.com/.extraheader=')
            self.assertEqual(private_ops, 2 if "verified_official" in name else 4)
            self.assertNotIn('git -c "http.https://github.com/.extraheader=', flow)

    def test_mnd_content_and_dapa_limits_stated_without_full_desk_promotion(self):
        doc = json.loads((ROOT / "desks/registry.json").read_text(encoding="utf-8"))
        rows = doc["desks"] if type(doc) is dict else doc
        korea = next(x for x in rows if x["slug"] == "korea")
        # Live is set only together with the production manifest; copy changes alone never promote the desk.
        self.assertEqual((korea["status"], korea["manifest"],
                          korea["has_production_records"]),
                         ("live", "desks/korea/manifest.json", True))
        self.assertIn("no human has reviewed", korea["status_explanation"])
        self.assertIn("does not certify comprehensive", korea["status_explanation"])
        public = " ".join([
            korea["scope"], korea["status_explanation"],
            *korea["limits"],
            *[part for pair in korea["research"]["blockers"] for part in pair],
            *[part for pair in korea["research"]["resolved"] for part in pair],
        ])
        for expected in (
            "MND", "DAPA", "Korean", "English", "approved",
            "publisher", "original", "rights", "metadata",
        ):
            self.assertIn(expected.lower(), public.lower())
        for stale in (
            "no archived Korean bodies, production records",
            "The directory reproduces Korean headline, canonical official link and source dates only",
            "without IPR analytical summaries",
            "No IPR translation, full original Korean article body",
            "Public scope is five frozen bibliographic links",
        ):
            self.assertNotIn(stale, public)
        self.assertIn("MND and DAPA official-link metadata", korea["scope"])
        for stale in ("DAPA collection remains research-only", "separate unadmitted issuer",
                      "No DAPA production", "production admission remain unapproved"):
            self.assertNotIn(stale, json.dumps(korea, ensure_ascii=False))
        self.assertIn("HWPX", public)
        self.assertIn("photographs", public)
        self.assertIn("human", public.lower()) if "human" in public.lower() else self.assertIn("editor", public.lower())

    def test_korea_page_rebuild_trigger_is_bounded_to_existing_writer(self):
        flow = (ROOT / ".github/workflows/korea_verified_official_link_production.yml"
                ).read_text(encoding="utf-8")
        self.assertIn("- desks/registry.json", flow)
        self.assertIn("git add -- pla_watch.db output/korea.html", flow)
        self.assertIn("cp ../output/korea.html korea.html", flow)
        self.assertIn("cmp ../output/korea.html korea.html", flow)
        self.assertIn("group: korea-verified-official-link-production", flow)
        self.assertIn("cancel-in-progress: false", flow)
        self.assertNotIn("korea_dapa_single_article_canary.yml", flow)

    def test_the_manual_source_is_healthy_and_judged_after_admission(self):
        """The Korea source stays manual: the Daily never fetches the portal."""
        from core import korea_corpus_bridge as bridge
        from core.collection import status as st
        from core.registry import get_registry
        from scripts import check_source_liveness as liveness

        self.assertEqual(get_registry().healthcheck(bridge.SOURCE_SLUG).status, st.OK)
        self.assertEqual({r.source_slug: r.status for r in get_registry().healthcheck_all()}
                         [bridge.SOURCE_SLUG], st.OK)
        expected = liveness.expectations()[bridge.SOURCE_SLUG]
        self.assertEqual((expected.manual, expected.inert, expected.broken),
                         (True, False, False))


if __name__ == "__main__":
    unittest.main()
