"""China-desk summaries attribute territorial terms for disputed features.

Synthetic sentences only. See analysis/attribution.py and
analysis.prompts.build_summary_messages.
"""
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analysis import prompts  # noqa: E402


class SummaryPrompt(unittest.TestCase):
    def setUp(self):
        self.text = prompts.build_summary_messages("T", "B")[0]["content"]

    def test_territorial_terms_must_be_attributed_in_the_same_clause(self):
        self.assertIn("territorial, sovereignty or legality term for a disputed feature", self.text)
        self.assertIn("in the same clause, including in the first sentence", self.text)

    def test_no_unprinted_chinese_characters(self):
        self.assertIn("no Chinese characters that the article below does not print", self.text)

    def test_prompt_version_marks_the_change(self):
        self.assertEqual(prompts.PROMPT_VERSION, "v2")


if __name__ == "__main__":
    unittest.main()
