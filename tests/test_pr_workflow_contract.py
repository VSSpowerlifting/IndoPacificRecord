"""
The pull-request workflow must stay offline, read-only and inert.

`.github/workflows/pr_offline_checks.yml` runs on pull requests, which means it
executes code the repository has not yet reviewed: `pip install` reads the PR's
`requirements.txt`, and the suite is the PR's own test code. What keeps that
safe is entirely a property of the workflow file — its trigger, its permissions,
the absence of any secret, the absence of a persisted checkout credential, and
the order of its steps. Those properties are asserted here so they cannot be
relaxed by accident.

On the trigger, precisely: `pull_request` runs the workflow definition taken
from the PR's merge commit, with the permissions the file declares.
`pull_request_target` instead runs the definition from the BASE branch in the
base repository's context, where a token and secrets can be available. That is
not dangerous in itself; the hazard is the combination of a privileged context
with checking out or executing PR-controlled code. This workflow sidesteps it:
`pull_request`, explicit read-only permissions, no secrets, no persisted
credential.

These tests inspect YAML *structure*, not substrings. A substring test for
`"pull_request"` also matches `pull_request_target`, so the distinction that
matters most is exactly the one a substring cannot draw.

`_parse` is not a YAML parser. It reads the block-subset these workflow files
use — block mappings, block sequences, sequences of mappings, literal and
folded block scalars (`|`, `>`, `|-`, `>-`, `|+`, `>+`), quote-aware trailing
comments, and scalars typed as quoted string, bool or int. It does NOT support
flow collections, anchors, aliases, tags, multiple documents, or multi-line
plain scalars. It fails closed: anything it does not understand, content left
over after the document, or a duplicate mapping key raises `YamlSubsetError`
rather than being silently dropped or overwritten. `TestTheReaderItself` pins
that behaviour, because a reader that quietly returned less would turn every
assertion below vacuously green.

One trap worth naming: in YAML 1.1 an unquoted `on` is the boolean true, so a
real loader returns the key `True` for a workflow's trigger block, not `"on"`.
This reader does no such coercion — it keeps the literal key — and
`test_the_trigger_key_is_read_literally` asserts that, so the tests below can
say `doc["on"]` and mean it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOW_DIR = REPO_ROOT / ".github" / "workflows"
WORKFLOW = WORKFLOW_DIR / "pr_offline_checks.yml"

# Workflows already in the repository, used only to discover which actions and
# versions are established here. Deliberately not a digest and not an
# exhaustive list of what may exist: adding a legitimate workflow is normal
# work and is not this module's business.
ESTABLISHED_WORKFLOWS = (
    "daily_update.yml",
    "publish_site.yml",
)

# Commands whose presence would mean this job is no longer offline and inert.
# Matched against the text of every `run:` body and every `uses:` value.
FORBIDDEN_COMMANDS = {
    "collection pipeline": r"\bpipeline\.py\b",
    "database migration": r"\bmigrations\.cli\b|\bmigrations/cli\b",
    "database reconciliation": r"\breconcile_db\.py\b",
    "source liveness / collection": r"\bcheck_source_liveness\.py\b",
    "site generation": r"\bsite/generator\.py\b|\bgenerate_pla_watch\b|\brerender_pla_watch\b",
    "scraping backfill": r"\bbackfill_\w+\.py\b",
    # `playwright install` was listed here while this job installed no browser.
    # It is now the step that makes the browser-backed classes run at all, so a
    # blanket ban would forbid the fix. The narrower property — that the install
    # happens exactly once, as its own governed step — is asserted by
    # TestBrowserBackedTestsActuallyRun below.
    "git commit": r"\bgit\s+commit\b",
    "git push": r"\bgit\s+push\b",
    "git tag": r"\bgit\s+tag\b",
    "gh CLI": r"(^|[^\w-])gh\s+(pr|api|release|workflow|auth)\b",
    "secret reference": r"secrets\.",
    "pages deployment": r"actions-gh-pages",
}


# ── a block-YAML subset reader (stdlib only, fails closed) ─────────────────

class YamlSubsetError(ValueError):
    """The input used a construct this reader does not implement."""


def _strip_comment(line: str) -> str:
    """Remove a trailing `#` comment, respecting quotes."""
    out, quote = [], None
    for ch in line:
        if quote:
            out.append(ch)
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            out.append(ch)
        elif ch == "#":
            break
        else:
            out.append(ch)
    return "".join(out).rstrip()


def _scalar(text: str):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    if text in ("true", "True"):
        return True
    if text in ("false", "False"):
        return False
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    return text


def _parse(text: str):
    lines = text.split("\n")

    def indent_of(i: int) -> int:
        return len(lines[i]) - len(lines[i].lstrip(" "))

    def skip_blank(i: int) -> int:
        while i < len(lines):
            stripped = lines[i].strip()
            if stripped == "" or stripped.startswith("#"):
                i += 1
            else:
                return i
        return i

    def block_scalar(i: int, parent_indent: int):
        """Literal/folded block: every deeper line, verbatim and dedented."""
        body = []
        while i < len(lines):
            if lines[i].strip() == "":
                body.append("")
                i += 1
                continue
            if indent_of(i) <= parent_indent:
                break
            body.append(lines[i])
            i += 1
        while body and body[-1] == "":
            body.pop()
        widths = [len(b) - len(b.lstrip(" ")) for b in body if b.strip()]
        base = min(widths) if widths else 0
        return "\n".join(b[base:] if b.strip() else "" for b in body), i

    def parse_node(i: int, minimum: int):
        i = skip_blank(i)
        if i >= len(lines) or indent_of(i) < minimum:
            return None, i
        if lines[i].lstrip().startswith("- "):
            return parse_seq(i, indent_of(i))
        return parse_map(i, indent_of(i))

    def parse_pair(i: int, indent: int):
        """One `key: …` at `indent`. Returns (key, value, next_index)."""
        body = _strip_comment(lines[i]).strip()
        if ":" not in body:
            raise YamlSubsetError("not a mapping entry: %r" % lines[i])
        key, _, rest = body.partition(":")
        key, rest = key.strip().strip("\"'"), rest.strip()
        i += 1
        if rest in ("|", ">", "|-", ">-", "|+", ">+"):
            value, i = block_scalar(i, indent)
        elif rest == "":
            value, i = parse_node(i, indent + 1)
        else:
            value = _scalar(rest)
        return key, value, i

    def parse_map(i: int, indent: int):
        result = {}
        while True:
            i = skip_blank(i)
            if i >= len(lines) or indent_of(i) != indent:
                break
            if _strip_comment(lines[i]).strip().startswith("- "):
                break
            key, value, i = parse_pair(i, indent)
            if key in result:
                # Silently keeping the last wins is how a guard stops guarding:
                # a second `permissions:` would quietly replace the first.
                raise YamlSubsetError("duplicate mapping key: %r" % key)
            result[key] = value
        return result, i

    def parse_seq(i: int, indent: int):
        items = []
        while True:
            i = skip_blank(i)
            if i >= len(lines) or indent_of(i) != indent:
                break
            body = _strip_comment(lines[i]).strip()
            if not body.startswith("- "):
                break
            inner = body[2:].strip()
            item_indent = indent + 2
            if ":" in inner and inner[0] not in "\"'":
                # A mapping whose first key sits on the dash line.
                lines[i] = " " * item_indent + inner
                key, value, i = parse_pair(i, item_indent)
                entry = {key: value}
                rest, i = parse_map(i, item_indent)
                clash = set(rest) & set(entry)
                if clash:
                    raise YamlSubsetError(
                        "duplicate mapping key: %r" % sorted(clash)[0])
                entry.update(rest)
                items.append(entry)
            else:
                items.append(_scalar(inner))
                i += 1
        return items, i

    doc, end = parse_map(skip_blank(0), 0)
    end = skip_blank(end)
    if end < len(lines):
        # Anything still here was not consumed — trailing garbage, a top-level
        # sequence, an unexpected indent. Returning `doc` anyway would mean
        # asserting against a document that is not the file.
        raise YamlSubsetError(
            "unconsumed content at line %d: %r" % (end + 1, lines[end]))
    return doc


def load_workflow() -> dict:
    return _parse(WORKFLOW.read_text(encoding="utf-8"))


def steps_of(doc: dict) -> list:
    return doc["jobs"]["offline-checks"]["steps"]


def run_bodies(doc: dict):
    """Every `run:` script in the workflow."""
    return [s["run"] for job in doc["jobs"].values()
            for s in job["steps"] if "run" in s]


def uses_values(doc: dict):
    return [s["uses"] for job in doc["jobs"].values()
            for s in job["steps"] if "uses" in s]


def index_of(doc: dict, predicate) -> int:
    for n, step in enumerate(steps_of(doc)):
        if predicate(step):
            return n
    raise AssertionError("no step matched")


class TestTheReaderItself(unittest.TestCase):
    """If the reader degrades, every assertion below turns vacuously green."""

    def test_the_workflow_file_exists(self):
        self.assertTrue(WORKFLOW.is_file(), "%s is missing" % WORKFLOW)

    def test_it_reads_this_file_correctly(self):
        doc = load_workflow()
        self.assertIsInstance(doc, dict)
        self.assertEqual(doc["name"], "PR offline checks")
        job = doc["jobs"]["offline-checks"]
        # Pinned runner image; ubuntu-latest moves without notice.
        self.assertEqual(job["runs-on"], "ubuntu-24.04")
        self.assertIsInstance(job["steps"], list)
        self.assertGreaterEqual(len(job["steps"]), 5)
        for step in job["steps"]:
            self.assertIsInstance(step, dict)
            self.assertIn("name", step)

    def test_the_trigger_key_is_read_literally(self):
        """
        YAML 1.1 makes an unquoted `on` the boolean true. A loader that did
        that would key this document by True, and `doc["on"]` would raise.
        Pin the behaviour rather than depend on it silently.
        """
        doc = load_workflow()
        self.assertIn("on", doc, "the trigger block must be keyed by the "
                                 "string 'on', not coerced to a boolean")
        self.assertNotIn(True, doc)

    def test_it_rejects_a_line_it_cannot_read(self):
        with self.assertRaises(YamlSubsetError):
            _parse("jobs:\n  build:\n    steps:\n      - just-a-scalar: x\n"
                   "        and then a line with no colon\n")

    def test_it_rejects_trailing_indented_garbage(self):
        """Unconsumed content must raise, not be dropped on the floor."""
        with self.assertRaises(YamlSubsetError) as ctx:
            _parse("name: fine\npermissions:\n  contents: read\n"
                   "    stray: deeper-than-anything\n")
        self.assertIn("unconsumed", str(ctx.exception))

    def test_it_rejects_a_trailing_top_level_sequence(self):
        with self.assertRaises(YamlSubsetError) as ctx:
            _parse("name: fine\n- unexpected\n- sequence\n")
        self.assertIn("unconsumed", str(ctx.exception))

    def test_it_rejects_a_duplicate_mapping_key(self):
        """
        Last-wins would let a second `permissions:` block silently replace a
        read-only one, and every permission assertion would still pass.
        """
        with self.assertRaises(YamlSubsetError) as ctx:
            _parse("permissions:\n  contents: read\n"
                   "permissions:\n  contents: write\n")
        self.assertIn("duplicate", str(ctx.exception))

    def test_it_rejects_a_duplicate_key_inside_a_sequence_item(self):
        with self.assertRaises(YamlSubsetError) as ctx:
            _parse("steps:\n  - name: a\n    run: one\n    run: two\n")
        self.assertIn("duplicate", str(ctx.exception))


class TestNothingUnexpectedIsDeclared(unittest.TestCase):
    """
    Fail-closed parsing only rejects what it cannot READ. A key that lands at a
    valid indent is valid YAML and gets absorbed silently — a real loader does
    the same. So the shape of the document has to be asserted separately, or an
    appended `container:`, `services:`, or `continue-on-error:` would simply
    become part of the job.
    """

    TOP_LEVEL = {"name", "on", "permissions", "concurrency", "jobs"}
    JOB = {"if", "runs-on", "timeout-minutes", "steps"}
    STEP = {"name", "id", "uses", "with", "run", "if"}

    def test_the_document_declares_only_the_expected_top_level_keys(self):
        self.assertEqual(set(load_workflow()), self.TOP_LEVEL)

    def test_the_job_declares_only_the_expected_keys(self):
        doc = load_workflow()
        self.assertEqual(set(doc["jobs"]), {"offline-checks"})
        self.assertEqual(set(doc["jobs"]["offline-checks"]), self.JOB)

    def test_no_step_declares_an_unexpected_key(self):
        """
        `continue-on-error: true` is the one that matters: on the protection
        step it would turn a detected modification into a green run.
        """
        for step in steps_of(load_workflow()):
            with self.subTest(step=step["name"]):
                allowed = self.STEP | ({"working-directory"}
                                      if step["name"] == "Validate rendered output" else set())
                unexpected = set(step) - allowed
                self.assertEqual(unexpected, set(),
                                 "unexpected step key(s): %s" % sorted(unexpected))

    def test_no_step_is_allowed_to_fail_silently(self):
        raw = WORKFLOW.read_text(encoding="utf-8")
        self.assertNotIn("continue-on-error", raw)


class TestTrigger(unittest.TestCase):

    def test_it_triggers_on_pull_requests_to_main_and_nothing_else(self):
        """
        Exact equality, not membership: `["main", "develop"]` also contains
        "main", and would silently widen the job to a branch nobody reviewed
        this workflow against.
        """
        triggers = load_workflow()["on"]
        self.assertIn("pull_request", triggers)
        self.assertEqual(triggers["pull_request"]["branches"], ["main"])

    def test_it_covers_exactly_the_activity_types_that_change_the_diff(self):
        """
        Sorted equality rather than membership: it catches an added type (a
        `closed` event runs the job on merge, for nothing) and a duplicated
        one, without pinning the order in which they happen to be written.
        """
        types = load_workflow()["on"]["pull_request"]["types"]
        self.assertEqual(
            sorted(types),
            sorted(["opened", "synchronize", "reopened", "ready_for_review"]))

    def test_only_pr_review_and_trusted_main_push_can_trigger(self):
        """
        `pull_request_target` would run the base branch's workflow definition
        in the base repository's context, where a token and secrets can be
        available. The sole additional trigger qualifies reviewed main with
        the same read-only, secret-free job and no production operations.
        """
        triggers = load_workflow()["on"]
        self.assertEqual(set(triggers), {"pull_request", "push"})
        self.assertEqual(triggers["push"], {"branches": ["main"]})
        for forbidden in ("schedule", "workflow_dispatch",
                          "pull_request_target", "workflow_run",
                          "repository_dispatch", "release"):
            self.assertNotIn(forbidden, triggers)


class TestDraftScheduling(unittest.TestCase):
    """Drafts skip before runner allocation; ready events retain the full gate."""

    def test_draft_guard_is_at_job_level(self):
        self.assertEqual(
            load_workflow()["jobs"]["offline-checks"]["if"],
            "${{ github.event_name == 'push' || github.event.pull_request.draft == false }}")

    def scheduled(self, action, draft):
        doc = load_workflow()
        # Evaluate the pinned, single boolean comparison, not a second copy
        # of the scheduling policy. GitHub supplies draft as a JSON boolean.
        expression = doc["jobs"]["offline-checks"]["if"]
        self.assertEqual(expression, "${{ github.event_name == 'push' || github.event.pull_request.draft == false }}")
        # These are PR events; only the PR clause applies. The separate main
        # push clause is exercised by the trigger and qualification contracts.
        comparison = expression.split(" || ")[1].removesuffix(" }}")
        expected = comparison.split(" == ")[1]
        return (action in doc["on"]["pull_request"]["types"]
                and str(draft).lower() == expected)

    def test_all_draft_events_skip_the_runner(self):
        for action in ("opened", "synchronize", "reopened"):
            with self.subTest(action=action):
                self.assertFalse(self.scheduled(action, True))

    def test_all_non_draft_events_run_the_gate(self):
        for action in ("opened", "ready_for_review", "reopened", "synchronize"):
            with self.subTest(action=action):
                self.assertTrue(self.scheduled(action, False))

    def test_skipped_draft_then_ready_without_a_push_then_every_push(self):
        events = [("opened", True), ("synchronize", True),
                  ("ready_for_review", False), ("synchronize", False),
                  ("synchronize", False)]
        self.assertEqual([self.scheduled(*event) for event in events],
                         [False, False, True, True, True])

    def test_returning_to_draft_skips_until_ready_again(self):
        self.assertFalse(self.scheduled("synchronize", True))
        self.assertTrue(self.scheduled("ready_for_review", False))

    def test_risk_classification_keeps_full_suite_and_validator_bound(self):
        steps = {s["name"]: s for s in steps_of(load_workflow())}
        self.assertEqual(steps["Run offline test suite"]["if"],
                         "${{ steps.scope.outputs.mode == 'full' }}")
        self.assertEqual(steps["Run focused timeline presentation contracts"]["if"],
                         "${{ steps.scope.outputs.mode == 'focused' }}")
        self.assertEqual(steps["Run editorial Brief contracts"]["if"],
                         "${{ steps.scope.outputs.mode == 'editorial' }}")
        self.assertEqual(steps["Render isolated output for validation"]["if"],
                         steps["Validate rendered output"]["if"])
        self.assertEqual(steps["Validate rendered output"]["if"],
                         "${{ steps.scope.outputs.mode == 'full' || steps.scope.outputs.mode == 'focused' || steps.scope.outputs.mode == 'editorial' }}")
        self.assertEqual(steps["Install Chromium for the browser-backed tests"]["if"],
                         "${{ steps.scope.outputs.browser == 'true' }}")
        self.assertEqual(steps["Verify Chromium launches"]["if"],
                         "${{ steps.scope.outputs.browser == 'true' }}")
        self.assertEqual(steps["Replay all frozen pilot sources and independent review excerpts"]["if"],
                         "${{ steps.scope.outputs.source_replay == 'true' }}")


class TestChangeRiskScope(unittest.TestCase):
    def test_pr_diff_classifier_fails_closed_and_uses_base_parent(self):
        steps = steps_of(load_workflow())
        checkout = next(s for s in steps if s.get("uses", "").startswith("actions/checkout"))
        self.assertEqual(checkout["with"]["fetch-depth"], 2)
        scope = next(s for s in steps if s.get("id") == "scope")
        self.assertIn("scripts/pr_ci_scope.py", scope["run"])
        self.assertIn("--base HEAD^1 --head HEAD", scope["run"])
        self.assertIn("--github-output", scope["run"])

    def test_docs_cannot_silently_bypass_database_preservation(self):
        steps = {s["name"]: s for s in steps_of(load_workflow())}
        self.assertNotIn("if", steps["Open the database and record its baseline"])
        self.assertEqual(steps["Assert the tracked database and output are unchanged"]["if"],
                         "${{ !cancelled() && steps.baseline.outcome == 'success' }}")
        self.assertEqual(steps["Install dependencies"]["if"],
                         "${{ steps.scope.outputs.mode == 'full' || steps.scope.outputs.mode == 'focused' || steps.scope.outputs.mode == 'editorial' }}")


class TestPermissions(unittest.TestCase):

    def test_the_token_is_read_only(self):
        self.assertEqual(load_workflow()["permissions"], {"contents": "read"})

    def test_no_job_widens_its_own_permissions(self):
        for name, job in load_workflow()["jobs"].items():
            with self.subTest(job=name):
                self.assertNotIn("permissions", job,
                                 "a job-level permissions block would "
                                 "override the read-only default")

    def test_no_step_carries_an_environment_secret(self):
        doc = load_workflow()
        for job in doc["jobs"].values():
            for step in job["steps"]:
                self.assertNotIn("env", step,
                                 "steps here need no environment; an env "
                                 "block is how a secret would arrive")
            self.assertNotIn("env", job)
        self.assertNotIn("env", doc)

    def test_checkout_does_not_persist_credentials(self):
        """
        The default writes the job token into .git/config, where this PR's own
        test code could read it. Nothing here needs git auth.
        """
        doc = load_workflow()
        checkouts = [s for s in steps_of(doc)
                     if s.get("uses", "").startswith("actions/checkout")]
        self.assertEqual(len(checkouts), 1)
        self.assertIs(checkouts[0]["with"]["persist-credentials"], False)

    def test_checkout_does_not_pin_a_writable_ref(self):
        """
        `ref: main` would check out the base branch instead of the PR, so the
        job would validate something the reviewer is not looking at.
        """
        for step in steps_of(load_workflow()):
            if step.get("uses", "").startswith("actions/checkout"):
                self.assertNotIn("ref", step.get("with") or {})


class TestItRunsTheRealChecks(unittest.TestCase):
    """The commands must be the repository's own, not weakened variants."""

    OFFLINE_SUITE = "python -m scripts.parallel_unittest -s tests -t . -v"
    EDITORIAL_LANE = "python -m scripts.parallel_unittest -s tests -t . -v --editorial"
    VALIDATOR = "python scripts/validate_output.py"

    def test_it_runs_the_full_offline_suite(self):
        self.assertIn(self.OFFLINE_SUITE, run_bodies(load_workflow()))

    def test_it_runs_the_production_validator(self):
        self.assertIn(self.VALIDATOR, run_bodies(load_workflow()))

    def test_validation_renders_the_exact_merge_in_an_isolated_repo_layout(self):
        steps = {s.get("name"): s for s in steps_of(load_workflow())}
        render = steps["Render isolated output for validation"]
        validator = steps["Validate rendered output"]
        self.assertEqual(render["if"], validator["if"])
        self.assertIn('${RUNNER_TEMP}/ipr-pr-validation.', render["run"])
        self.assertIn('git archive HEAD | tar -x -C "$candidate"', render["run"])
        self.assertIn('python "$candidate/site/render.py" --site-origin https://indopacificrecord.org',
                      render["run"])
        self.assertNotIn("--out", render["run"])
        self.assertEqual(validator["working-directory"],
                         "${{ steps.validation_tree.outputs.root }}")
        self.assertEqual(validator["run"], self.VALIDATOR)

    def test_those_are_the_commands_the_daily_run_uses(self):
        """
        Cross-check against the production workflow, so renaming the suite or
        the validator in one place and not the other is caught here rather
        than by a green PR check that ran nothing.
        """
        daily = (WORKFLOW_DIR / "daily_update.yml").read_text(encoding="utf-8")
        self.assertIn("run: %s" % self.OFFLINE_SUITE, daily)
        self.assertIn("run: %s" % self.VALIDATOR, daily)

    def test_the_suite_is_not_narrowed_to_a_subset(self):
        # A focused preflight imports unittest and prints "discovered";
        # neither string makes that step the mandatory full test suite.
        bodies = run_bodies(load_workflow())
        self.assertEqual(
            bodies.count(self.OFFLINE_SUITE), 1,
            "the exact mandatory full-suite command must appear once",
        )
        direct_suites = [
            body for body in bodies
            if re.search(r"\bpython(?:3)?\s+-m\s+(?:unittest|scripts\.parallel_unittest)\b", body)
        ]
        self.assertEqual(
            sorted(direct_suites), sorted([self.OFFLINE_SUITE, self.EDITORIAL_LANE]),
            "only the full suite and the mode-gated editorial lane may run directly",
        )
        steps = {s["name"]: s for s in steps_of(load_workflow())}
        self.assertEqual(steps["Run offline test suite"]["run"], self.OFFLINE_SUITE)
        self.assertEqual(steps["Run editorial Brief contracts"]["run"], self.EDITORIAL_LANE)

    def test_the_validator_is_not_given_a_softening_flag(self):
        for body in run_bodies(load_workflow()):
            if "validate_output.py" in body:
                self.assertEqual(body.strip(), self.VALIDATOR)

    def test_it_uses_the_governed_python_and_install_convention(self):
        doc = load_workflow()
        setup = [s for s in steps_of(doc)
                 if s.get("uses", "").startswith("actions/setup-python")]
        self.assertEqual(len(setup), 1)
        self.assertEqual(str(setup[0]["with"]["python-version"]), "3.13")
        self.assertIn("pip install -r requirements.txt", run_bodies(doc))

    def test_it_uses_only_first_party_actions_already_in_use(self):
        established = set()
        for name in ESTABLISHED_WORKFLOWS:
            path = WORKFLOW_DIR / name
            if path.is_file():
                established.update(re.findall(
                    r"uses:\s*(\S+)", path.read_text(encoding="utf-8")))
        for used in uses_values(load_workflow()):
            with self.subTest(action=used):
                self.assertTrue(used.startswith("actions/"),
                                "third-party action introduced: %s" % used)
                self.assertIn(used, established,
                              "action/version not already used by this "
                              "repository: %s" % used)


class TestItIsInert(unittest.TestCase):

    def test_no_step_runs_a_forbidden_command(self):
        doc = load_workflow()
        text = "\n".join(run_bodies(doc) + uses_values(doc))
        for label, pattern in FORBIDDEN_COMMANDS.items():
            with self.subTest(command=label):
                hit = re.search(pattern, text, re.MULTILINE)
                self.assertIsNone(
                    hit, "the PR workflow must not %s (matched %r)"
                         % (label, hit.group(0) if hit else ""))

    def test_the_whole_file_is_free_of_secret_interpolation(self):
        raw = WORKFLOW.read_text(encoding="utf-8")
        self.assertNotIn("secrets.", raw)
        self.assertNotIn("GITHUB_TOKEN", raw)

    def test_it_declares_a_timeout(self):
        job = load_workflow()["jobs"]["offline-checks"]
        self.assertIsInstance(job["timeout-minutes"], int)
        self.assertLessEqual(job["timeout-minutes"], 45)

    CONCURRENCY_GROUP = "pr-offline-checks-${{ github.event.pull_request.number || github.sha }}"

    def test_superseded_runs_are_cancelled_per_pull_request(self):
        """
        Exact equality, because a group that merely mentions "pull_request" can
        still be one static string shared by every PR — for example
        `pr-offline-checks-pull_request`. With `cancel-in-progress: true` that
        would make each new PR cancel the checks of every other open PR.
        """
        concurrency = load_workflow()["concurrency"]
        self.assertIs(concurrency["cancel-in-progress"], True)
        self.assertEqual(concurrency["group"], self.CONCURRENCY_GROUP)


class TestStepOrder(unittest.TestCase):
    """
    Ordering is a safety property here, not a style preference: the baseline
    must predate the first execution of anything the pull request controls.
    """

    def setUp(self):
        self.doc = load_workflow()
        self.baseline = index_of(self.doc, lambda s: s.get("id") == "baseline")
        self.install = index_of(
            self.doc, lambda s: "pip install" in s.get("run", ""))
        # A fast pre-browser subset also imports unittest. This position
        # must identify the exact mandatory *full* suite, not its preflight.
        self.suite = index_of(
            self.doc,
            lambda s: s.get("run", "").strip()
            == TestItRunsTheRealChecks.OFFLINE_SUITE)
        self.validator = index_of(
            self.doc, lambda s: "validate_output.py" in s.get("run", ""))
        self.guard = index_of(
            self.doc,
            lambda s: "git diff --quiet -- corpus/" in s.get("run", ""))

    def test_the_baseline_is_recorded_before_dependencies_are_installed(self):
        """
        `requirements.txt` comes from the pull request, so `pip install` is the
        first point at which PR-controlled code runs. A baseline taken after it
        would measure a state the PR could already have changed.
        """
        self.assertLess(self.baseline, self.install,
                        [s["name"] for s in steps_of(self.doc)])

    def test_dependencies_are_installed_before_the_suite_and_validator(self):
        self.assertLess(self.install, self.suite)
        self.assertLess(self.install, self.validator)

    def test_the_protection_step_runs_after_the_checks(self):
        self.assertLess(self.suite, self.guard)
        self.assertLess(self.validator, self.guard)

    def test_the_protection_step_is_last(self):
        self.assertEqual(self.guard, len(steps_of(self.doc)) - 1)


class TestBrowserBackedTestsActuallyRun(unittest.TestCase):
    """
    The gap this closes: `requirements.txt` carries the playwright PACKAGE, so
    the import in the fixtures always succeeded, but `pip install` fetches no
    browser. `chromium.launch()` then failed and the fixtures turned that into
    `SkipTest` — a class-level skip, which unittest counts as one entry and
    whose test methods are never even reported. Thirteen browser-backed classes
    left the run that way while the check stayed green (PR #51: `Ran 2045 tests
    … OK (skipped=14)`); the daily run, which installs the browser, reported
    `Ran 2091 tests … OK (skipped=1)` over the same tree.

    Deliberately NOT asserted here: a total test count. Suites grow, and a
    pinned 2091 would fail on the next honest test added. The durable contract
    is that the browser is installed, proved to launch, and that both happen
    before the suite — after which the fixtures have nothing to skip past.
    """

    INSTALL = re.compile(r"\bplaywright\s+install\s+chromium\b")

    def setUp(self):
        self.doc = load_workflow()
        self.bodies = run_bodies(self.doc)

    def install_body(self) -> str:
        matched = [b for b in self.bodies if self.INSTALL.search(b)]
        self.assertEqual(len(matched), 1,
                         "expected exactly one chromium install step, found %d"
                         % len(matched))
        return matched[0]

    def smoke_body(self) -> str:
        matched = [b for b in self.bodies if "chromium.launch()" in b]
        self.assertEqual(len(matched), 1,
                         "expected exactly one chromium launch smoke check, "
                         "found %d" % len(matched))
        return matched[0]

    # ── the browser is there ──────────────────────────────────────────────
    def test_it_installs_chromium(self):
        self.install_body()

    def test_pr_browser_install_avoids_package_mirror_without_skipping_launch(self):
        """
        The PR job runs on ubuntu-24.04. The November 11 apt mirror DNS
        outage blocked testing before it started. Download Chromium without
        invoking apt, but require the separate actual launch check below so
        missing system libraries still fail the PR rather than skip tests.
        """
        self.assertEqual(self.install_body().strip(), "playwright install chromium")
        self.assertNotIn("--with-deps", self.install_body())
        self.assertIn("chromium.launch()", self.smoke_body())

    def test_daily_installs_the_same_chromium_and_launches_it(self):
        """
        Qualification reuse compares a declared environment identity, so
        Daily installs Chromium with the identical command (no apt mirror,
        no extra native packages) and carries the same fail-closed launch
        check before migrations, collection or spending.
        """
        daily = (WORKFLOW_DIR / "daily_update.yml").read_text(encoding="utf-8")
        steps = {s["name"]: s for s in _parse(daily)["jobs"]["update"]["steps"]}
        for step in steps.values():
            self.assertNotIn("--with-deps", step.get("run", ""))
        self.assertEqual(steps["Install Playwright browser"]["run"].strip(),
                         self.install_body().strip())
        self.assertEqual(steps["Verify Chromium launches"]["run"].strip(),
                         self.smoke_body().strip())

    # ── and it actually starts ────────────────────────────────────────────
    def test_the_smoke_check_launches_a_browser(self):
        """
        A path test would pass on a half-extracted download, a missing libnss3,
        or a blocked sandbox — every one of which is a browser that will not
        start, and so a silent skip. Only a launch distinguishes them.
        """
        body = self.smoke_body()
        self.assertIn("sync_playwright", body)
        self.assertIn("chromium.launch()", body)

    def test_the_smoke_check_reports_the_version_it_launched(self):
        """So a reviewer can read which browser ran, not just that one did."""
        self.assertIn("browser.version", self.smoke_body())

    def test_the_smoke_check_closes_the_browser(self):
        self.assertIn("browser.close()", self.smoke_body())

    def test_the_smoke_check_is_not_a_file_existence_probe(self):
        body = self.smoke_body()
        for probe in ("os.path.exists", "test -x", "test -f", "which chromium"):
            self.assertNotIn(probe, body)

    def test_the_smoke_check_fails_the_job_when_the_launch_fails(self):
        """
        No `|| true`, no swallowed exit status: an unstartable browser must
        stop the run here rather than be absorbed into a skip downstream.
        """
        body = self.smoke_body()
        for softener in ("|| true", "|| exit 0", "continue-on-error", "set +e"):
            self.assertNotIn(softener, body)
        self.assertIn("set -euo pipefail", body)

    # ── before the suite, or it proves nothing ────────────────────────────
    def test_the_browser_is_installed_and_proved_before_the_suite(self):
        install = index_of(self.doc,
                           lambda s: self.INSTALL.search(s.get("run", "")))
        smoke = index_of(self.doc,
                         lambda s: "chromium.launch()" in s.get("run", ""))
        deps = index_of(self.doc,
                        lambda s: "pip install" in s.get("run", ""))
        suite = index_of(
            self.doc, lambda s: s.get("run", "").strip()
            == TestItRunsTheRealChecks.OFFLINE_SUITE)
        names = [s["name"] for s in steps_of(self.doc)]
        self.assertLess(deps, install, names)     # playwright CLI must exist
        self.assertLess(install, smoke, names)
        self.assertLess(smoke, suite, names)

    def test_focused_browser_contracts_do_not_replace_full_mode(self):
        steps = steps_of(self.doc)
        full = index_of(self.doc, lambda s: s["name"] == "Run offline test suite")
        focused = index_of(self.doc, lambda s: s["name"] == "Run focused timeline presentation contracts")
        browser = index_of(self.doc, lambda s: "chromium.launch()" in s.get("run", ""))
        self.assertLess(browser, full)
        self.assertLess(browser, focused)
        body = steps[focused]["run"]
        for test_module in ("tests.test_timeline_rendering", "tests.test_timelines",
                            "tests.test_relief_primitives", "tests.test_site_mode_contract"):
            self.assertIn(test_module, body)
        self.assertIn("result.wasSuccessful()", body)
        self.assertEqual(steps[full]["run"],
                         TestItRunsTheRealChecks.OFFLINE_SUITE)

    def test_the_job_allows_time_for_the_browser_assertions(self):
        """
        The browser classes add roughly three minutes on a hosted runner. The
        old 15-minute ceiling was set against a run that skipped them; keeping
        it would trade a silent skip for a timeout. Still bounded — a runaway
        browser must not hold a runner indefinitely. Raised to 35 on
        2026-10-05: the suite alone reached 24 minutes on a hosted runner.
        Raised to 45 on 2026-10-26: run 40346079812 attempt 1 hit 35 minutes
        after a 12m19s Chromium install and a successful 21m52s suite.
        """
        timeout = self.doc["jobs"]["offline-checks"]["timeout-minutes"]
        self.assertGreaterEqual(timeout, 30)
        self.assertLessEqual(timeout, 45)

    # ── and none of it widens the job ─────────────────────────────────────
    def test_the_browser_steps_introduce_no_action_and_no_secret(self):
        """
        The security posture is the reason this job may run PR-controlled code
        at all; adding a browser must not spend any of it.
        """
        doc = self.doc
        self.assertEqual(doc["permissions"], {"contents": "read"})
        self.assertNotIn("pull_request_target", doc["on"])
        checkout = [s for s in steps_of(doc)
                    if s.get("uses", "").startswith("actions/checkout")][0]
        self.assertIs(checkout["with"]["persist-credentials"], False)
        for body in (self.install_body(), self.smoke_body()):
            self.assertNotIn("secrets.", body)
            self.assertNotIn("${{", body)

    def test_the_browser_steps_are_plain_run_steps(self):
        """No new action, and nothing downloaded outside the install itself."""
        for step in steps_of(self.doc):
            if step.get("run") in (self.install_body(), self.smoke_body()):
                self.assertEqual(set(step), {"name", "run", "if"})

    def test_no_step_rewrites_a_workflow_file(self):
        """
        The daily and deployment workflows are out of this job's scope, and a
        read-only job that edited one would be a contradiction worth catching.
        """
        for body in self.bodies:
            self.assertNotRegex(body, r"\.github/workflows")


class TestItProtectsProductionState(unittest.TestCase):

    def guard_step(self):
        doc = load_workflow()
        return steps_of(doc)[index_of(
            doc,
            lambda s: "git diff --quiet -- corpus/" in s.get("run", ""))]

    def test_it_compares_the_database_by_content_hash(self):
        body = self.guard_step()["run"]
        self.assertIn("sha256sum pla_watch.db", body)
        self.assertIn("steps.baseline.outputs.db", body)

    def test_it_asserts_the_tracked_database_is_unchanged(self):
        self.assertIn("git diff --quiet -- corpus/",
                      self.guard_step()["run"])

    def test_it_asserts_output_is_unchanged(self):
        self.assertIn("git diff --quiet -- output/", self.guard_step()["run"])

    def test_the_status_check_sees_untracked_files(self):
        """
        A diff against the index cannot see a file that was never added, and a
        new untracked file beside the database is exactly the residue worth
        catching.
        """
        self.assertIn(
            "git status --porcelain --untracked-files=all -- corpus/ output/",
            self.guard_step()["run"])

    def test_it_checks_for_sidecar_residue(self):
        body = self.guard_step()["run"]
        for sidecar in ("pla_watch.db-wal", "pla_watch.db-shm"):
            self.assertIn(sidecar, body)

    def test_the_baseline_step_refuses_a_checkout_carrying_sidecars(self):
        doc = load_workflow()
        baseline = steps_of(doc)[index_of(
            doc, lambda s: s.get("id") == "baseline")]
        self.assertIn("git ls-files -- 'pla_watch.db*'", baseline["run"])
        self.assertIn("sha256sum pla_watch.db", baseline["run"])

    def test_the_baseline_is_joined_in_shell_and_matched_to_the_manifest(self):
        """No code from the pull request takes part in making its own baseline."""
        doc = load_workflow()
        body = steps_of(doc)[index_of(doc, lambda s: s.get("id") == "baseline")]["run"]
        self.assertNotIn("python", body)
        damaged = subprocess.run(
            ["bash", "-c", body], cwd=str(self.checkout(b"changed")), text=True,
            capture_output=True, env={**os.environ, "GITHUB_OUTPUT": os.devnull})
        self.assertNotEqual(damaged.returncode, 0, damaged.stdout)
        self.assertIn("Corpus damaged", damaged.stdout)
        whole = subprocess.run(
            ["bash", "-c", body], cwd=str(self.checkout(b"")), text=True,
            capture_output=True, env={**os.environ, "GITHUB_OUTPUT": os.devnull})
        self.assertEqual(whole.returncode, 0, whole.stdout + whole.stderr)

    def checkout(self, extra):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "corpus/pages").mkdir(parents=True)
        (root / "corpus/pages/00000.part").write_bytes(b"one" + extra)
        (root / "corpus/pages/00001.part").write_bytes(b"two")
        (root / "corpus/manifest.json").write_text(json.dumps(
            {"snapshot_sha256": hashlib.sha256(b"onetwo").hexdigest()}))
        # GNU's name for the tool every macOS has under another one.
        (root / "bin").mkdir()
        for name, command in (("sha256sum", "shasum -a 256"),):
            if shutil.which(name) is None:
                (root / "bin" / name).write_text('#!/bin/sh\nexec %s "$@"\n' % command)
                (root / "bin" / name).chmod(0o755)
        subprocess.run(["git", "init", "-q"], cwd=str(root), check=True)
        return root

    def test_every_lane_checks_the_stored_corpus(self):
        step = next(s for s in steps_of(load_workflow()) if s["name"] == "Check the stored corpus")
        self.assertNotIn("if", step)
        for command in ("open", "verify", "check HEAD^1 HEAD"):
            self.assertIn("python scripts/corpus_commit.py " + command, step["run"])

    GUARD_CONDITION = "${{!cancelled()&&steps.baseline.outcome=='success'}}"

    def test_it_runs_after_a_failing_check_but_not_after_cancellation(self):
        """
        The default `success()` would skip this step precisely when it matters
        most — a suite that failed *and* dirtied the tracked database. It must
        not run after cancellation, where a half-finished job proves nothing,
        nor when the baseline it compares against never succeeded.

        Whitespace-normalised exact equality, because asserting the two operands
        separately says nothing about the operator between them: swapping `&&`
        for `||` leaves both substrings present while changing the meaning to
        "run whenever the baseline succeeded, cancelled or not".
        """
        normalised = self.guard_step()["if"].replace(" ", "")
        self.assertEqual(normalised, self.GUARD_CONDITION)

    def test_the_removed_head_output_pseudo_check_is_absent(self):
        """
        `git rev-parse HEAD:output` reads the committed tree, which cannot
        change during a job. Comparing it before and after compared a constant
        to itself and proved nothing; keeping it would suggest coverage that
        does not exist.
        """
        raw = WORKFLOW.read_text(encoding="utf-8")
        self.assertNotIn("HEAD:output", raw)
        self.assertNotIn("steps.baseline.outputs.output", raw)


if __name__ == "__main__":
    unittest.main(verbosity=2)
