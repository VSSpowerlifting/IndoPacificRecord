"""Growth-aware corpus custody for dated research dockets.

A docket records the corpus it was drafted against as ``{"date", "records"}``.
A later corpus may be larger (normal growth) or smaller *only* by records
that were deliberately retired with an authenticated tombstone in
``retired_article_urls``. Anything else is unexplained loss and fails.

The docket baseline is never rewritten; the reconciliation is computed from
the live index and the tombstone table every time, so genuine evidence loss
stays visible.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Dict, Iterable, Mapping, Optional

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "pla_watch.db"


def load_tombstones(db_path: Path = DEFAULT_DB) -> Dict[int, str]:
    """Return ``{original_article_id: retired_at}`` without writing anything."""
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
              tombstones: Optional[Mapping[int, str]], error: str) -> Dict[str, int]:
    """Check ``current`` still accounts for every record in ``baseline``.

    Passes when the corpus date has not moved backwards, no retired ID has
    reappeared, and live records plus records tombstoned *after* the baseline
    date cover the baseline count. Callers validate the date strings.
    Raises ``ValueError(error)`` on unexplained loss.
    """
    tombstones = dict(tombstones or {})
    live = set(live_ids)
    if live & set(tombstones):
        raise ValueError("retired record ID reappeared in the live corpus")
    if current["date"] < baseline["date"]:
        raise ValueError(error)
    retired = sum(1 for when in tombstones.values()
                  if when[:10] > baseline["date"])
    if current["records"] + retired < baseline["records"]:
        raise ValueError(error)
    return {
        "baseline_records": baseline["records"],
        "live_records": current["records"],
        "retired_since_baseline": retired,
        "net_growth_since_baseline":
            current["records"] + retired - baseline["records"],
    }
