"""Read the MPS feed snapshots preserved in the collector's own state.

No original article import, clock rewrite or historical success
reclassification. Snapshots recovered from failed attempts in October 2026
keep the capture role ``recovery_listing`` and are read like any other.
"""
import hashlib
from pathlib import Path

from scripts.attest_vietnam_run_state import utc
from scripts.publish_shadow_review import strict_loads
from scraper.sources.vn_shadow_http import Raw, MAX_BODY_BYTES

MPS = "vn_mps_foreign_affairs_vi"


def need(ok, why):
    if not ok:
        raise ValueError(why)


def snapshot(adapter, cap, payload):
    need(cap["role"] in ("listing", "recovery_listing")
         and cap["url"] == adapter.profile.listing and cap["http_status"] == 200
         and len(payload) == cap["payload_bytes"] <= MAX_BODY_BYTES
         and hashlib.sha256(payload).hexdigest() == cap["payload_sha256"],
         "RSS capture hash or scope differs")
    utc(cap["retrieved_at"])
    raw = Raw(cap["url"], cap["http_status"], {"content-type": cap["content_type"]},
              payload, False, cap["retrieved_at"])
    items, _ = adapter._rss(raw)
    need(bool(items), "empty preserved RSS")
    return {"items": items, "retrieved_at": cap["retrieved_at"],
            "sha256": cap["payload_sha256"]}, raw


def stored(adapter, state):
    # The caller verifies the complete source state using the existing reviewer.
    result = []
    for path in sorted((Path(state) / "ledger").glob("*.json")):
        row = strict_loads(path.read_text(), "MPS ledger")
        need(row["source_slug"] == MPS, "foreign RSS history")
        for cap in row["captures"]:
            if cap["role"] in ("listing", "recovery_listing"):
                payload = (Path(state) / "captures" / (cap["payload_sha256"] + ".bin")).read_bytes()
                item, _ = snapshot(adapter, cap, payload)
                result.append(item)
    # Retain the latest bounded history; a missing starting boundary still fails.
    return result[-48:]
