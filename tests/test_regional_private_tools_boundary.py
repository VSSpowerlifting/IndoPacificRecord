"""Regional review tools stay offline: no model calls, mail, network or uploads.

These fragments were checked by grep steps in nine retired pull-request
workflows (6 December 2026). They now run in the full suite with the rest of
the regional tests, so the boundary is enforced on every code change.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN = {
    ("core/regional_reviewed_evidence.py", "scripts/regional_reviewed_evidence.py"): (
        "import anthropic", "Anthropic(", "smtplib", "requests.", "subprocess.",
        "send_email("),
    # The preview legitimately names ANTHROPIC_API_KEY to refuse it.
    ("scripts/regional_sunday_theme_preview.py",): ("smtplib", "send_packet("),
    ("core/regional_theme_selector.py",): (
        "smtplib", "send_email("),
    ("core/regional_typed_human_review_prep.py",
     "scripts/regional_typed_human_review_prep.py"): (
        "ANTHROPIC_API_KEY", "smtplib", "send_packet("),
    ("core/regional_typed_research_holds.py",
     "scripts/regional_typed_research_holds.py"): (
        "ANTHROPIC", "smtplib", "send_packet("),
    ("core/regional_typed_source_use_decision.py",): (
        "smtplib", "ANTHROPIC_API_KEY", "send_packet(", "upload-artifact",
        "urllib.request", "requests.get("),
}


class RegionalPrivateToolsBoundary(unittest.TestCase):
    def test_no_model_mail_network_or_upload_capability(self):
        for paths, fragments in FORBIDDEN.items():
            for rel in paths:
                text = (ROOT / rel).read_text(encoding="utf-8")
                for fragment in fragments:
                    with self.subTest(path=rel, fragment=fragment):
                        self.assertNotIn(fragment, text)


if __name__ == "__main__":
    unittest.main()
