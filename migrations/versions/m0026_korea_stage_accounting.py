"""Per-stage accounting for the Korea MND lane (translation vs summary).

`processing_attempts` keeps counting translation-stage dispatches exactly as
before; nothing existing is reset or rewritten. The new columns record the
summary stage separately, and bind a QA-passed translation to the exact
original-text digest it was produced from, so a later summary-only retry can
reuse it instead of paying for it again (D3: a failed summary holds only
the summary).
"""

VERSION = "0026"
NAME = "korea_stage_accounting"
TABLE = "korea_corpus_admissions"
COLUMNS = ("translation_original_sha256", "summary_state",
           "summary_attempts", "summary_reason")


def _columns(conn):
    return {r[1] for r in conn.execute("PRAGMA table_info(%s)" % TABLE)}


def is_already_applied(conn):
    return set(COLUMNS) <= _columns(conn)


def up(conn):
    have = _columns(conn)
    if "translation_original_sha256" not in have:
        conn.execute(
            "ALTER TABLE korea_corpus_admissions ADD COLUMN "
            "translation_original_sha256 TEXT CHECK (translation_original_sha256 "
            "IS NULL OR (length(translation_original_sha256) = 64 AND "
            "translation_original_sha256 NOT GLOB '*[^0-9a-f]*'))")
    if "summary_state" not in have:
        conn.execute(
            "ALTER TABLE korea_corpus_admissions ADD COLUMN summary_state TEXT "
            "CHECK (summary_state IS NULL OR summary_state IN "
            "('retryable','qa_held','processed','paused'))")
    if "summary_attempts" not in have:
        conn.execute(
            "ALTER TABLE korea_corpus_admissions ADD COLUMN summary_attempts "
            "INTEGER NOT NULL DEFAULT 0 CHECK (summary_attempts >= 0)")
    if "summary_reason" not in have:
        conn.execute(
            "ALTER TABLE korea_corpus_admissions ADD COLUMN summary_reason TEXT "
            "CHECK (summary_reason IS NULL OR summary_reason NOT GLOB "
            "'*[^a-z0-9_,]*')")
