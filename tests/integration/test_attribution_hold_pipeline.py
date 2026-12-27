"""A summary held for a territorial claim, through the real pipeline.

Scripted model replies, a disposable database and a disposable site.
"""
import json
import sqlite3
from unittest import mock

from tests.integration.test_pipeline_run import PipelineRunCase, article, scraper_factory
from tests.test_llm_usage_telemetry import (
    CATEGORY_JSON, FakeClient, RELEVANCE_JSON, SUMMARY_JSON, analyzer_for,
    text_response, tool_response, usage,
)

HELD = json.dumps({"summary": "Cutters patrolled the territorial waters of Huangyan Dao."})


class AttributionHoldPipeline(PipelineRunCase):
    def setUp(self):
        super().setUp()
        # The approved dossier cites records this tiny corpus does not hold.
        loader = mock.patch("core.dossiers.load_dossiers", return_value=([], []))
        loader.start()
        self.addCleanup(loader.stop)

    def client(self, summary, categories=CATEGORY_JSON):
        class RoutedClient(FakeClient):
            def create(client, **kwargs):
                client.create_kwargs.append(kwargs)
                if kwargs["max_tokens"] == 1000:
                    reply = summary
                elif len(client.create_kwargs) == 1:
                    reply = RELEVANCE_JSON
                else:
                    reply = categories
                return text_response(reply, usage(100, 20))
        return RoutedClient(streams=[tool_response(
            {"title_en": "Synthetic report", "body_en": "Synthetic body."}, usage(100, 20))])

    def analyze(self, client, *slugs):
        urls = [f"http://www.81.cn/x/{slug}.html" for slug in slugs]
        adapters = {"pla_daily": scraper_factory(
            urls=urls, pages={url: "<html/>" for url in urls},
            parsed={url: article(url) for url in urls})}
        with mock.patch("analysis.analyzer.SUMMARY_MODEL", ""), \
             mock.patch("analysis.analyzer.FALLBACK_MODEL", ""), \
             mock.patch("analysis.analyzer.Analyzer", return_value=analyzer_for(client)), \
             mock.patch.object(self.pipeline, "ANTHROPIC_API_KEY", "synthetic"):
            self.run_pipeline(adapters, no_analysis=False)

    def row(self):
        con = sqlite3.connect(self.db_path)
        try:
            return con.execute(
                "SELECT processing_state, processing_reason, processing_attempts, "
                "analyzed_at, summary_english FROM articles").fetchone()
        finally:
            con.close()

    def test_a_held_summary_pauses_once_and_is_never_bought_again(self):
        client = self.client(HELD)
        self.analyze(client, "held")        # a held-only run is not an outage
        self.assertEqual(self.row(), ("paused", "attribution_held", 1, None, None))
        self.assertFalse(any("territorial waters" in p.read_text(encoding="utf-8")
                             for p in self.out_dir.rglob("*.html")))

        again = self.client(SUMMARY_JSON)
        self.analyze(again, "held")
        self.assertEqual(again.create_kwargs + again.stream_kwargs, [])
        self.assertEqual(self.row(), ("paused", "attribution_held", 1, None, None))

    def test_an_unusable_summary_still_fails_the_run_and_stays_queued(self):
        with self.assertRaises(SystemExit):
            self.analyze(self.client(json.dumps({"summary": ""})), "outage")
        self.assertEqual(self.row()[0:2], ("retriable", "analysis_incomplete"))


    def test_a_hold_does_not_hide_a_failure_in_the_same_run(self):
        """One article is held and the other gets no usable summary: still an outage."""
        replies = iter((HELD, HELD, json.dumps({"summary": ""})))

        class RoutedClient(FakeClient):
            def create(client, **kwargs):
                client.create_kwargs.append(kwargs)
                text = next(replies) if kwargs["max_tokens"] == 1000 else RELEVANCE_JSON
                return text_response(text, usage(100, 20))

        translation = {"title_en": "Synthetic report", "body_en": "Synthetic body."}
        client = RoutedClient(streams=[
            tool_response(translation, usage(100, 20)) for _ in range(2)])
        with self.assertRaises(SystemExit):
            self.analyze(client, "held", "outage")
        con = sqlite3.connect(self.db_path)
        self.addCleanup(con.close)
        self.assertEqual(
            {row[0] for row in con.execute("SELECT processing_reason FROM articles")},
            {"attribution_held", "analysis_incomplete"})


if __name__ == "__main__":
    import unittest
    unittest.main()
