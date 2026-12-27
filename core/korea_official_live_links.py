"""Read public Korea official-link metadata from the production SQLite table.

This is deliberately not the article feed. No title, body, media, translation,
analysis, original HWPX, signed reviewer or source Git path is returned.
"""
from __future__ import annotations

from pathlib import Path

from core.record_corrections import publishing_withdrawals
from scripts.reconcile_db import _read_only

from core.korea_official_metadata_admission import NOT_CAPTURED, PREFIX

SOURCE_FAMILIES = {
    "korea-policy:": ("kr_mnd", "Republic of Korea Ministry of National Defense", "국방부", "MND"),
    "korea-dapa-policy:": ("kr_dapa", "Republic of Korea Defense Acquisition Program Administration", "방위사업청", "DAPA"),
}

#: Added to a release IPR links without having captured its text.
TEXT_NOT_CAPTURED = {
    "text_not_captured": True,
    "processing_note": "Official-link metadata only; IPR has not captured the text of this "
                       "release, and this reference includes no independent verification",
}


def load_live_korea_official_links(db_path, *, exclude=()):
    path = Path(db_path)
    if not path.is_file():
        raise ValueError("production_metadata_database_missing")
    excluded = set(exclude)
    withdrawn = publishing_withdrawals()
    if any(not isinstance(k, str) for k in excluded):
        raise ValueError("invalid_fixed_reference_id")
    # The native tracked database is WAL-mode. A plain mode=ro SQLite open
    # may create -wal/-shm beside the live Git-tracked file, even on SELECT.
    # Use the established scratch-copy read boundary shared by the renderer.
    with _read_only(str(path)) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='korea_official_source_records'").fetchone():
            # Existing deployed production database, before schema migration.
            return []
        columns = {r[1] for r in db.execute(
            "PRAGMA table_info(korea_official_source_records)")}
        # A table from before 0027 holds only releases with their text.
        form = ("original_document_format" if "original_document_format" in columns
                else "'hwpx'")
        rows = db.execute(
            "SELECT source_identity,canonical_official_url,publisher_posted_date, "
            "official_issuer,official_republisher," + form + " "
            "FROM korea_official_source_records "
            "WHERE public_scope='official_link_only' "
            "ORDER BY publisher_posted_date DESC,source_identity DESC"
        ).fetchall()
    out = []
    seen = set()
    for ident, url, day, issuer, republisher, original in rows:
        if not isinstance(ident, str) or ident in seen:
            raise ValueError("admitted_official_link_provenance_invalid")
        matches = [(prefix, family) for prefix, family in SOURCE_FAMILIES.items()
                   if ident.startswith(prefix)]
        if len(matches) != 1:
            raise ValueError("admitted_official_link_provenance_invalid")
        prefix, (expected_issuer, english, korean, short) = matches[0]
        article_id = ident[len(prefix):]
        if (len(article_id) != 9 or not article_id.isdigit()
                or url != PREFIX + article_id or issuer != expected_issuer
                or republisher != "kr_policy_briefing"):
            raise ValueError("admitted_official_link_provenance_invalid")
        seen.add(ident)
        if ident not in excluded and url not in withdrawn:
            out.append({
                "source_identity": ident, "source_url": url,
                "published_date": day,
                "issuer_label": english,
                "issuer_original_label": korean,
                "republisher_label": "Republic of Korea Policy Briefing",
                "neutral_label": short + " official press release " + article_id,
                **(TEXT_NOT_CAPTURED if original == NOT_CAPTURED else {}),
            })
    return out


def load_live_korea_link_times(db_path) -> dict:
    """When each official link was admitted: {source_identity: admitted_at_utc}.

    Read apart from `load_live_korea_official_links`, whose rows feed the
    public link index and its verifier, so those rows stay unchanged.
    """
    path = Path(db_path)
    if not path.is_file():
        return {}
    with _read_only(str(path)) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='korea_official_source_records'").fetchone():
            return {}
        columns = {r[1] for r in db.execute(
            "PRAGMA table_info(korea_official_source_records)")}
        if "admitted_at_utc" not in columns:
            return {}
        return {ident: when for ident, when in db.execute(
            "SELECT source_identity,admitted_at_utc FROM korea_official_source_records "
            "WHERE public_scope='official_link_only'")
            if isinstance(ident, str) and isinstance(when, str)}
