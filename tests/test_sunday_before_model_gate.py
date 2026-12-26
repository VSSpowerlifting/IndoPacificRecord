"""Actual Sunday workflow rejects an unready corpus before Claude or email."""
from __future__ import annotations

import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.sunday_before_model_gate import BeforeModelRefused, gate, main
from scripts.sunday_corpus_readiness import evaluate
from tests.test_sunday_corpus_readiness import assess, row

SAT = "2026-10-10"
SUN = "2026-10-11"
ROOT = Path(__file__).resolve().parents[1]
READINESS_STEP = "Require Sunday source readiness with verified editorial research"


def invoke(day=SUN, cutoff=SAT):
    return gate(week_ending=SAT, as_of=cutoff, review_local_day=day)


class SundayBeforeModelContracts(unittest.TestCase):
    def test_current_sunday_ready_requires_actual_collected_full_text(self):
        report = assess()
        with patch("scripts.sunday_before_model_gate.inspect",
                   return_value=report) as audit:
            result = invoke()
        audit.assert_called_once()
        self.assertEqual(result["pre_model_scope"],
                         "current_sunday_collection_marker_and_corpus_checked")
        self.assertTrue(result["sunday_collection_verified_for_this_execution"])
        self.assertEqual(result["usable_text_records"], 2)
        self.assertEqual(result["production_desks_with_usable_text"],
                         ["china", "singapore"])
        self.assertFalse(result["model_output_reviewed"])
        self.assertFalse(result["external_research_reviewed"])
        self.assertFalse(result["editor_delivery_authorized"])
        self.assertFalse(result["publication_authorized"])
        self.assertNotIn("Official original text", json.dumps(result))

    def test_stale_or_missing_sunday_marker_is_hard_refusal(self):
        for value in ("", "2026-10-08", "2026-10-10"):
            with self.subTest(marker=value), patch(
                "scripts.sunday_before_model_gate.inspect",
                return_value=assess(marker=value)):
                with self.assertRaisesRegex(
                    BeforeModelRefused, "same_sunday_success_marker"):
                    invoke()

    def test_current_sunday_one_usable_desk_does_not_trigger_model(self):
        incomplete = assess(rows=[
            row(1, "china", "2026-10-08"),
            row(2, "singapore", "2026-10-07", chars=40),
        ])
        with patch("scripts.sunday_before_model_gate.inspect",
                   return_value=incomplete):
            with self.assertRaisesRegex(BeforeModelRefused, "fewer_than_two"):
                invoke()

    def test_one_production_desk_can_pair_with_validated_research_for_draft_only(self):
        limited = assess(rows=[row(1, "china", "2026-10-08")])
        with patch("scripts.sunday_before_model_gate.inspect", return_value=limited):
            with patch("core.brief_editorial_evidence.load_editorial_evidence",
                       return_value=[{"desk": "japan", "id": "JP-W41-07"}]):
                with patch("pathlib.Path.is_file", return_value=True):
                    outcome = gate(
                        week_ending=SAT, as_of=SAT, review_local_day=SUN,
                        research_packet=Path("/tmp/private/2026-10-10.json"))
        self.assertTrue(outcome["research_supported_editorial_draft_only"])
        self.assertEqual(outcome["typed_research_candidates"], 1)
        self.assertEqual(outcome["production_desks_with_usable_text"], ["china"])
        self.assertFalse(outcome["editor_delivery_authorized"])
        self.assertFalse(outcome["publication_authorized"])

    def test_research_never_bypasses_stale_marker_or_missing_production(self):
        for report in (assess(marker="2026-10-10",
                              rows=[row(1, "china", "2026-10-08")]),
                       assess(rows=[])):
            with self.subTest(report=report["unmet_gates"]):
                with patch("scripts.sunday_before_model_gate.inspect",
                           return_value=report):
                    with patch("core.brief_editorial_evidence.load_editorial_evidence",
                               return_value=[{"desk": "japan", "id": "JP-W41-07"}]):
                        with patch("pathlib.Path.is_file", return_value=True):
                            with self.assertRaises(BeforeModelRefused):
                                gate(week_ending=SAT, as_of=SAT, review_local_day=SUN,
                                     research_packet=Path("/tmp/private/2026-10-10.json"))

    def test_research_packet_must_match_reporting_saturday(self):
        limited = assess(rows=[row(1, "china", "2026-10-08")])
        with patch("scripts.sunday_before_model_gate.inspect", return_value=limited):
            for filename in ("2026-10-03.json", "not-a-packet.json"):
                with self.subTest(filename=filename):
                    with self.assertRaisesRegex(BeforeModelRefused, "invalid exact-week"):
                        gate(week_ending=SAT, as_of=SAT, review_local_day=SUN,
                             research_packet=Path("/tmp/private") / filename)

    def test_saturday_provisional_week_refused_before_archive_read(self):
        with patch("scripts.sunday_before_model_gate.inspect") as audit:
            with self.assertRaisesRegex(BeforeModelRefused,
                                        "reporting Saturday has not ended"):
                invoke(day="2026-10-10")
            audit.assert_not_called()

    def test_incomplete_saturday_cutoff_still_refused_on_sunday(self):
        r = assess(as_of="2026-10-09")
        with patch("scripts.sunday_before_model_gate.inspect", return_value=r):
            with self.assertRaisesRegex(BeforeModelRefused,
                                        "reporting_week_not_complete"):
                invoke(cutoff="2026-10-09")

    def test_historical_preview_never_claims_sunday_collection_verified(self):
        old = assess(review_day="2026-10-12", marker="2026-10-12")
        self.assertEqual(old["unmet_gates"],
                         ["same_sunday_success_marker_missing_or_stale"])
        with patch("scripts.sunday_before_model_gate.inspect",
                   return_value=old):
            result = invoke(day="2026-10-12")
        self.assertEqual(result["pre_model_scope"],
                         "historical_snapshot_only_sunday_collection_unattested")
        self.assertFalse(result["sunday_collection_verified_for_this_execution"])
        self.assertEqual(result["usable_text_records"], 2)
        self.assertFalse(result["editor_delivery_authorized"])

    def test_historical_unusable_archive_still_refuses(self):
        old = assess(review_day="2026-10-12", marker="2026-10-12",
                     rows=[row(1, "china", "2026-10-08")])
        with patch("scripts.sunday_before_model_gate.inspect",
                   return_value=old):
            with self.assertRaisesRegex(BeforeModelRefused, "fewer_than_two"):
                invoke(day="2026-10-12")

    def test_source_date_provenance_not_bypassed(self):
        with patch("scripts.sunday_before_model_gate.inspect",
                   side_effect=ValueError("archive/source integrity refused")):
            with self.assertRaisesRegex(ValueError, "integrity refused"):
                invoke()

    def test_metadata_only_cli_and_no_publish_or_send(self):
        with patch("scripts.sunday_before_model_gate.inspect",
                   return_value=assess()):
            with patch("sys.stdout", new_callable=io.StringIO) as stdout:
                result = main([
                    "--week-ending", SAT, "--as-of", SAT,
                    "--review-local-day", SUN,
                ])
        self.assertEqual(result, 0)
        output = json.loads(stdout.getvalue())
        self.assertEqual(output["usable_text_records"], 2)
        self.assertFalse(output["publication_authorized"])
        self.assertNotIn("https://", stdout.getvalue())
        self.assertNotIn("Official original text", stdout.getvalue())

    def run_cli(self, rows, marker=SAT, outputs=True, *, day=SAT, error=None):
        """The CLI as the workflow runs it: exit code, output, summary.

        ``day`` is the review day, and only Saturday's run is provisional.
        ``error`` makes the inspection raise; if it escapes main, it is the code.
        """
        report = evaluate(rows=rows, desks=["china", "singapore"], week_ending=SAT,
                          as_of=SAT, review_day=SAT, marker=marker, provisional=True)
        with tempfile.TemporaryDirectory() as folder:
            output, summary = Path(folder, "out"), Path(folder, "summary")
            args = ["--week-ending", SAT, "--as-of", SAT, "--review-local-day", day]
            if day == SAT:
                args.append("--saturday-provisional")
            if outputs:
                args += ["--github-output", str(output), "--summary", str(summary)]
            with patch("scripts.sunday_before_model_gate.inspect",
                       return_value=report, side_effect=error) as audit, \
                    patch("sys.stdout", new_callable=io.StringIO), \
                    patch("sys.stderr", new_callable=io.StringIO):
                try:
                    code = main(args)
                except SystemExit as exc:
                    code = exc.code
                except Exception as exc:
                    if exc is not error:
                        raise
                    code = exc
            if error is not None:
                audit.assert_called_once()
            return (code, output.read_text() if output.is_file() else "",
                    summary.read_text() if summary.is_file() else "")

    def test_one_usable_desk_on_saturday_ends_quietly_and_says_why(self):
        code, output, summary = self.run_cli(
            [row(1, "china", "2026-10-08"), row(2, "singapore", "2026-10-07", chars=40)])
        self.assertEqual((code, output), (0, "draft=false\n"))
        self.assertIn("No Saturday draft was made for the week ending 2026-10-10", summary)
        self.assertIn("or from one desk and a typed research note from a second.", summary)
        self.assertIn("Only china has usable source text, and this run has no research "
                      "note from another desk.", summary)
        self.assertIn("china 1 of 1, singapore 0 of 1", summary)
        self.assertIn("Records screened as not selected are not counted as usable.", summary)
        self.assertNotIn("Official original text", summary)
        self.assertNotIn("https://", summary)

    def test_screened_out_text_does_not_make_a_second_desk(self):
        code, output, summary = self.run_cli(
            [row(1, "china", "2026-10-08"), row(2, "singapore", "2026-10-07", passed=0)])
        self.assertEqual((code, output), (0, "draft=false\n"))
        self.assertIn("china 1 of 1, singapore 0 of 1", summary)

    def test_two_usable_desks_on_saturday_ask_for_the_draft(self):
        code, output, summary = self.run_cli(
            [row(1, "china", "2026-10-08"), row(2, "singapore", "2026-10-07")])
        self.assertEqual((code, output, summary), (0, "draft=true\n", ""))

    def test_saturday_faults_still_fail(self):
        one = [row(1, "china", "2026-10-08")]
        for label, rows, marker in (
                ("no usable text anywhere",
                 [row(1, "china", "2026-10-08", chars=40)], SAT),
                ("no records at all", [], SAT),
                ("stale marker with one desk", one, "2026-10-09")):
            with self.subTest(label):
                self.assertEqual(self.run_cli(rows, marker=marker), (2, "", ""))
        # Without the workflow's output flag the command refuses as before.
        self.assertEqual(self.run_cli(one, outputs=False), (2, "", ""))

    def test_unreadable_database_or_unexpected_error_never_reads_as_a_quiet_week(self):
        for day in (SAT, SUN):
            for error in (OSError("unreadable"),
                          sqlite3.DatabaseError("file is not a database"),
                          RuntimeError("unexpected")):
                with self.subTest(day=day, error=type(error).__name__):
                    code, output, summary = self.run_cli([], day=day, error=error)
                    # A usage refusal or the error itself: never a success.
                    self.assertIn(code, (2, error))
                    self.assertEqual((output, summary), ("", ""))

    def test_sunday_shortfall_is_still_a_refusal(self):
        with patch("scripts.sunday_before_model_gate.inspect",
                   return_value=assess(rows=[row(1, "china", "2026-10-08")])), \
                patch("sys.stderr", new_callable=io.StringIO), \
                self.assertRaises(SystemExit) as raised:
            main(["--week-ending", SAT, "--as-of", SAT, "--review-local-day", SUN,
                  "--github-output", "/nonexistent/never-written"])
        self.assertEqual(raised.exception.code, 2)

    def test_sunday_and_historical_successes_ask_for_the_draft(self):
        for review_day in ("2026-10-11", "2026-10-14"):
            report = assess(review_day=review_day, marker=review_day)
            with self.subTest(review_day=review_day), tempfile.TemporaryDirectory() as folder:
                output = Path(folder, "out")
                with patch("scripts.sunday_before_model_gate.inspect", return_value=report), \
                        patch("sys.stdout", new_callable=io.StringIO):
                    code = main(["--week-ending", SAT, "--as-of", SAT,
                                 "--review-local-day", review_day,
                                 "--github-output", str(output)])
                self.assertEqual((code, output.read_text()), (0, "draft=true\n"))

    def handoff_steps(self):
        """The draft job's steps in order: (name, its lines without comments)."""
        source = (ROOT / ".github/workflows/sunday_briefs_editorial_handoff.yml").read_text(
            encoding="utf-8")
        job = source[source.index("\n  sunday-editor-handoff:\n"):]
        steps = []
        for block in job.split("\n      - ")[1:]:
            lines = [line for line in block.split("\n")
                     if line.strip() and not line.strip().startswith("#")]
            steps.append((lines[0].removeprefix("name: "), lines[1:]))
        return job, steps

    def test_workflow_skips_every_draft_step_when_there_is_no_draft(self):
        _, steps = self.handoff_steps()
        names = [name for name, _ in steps]
        after = steps[names.index(READINESS_STEP) + 1:]
        # The whole tail of the job: a new step here must decide what a week
        # with no draft means for it. None means the step always runs.
        self.assertEqual(
            [(name, [line.strip() for line in lines if line.startswith("        if:")])
             for name, lines in after],
            [("Create read-only full Saturday-ending week source scaffold",
              ["if: steps.readiness.outputs.draft == 'true'"]),
             ("Compute source liveness for the draft (offline, no model)", []),
             ("Model attempt ${{ needs.weekend-collection.outputs.reservation }}",
              ["if: env.IPR_SATURDAY_PROVISIONAL == 'true' && "
               "steps.readiness.outputs.draft == 'true'"]),
             ("Generate source-cited Sunday manuscript and optionally email Dylan",
              ["if: steps.readiness.outputs.draft == 'true'"])])
        # The one unconditional step reads nothing that a quiet week lacks.
        liveness = "\n".join(after[1][1])
        for absent in ("ipr-sunday-scaffold", "PRIVATE_WEEK_PACKET", "IPR-Briefs-Editorial",
                       "steps."):
            self.assertNotIn(absent, liveness)

    def test_workflow_cannot_swallow_a_gate_refusal(self):
        job, steps = self.handoff_steps()
        self.assertNotIn("continue-on-error", job)
        ready = dict(steps)[READINESS_STEP]
        self.assertIn("        id: readiness", ready)
        self.assertIn("        shell: bash", ready)
        script = [line.strip() for line in ready[ready.index("        run: |") + 1:]]
        # The whole script, so that the gate's exit status is the step's: nothing
        # before the command can override it, and what follows only refuses.
        self.assertEqual(script, [
            "set -euo pipefail",
            'args=(--week-ending "$IPR_SUNDAY_WEEK_END"',
            '--as-of "$IPR_SUNDAY_AS_OF"',
            '--research-packet "$PRIVATE_WEEK_PACKET")',
            'if [[ "$IPR_SATURDAY_PROVISIONAL" == "true" ]]; then',
            'args+=(--saturday-provisional --review-local-day "$IPR_COLLECTION_DAY")',
            "fi",
            'args+=(--github-output "$GITHUB_OUTPUT" --summary "$GITHUB_STEP_SUMMARY")',
            'python -m scripts.sunday_before_model_gate "${args[@]}"',
            "grep -Eqx 'draft=(true|false)' \"$GITHUB_OUTPUT\" || {",
            'echo "::error::HELD readiness gave no draft answer"; exit 2;',
            "}",
        ])

    def test_workflow_gate_precedes_research_and_model(self):
        path = ROOT / ".github/workflows/sunday_briefs_editorial_handoff.yml"
        source = path.read_text(encoding="utf-8")
        preflight = source.index(
            "- name: Require Sunday source readiness with verified editorial research")
        refresh = source.index(
            "- name: Audit current Vietnam MPS shadow state")
        model = source.index(
            "- name: Generate source-cited Sunday manuscript")
        self.assertLess(refresh, preflight)
        self.assertLess(preflight, model)
        section = source[preflight:source.index(
            "- name: Create read-only full Saturday-ending week source scaffold", preflight)]
        self.assertIn("python -m scripts.sunday_before_model_gate", section)
        self.assertIn("--research-packet", section)
        for forbidden in ("ANTHROPIC_API_KEY", "IPR_SMTP_APP_PASSWORD",
                          "upload-artifact", "git push", "send_packet"):
            self.assertNotIn(forbidden, section)


if __name__ == "__main__":
    unittest.main()
