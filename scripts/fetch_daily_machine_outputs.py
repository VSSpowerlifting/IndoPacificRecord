"""Fetch only public-safe signed outputs from private custody; no originals.

Activation is a separate owner act. Missing/failed families do not stop other
Daily desks. A snapshot is replayable; admission verifies its family MAC and
the current source-specific public policy, not the downloader's assertions.
"""
import json
import os
from pathlib import Path
import re
import subprocess

from core.daily_sources import SOURCES, attended_pilot_gate
from processing.daily_intake import load_policy


_QUIET = ("fetched", "policy_disabled", "pilot_gate_closed", "public_switch_off")


LINKS_NAME = "sg_mindef_releases.links.json"


LINKS_REF = "state/singapore-mindef-links"


# Signed envelopes are shallow records. Bound nesting explicitly instead of
# relying on the interpreter's recursion limit: Python 3.12+ decodes far
# deeper JSON than 3.9 without raising RecursionError.
_MAX_ENVELOPE_DEPTH = 100


def _nesting_depth(value):
    """Deepest container nesting in a decoded JSON value, iteratively."""
    deepest, stack = 0, [(value, 1)]
    while stack:
        node, depth = stack.pop()
        if isinstance(node, dict):
            children = node.values()
        elif isinstance(node, list):
            children = node
        else:
            continue
        deepest = max(deepest, depth)
        if deepest > _MAX_ENVELOPE_DEPTH:
            return deepest
        stack.extend((child, depth + 1) for child in children)
    return deepest


def _fetch(remote_path, path, ref="state/shared-daily"):
    """One signed envelope from a private state branch to ``path``; a status."""
    try:
        proc = subprocess.run(["gh", "api", "-H", "Accept: application/vnd.github.raw+json",
            "repos/VSSpowerlifting/ipr-source-evidence-private/contents/" + remote_path +
            "?ref=" + ref], capture_output=True, timeout=45)
    except (OSError, subprocess.TimeoutExpired):
        return "fetch_unavailable"
    if proc.returncode:
        # GitHub CLI ends HTTP failures with "gh: <message> (HTTP <status>)".
        # Read only that numeric status. The message and body stay private.
        status = re.search(rb"(?:^|\n)gh: [^\r\n]* \(HTTP ([45][0-9]{2})\)\s*\Z",
                           proc.stderr or b"")
        return "fetch_http_" + status.group(1).decode("ascii") if status else "fetch_failed"
    if len(proc.stdout) > 512000:
        return "envelope_too_large"
    try:
        envelope = json.loads(proc.stdout)
        if not isinstance(envelope, dict):
            raise ValueError("not an envelope object")
        if _nesting_depth(envelope) > _MAX_ENVELOPE_DEPTH:
            raise ValueError("envelope nested too deeply")
    except (ValueError, UnicodeError, RecursionError):
        return "envelope_malformed"
    # Authentication and public-field validation remain in the admitting code.
    temporary = path.with_suffix(".tmp")
    try:
        temporary.write_bytes(proc.stdout)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return "fetched"


def _report(results):
    """Expose failed delivery without blocking unrelated source admission."""
    failed = sum(status not in _QUIET for status in results.values())
    for family, status in results.items():
        if status not in _QUIET:
            # Never print API stderr or response bodies: they may be private.
            print("::warning title=Shared Daily handoff unavailable::%s: %s" % (family, status))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write("failed_families=%d\n" % failed)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write("### Shared Daily output fetch\n\n")
            for family, status in results.items():
                fh.write("- `%s`: %s\n" % (family, status))
    return results


def main():
    if os.environ.get("IPR_PRIVATE_DAILY_ENABLED") != "true":
        return
    policy = load_policy()
    target = Path(os.environ["IPR_DAILY_INTAKE_DIR"])
    target.mkdir(parents=True, exist_ok=True)
    results = {}
    for family in SOURCES:
        path = target / (family + ".json")
        # A failed/disabled refresh must never leave a prior invocation's
        # envelope available for this run's public intake. Accepted DB rows
        # remain untouched; absence is not a signed withdrawal.
        path.unlink(missing_ok=True)
        gated, _identity = attended_pilot_gate(family)
        if gated and _identity is None:
            # Scheduled/ordinary runs skip an attended-only family cleanly.
            results[family] = "pilot_gate_closed"
            continue
        p = policy["sources"][family]
        if not all(p[k] for k in ("private_model_processing", "public_machine_explanation", "unattended_release")):
            results[family] = "policy_disabled"
            continue
        if not SOURCES[family].public_switch_on():
            # The family's owner rollback switch (e.g. JP_JCG_LINKS_ENABLED):
            # no machine envelope is fetched, so none can be admitted against
            # an already-admitted parent. The stale copy is already removed.
            results[family] = "public_switch_off"
            continue
        results[family] = _fetch("envelopes/" + family + ".json", path)
    # Singapore official-link parents (identity, URL, date and hashes only) are
    # a separate owner switch from machine output: a parent row is what a later
    # explanation binds to, and shows nothing to readers by itself.
    links = target / LINKS_NAME
    links.unlink(missing_ok=True)
    if os.environ.get("SG_MINDEF_LINKS_ENABLED") == "true":
        # Its own branch: the collector that signs links never contends with
        # the shared-processing writer of state/shared-daily.
        results[LINKS_NAME] = _fetch(LINKS_NAME, links, LINKS_REF)
    # Japan Coast Guard official-link parents: the same link-scope contract,
    # with its own owner switch and private state branch.
    from core import japan_jcg_links
    jcg = target / japan_jcg_links.LINKS_NAME
    jcg.unlink(missing_ok=True)
    if os.environ.get("JP_JCG_LINKS_ENABLED") == "true":
        results[japan_jcg_links.LINKS_NAME] = _fetch(
            japan_jcg_links.LINKS_NAME, jcg, japan_jcg_links.LINKS_REF)
    # USCC press-release official-link parents: same contract, own owner switch.
    from core import uscc_press_links
    uscc = target / uscc_press_links.LINKS_NAME
    uscc.unlink(missing_ok=True)
    if os.environ.get("US_USCC_LINKS_ENABLED") == "true":
        results[uscc_press_links.LINKS_NAME] = _fetch(
            uscc_press_links.LINKS_NAME, uscc, uscc_press_links.LINKS_REF)
    # Global Times signed captures (DECISION_LOG 2026-11-22, action D): the
    # private collector's envelope, replayed by the public adapter. Its own
    # owner switch and private state branch; absence fails the source closed.
    from core.collection import global_times_handoff
    gt = target / global_times_handoff.ENVELOPE_NAME
    gt.unlink(missing_ok=True)
    if os.environ.get("CN_GLOBAL_TIMES_HANDOFF_ENABLED") == "true":
        results[global_times_handoff.ENVELOPE_NAME] = _fetch(
            global_times_handoff.ENVELOPE_NAME, gt, global_times_handoff.ENVELOPE_REF)
    return _report(results)


if __name__ == "__main__":
    main()
