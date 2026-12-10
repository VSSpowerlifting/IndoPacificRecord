#!/usr/bin/env python3
"""Rebase the Daily's unpushed commit onto origin/main.

An engineering merge that lands while the Daily runs usually changes
generated pages too (archive index, sitemap, record pages), so a plain
``git pull --rebase`` stops on conflicts in ``output/`` and the day's
collection is not published (run 48493844343, 10 December 2026).

Generated output is never merged by hand: the commit step re-renders the
whole site from the rebased database and code immediately after this
script, validates it and amends the commit. So a conflict confined to
``output/`` is resolved by keeping this run's render as a placeholder and
continuing; the re-render replaces it. A conflict anywhere else
(``pla_watch.db``, which has its own merge driver, state files, code)
aborts the rebase and fails, exactly as before.

Exit status: 0 rebased (clean or output-only conflicts resolved);
1 a conflict outside output/ (rebase aborted, nothing pushed).
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

GENERATED_PREFIX = "output/"
MAX_STEPS = 20  # one Daily commit; bounded in case the branch carries more


def git(*args: str, check: bool = True, cwd: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], check=check, cwd=cwd, text=True,
                          capture_output=True)


def conflicted(cwd: str | None) -> list[str]:
    out = git("diff", "--name-only", "--diff-filter=U", cwd=cwd).stdout
    return [p for p in out.splitlines() if p]


def rebase_in_progress(cwd: str | None) -> bool:
    gitdir = git("rev-parse", "--git-path", "rebase-merge", cwd=cwd).stdout.strip()
    applydir = git("rev-parse", "--git-path", "rebase-apply", cwd=cwd).stdout.strip()
    base = cwd or "."
    return any(os.path.isdir(os.path.join(base, d)) for d in (gitdir, applydir))


def rebase(remote: str = "origin", branch: str = "main", cwd: str | None = None) -> int:
    pull = git("pull", "--rebase", "--autostash", remote, branch, check=False, cwd=cwd)
    sys.stdout.write(pull.stdout)
    sys.stderr.write(pull.stderr)
    if pull.returncode == 0:
        return 0
    for _ in range(MAX_STEPS):
        if not rebase_in_progress(cwd):
            break
        files = conflicted(cwd)
        outside = [f for f in files if not f.startswith(GENERATED_PREFIX)]
        if not files or outside:
            git("rebase", "--abort", check=False, cwd=cwd)
            print("::error title=Rebase conflict::conflict outside generated output: "
                  + (", ".join(outside) or "(no conflicted paths; rebase failed)"))
            return 1
        # During a rebase "theirs" is the commit being replayed: this run's render.
        git("checkout", "--theirs", "--", *files, cwd=cwd)
        git("add", "--", *files, cwd=cwd)
        print("::warning title=Generated output conflict::main advanced during the "
              "Daily; kept this run's render for " + ", ".join(files)
              + " pending the post-rebase re-render")
        cont = git("-c", "core.editor=true", "rebase", "--continue", check=False, cwd=cwd)
        if cont.returncode == 0 and not rebase_in_progress(cwd):
            return 0
    if rebase_in_progress(cwd):
        git("rebase", "--abort", check=False, cwd=cwd)
        print("::error title=Rebase conflict::rebase did not complete")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--remote", default="origin")
    p.add_argument("--branch", default="main")
    a = p.parse_args(argv)
    return rebase(a.remote, a.branch)


if __name__ == "__main__":
    sys.exit(main())
