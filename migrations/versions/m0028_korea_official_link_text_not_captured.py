"""0028 - let a ministry link say that IPR has not captured its text.

A Ministry of National Defense release whose attachment IPR cannot use as
original text had no link, because the table demanded title, text and document
hashes. Such a row now says `original_document_format='not_captured'` and leaves
those four hashes NULL. Its one evidence hash is the release page's. An 'hwpx'
or 'pdf' row must still carry its title, text and document hashes.

No column, stored row or DAPA rule changes, and no row is added.

Rollback: delete the 'not_captured' rows before running code from before 0028,
which cannot upgrade one when its text arrives.
"""
from __future__ import annotations

import sqlite3

from migrations.versions.m0008_korea_official_source_metadata import INDEX, TABLE
from migrations.versions.m0027_korea_official_link_original_format import (
    SCHEMA as V27_SCHEMA, is_already_applied as v27_applied,
)

VERSION = "0028"
NAME = "korea_official_link_text_not_captured"
STAGING = "korea_official_source_records_v28"
NOT_CAPTURED = "not_captured"


def _replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("Korea metadata schema drift: cannot derive 0028")
    return text.replace(old, new)


SCHEMA = V27_SCHEMA
for _name in ("original_title_sha256", "original_text_sha256"):
    SCHEMA = _replace_once(SCHEMA, "    %s TEXT NOT NULL,\n" % _name,
                           "    %s TEXT,\n" % _name)
    # A CHECK that evaluates to NULL passes, so the presence of each hash is
    # tied to the format explicitly.
    SCHEMA = _replace_once(
        SCHEMA, "    CHECK (length(%s) = 64),\n" % _name,
        "    CHECK ((original_document_format = 'not_captured') = (%s IS NULL)),\n"
        "    CHECK (%s IS NULL OR length(%s) = 64),\n" % (_name, _name, _name))
SCHEMA = _replace_once(
    SCHEMA,
    "       AND length(original_pdf_sha256) = 64\n"
    "       AND original_hwpx_sha256 IS NULL)\n",
    "       AND length(original_pdf_sha256) = 64\n"
    "       AND original_hwpx_sha256 IS NULL)\n"
    "      OR\n"
    "      (original_document_format = 'not_captured'\n"
    "       AND official_issuer = 'kr_mnd'\n"
    "       AND original_hwpx_sha256 IS NULL\n"
    "       AND original_pdf_sha256 IS NULL)\n")


def is_already_applied(conn: sqlite3.Connection) -> bool:
    # The columns are those of 0027; only the constraints differ.
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
                       (TABLE,)).fetchone()
    return row is not None and "'%s'" % NOT_CAPTURED in row[0]


def up(conn: sqlite3.Connection) -> None:
    if is_already_applied(conn):
        return
    if not v27_applied(conn):
        raise ValueError("Korea original-format table must exist before 0028")
    # Copied out and back for the reason 0027 gives.
    conn.execute("CREATE TEMP TABLE %s AS SELECT * FROM %s" % (STAGING, TABLE))
    names = ",".join(r[1] for r in conn.execute("PRAGMA table_info(%s)" % TABLE))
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
        raise ValueError("Korea source metadata rows changed during 0028")
    conn.execute("DROP TABLE temp.%s" % STAGING)
