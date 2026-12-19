"""0027 - name the original's file format on each Korea official-link row.

`original_hwpx_sha256` was NOT NULL, so a Ministry of National Defense release
whose only original is a PDF could not be stored and lost its official link.
The table now records which format the original has and keeps each hash in the
column named for it. A PDF hash is never stored as an HWPX hash.

Existing rows keep every value and gain only `original_document_format='hwpx'`.
Only MND may hold a PDF original (founder decision of 7 December 2026); DAPA
rows stay HWPX. The migration adds no row and authorizes no release.
"""
from __future__ import annotations

import sqlite3

from migrations.versions.m0008_korea_official_source_metadata import (
    EXPECTED_COLUMNS, INDEX, TABLE,
)
from migrations.versions.m0011_korea_dapa_metadata_source_separation import (
    SCHEMA as V11_SCHEMA, TEMP as V11_TEMP, is_already_applied as v11_applied,
)

VERSION = "0027"
NAME = "korea_official_link_original_format"
NEW_COLUMNS = frozenset(("original_document_format", "original_pdf_sha256"))
STAGING = "korea_official_source_records_v27"


def _replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("Korea metadata schema drift: cannot derive 0027")
    return text.replace(old, new)


# Derived from the 0011 table so every other constraint stays the same. The new
# columns come last, which keeps the order older readers rely on.
SCHEMA = _replace_once(V11_SCHEMA, V11_TEMP, TABLE)
SCHEMA = _replace_once(
    SCHEMA, "    original_hwpx_sha256 TEXT NOT NULL,\n",
    "    original_hwpx_sha256 TEXT,\n")
SCHEMA = _replace_once(
    SCHEMA, "    released_at_utc TEXT,\n",
    "    released_at_utc TEXT,\n"
    "    original_document_format TEXT NOT NULL DEFAULT 'hwpx',\n"
    "    original_pdf_sha256 TEXT,\n")
SCHEMA = _replace_once(
    SCHEMA, "    CHECK (length(original_hwpx_sha256) = 64),\n",
    """    CHECK (
      (original_document_format = 'hwpx'
       AND original_hwpx_sha256 IS NOT NULL
       AND length(original_hwpx_sha256) = 64
       AND original_pdf_sha256 IS NULL)
      OR
      (original_document_format = 'pdf'
       AND official_issuer = 'kr_mnd'
       AND original_pdf_sha256 IS NOT NULL
       AND length(original_pdf_sha256) = 64
       AND original_hwpx_sha256 IS NULL)
    ),
""")


def is_already_applied(conn: sqlite3.Connection) -> bool:
    columns = {r[1] for r in conn.execute("PRAGMA table_info(%s)" % TABLE)}
    if not columns & NEW_COLUMNS:
        return False
    if columns != EXPECTED_COLUMNS | NEW_COLUMNS:
        raise ValueError("Korea metadata schema drift: cannot migrate")
    return True


def up(conn: sqlite3.Connection) -> None:
    if is_already_applied(conn):
        return
    if not v11_applied(conn):
        raise ValueError("Korea combined-issuer table must exist before 0027")
    # Copied out and back instead of renamed: triggers on daily_machine_records
    # name this table, and RENAME would have to re-resolve them.
    conn.execute("CREATE TEMP TABLE %s AS SELECT * FROM %s" % (STAGING, TABLE))
    old = [r[1] for r in conn.execute("PRAGMA table_info(%s)" % TABLE)]
    names = ",".join(old)
    conn.execute("DROP TABLE %s" % TABLE)
    conn.execute(SCHEMA)
    conn.execute("INSERT INTO %s (%s) SELECT %s FROM temp.%s"
                 % (TABLE, names, names, STAGING))
    conn.execute(INDEX)
    if conn.execute(
        "SELECT COUNT(*) FROM (SELECT %s FROM temp.%s EXCEPT SELECT %s FROM %s)"
        % (names, STAGING, names, TABLE)).fetchone()[0] or conn.execute(
        "SELECT (SELECT COUNT(*) FROM temp.%s) <> (SELECT COUNT(*) FROM %s)"
            % (STAGING, TABLE)).fetchone()[0]:
        raise ValueError("Korea source metadata rows changed during 0027")
    conn.execute("DROP TABLE temp.%s" % STAGING)
