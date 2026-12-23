#!/usr/bin/env python3
"""Merge a pull request only when every check on its exact head is green.

    scripts/merge_when_green.py --repo OWNER/NAME PR HEAD_SHA [--require NAME]...
                                [--dry-run]

The one merge path for autonomous engineering merges (AGENTS.md). `main` has
no branch protection: daily publishers push to it directly with the workflow
token, so a required-check rule would block publication. This script holds
the line for merges instead. On 6 December #1170 was merged while its
`offline-checks` run was still in progress; that run then failed.

It merges only when all of these hold, then squash-merges through the API
pinned to that head (`sha`; GitHub answers 409 if the head moved):
  * the PR is open, not a draft, targets `main`, and its head is HEAD_SHA;
  * the latest run of each check, and every commit status, on HEAD_SHA has completed;
  * none failed, was cancelled, timed out or needs action (the latest run of
    each name counts, so a successful re-run supersedes an older failure);
  * every required check exists and succeeded. A skipped required check is
    not evidence: `offline-checks` skips on drafts;
  * at least one required check is named. A repository that is not listed in
    DEFAULT_REQUIRED needs --require NAME, and a blank NAME is refused.
    For a listed repository, --require adds to the default and never replaces it,
    whatever the letter case or former name given to --repo;
  * GitHub returned every commit status it counted. A partial list is refused.

It refuses (exit 1) rather than waiting. It never polls. Re-run it once the
checks have finished. The GREEN line names the checks that succeeded apart
from those that were skipped or neutral, which ran no verdict of their own.
"""
import argparse
import json
import subprocess
import sys

DEFAULT_REQUIRED = {"VSSpowerlifting/IndoPacificRecord": ["offline-checks"]}
PASSING = {"success", "skipped", "neutral"}


def latest_runs(check_runs):
    """The newest run of each check name, keyed by name."""
    latest = {}
    for run in check_runs:
        name = run.get("name")
        if name not in latest or run.get("id", 0) > latest[name].get("id", 0):
            latest[name] = run
    return latest


def outcomes(check_runs):
    """Name the latest runs by conclusion, so a skip never reads as a pass."""
    latest = latest_runs(check_runs)
    groups = []
    for conclusion, label in (("success", "succeeded"), ("skipped", "skipped"),
                              ("neutral", "neutral")):
        names = sorted(n for n, r in latest.items() if r.get("conclusion") == conclusion)
        groups.append("%s (%d): %s" % (label, len(names), ", ".join(names) or "none"))
    return "; ".join(groups)


def verdict(pr, check_runs, statuses, head_sha, required):
    """Return the list of reasons to refuse; empty means mergeable."""
    reasons = []
    if pr.get("state") != "open":
        reasons.append("pr_not_open")
    if pr.get("draft"):
        reasons.append("pr_is_draft")
    if (pr.get("base") or {}).get("ref") != "main":
        reasons.append("base_not_main")
    if (pr.get("head") or {}).get("sha") != head_sha:
        reasons.append("head_moved")
    latest = latest_runs(check_runs)
    if not latest:
        reasons.append("no_checks_on_head")
    if not required or not all(name.strip() for name in required):
        reasons.append("no_required_checks_configured")
    for name, run in sorted(latest.items()):
        if run.get("status") != "completed":
            reasons.append("check_incomplete:" + name)
        elif run.get("conclusion") not in PASSING:
            reasons.append("check_failed:%s:%s" % (name, run.get("conclusion")))
    for name in required:
        run = latest.get(name)
        if run is None:
            reasons.append("required_missing:" + name)
        elif run.get("status") == "completed" and run.get("conclusion") != "success":
            reasons.append("required_not_success:%s:%s" % (name, run.get("conclusion")))
    for status in statuses:
        if status.get("state") != "success":
            reasons.append("status_%s:%s" % (status.get("state"), status.get("context")))
    return reasons


def gh_json(*args):
    out = subprocess.run(["gh", "api", *args], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("pr", type=int)
    ap.add_argument("head_sha")
    ap.add_argument("--require", action="append", default=None)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if len(a.head_sha) != 40:
        ap.error("HEAD_SHA must be the full 40-character commit")
    pr = gh_json("repos/%s/pulls/%d" % (a.repo, a.pr))
    # GitHub accepts any letter case and a former name, so also match the name it returns.
    current = ((pr.get("base") or {}).get("repo") or {}).get("full_name") or ""
    given = {a.repo.lower(), current.lower()}
    required = [check for repo, checks in DEFAULT_REQUIRED.items() if repo.lower() in given
                for check in checks] + (a.require or [])
    pages = gh_json("--paginate", "--slurp",
                    "repos/%s/commits/%s/check-runs?per_page=100" % (a.repo, a.head_sha))
    runs = [r for page in pages for r in page.get("check_runs", [])]
    status = gh_json("repos/%s/commits/%s/status?per_page=100" % (a.repo, a.head_sha))
    statuses = status.get("statuses", [])
    reasons = verdict(pr, runs, statuses, a.head_sha, required)
    total = status.get("total_count")
    if not isinstance(total, int) or total > len(statuses):
        reasons.append("statuses_incomplete:%d_of_%s" % (len(statuses), total))
    if reasons:
        print("REFUSED #%d at %s: %s" % (a.pr, a.head_sha[:10], ", ".join(reasons)))
        return 1
    print("GREEN #%d at %s: %s; required %s succeeded"
          % (a.pr, a.head_sha[:10], outcomes(runs), required))
    if a.dry_run:
        return 0
    # The merge API's `sha` pins the head exactly as --match-head-commit does
    # (409 if it moved), and needs no local checkout.
    merged = gh_json("-X", "PUT", "repos/%s/pulls/%d/merge" % (a.repo, a.pr),
                     "-f", "merge_method=squash", "-f", "sha=" + a.head_sha,
                     "-f", "commit_title=%s (#%d)" % (pr["title"], a.pr))
    print("MERGED #%d as %s" % (a.pr, merged.get("sha")))
    return 0 if merged.get("merged") else 1


if __name__ == "__main__":
    sys.exit(main())
