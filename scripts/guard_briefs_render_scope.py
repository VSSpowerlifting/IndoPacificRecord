"""Audit output scope for the Briefs presentation release.

This allow-list covers the reviewed historical/native Brief shells, the
catalogue, No. 17 cover assets and the shared journal stylesheet/disclosure defaults. A Pages
deploy ships the entire output tree, so every changed, staged, untracked, and
ignored output path is checked before a release may commit or deploy.
"""
from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

REVIEWED_OUTPUT_PATHS = frozenset({
    "output/index.html",
    "output/sitemap.xml",
    "output/authors/benjamin-yang.html",
    "output/briefs/feed.xml",
    "output/briefs/china-western-pacific-deployment-coordination-2026.html",
    "output/briefs/bersama-lima-2026-five-power-coordination-at-sea.html",
    "output/briefs/japan-us-amraam-final-assembly-sm3-production.html",
    "output/briefs/japan-philippines-first-destroyer-2026.html",
    "output/record/cited-b9a27aaa35d15b52.html",
    "output/record/cited-984b3bff98a5a213.html",
    "output/assets/editorial/derivatives/liaoning-j15-20220506-cover-1600.jpg",
    "output/assets/editorial/derivatives/liaoning-j15-20220506-cover-800.webp",
    "output/assets/editorial/derivatives/liaoning-j15-20220506-cover-1600.webp",
    "output/assets/catalogue/media/no-23-liaoning-j15-20220506-cover.jpg",
    "output/briefs/singapore-indonesia-first-joint-fighter-patrol.html",
    "output/assets/editorial/derivatives/patkor-indopura-context-2025-1600.jpg",
    "output/assets/editorial/derivatives/patkor-indopura-context-2025-800.webp",
    "output/assets/editorial/derivatives/patkor-indopura-context-2025-1600.webp",
    "output/assets/catalogue/media/no-24-patkor-indopura-context-2025.jpg",
    "output/record/cited-bf3d65872814c419.html",
    "output/authors/dylan-tanzi.html",
    "output/analysis.html",
    "output/briefs.css",
    "output/shell.js",
    "output/briefs-catalog.css",
    "output/briefs/maritime-cooperation-2026.html",
    "output/briefs/xiangshan-security-frames-defense-ties.html",
    "output/briefs/trident-resolve-regional-scale-specific-chinese-tasks.html",
    "output/assets/editorial/derivatives/trident-resolve-basarnas-drone-1600.jpg",
    "output/assets/editorial/derivatives/trident-resolve-basarnas-drone-800.webp",
    "output/assets/editorial/derivatives/trident-resolve-basarnas-drone-1600.webp",
    "output/assets/catalogue/media/no-17-trident-resolve-basarnas-drone.jpg",
    # Collection-wide Brief presentation (compact photo captions and
    # issue-number navigation, 14 December 2026): every published Brief page.
    "output/briefs/what-is-being-built-in-laos.html",
    "output/briefs/three-days-chinese-flights-six-months-japanese-scrambles.html",
    "output/briefs/four-country-coordination-center-philippines-2026.html",
    "output/briefs/south-korea-nuclear-submarine-strategy-fuel-2026.html",
    "output/briefs/japan-australia-philippines-trilateral-agreements-2026.html",
    "output/briefs/viettel-vietnam-defense-industrial-ambitions.html",
    "output/briefs/philippines-vietnam-military-logistics-memorandum.html",
    "output/briefs/taiwan-f16-deliveries-costs-of-delay.html",
    "output/assets/editorial/derivatives/duncan-kirk-tucson-f16v-93-0814-1600.jpg",
    "output/assets/editorial/derivatives/duncan-kirk-tucson-f16v-93-0814-800.webp",
    "output/assets/editorial/derivatives/duncan-kirk-tucson-f16v-93-0814-1600.webp",
    "output/assets/catalogue/media/taiwan-f16-deliveries-costs-of-delay.jpg",
    # No. 30 publisher metadata Records.
    "output/record/cited-27e1d4afb0fbe793.html",
    "output/record/cited-2fcc6f7c8ac5af32.html",
    "output/record/cited-34b86c7d5e016385.html",
    "output/record/cited-38512f391e658e90.html",
    "output/record/cited-3a27be997132070b.html",
    "output/record/cited-4c8f05e4857e03ed.html",
    "output/record/cited-5107ec475c3b594b.html",
    "output/record/cited-7da6ae3becee1f8a.html",
    "output/record/cited-8ccbbc47577c01cf.html",
    "output/record/cited-978559174411e646.html",
    "output/record/cited-9b4a547711a955fa.html",
    "output/record/cited-9b78be903dcb0e68.html",
    "output/record/cited-a1a09fec7ae4dbde.html",
    "output/record/cited-a499511b841d6c50.html",
    "output/record/cited-a573d468f6af738c.html",
    "output/record/cited-ae7c8127fd71eb3f.html",
    "output/record/cited-af824e372ebee181.html",
    "output/record/cited-b0daf1437ceebc68.html",
    "output/record/cited-b180aad21f946626.html",
    "output/record/cited-b77b88fd6ca6b575.html",
    "output/record/cited-b8a8187b2e3b781a.html",
    "output/record/cited-be058deae9128109.html",
    "output/record/cited-c48eb8e22fa7c918.html",
    "output/record/cited-c5a8cd546c09a4fb.html",
    "output/record/cited-ce6da4f14c9ea883.html",
    "output/record/cited-d3890c253c465d04.html",
    "output/record/cited-def39d7835788770.html",
    "output/record/cited-dfd1505f475f0e56.html",
    "output/record/cited-e3a64ebe5e6dbb44.html",
    "output/record/cited-e5609a9d14174bb8.html",
    "output/record/cited-f3685511e9842db0.html",
    "output/record/cited-f3ea88f325d69229.html",
    # No. 31, paired cover derivatives and eligible citation metadata Records.
    "output/briefs/singapore-rules-on-fighting-abroad.html",
    "output/assets/editorial/derivatives/chainwit-parliament-house-singapore-2025-1600.jpg",
    "output/assets/editorial/derivatives/chainwit-parliament-house-singapore-2025-800.webp",
    "output/assets/editorial/derivatives/chainwit-parliament-house-singapore-2025-1600.webp",
    "output/assets/catalogue/media/singapore-rules-on-fighting-abroad.jpg",
    "output/record/cited-67f58bdf1be1feaf.html",
    "output/record/cited-20dd62dc11d8d9ca.html",
    "output/record/cited-c0aeff9ed6388a07.html",
    "output/record/cited-a3a18c96b9ddce45.html",
    "output/record/cited-1e68c1eb665beeb1.html",
    "output/record/cited-bfa7c2ddfc6536af.html",
    "output/record/cited-3aca2e290be6837a.html",
    "output/record/cited-e493f9aaa14b9d13.html",
    "output/record/cited-0d6268a096b8a291.html",
    "output/record/cited-82783789943d019b.html",
    "output/record/cited-be3dc4923b9c755e.html",
    "output/record/cited-f42eb5f920b3b9e6.html",
    "output/record/cited-1dba3e7c1901153a.html",
    "output/record/cited-d5629abec6fae870.html",
    "output/record/cited-795a8d3b2f4d1515.html",
    "output/record/cited-135f0aa92db68280.html",
    "output/record/cited-e04b2528bf8a149e.html",
    "output/the-pla-watch/posts/2026-05-09.html",
    "output/the-pla-watch/posts/2026-05-16.html",
    "output/the-pla-watch/posts/2026-05-23.html",
    "output/the-pla-watch/posts/2026-05-30.html",
    "output/the-pla-watch/posts/2026-06-06.html",
    "output/the-pla-watch/posts/2026-06-13.html",
    "output/the-pla-watch/posts/2026-06-20.html",
    "output/the-pla-watch/posts/2026-06-27.html",
    "output/the-pla-watch/posts/2026-07-04.html",
    "output/the-pla-watch/posts/2026-07-11.html",
    "output/the-pla-watch/posts/2026-07-18.html",
    "output/the-pla-watch/posts/2026-08-01.html",
    "output/the-pla-watch/posts/2026-08-08.html",
    "output/the-pla-watch/posts/2026-08-15.html",
})


def is_reviewed_path(path: str) -> bool:
    """True only for a route explicitly reviewed for this release."""
    return path in REVIEWED_OUTPUT_PATHS


def _git_paths(root: Path, *args: str) -> set[str]:
    result = subprocess.run(
        ["git", *args, "-z", "--", "output/"],
        cwd=root, check=True, capture_output=True,
    )
    return {
        item.decode("utf-8", errors="surrogateescape")
        for item in result.stdout.split(b"\0") if item
    }


def classify_output_changes(root: Path) -> tuple[set[str], set[str]]:
    """Return (all output deltas, paths not explicitly reviewed).

    Do not pass --exclude-standard to ls-files: ignored files are still shipped
    by the Pages deploy action and therefore count as part of the release.
    """
    root = Path(root)
    changed = (
        _git_paths(root, "diff", "--name-only", "--no-renames")
        | _git_paths(root, "diff", "--cached", "--name-only", "--no-renames")
        | _git_paths(root, "ls-files", "--others")
    )
    return changed, changed - REVIEWED_OUTPUT_PATHS



def restore_unreviewed_output(root: Path, paths) -> list[str]:
    """Return every unreviewed generated path to the exact HEAD baseline.

    Tracked paths are restored from HEAD. Newly generated, untracked or ignored
    files are removed. This is safe only in the release workflow's clean CI
    checkout: classify_output_changes is checked before rendering to prove no
    pre-existing output drift is being discarded. No allow-list is widened.
    """
    import shutil

    root = Path(root).resolve()
    restored = []
    for rel in sorted(set(paths)):
        parts = Path(rel).parts
        if not rel.startswith("output/") or not parts or parts[0] != "output" or ".." in parts:
            raise ValueError("refusing to restore a path outside output/: " + repr(rel))
        target = root / rel
        tracked = subprocess.run(
            ["git", "ls-files", "--error-unmatch", "--", rel],
            cwd=root, capture_output=True, text=True,
        )
        if tracked.returncode == 0:
            subprocess.run(
                ["git", "restore", "--source=HEAD", "--staged", "--worktree", "--", rel],
                cwd=root, check=True,
            )
            print("RESTORED TO HEAD BASELINE: " + rel)
        else:
            if target.is_symlink() or target.is_file():
                target.unlink()
            elif target.exists():
                shutil.rmtree(target)
            print("REMOVED GENERATED UNTRACKED PATH: " + rel)
        restored.append(rel)
    _drop_sitemap_entries(root, restored)
    return restored


def _drop_sitemap_entries(root: Path, removed) -> None:
    """Keep the sitemap from advertising a route this release does not ship.

    A reviewed sitemap is rendered from every generated route, including
    routes the scope reconciliation has just removed (for example source
    records whose admission published only a country page). Each removed
    route's <url> entry is dropped so the shipped sitemap lists no 404s.
    """
    import re

    sitemap = root / "output" / "sitemap.xml"
    if not sitemap.is_file():
        return
    gone = {rel[len("output/"):] for rel in removed
            if rel.endswith(".html") and not (root / rel).exists()}
    if not gone:
        return
    text = sitemap.read_text(encoding="utf-8")

    def keep(match):
        route = match.group(2).split("://", 1)[-1].split("/", 1)[-1]
        if route in gone:
            print("DROPPED SITEMAP ENTRY FOR REMOVED ROUTE: output/" + route)
            return ""
        return match.group(0)

    pruned = re.sub(r"(  <url>\n    <loc>([^<]+)</loc>\n(?:    <[^\n]*\n)*?  </url>\n)", keep, text)
    if pruned != text:
        sitemap.write_text(pruned, encoding="utf-8")

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--report-only", action="store_true",
        help="report unexpected output paths without failing; preview only",
    )
    args = parser.parse_args(argv)
    try:
        changed, unexpected = classify_output_changes(Path.cwd())
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"BLOCKED: cannot audit generated output paths: {exc}")
        return 2

    print(f"Briefs release output deltas: {len(changed)}")
    for path in sorted(changed):
        print(("BLOCKED: " if path in unexpected else "REVIEWED: ") + path)
    if not changed and not args.report_only:
        print("BLOCKED: no generated output changes; refusing an empty release.")
        return 1
    if unexpected:
        print("BLOCKED: unrelated generated output would ship with the Briefs release.")
        print("Keep preview-only and reconcile the additional paths under separate review.")
        return 0 if args.report_only else 1
    print("Output scope is within the explicit Briefs release allow-list.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
