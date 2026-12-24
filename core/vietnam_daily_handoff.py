"""Signed handoff of approved Vietnam Daily articles: private runner -> public corpus.

The private runner holds the originals. It runs core.vietnam_corpus_bridge on a
copy of public main's database, so its corpus copy is discarded; what crosses
to the canonical database is only the projection the bridge wrote for this
run's PUBLISHED records (the permitted article columns and their provenance),
MAC'd with VIETNAM_PRIVATE_BRIDGE_KEY, plus a per-family count of this run's
outcome codes so the Daily row reports held, screened, duplicate and
owner-withheld items.
A record whose explanation alone is held crosses as its verified official-link
metadata: identity, official URL, publisher date, issuer and hashes. Nothing
else crosses: no ledger, no withheld original, no held explanation, no screened
record, no owner-withheld identity, no token.

The public side trusts the MAC for authenticity only. Rights are re-derived
from the owner-sealed decision committed to public main
(config/vietnam_source_use/<family>.json): every record must carry exactly the
permission snapshot that decision gives its identity, omit every field the
decision withholds, and belong to a family with no source hold on a promoted
desk. Records reuse bridge._insert, so a re-admitted handoff is a no-op and a
changed version is held, never overwritten.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from core import vietnam_corpus_bridge as bridge
from core import vietnam_daily_qa as qa
from core import vietnam_official_link_admission as vn
from core import vietnam_source_use as source_use
from core.collection import attempts, status as collection_status
from core.collection.vietnam_sources import PROCESSING_SOURCES as SOURCES
from core.corpus_store import ensure, replace
from core.regional_official_link_release import RegionalLinkHold, store_verified_links
from core.retired_article_urls import is_retired
from processing.mps_recovery import link_withheld, withheld

SCHEMA = "ipr-vietnam-private-daily-articles/1"
DOMAIN = b"IPR-VIETNAM-PRIVATE-DAILY-ARTICLES-v1\n"
BRANCH = "daily/vietnam"
PATH = "daily/handoff.json"
# The contents API response (base64 plus envelope) must fit
# attest_vietnam_run_state.MAX_API_BYTES; records past this wait for the next
# run, where the bridge offers them again from its ledger without a model call.
MAX_BYTES = 160_000
ROOT = Path(__file__).resolve().parents[1]
DECISIONS = ROOT / "config" / "vietnam_source_use"
_KEYS = {"schema", "source_repository", "run_id", "generated_utc", "families",
         "deferred", "mac"}
_FAMILY_KEYS = {"source_family", "source_ref", "source_git_commit",
                "rights_decision_sha256", "records"}
_BRIDGE_FAILURES = {"bridge_failed", "bridge_result_invalid", "held_source",
                    "private_source_unavailable"}
# A finished explanation the owner withholds (processing.mps_recovery.withheld).
# The bridge reports it published on every run and it never crosses, so it is
# counted apart from one that is only waiting for a later envelope.
OWNER_WITHHELD = "owner_withheld"
# Every per-record outcome core.vietnam_corpus_bridge reports (the QA outcomes
# plus the bridge's own duplicate and settled) and OWNER_WITHHELD, in the order
# the Daily run detail lists them. A family entry's optional signed
# "dispositions" block counts this run's outcomes by these codes only: counts,
# never identities, failure reasons or text.
DISPOSITIONS = (qa.HELD_RETRYABLE, qa.HELD_REVIEW, qa.HELD_RIGHTS, qa.HELD_SOURCE,
                qa.HELD_ESCALATED, qa.SCREENED_OUT, bridge.SETTLED, bridge.DUPLICATE,
                OWNER_WITHHELD, qa.PUBLISHED)
DISPOSITIONS_INVALID = {"valid": False, "reason": "dispositions_invalid"}
# The 26 November scheduled Daily ran the compatible reader before this flip.
# Roll back the signer before reverting the reader or rerunning an older SHA.
SIGN_DISPOSITIONS = True
# Same rollback order: stop signing links before reverting the reader.
SIGN_LINKS = True
_MAX_DISPOSITION_COUNT = 1_000_000


class HandoffError(bridge.BridgeError):
    """The handoff is not authentic, not permitted, or not well formed."""


def _need(ok, code):
    if not ok:
        raise HandoffError(code)


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def _mac(key: bytes, body: dict) -> str:
    return hmac.new(key, DOMAIN + _canonical(body), hashlib.sha256).hexdigest()


def _check_keys(bridge_key: bytes, review_key: Optional[bytes] = None):
    _need(isinstance(bridge_key, bytes) and len(bridge_key) >= 32,
          "vietnam_private_bridge_key_required")
    _need(review_key is None or not hmac.compare_digest(bridge_key, review_key),
          "vietnam_bridge_key_must_differ_from_review_key")


# ── Private runner ───────────────────────────────────────────────────────────

def sign(reports: List[dict], ledgers: Dict[str, dict], *, key: bytes, run_id: str,
         generated_utc: str, collection=None, failed_families=None) -> dict:
    """The MAC'd envelope of this run's PUBLISHED projections, in stable order,
    then the official links of records whose explanation is held."""
    _check_keys(key)
    families, size, deferred = [], 2048, 0
    collection = collection or {}
    for family, (commit, status) in (failed_families or {}).items():
        _need(family in SOURCES and status in _BRIDGE_FAILURES
              and _valid_collection_pin(commit, status), "vietnam_handoff_family_invalid")
        families.append({"source_family": family, "source_ref": vn.private_ref(family),
                         "source_git_commit": commit, "rights_decision_sha256": None,
                         "records": [], "bridge_status": status})
    if families or collection:
        size += len(_canonical(families)) + len(_canonical(collection))
    seen = {entry["source_family"] for entry in families}
    for report in sorted(reports, key=lambda r: r["source_family"]):
        family = report["source_family"]
        _need(family not in seen, "vietnam_handoff_family_invalid")
        seen.add(family)
        # Reporting only: what the bridge decided for every record this run,
        # including the held, screened and duplicate ones that never cross.
        extra = {}
        if SIGN_DISPOSITIONS:
            extra["dispositions"] = _dispositions(
                report["outcomes"], (ledgers.get(family) or {}).get("items"))
            size += len(_canonical(extra))
        records = []
        facts = _bound_collection(collection.get(family), family, report["source_git_commit"])
        if not _collection_failed(facts):
            items = ledgers[family]["items"]
            for identity in sorted(o["source_identity"] for o in report["outcomes"]
                                   if o["outcome"] == qa.PUBLISHED):
                if withheld(identity, items[identity]):
                    continue  # an owner recovery waits for its reviewed release
                article = items[identity]["article"]
                cost = len(_canonical(article))
                if size + cost > MAX_BYTES:
                    deferred += 1
                    continue
                size += cost
                records.append(article)
            if SIGN_LINKS:
                links, left = _links(report, items, MAX_BYTES - size)
                if links:
                    extra["links"] = links
                    size += sum(len(_canonical(row)) for row in links)
                deferred += left
        families.append({"source_family": family, "source_ref": report["custody"]["source_ref"],
                         "source_git_commit": report["source_git_commit"],
                         "rights_decision_sha256": report["rights_decision_sha256"],
                         "records": records, **extra})
    for entry in families:
        family = entry["source_family"]
        if family not in collection:
            continue
        commit = entry["source_git_commit"]
        if commit is not None:
            entry["collection"] = _bound_collection(collection[family], family, commit) or (
                attempts.unattested(family, commit, "collection_attestation_invalid"))
    families.sort(key=lambda entry: entry["source_family"])
    body = {"schema": SCHEMA, "source_repository": vn.PRIVATE_REPO, "run_id": run_id,
            "generated_utc": generated_utc, "families": families, "deferred": deferred}
    return dict(body, mac=_mac(key, body))


def _links(report: dict, items: dict, room: int) -> tuple:
    """(link rows that fit, rows left out), newest first. The bridge offers only
    links that are not public yet, so a row left out crosses on a later run."""
    links, left = [], 0
    for row in sorted(report.get("links", ()), reverse=True,
                      key=lambda r: (r["publisher_posted_date"], r["source_identity"])):
        if link_withheld(row["source_identity"], items.get(row["source_identity"])):
            continue
        cost = len(_canonical(row))
        if cost > room:
            left += 1
            continue
        room -= cost
        links.append(row)
    return links, left


def _dispositions(outcomes, items=None) -> Dict[str, int]:
    """{outcome code: count}, with a published item the owner withholds counted
    as OWNER_WITHHELD. An unexpected code is kept, never dropped, so the
    public verifier reports the block as invalid instead of under-counting."""
    counts: Dict[str, int] = {}
    for outcome in outcomes:
        code = outcome["outcome"]
        if code == qa.PUBLISHED:
            identity = outcome["source_identity"]
            if withheld(identity, (items or {}).get(identity) or {}):
                code = OWNER_WITHHELD
        counts[code] = counts.get(code, 0) + 1
    return counts


def valid_dispositions(block) -> bool:
    """A dispositions block holds only fixed codes with bounded integer counts."""
    return (isinstance(block, dict) and len(block) <= len(DISPOSITIONS)
            and all(isinstance(code, str) and code in DISPOSITIONS
                    and type(count) is int and 0 <= count <= _MAX_DISPOSITION_COUNT
                    for code, count in block.items()))


def _valid_collection_pin(commit, bridge_status):
    if bridge_status == "private_source_unavailable":
        return commit is None
    return isinstance(commit, str) and bool(re.fullmatch(r"[0-9a-f]{40}", commit))


def _bound_collection(block, family, commit):
    facts = attempts.validate(block)
    if facts is not None and facts["family"] == family and facts["custody_commit"] == commit:
        return facts
    return None


def _collection_failed(facts):
    if facts is None or not facts["attested"]:
        return False
    latest = facts["latest"]
    return (facts["unledgered_exit"] is not None
            or (latest is not None
                and (latest["health"] == "fail"
                     or collection_status.is_failure(latest["result"]))))


# ── Public side ──────────────────────────────────────────────────────────────

def fetch(private_api) -> dict:
    """The current handoff on the private repository's daily branch."""
    from scripts.attest_vietnam_run_state import encoded_content
    return encoded_content(private_api, PATH, BRANCH, prefix=vn.PRIVATE_PREFIX)


def _decision(family: str, review_key: bytes, as_of: str, decisions: Path):
    path = Path(decisions) / ("%s.json" % family)
    _need(path.is_file() and not path.is_symlink() and path.stat().st_size <= 131072,
          "vietnam_source_use_decision_absent")
    from scripts.publish_shadow_review import strict_loads
    sealed = strict_loads(path.read_text(encoding="utf-8"), "Vietnam source-use decision")
    return source_use.verify_decision(sealed, review_key, family, as_of=as_of[:10])


def _check_record(family: str, entry: dict, policy, article) -> dict:
    _need(isinstance(article, dict) and set(article) == {"row", "provenance"},
          "vietnam_handoff_record_fields")
    row, prov = article["row"], article["provenance"]
    _need(isinstance(row, dict) and set(row) == bridge.ROW_COLUMNS
          and isinstance(prov, dict) and set(prov) == bridge.PROVENANCE_COLUMNS,
          "vietnam_handoff_record_columns")
    identity = prov["source_identity"]
    vn.exact_url(family, identity, prov["canonical_official_url"])
    # An article may be re-offered from the private ledger after new captures
    # advance the family archive tip. Keep its originally authenticated evidence
    # commit; the signed envelope separately identifies the latest archive tip.
    _need(prov["source_family"] == family
          and isinstance(prov["source_git_commit"], str)
          and re.fullmatch(r"[0-9a-f]{40}", prov["source_git_commit"])
          and prov["rights_decision_sha256"] == policy.decision_sha256
          and prov["rights_policy_version"] == policy.policy_version
          and prov["attribution_text"] == policy.attribution_text
          and prov["license_terms"] == policy.license_terms,
          "vietnam_handoff_provenance_mismatch")
    _need(row["content_hash"] == prov["content_sha256"]
          and row["published_date"] == prov["publisher_posted_date"]
          and row["passed_relevance"] == 1
          and isinstance(row["summary_english"], str) and row["summary_english"].strip(),
          "vietnam_handoff_row_mismatch")
    if family == source_use.VPCP:
        proof = json.loads(prov["qa_json"])
        _need(proof.get("outcome") == qa.PUBLISHED and proof.get("second_pass",{}).get("ok") is True,
              "vpcp_handoff_quality_missing")
        document = proof.get("details",{}).get("VPCP_DOCUMENT",{})
        checks = document.get("identity_checks",{})
        _need(document.get("pdf_sha256") == prov["capture_sha256"]
              and type(document.get("page_count")) is int and 1 <= document["page_count"] <= 40
              and all(checks.get(k)=="match" for k in ("number","date","issuer"))
              and checks.get("basis") in ("page_text","page_text_and_widget_appearances"),
              "vpcp_handoff_document_proof_missing")
    perms = policy.snapshot(identity)
    _need(prov["permissions_json"] == json.dumps(perms, sort_keys=True)
          and perms["external_model_transmission"] and perms["public_ipr_analysis"],
          "vietnam_handoff_permissions_mismatch")
    analysis_headline = (family in (source_use.MPS, source_use.VPCP) and not prov["translation_published"]
                         and prov["translation_prompt_version"] is None)
    if analysis_headline:
        from core.title_translation import valid_english
        _need(valid_english(row["title_english"]) and len(row["title_english"]) <= 200,
              "vietnam_handoff_headline_invalid")
    for column, permission in (("title_original", "public_title_display"),
                               ("text_original", "public_original_storage"),
                               ("title_english", "public_ipr_analysis" if analysis_headline
                                else "public_full_translation"),
                               ("text_english", "public_full_translation")):
        _need(row[column] is None or perms[permission], "vietnam_handoff_withheld_field")
    _need(prov["original_withheld"] == (0 if row["text_original"] else 1)
          and prov["translation_published"] == (1 if row["text_english"] else 0),
          "vietnam_handoff_flags_mismatch")
    return {"source_identity": identity, "content_sha256": prov["content_sha256"],
            "canonical_official_url": prov["canonical_official_url"]}


def _check_link(entry: dict, policy, row) -> str:
    vn.check_metadata_row(row, entry["source_git_commit"])
    identity = row["source_identity"]
    _need(not link_withheld(identity), "vietnam_handoff_link_owner_withheld")
    _need(policy.snapshot(identity)["public_ipr_analysis"],
          "vietnam_handoff_permissions_mismatch")
    return identity


def verify(envelope, *, bridge_key: bytes, review_key: bytes, as_of: str, desk=None,
           decisions: Optional[Path] = None) -> List[tuple]:
    """Every record to admit as (family, record, row, provenance); refuses the whole
    handoff on any defect, before anything is written."""
    _check_keys(bridge_key, review_key)
    _need(isinstance(envelope, dict) and set(envelope) == _KEYS
          and isinstance(envelope["mac"], str), "vietnam_handoff_fields")
    body = {k: v for k, v in envelope.items() if k != "mac"}
    _need(hmac.compare_digest(_mac(bridge_key, body), envelope["mac"]),
          "vietnam_handoff_mac_invalid")
    _need(envelope["schema"] == SCHEMA and envelope["source_repository"] == vn.PRIVATE_REPO
          and isinstance(envelope["families"], list) and type(envelope["deferred"]) is int,
          "vietnam_handoff_scope_invalid")
    if desk is None:
        from core.desk_registry import load_registry
        desk = load_registry().get("vietnam")
    out, seen, seen_families = [], set(), set()
    for entry in envelope["families"]:
        # `collection` is an optional signed attestation and `dispositions` an
        # optional signed count of this run's bridge outcomes (the MAC already
        # covers both). A malformed block is reported by collection_by_family or
        # dispositions_by_family; it never refuses the handoff. Optional
        # `links` are published, so they are checked as strictly as records.
        _need(isinstance(entry, dict)
              and set(entry) - {"collection", "bridge_status", "dispositions", "links"} == _FAMILY_KEYS
              and entry["source_family"] in SOURCES
              and entry["source_family"] not in seen_families
              and entry["source_ref"] == vn.private_ref(entry["source_family"])
              and _valid_collection_pin(entry["source_git_commit"], entry.get("bridge_status"))
              and isinstance(entry["records"], list)
              and isinstance(entry.get("links", []), list), "vietnam_handoff_family_invalid")
        family, links = entry["source_family"], entry.get("links", [])
        seen_families.add(family)
        if "bridge_status" in entry:
            _need(isinstance(entry["bridge_status"], str)
                  and entry["bridge_status"] in _BRIDGE_FAILURES
                  and not entry["records"] and not links
                  and entry["rights_decision_sha256"] is None,
                  "vietnam_handoff_bridge_status_invalid")
        if not entry["records"] and not links:
            continue
        facts = _bound_collection(entry.get("collection"), family, entry["source_git_commit"])
        _need(not _collection_failed(facts), "vietnam_handoff_collection_failure_has_records")
        if family != source_use.VPCP:
            _need(family not in vn.HOLDS, "vietnam_handoff_source_hold")
        _need(bridge.desk_promoted(desk), "vietnam_desk_not_promoted")
        if family == source_use.VPCP:
            # The legacy original/link-admission map holds every non-MPS
            # source. This separately authorized private-text projection uses
            # its own fail-closed policy, sealed decision and document QA below.
            # Do not clear the original-admission hold or another family's hold.
            from processing.vpcp_policy import require_permission
            require_permission("public_ipr_analysis")
        policy = _decision(family, review_key, as_of, decisions or DECISIONS)
        _need(entry["rights_decision_sha256"] == policy.decision_sha256,
              "vietnam_handoff_decision_mismatch")
        for article in entry["records"]:
            record = _check_record(family, entry, policy, article)
            _need(record["source_identity"] not in seen, "vietnam_handoff_record_repeated")
            seen.add(record["source_identity"])
            out.append((family, record, article["row"], article["provenance"]))
        for row in links:
            _need(family == vn.MPS, "vietnam_handoff_link_family_invalid")
            identity = _check_link(entry, policy, row)
            _need(identity not in seen, "vietnam_handoff_record_repeated")
            seen.add(identity)
    return out


def collection_by_family(envelope: dict) -> dict:
    """{family: validated collection facts | not-attested marker | None} from
    an already verified handoff.

    None for missing or null blocks (an older signer). A malformed block, or
    a block for a different family or custody commit, becomes the not-attested marker
    the Shared Daily reader uses (processing.daily_intake.collection_facts), so
    a signed defective attestation is reported, never read as a quiet day.
    """
    out = {}
    for entry in envelope["families"]:
        if entry.get("collection") is None:
            out[entry["source_family"]] = None
            continue
        facts = _bound_collection(entry["collection"], entry["source_family"],
                                  entry["source_git_commit"])
        out[entry["source_family"]] = (
            facts if facts is not None
            else {"attested": False, "reason": "collection_attestation_invalid"})
    return out


def dispositions_by_family(envelope: dict) -> dict:
    """{family: {code: count} | DISPOSITIONS_INVALID | None} from an already
    verified handoff.

    None when the entry has no block (an older signer, or a family whose
    bridge failed). A present block that is not a dict of fixed codes to
    bounded non-negative integers becomes DISPOSITIONS_INVALID: reported,
    never read as zero.
    """
    out = {}
    for entry in envelope["families"]:
        if "dispositions" not in entry:
            out[entry["source_family"]] = None
            continue
        block = entry["dispositions"]
        out[entry["source_family"]] = (dict(block) if valid_dispositions(block)
                                       else dict(DISPOSITIONS_INVALID))
    return out


def admit(conn, records: List[tuple], by_family: Optional[dict] = None) -> dict:
    """Insert verified records through the bridge's own write path.

    `by_family`, when given, also receives the same tally per source family so
    each family's run-result row reports its own outcomes, not the aggregate.
    """
    counts: Dict[str, int] = {}
    for family, record, row, prov in records:
        outcome, _article_id, code = bridge._insert(conn, family, record, row, prov)
        key = outcome if code is None else "%s:%s" % (outcome, code)
        counts[key] = counts.get(key, 0) + 1
        if by_family is not None:
            tally = by_family.setdefault(family, {})
            tally[key] = tally.get(key, 0) + 1
    return counts


def admit_links(conn, envelope: dict, *, as_of: str) -> Dict[str, dict]:
    """{family: {outcome: count}} for the links of an already verified handoff.

    Each link is stored on its own, so one conflict never holds an article or
    another link. An explained record needs no link row, and a stored link is
    never rewritten: a later observation of the same URL and date is unchanged.
    """
    out: Dict[str, dict] = {}
    for entry in envelope["families"]:
        tally = out.setdefault(entry["source_family"], {})
        proof = vn.digest({"mac": envelope["mac"], "run_id": envelope["run_id"],
                           "rights_decision_sha256": entry["rights_decision_sha256"]})
        for row in entry.get("links", ()):
            if bridge._existing(conn, row["source_identity"]) is not None:
                key = "explained"
            elif is_retired(conn, row["canonical_official_url"]):
                key = "held:retired_url"
            else:
                try:
                    stored = store_verified_links(conn, [row], proof, as_of)
                    key = "new" if stored["new_official_links"] else "unchanged"
                except RegionalLinkHold as exc:
                    key = "held:%s" % exc
            tally[key] = tally.get(key, 0) + 1
    return out


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def admit_database(db: Path, records: List[tuple], by_family: Optional[dict] = None,
                   envelope: Optional[dict] = None, as_of: str = "") -> tuple:
    """(article counts, link counts) from admit() and admit_links() on a sibling
    copy that replaces db only after integrity checks."""
    ensure(db)
    if any(Path(str(db) + s).exists() for s in ("-wal", "-shm", "-journal")):
        raise HandoffError("database_has_active_sidecars")
    before = _sha(db)
    fd, name = tempfile.mkstemp(prefix=".vietnam-handoff-", dir=str(db.parent))
    os.close(fd)
    scratch = Path(name)
    try:
        scratch.write_bytes(db.read_bytes())
        with closing(sqlite3.connect(str(scratch), isolation_level=None)) as conn:
            if conn.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
                raise HandoffError("vietnam_daily_requires_single_file_journal")
            conn.execute("PRAGMA foreign_keys=ON")
            from migrations.runner import applied_versions, apply_all, discover
            pending = {m.version for m in discover()} - set(applied_versions(conn))
            if not pending <= {"0017", "0018", "0019"}:
                raise HandoffError("unrelated_pending_migrations")
            apply_all(conn, sync_config=False)
            counts = admit(conn, records, by_family)
            links = admit_links(conn, envelope, as_of=as_of) if envelope else {}
            if (conn.execute("PRAGMA integrity_check").fetchone() != ("ok",)
                    or conn.execute("PRAGMA foreign_key_check").fetchall()):
                raise HandoffError("vietnam_daily_integrity_failed")
        if _sha(db) != before:
            raise HandoffError("database_changed_concurrently")
        os.chmod(scratch, db.stat().st_mode & 0o777)
        replace(str(scratch), str(db))
        return counts, links
    finally:
        scratch.unlink(missing_ok=True)


def main(argv=None) -> int:
    """Admit the private runner's current handoff into the canonical database.

    Exit 0: admitted, or nothing to admit. Exit 2: held, database untouched.
    Prints counts and codes only, never article text.
    """
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--database", type=Path, default=ROOT / "pla_watch.db")
    p.add_argument("--handoff", type=Path,
                   help="a local signed handoff instead of the private daily branch")
    args = p.parse_args(argv)
    as_of = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        if args.database.is_symlink():
            raise HandoffError("symlink_database_refused")
        db = args.database.resolve(strict=True)
        bridge_key = os.environ.get("VIETNAM_PRIVATE_BRIDGE_KEY", "").encode()
        review_key = os.environ.get("VIETNAM_SOURCE_USE_REVIEW_KEY", "").encode()
        _check_keys(bridge_key, review_key)
        if args.handoff is not None:
            from scripts.publish_shadow_review import strict_loads
            envelope = strict_loads(args.handoff.read_text(encoding="utf-8"), "Vietnam handoff")
        else:
            token = os.environ.get("VIETNAM_PRIVATE_PROVENANCE_TOKEN")
            if not token:
                raise HandoffError("vietnam_private_provenance_token_required")
            from scripts.attest_vietnam_run_state import GithubRead
            envelope = fetch(GithubRead(token, repository=vn.PRIVATE_REPO))
        records = verify(envelope, bridge_key=bridge_key, review_key=review_key, as_of=as_of)
        # Every family the private runner reported this envelope, even one
        # with nothing published, so a quiet family is told from a missing one.
        by_family = {entry["source_family"]: {} for entry in envelope["families"]}
        links = {family: {} for family in by_family}
        counts = {}
        if records or any(entry.get("links") for entry in envelope["families"]):
            counts, links = admit_database(db, records, by_family, envelope, as_of)
        print(json.dumps({"status": "OK", "run_id": envelope["run_id"], "counts": counts,
                          "by_family": by_family, "links_by_family": links,
                          "bridge_by_family": {entry["source_family"]: entry["bridge_status"]
                                               for entry in envelope["families"]
                                               if "bridge_status" in entry},
                          "collection_by_family": collection_by_family(envelope),
                          "dispositions_by_family": dispositions_by_family(envelope),
                          "generated_utc": envelope["generated_utc"],
                          "deferred": envelope["deferred"]}, sort_keys=True))
        return 0
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
        # An outage keeps its own code: only a refusal is reported on day one.
        reason = ("private_repository_unanswered" if getattr(exc, "unanswered", False)
                  else str(exc) or type(exc).__name__)
        print(json.dumps({"status": "HOLD", "reason": reason,
                          "database_replaced": False}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
