#!/usr/bin/env python3
"""Offline declaration drift check for shadow source families, not run attestation.

Reads source family declarations and repository-local GitHub workflow text.
Never runs collection, reaches GitHub, reads isolated state branches, promotes
sources, or authenticates scheduled run coverage.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "ipr-shadow-source-workflow-bindings/1"
TRIGGERS = frozenset(("scheduled", "manual_only", "research_only", "private_handoff_pending", "private_scheduled",
                      "retired_public_collector"))
# Public collectors retired with their state branches kept as custody:
# source slug -> (manifest, preserved state branch, retired workflow files).
RETIRED_PUBLIC_COLLECTORS = {
    "us_dvids_indopacom": (
        "shadow/us_indopacom/manifest.json", "shadow/us-indopacom",
        (".github/workflows/us_shadow.yml",)),
    "jp_jcg_press_en": (
        "shadow/jp_jcg/manifest.json", "shadow/japan-jcg",
        (".github/workflows/jcg_guarded_daily_shadow.yml",
         ".github/workflows/japan_jcg_shadow_manual.yml")),
    "sg_mindef_releases": (
        "shadow/singapore_mindef/manifest.json", "shadow/singapore-mindef",
        (".github/workflows/singapore_shadow.yml",)),
}
FIELDS = frozenset(("manifest", "source_slug", "state_branch", "workflow", "cron", "trigger"))
NAME = re.compile(r"[a-z0-9][a-z0-9_-]*\Z")
CRON = re.compile(r"([0-9*,-/]+ ){4}[0-9*,-/]+\Z")


class BindingError(ValueError):
    pass


def require(ok, why):
    if not ok:
        raise BindingError(why)


def local_path(root, value, prefix, suffix):
    require(type(value) is str and value.startswith(prefix) and value.endswith(suffix),
            "invalid declared repository path")
    segments = Path(value).parts
    require(all(part not in (".", "..", "") for part in segments) and
            not Path(value).is_absolute(), "unsafe declared repository path")
    path = (root / value).resolve()
    require(root.resolve() in path.parents, "path escapes repository")
    return path


def workflow_crons(text):
    """Only extract on.schedule[].cron, ignoring comments and sample text.

    This is intentionally a minimal GitHub Actions YAML parser. Alternative
    schedule syntax fails closed rather than claiming a live schedule.
    """
    on = False
    on_indent = None
    schedule = False
    schedule_indent = None
    result = []
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        level = len(raw) - len(raw.lstrip(" "))
        clean = raw.split("#", 1)[0].rstrip()
        if on and level <= on_indent:
            on, schedule = False, False
        if re.fullmatch(r"on:\s*", clean) and level == 0:
            on = True
            on_indent = level
            schedule = False
            continue
        if not on:
            continue
        if schedule and level <= schedule_indent:
            schedule = False
        if re.fullmatch(r"\s+schedule:\s*", clean):
            require(level > on_indent, "schedule not nested under workflow trigger")
            schedule, schedule_indent = True, level
            continue
        if schedule:
            m = re.fullmatch(r"\s*-\s*cron:\s*['\"]?([^'\"]+)['\"]?\s*", clean)
            if m and level > schedule_indent:
                result.append(m.group(1).strip())
    return result


def uncommented_workflow_text(raw):
    """Keep actual YAML lines, not comments claiming a branch exists."""
    return "\n".join(line.split("#", 1)[0] for line in raw.splitlines()
                     if not line.lstrip().startswith("#"))


def contains_literal_branch(text, branch):
    """Match a branch token without matching another branch's prefix."""
    return bool(re.search(r"(?<![A-Za-z0-9_/-])" + re.escape(branch) +
                          r"(?![A-Za-z0-9_/-])", text))


def validate(root=ROOT, contract_path=None):
    root = Path(root).resolve()
    path = Path(contract_path) if contract_path else root / "config/shadow_source_workflow_bindings.json"
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BindingError("binding document missing or invalid JSON") from exc
    require(type(config) is dict and
            set(config) == {"schema", "status", "sources"} and
            config["schema"] == SCHEMA and
            config["status"] == "declaration_only_not_live_evidence" and
            type(config["sources"]) is list,
            "binding document structure or non-live evidence label changed")
    shadow = root / "shadow"
    actual_manifests = sorted(p for p in shadow.glob("*/manifest.json"))
    require(bool(actual_manifests), "no shadow manifests in repository")
    expected = {}
    desk_by_manifest = {}
    for p in actual_manifests:
        require(not p.is_symlink() and p.resolve().is_relative_to(shadow.resolve()),
                "unsafe shadow manifest symlink")
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise BindingError("invalid shadow manifest: " + str(p)) from exc
        desk = data.get("desk")
        sources = data.get("sources")
        require(type(desk) is dict and type(sources) is list and bool(sources),
                "malformed shadow source declaration: " + str(p))
        require(desk.get("active") is False and
                desk.get("public_status") in ("shadow", "research"),
                "shadow manifest changed admission status; review map manually")
        desk_by_manifest[p] = desk.get("desk_id")
        require(type(desk.get("desk_id")) is str, "missing desk identity")
        for source in sources:
            require(type(source) is dict and type(source.get("slug")) is str and
                    bool(NAME.fullmatch(source["slug"])) and
                    type(source.get("enabled")) is bool,
                    "invalid shadow source declaration")
            identity = (p, source["slug"])
            require(identity not in expected, "duplicate shadow source slug within manifest")
            expected[identity] = source
    declared = {}
    workflow_cache = {}
    summaries = []
    for binding in config["sources"]:
        require(type(binding) is dict and set(binding) == FIELDS,
                "binding row has missing/unexpected fields")
        manifest = local_path(root, binding["manifest"], "shadow/", "/manifest.json")
        slug = binding["source_slug"]
        require(type(slug) is str and bool(NAME.fullmatch(slug)), "invalid source slug")
        identity = (manifest, slug)
        require(identity in expected, "binding references missing manifest/source")
        require(identity not in declared, "duplicate source-family binding")
        declared[identity] = binding
        workflow = binding["workflow"]
        branch = binding["state_branch"]
        cron = binding["cron"]
        trigger = binding["trigger"]
        require(trigger in TRIGGERS, "unknown source collection trigger")
        if trigger == "research_only":
            require(workflow is None and branch is None and cron is None,
                    "research-only source must not claim a workflow or branch")
            classification = "no_collection_workflow_declared"
        elif trigger == "retired_public_collector":
            # Public collectors retired with their state branches kept as
            # custody. The DVIDS shadow (us_shadow.yml) retired on 1 Dec 2026
            # after no run since the 7 Oct 2026 egress pause. The JCG shadow
            # workflows retired on 6 Dec 2026: JCG has been collected through
            # the shared private-custody Daily lane since 13 Nov 2026, and the
            # guarded schedule never ran (its enabling variable was never set).
            # The Singapore shadow workflow retired in December 2026: its job
            # had been disabled since the October private cutover, and
            # scripts/shadow_collect.py remains for private custody.
            # No collector may be declared and the files must not return.
            require(slug in RETIRED_PUBLIC_COLLECTORS
                    and (binding["manifest"], branch) == RETIRED_PUBLIC_COLLECTORS[slug][:2],
                    "retired collector limited to exact declared source and branch")
            require(workflow is None and cron is None,
                    "retired collector cannot claim a workflow or schedule")
            for rel in RETIRED_PUBLIC_COLLECTORS[slug][2]:
                retired = root / rel
                require(not retired.exists() and not retired.is_symlink(),
                        "retired shadow workflow is present")
            classification = "public_collector_retired_state_branch_kept"
        elif trigger == "private_scheduled":
            # A public-only source map cannot attest an external private run.
            # Pin the existing Korea sources and the three coordinated Vietnam
            # declarations; this says nothing about actual activation/success.
            private_sources = {
                "kr_policy_dapa_releases": (
                    "shadow/kr_dapa_policy_briefing/manifest.json",
                    "archive/korea-dapa-policy-briefing",
                    "https://github.com/VSSpowerlifting/ipr-source-evidence-private/blob/main/.github/workflows/korea_dapa_private_first_collector.yml",
                    "17 22 * * *"),
                "kr_policy_mnd_releases": (
                    "shadow/kr_policy_briefing/manifest.json",
                    "archive/korea-policy-briefing",
                    "https://github.com/VSSpowerlifting/ipr-source-evidence-private/blob/main/.github/workflows/korea_mnd_private_first_collector.yml",
                    "47 17 * * *"),
            }
            # This audit is a standalone stdlib CLI, before dependencies are
            # installed. Keep its three explicitly reviewed bindings local.
            vietnam_sources = {
                "vn_mps_foreign_affairs_vi": "archive/vietnam-mps-foreign-affairs",
                "vn_moit_energy_vi": "archive/vietnam-moit-energy",
                "vn_moit_foundational_industry_vi": "archive/vietnam-moit-foundational-industry",
            }
            for family, private_ref in vietnam_sources.items():
                private_sources[family] = (
                    "shadow/vietnam_ministries/manifest.json",
                    private_ref,
                    "https://github.com/VSSpowerlifting/ipr-source-evidence-private/blob/main/.github/workflows/vietnam_private_first_collector.yml",
                    "17 18 * * *")
            require(slug in private_sources and
                    (binding["manifest"], branch, workflow, cron) == private_sources[slug],
                    "private schedule limited to exact source custody workflow")
            if slug in vietnam_sources:
                raw = (root / ".github/workflows/vietnam_ministry_shadow.yml").read_text()
                require(not workflow_crons(raw) and re.search(r"(?m)^  shadow:\n    if: false(?:\s|$)", raw),
                        "private Vietnam handoff still has a public original writer")
            classification = "private_schedule_declared_external_runs_unverified"
        elif trigger == "private_handoff_pending":
            # Private writer histories are external to this public-repo audit.
            # Exactly three individually governed source families are allowed
            # to retire public collection; no source is inferred to be live.
            require(workflow is None and cron is None,
                    "private handoff cannot claim an active public collector")
            if slug == "id_kemhan_news":
                # The Indonesia *historical public* source ref remains
                # accessible, but the old public writer must be retired before
                # the owner can authorize private collection.
                require(binding["manifest"] == "shadow/id_kemhan/manifest.json"
                        and branch == "shadow/indonesia-kemhan",
                        "private handoff limited to exact Indonesia Kemhan source")
                legacy_path = root / ".github/workflows/indonesia_korea_shadow.yml"
                require(legacy_path.is_file() and not legacy_path.is_symlink(),
                        "missing Korea-only legacy workflow during private handoff")
                raw = legacy_path.read_text(encoding="utf-8")
                active = uncommented_workflow_text(raw)
                require(workflow_crons(raw) == []
                        and not contains_literal_branch(active, branch)
                        and not contains_literal_branch(active, "shadow/korea-policy-briefing")
                        and "candidate-shadow-indonesia-" not in active
                        and not re.search(r"(?m)^\s*-\s*indonesia\s*$", active)
                        and "scripts/shadow_collect_desk.py" not in active,
                        "private Indonesia handoff still has a public writer or Korea cadence drift")
            elif slug == "ph_afp_articles":
                require(binding["manifest"] == "shadow/ph_afp/manifest.json"
                        and branch == "shadow/ph-afp",
                        "private AFP handoff requires exact source family and branch")
                legacy_path = root / ".github/workflows/ph_afp_shadow.yml"
                require(legacy_path.is_file() and not legacy_path.is_symlink(),
                        "retired public AFP workflow missing")
                raw = legacy_path.read_text(encoding="utf-8")
                active = uncommented_workflow_text(raw)
                require(not workflow_crons(raw)
                        and not re.search(r"(?m)^\s*workflow_dispatch:\s*$", active)
                        and not re.search(r"\bgit\s+push\b", active)
                        and "pull_request:" in active,
                        "private AFP handoff still has public writer or active trigger")
            elif slug == "ph_nsc_official_statements":
                require(binding["manifest"] == "shadow/ph_nsc/manifest.json"
                        and branch == "shadow/ph-nsc",
                        "private NSC handoff requires exact source family and branch")
                legacy_path = root / ".github/workflows/ph_nsc_shadow.yml"
                require(legacy_path.is_file() and not legacy_path.is_symlink(),
                        "retired public NSC workflow missing")
                raw = legacy_path.read_text(encoding="utf-8")
                active = uncommented_workflow_text(raw)
                require(not workflow_crons(raw)
                        and not re.search(r"(?m)^\s*workflow_dispatch:\s*$", active)
                        and not re.search(r"\bgit\s+push\b", active)
                        and "shadow_collect_ph_nsc" not in active
                        and "pull_request:" in active,
                        "private NSC handoff still has public writer or active trigger")
            else:
                raise BindingError("private handoff limited to exact Indonesia Kemhan or Philippines AFP/NSC sources")
            classification = "private_handoff_pending_external_runs_unverified"
        else:
            require(type(branch) is str and
                    re.fullmatch(r"shadow/[a-z0-9][a-z0-9_/-]*", branch),
                    "missing/invalid isolated shadow state branch")
            workflow_path = local_path(root, workflow, ".github/workflows/", ".yml")
            require(workflow_path.is_file() and not workflow_path.is_symlink(),
                    "missing or unsafe declared shadow workflow")
            if workflow_path not in workflow_cache:
                raw = workflow_path.read_text(encoding="utf-8")
                workflow_cache[workflow_path] = (
                    workflow_crons(raw), uncommented_workflow_text(raw)
                )
            active_crons, active_text = workflow_cache[workflow_path]
            require(contains_literal_branch(active_text, branch),
                    "declared shadow branch not in active workflow text: " + branch)
            # For multiplexed collectors, a branch appearing *somewhere* in
            # the YAML is insufficient: prove its explicit source routing.
            if workflow_path.name == "indonesia_korea_shadow.yml":
                desk_id = desk_by_manifest[manifest]
                hhmm = cron.split(" *", 1)[0].split(" ")
                require(len(hhmm) == 2 and
                        bool(re.search(
                            r"(?m)^\s*" + re.escape(desk_id) +
                            r"\)\s+state_branch=" + re.escape(branch) +
                            r";\s+cron_utc=" + re.escape(hhmm[1] + ":" + hhmm[0]) +
                            r"\s*;;\s*$", active_text)),
                        "shared Indonesia/Korea desk-to-state/cron routing mismatch")
            if workflow_path.name == "vietnam_ministry_shadow.yml":
                require(bool(re.search(
                    r"(?<![A-Za-z0-9_/-])" + re.escape(slug + ":" + branch) +
                    r"(?![A-Za-z0-9_/-])", active_text)),
                    "shared Vietnam ministry source-to-state routing mismatch")
            if trigger == "scheduled":
                require(type(cron) is str and bool(CRON.fullmatch(cron)),
                        "invalid declared UTC cron expression")
                require(cron in active_crons,
                        "expected active schedule not in workflow: " + cron)
                classification = "cron_and_branch_literals_found_not_run_verified"
            else:
                require(cron is None and not active_crons,
                        "manual-only binding has active schedule")
                require(re.search(r"(?m)^\s+workflow_dispatch:\s*$", active_text),
                        "manual-only workflow has no dispatch trigger")
                classification = "manual_only_workflow_literal_found_not_run_verified"
        summaries.append({
            "manifest": binding["manifest"], "source_slug": slug,
            "desk_id": desk_by_manifest[manifest],
            "state_branch": branch, "workflow": workflow, "cron": cron,
            "trigger": trigger, "evidence": classification,
            "shadow_source_enabled_declared": expected[identity]["enabled"],
            "production_eligible": False, "editorial_authorized": False,
            "run_attested": False,
        })
    # A matching expected cron is not enough: an added *unexpected* active
    # schedule can silently increase shadow collection frequency. Compare the
    # entire cron multiset to explicitly reviewed workflow-level expectations.
    by_workflow = {}
    for binding in config["sources"]:
        if binding["workflow"] is not None and binding["trigger"] != "private_scheduled":
            by_workflow.setdefault(root / binding["workflow"], set())
            if binding["trigger"] == "scheduled":
                by_workflow[root / binding["workflow"]].add(binding["cron"])
    for workflow_path, approved_crons in by_workflow.items():
        observed_crons = workflow_cache[workflow_path][0]
        require(len(observed_crons) == len(set(observed_crons)) and
                set(observed_crons) == approved_crons,
                "unexpected, duplicated or missing active workflow schedule: " +
                str(workflow_path.relative_to(root)))
    require(set(expected) == set(declared),
            "shadow source-family coverage drift: missing=%s extra=%s" %
            (sorted((str(p.relative_to(root)), s) for p, s in set(expected) - set(declared)),
             sorted((str(p.relative_to(root)), s) for p, s in set(declared) - set(expected))))
    return {
        "schema": SCHEMA,
        "declaration_only": True,
        "manifests_checked": len(actual_manifests),
        "source_families_checked": len(expected),
        "workflows_with_binding": len(workflow_cache),
        "sources": sorted(summaries, key=lambda x: (x["manifest"], x["source_slug"])),
        "all_runs_attested": False, "production_eligible": False,
        "shadow_promotion_authorized": False,
        "editorial_publication_authorized": False,
        "writes": 0,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=ROOT)
    p.add_argument("--contract", type=Path)
    args = p.parse_args(argv)
    try:
        print(json.dumps(validate(args.root, args.contract),
                         indent=2, ensure_ascii=False, sort_keys=True))
    except (BindingError, OSError, ValueError) as exc:
        p.exit(1, "Shadow workflow binding drift: %s\n" % exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
