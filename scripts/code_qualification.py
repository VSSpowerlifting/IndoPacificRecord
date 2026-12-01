"""Read-only qualification reuse for Daily; GitHub job evidence, never artifacts.

Trust starts at Daily's reviewed main checkout. Only authenticated main-push
full runs may qualify equivalent inputs when their execution-input map
(including this verifier, scope selector and workflow) equals that checkout. No candidate code
is checked out or executed. API/identity/availability failures require the old
offline suite, and cannot authorize collection or publication themselves.

Execution inputs are every tracked path except:
  * data: regular non-executable blobs at pla_watch.db, output/** and
    .github/state/**. Daily, desk writers and bot commits change these every
    day; the post-render validator and page-budget check gate them instead.
  * non-execution documentation: regular non-executable Markdown at the top
    level or under docs/ (docs/evidence/** excepted) and files under .claude/,
    when no executed code or test reads them (DOCS_READ below). Only their
    content is free; adding, deleting or renaming one still changes the map.
Symlinks, executables, submodules and every other path stay inputs.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.request

from scripts.pr_ci_scope import parse_raw

REPOSITORY = "VSSpowerlifting/IndoPacificRecord"
WORKFLOW = ".github/workflows/pr_offline_checks.yml"
SHA = r"[0-9a-f]{40}"
RECEIPT = re.compile(r"Qualification environment ([0-9a-f]{64})")
ENVIRONMENT_VERSION = 2

DATA_PREFIXES = ("output/", ".github/state/")
DATA_FILES = {"pla_watch.db"}

# Documentation whose bytes or wording executed code or tests read. These stay
# full execution inputs. tests/test_code_qualification.py re-derives the
# quoted-literal references from tracked Python/shell/JavaScript, so a new
# reader fails CI until its document is listed here (or reviewed as a mention).
DOCS_READ = frozenset({
    "README.md",
    "CONTENT_AND_DATA_RIGHTS.md",
    # scripts/weekly_briefs_saturday_audit.policy_snapshot hashes its bytes.
    "DECISION_LOG.md",
    "docs/DEFAULT_RELEVANCE_VALUE_VALIDATION.md",
    "docs/DESK_STRENGTH_CRITERIA.md",
    "docs/INDO_PACIFIC_RECORD_EVOLUTION.md",
    "docs/MODEL_PARSE_ERROR_REDACTION.md",
    "docs/PERMANENT_DESK_ACCELERATED_ACTIVATION_2026-10-15.md",
    "docs/REGIONAL_TOPIC_PILOT.md",
    "docs/RELEVANCE_TOOL_OPTIN.md",
    "docs/SHADOW_COLLECTION.md",
    "docs/SITE_MODES.md",
    "docs/TRANSLATION_TOOL_VALUE_VALIDATION.md",
    "docs/engineering/KOREA_MND_14_PAGE_KOGL_TYPE1_TEXT_MARK_AUDIT_2026-10-15.md",
    "docs/engineering/USCC_OFFICIAL_METADATA_COLLECTION_2026-10-15.md",
    "docs/engineering/VIETNAM_GOVERNMENT_DOCUMENTS_2026-10-23.md",
    "docs/engineering/VIETNAM_GOVERNMENT_DOCUMENT_TEXT_2026-10-23.md",
    "docs/engineering/VIETNAM_SOURCE_USE_OWNER_REVIEW_2026-10-21.md",
})
DOCUMENT = "document"  # Map value for a non-execution document: presence only.


class Unqualified(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise Unqualified(reason)


def data(path, mode="100644"):
    return mode == "100644" and (path in DATA_FILES or path.startswith(DATA_PREFIXES))


def documentation(path):
    """Path rule only; DOCS_READ and the file mode are checked separately."""
    if path.startswith(".claude/"):
        return True
    if not path.endswith(".md") or path.startswith("docs/evidence/"):
        return False
    return "/" not in path or path.startswith("docs/")


def non_execution(path, mode="100644"):
    return mode == "100644" and documentation(path) and path not in DOCS_READ


class Git:
    def __init__(self, root):
        self.root = root

    def run(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root,
                                       stderr=subprocess.DEVNULL)

    def revision(self):
        return self.run("rev-parse", "HEAD").decode().strip()

    def inputs(self, revision):
        # Include names, modes, object types and immutable blob/submodule IDs.
        # A newly introduced unknown file or data-path symlink is an input.
        result = {}
        for entry in self.run("ls-tree", "-rz", "--full-tree", revision).split(b"\0"):
            if not entry:
                continue
            meta, path = entry.split(b"\t", 1)
            name = path.decode("utf-8", "surrogateescape")
            mode = meta.split(b" ", 1)[0].decode()
            if data(name, mode):
                continue
            # A document's presence is still bound: tests check that linked
            # files exist. Only its wording is free when nothing reads it.
            result[name] = DOCUMENT if non_execution(name, mode) else meta.decode()
        return result

    def obtain(self, revision):
        require(re.fullmatch(SHA, revision), "invalid tested revision")
        # Daily checks out full main history; every eligible ancestor is
        # already present. Missing objects fall back, with no extra fetch,
        # candidate checkout or execution.
        self.run("cat-file", "-e", revision + "^{commit}")

    def parents(self, revision):
        return self.run("rev-list", "--parents", "-n", "1", revision).decode().split()[1:]

    def ancestor(self, ancestor, current):
        return subprocess.run(["git", "merge-base", "--is-ancestor", ancestor, current],
                              cwd=self.root, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode == 0

    def scope(self, base, tested):
        # The same main-push selection the tested run made for itself.
        from scripts.pr_ci_scope import main_push_scope
        paths = self.run("diff", "--name-only", "-z", "--no-renames", base, tested, "--")
        return main_push_scope(self.root, base, tested,
                               [p.decode("utf-8", "surrogateescape")
                                for p in paths.split(b"\0") if p])

    def clean_inputs(self):
        entries = parse_raw(self.run("diff", "HEAD", "--raw", "-z", "--no-renames",
                                     "--no-abbrev", "--"))
        # Data may change in any way that leaves a regular file or nothing;
        # a document only in wording (presence is part of the input map).
        require(all((data(e.path) and e.new_mode in ("100644", "000000")) or
                    (non_execution(e.path) and e.status == "M" and
                     e.old_mode == e.new_mode == "100644") for e in entries),
                "execution inputs modified after checkout")
        # Untracked executable/configuration files could shadow checked-in code.
        require(not self.run("ls-files", "--others", "--exclude-standard", "-z").strip(b"\0"),
                "untracked checkout files")

    def workflow_matches(self, revision, current):
        require(re.fullmatch(SHA, revision or ""), "Daily workflow revision unavailable")
        path = ".github/workflows/daily_update.yml"
        require(self.run("rev-parse", revision + ":" + path) ==
                self.run("rev-parse", current + ":" + path),
                "executing Daily workflow differs from checked-out workflow")


def chromium_revisions():
    """Playwright's declared Chromium builds (full and headless shell).

    `playwright install chromium` downloads exactly these revisions; both PR
    CI and Daily then prove a launch in a separate fail-closed step.
    """
    spec = importlib.util.find_spec("playwright")
    require(spec is not None and spec.origin, "playwright package unavailable")
    manifest = Path(spec.origin).parent / "driver" / "package" / "browsers.json"
    browsers = json.loads(manifest.read_text(encoding="utf-8"))["browsers"]
    result = {}
    for name in ("chromium", "chromium-headless-shell"):
        entries = [b for b in browsers if b.get("name") == name]
        require(len(entries) == 1 and entries[0].get("revision"),
                "Chromium revision unavailable: " + name)
        result[name] = [entries[0]["revision"], entries[0].get("browserVersion", "")]
    return result


def environment_identity(root=None):
    """Declared-pin environment identity, measured before tests.

    Binds the runner OS/architecture and image major version, Python
    major.minor, the exact requirement files, the installed playwright package
    and its Chromium revisions. Image patch releases, apt package versions and
    wheel RECORD hashes are deliberately not bound: they changed between
    otherwise identical PR and Daily runners, so reuse could never match. A
    change to any declared pin selects the full suite. No secrets or runtime
    activation values are read into this identity.
    """
    image_version = os.environ.get("ImageVersion", "")
    runner = {"os": os.environ.get("RUNNER_OS", ""),
              "arch": os.environ.get("RUNNER_ARCH", ""),
              "image": os.environ.get("ImageOS", ""),
              "image_major": image_version.split(".", 1)[0]}
    require(all(runner.values()), "runner image identity unavailable")
    base = Path.cwd() if root is None else Path(root)
    requirements = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in sorted(base.glob("requirements*.txt")) if p.is_file()}
    require(requirements, "requirements file unavailable")
    identity = {"version": ENVIRONMENT_VERSION, "runner": runner,
                "python": "%d.%d" % sys.version_info[:2],
                "requirements": requirements,
                "playwright": importlib.metadata.version("playwright"),
                "chromium": chromium_revisions()}
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


class GitHub:
    def __init__(self, token):
        require(bool(token), "GitHub read token unavailable")
        self.token = token

    def get(self, path):
        request = urllib.request.Request(
            "https://api.github.com/repos/" + REPOSITORY + "/" + path,
            headers={"Authorization": "Bearer " + self.token,
                     "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28"})
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.load(response)


REQUIRED_STEPS = (
    "Check out the pull request", "Set up Python 3.13",
    "Record tracked database baseline", "Classify changed paths against PR base",
    "Verify GPG and restore frozen historical replay objects", "Install dependencies",
    "Install Chromium for the browser-backed tests", "Verify Chromium launches",
    "Measure qualification environment", "Run offline test suite",
    "Render isolated output for validation", "Validate rendered output",
    "Assert the tracked database and output are unchanged",
)


def successful(obj):
    return obj.get("status") == "completed" and obj.get("conclusion") == "success"


def verify_run(api, git, run, workflow_id, current, current_inputs, environment):
    require(run.get("repository", {}).get("full_name") == REPOSITORY,
            "wrong evidence repository")
    require(run.get("head_repository", {}).get("full_name") == REPOSITORY,
            "external head repository")
    require(run.get("workflow_id") == workflow_id and run.get("path") == WORKFLOW,
            "wrong workflow identity")
    # For push, GitHub binds head_sha to the actual checkout/workflow revision.
    # PR head_sha is NOT its executed synthetic merge. A PR-controlled step
    # name claiming a merge SHA cannot authenticate the workflow that ran.
    require(run.get("event") == "push" and run.get("head_branch") == "main" and successful(run),
            "run is not a completed successful trusted main-push qualification")
    run_id, attempt = run["id"], run["run_attempt"]
    require(type(run_id) is int and run_id > 0 and type(attempt) is int and attempt > 0,
            "invalid run/attempt identity")
    # Local Git equivalence first: most runs in the window differ, and this
    # avoids one jobs API request per non-equivalent run.
    tested = run.get("head_sha", "")
    git.obtain(tested)
    parents = git.parents(tested)
    require(parents and git.ancestor(tested, current), "tested revision is not an ancestor of current main")
    inputs = git.inputs(tested)
    differing = sorted(p for p in inputs.keys() | current_inputs.keys()
                       if inputs.get(p) != current_inputs.get(p))
    require(not differing, "execution inputs changed: " + ", ".join(differing[:8]))
    scope = git.scope(parents[0], tested)
    require(scope.mode == "full", "tested push did not run the full suite")
    jobs = api.get(f"actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100")
    require(jobs["total_count"] == len(jobs["jobs"]) == 1,
            "incomplete or unexpected qualification jobs")
    job = jobs["jobs"][0]
    require(job.get("name") == "offline-checks" and successful(job) and
            job.get("run_id") == run_id and job.get("run_attempt") == attempt and
            job.get("head_sha") == run.get("head_sha") and
            job.get("labels") == ["ubuntu-24.04"], "job identity/environment mismatch")
    steps = job.get("steps", [])
    receipts = [s for s in steps if RECEIPT.fullmatch(s.get("name", ""))]
    require(len(receipts) == 1 and successful(receipts[0]),
            "missing successful versioned qualification step")
    measured = RECEIPT.fullmatch(receipts[0]["name"]).group(1)
    require(measured == environment, "resolved test environment changed")
    required = list(REQUIRED_STEPS)
    if scope.source_replay:
        required.append("Replay all frozen pilot sources and independent review excerpts")
    for name in required:
        matches = [s for s in steps if s.get("name") == name]
        require(len(matches) == 1 and successful(matches[0]),
                "required step did not succeed: " + name)
    return {"run": run_id, "attempt": attempt, "job": job["id"], "tested": tested,
            "environment": environment,
            "inputs_sha256": hashlib.sha256(
                json.dumps(current_inputs, sort_keys=True).encode()).hexdigest(),
            "url": f"https://github.com/{REPOSITORY}/actions/runs/{run_id}/attempts/{attempt}"}


def decide(api, git, environment, workflow_revision):
    current = git.revision()  # Actual job-start checkout, never triggering SHA.
    result = {"reused": False, "current": current, "reason": "no qualifying full run"}
    try:
        require(re.fullmatch(r"[0-9a-f]{64}", environment or ""),
                "current environment unavailable")
        git.clean_inputs()
        git.workflow_matches(workflow_revision, current)
        inputs = git.inputs(current)
        workflow = api.get("actions/workflows/pr_offline_checks.yml")
        require(workflow.get("path") == WORKFLOW and workflow.get("state") == "active",
                "trusted workflow unavailable")
        runs = api.get(f"actions/workflows/{workflow['id']}/runs?event=push&branch=main&per_page=100")
        # Bounded search (GitHub's maximum page): history beyond this window
        # safely takes the fallback. Data-only and wording-only pushes run no
        # suite and write no receipt; they need none, because their input map
        # equals the earlier full run's, which this search finds directly.
        reasons = []
        for run in runs["workflow_runs"]:
            try:
                evidence = verify_run(api, git, run, workflow["id"], current, inputs, environment)
                return dict(result, reused=True, reason="trusted full qualification reused",
                            evidence=evidence)
            except (Unqualified, KeyError, TypeError, ValueError, subprocess.SubprocessError) as exc:
                reasons.append(f"run {run.get('id', '?')}: {exc}")
        if reasons:
            result["reason"] = "; ".join(reasons)
    except Exception as exc:
        # Authentication/rate limits/deleted history/network/shape errors must
        # never skip the suite. Report type only: HTTP errors can contain URLs.
        result["reason"] = str(exc) if isinstance(exc, Unqualified) else type(exc).__name__
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("environment", "decide"))
    parser.add_argument("--github-output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "environment":
        try:
            digest = environment_identity()
        except Exception as exc:
            # Measurement is eligibility for reuse, never an alternative gate.
            # Unavailable metadata/tools require the unchanged full fallback.
            print("Qualification environment unavailable; full suite required:",
                  type(exc).__name__)
            digest = ""
        with args.github_output.open("a") as out:
            out.write("digest=" + digest + "\n")
        print("Resolved qualification environment:", digest)
        return
    try:
        api = GitHub(os.environ.get("GH_TOKEN"))
        result = decide(api, Git(Path.cwd()), os.environ.get("QUALIFICATION_ENVIRONMENT"),
                        os.environ.get("DAILY_WORKFLOW_SHA"))
    except Unqualified as exc:
        result = {"reused": False, "current": Git(Path.cwd()).revision(), "reason": str(exc)}
    with args.github_output.open("a") as out:
        out.write("reused=" + str(result["reused"]).lower() + "\n")
    print(json.dumps(result, indent=2))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
            summary.write("### Code qualification\n\n```json\n" +
                          json.dumps(result, indent=2) + "\n```\n\n")


if __name__ == "__main__":
    main()
