"""Growth-aware corpus custody for dated research dockets.

A docket records the corpus it was drafted against as ``{"date", "records"}``.
A later corpus may be larger (normal growth) or smaller *only* by records
that were deliberately retired with an authenticated tombstone in
``retired_article_urls``. Anything else is unexplained loss and fails.

When the exact baseline record IDs are available (the pinned October corpus
fixture), every baseline ID must still be live or tombstoned after the
baseline date, so corpus growth can never mask the loss of a baseline record.

The docket baseline is never rewritten; the reconciliation is computed from
the live index and the tombstone table every time, so genuine evidence loss
stays visible.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import AbstractSet, Dict, Iterable, Mapping, Optional

from core.corpus_store import ensure

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "pla_watch.db"
# Authentic 2026-10-14 corpus index; CI pins its Git blob.
BASELINE_INDEX = ROOT / "tests/fixtures/china-corpus-index-2026-10-14.json"


def load_baseline_ids(baseline: Mapping, path: Path = BASELINE_INDEX) -> frozenset:
    """Return the record IDs of the pinned index matching ``baseline``."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("snapshot") != {"date": baseline["date"], "records": baseline["records"]}:
        raise ValueError("baseline index does not match the docket baseline")
    ids = frozenset(row[0] for row in data["records"])
    if len(ids) != baseline["records"]:
        raise ValueError("baseline index has duplicate or missing record IDs")
    return ids


def load_tombstones(db_path: Path = DEFAULT_DB) -> Dict[int, str]:
    """Return ``{original_article_id: retired_at}`` without writing anything."""
    ensure(db_path)
    uri = "file:%s?mode=ro&immutable=1" % Path(db_path).resolve()
    con = sqlite3.connect(uri, uri=True)
    try:
        rows = con.execute(
            "SELECT original_article_id, retired_at FROM retired_article_urls"
        ).fetchall()
    finally:
        con.close()
    return {int(ident): str(when) for ident, when in rows}


def reconcile(baseline: Mapping, current: Mapping, live_ids: Iterable[int],
              tombstones: Optional[Mapping[int, str]], error: str,
              baseline_ids: Optional[AbstractSet[int]] = None) -> Dict[str, int]:
    """Check ``current`` still accounts for every record in ``baseline``.

    Fails when the corpus date moves backwards or a retired ID reappears live.
    With ``baseline_ids``, every baseline ID must be live or tombstoned after
    the baseline date. Without them, live records plus post-baseline
    tombstones must cover the baseline count. Callers validate date strings.
    Raises ``ValueError`` on unexplained loss.
    """
    tombstones = dict(tombstones or {})
    live = set(live_ids)
    if live & set(tombstones):
        raise ValueError("retired record ID reappeared in the live corpus")
    if current["date"] < baseline["date"]:
        raise ValueError(error)
    later = {ident for ident, when in tombstones.items()
             if when[:10] > baseline["date"]}
    if baseline_ids is None:
        retired = len(later)
        if current["records"] + retired < baseline["records"]:
            raise ValueError(error)
        return {
            "baseline_records": baseline["records"],
            "live_records": current["records"],
            "retired_since_baseline": retired,
            "net_growth_since_baseline":
                current["records"] + retired - baseline["records"],
        }
    if len(baseline_ids) != baseline["records"]:
        raise ValueError(error)
    lost = set(baseline_ids) - live - later
    if lost:
        raise ValueError("%s: %d baseline record(s) neither live nor retired, "
                         "e.g. %s" % (error, len(lost), sorted(lost)[:5]))
    retired = len(set(baseline_ids) & later)
    return {
        "baseline_records": baseline["records"],
        "baseline_records_live": len(set(baseline_ids) & live),
        "baseline_records_retired": retired,
        "live_records": current["records"],
        "records_added_since_baseline": len(live - set(baseline_ids)),
    }
