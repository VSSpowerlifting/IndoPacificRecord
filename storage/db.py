"""
Database access layer for PLA Watch.

All SQL lives here. No ORM — keeping it transparent and dependency-light.
Connection uses WAL mode for safe concurrent reads during site generation.
"""

import json
import logging
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Generator, Optional
from typing import Callable

from config import DB_PATH
from core.corpus_store import ensure
from core.collection.unread_pages import CATCHUP_MAX_LOOKBACK_DAYS
from core.retired_article_urls import is_retired, next_available_article_id

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DatabaseContext:
    """Explicit fictional runtime authority; no environment/default activation.

    Every connection revalidates the selected working copy. ContextVar keeps
    nested/concurrent sessions independent; this does not wire Daily or readers
    outside this DAO. C2 must explicitly integrate those callers separately.
    """
    path: Path
    validate: Callable[[], None]
    execution_id: Optional[str] = None
    logical_date: Optional[str] = None
    read_only: bool = False


_database_context = ContextVar("ipr_database_context", default=None)


def current_database_context():
    return _database_context.get()


@contextmanager
def use_database_context(context):
    context.validate()
    token = _database_context.set(context)
    try:
        yield context
    finally:
        _database_context.reset(token)


def _open_connection(*, writing=False):
    context = current_database_context()
    if context is None:
        ensure(DB_PATH)
        return sqlite3.connect(DB_PATH)
    from core.evidence_snapshot import require
    context.validate()
    require(not writing or not context.read_only, "custody_read_only")
    mode = "ro" if context.read_only else "rw"
    connection = sqlite3.connect(context.path.as_uri() + "?mode=" + mode, uri=True)
    if context.read_only:
        connection.execute("PRAGMA query_only=ON")
    return connection

# ── Connection ────────────────────────────────────────────────────────────────

@contextmanager
def get_conn() -> Generator[sqlite3.Connection, None, None]:
    """Yield a connection that auto-commits on clean exit, rolls back on error."""
    conn = _open_connection()
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if not (current_database_context() and current_database_context().read_only):
        conn.execute("PRAGMA journal_mode = WAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ── Initialization ────────────────────────────────────────────────────────────

def init_db(apply_migrations: bool = True) -> None:
    """
    Create tables and seed data if they don't exist, then bring the schema up to
    date. Safe to call repeatedly.

    Why migrations run here: `scripts/reconcile_db.py` resolves a diverged
    database by copying the published side's *file*, so a rebase against an
    origin that predates a schema change silently restores the older shape — no
    conflict, no warning. That has already happened twice to the `'degraded'`
    constraint (DECISION_LOG 2026-08-09 §7, and again by the Phase 0 audit).

    `init_db()` is the pipeline's single write-path entry point and runs before
    any collection, so applying migrations here makes the schema self-healing
    instead of dependent on someone remembering the standing re-apply rule.
    Migrations are idempotent; on an already-current database this is a
    no-op costing one table scan of `schema_migrations`.

    Pass `apply_migrations=False` for the rare case of wanting the legacy schema
    exactly as `schema.sql` defines it (the migration tests use this to build
    pre-migration fixtures).
    """
    if current_database_context() is not None:
        from core.evidence_snapshot import EvidenceContractError
        current_database_context().validate()
        raise EvidenceContractError("custody_migration_disabled")
    schema_path = Path(__file__).parent / "schema.sql"
    sql = schema_path.read_text(encoding="utf-8")
    with get_conn() as conn:
        conn.executescript(sql)
    logger.info("Database initialized at %s", DB_PATH)

    if not apply_migrations:
        return

    # Imported lazily: storage/ must stay importable in contexts that have no
    # desk configuration on disk (and to keep the import graph acyclic).
    from migrations.runner import apply_all, connect

    conn = connect(DB_PATH)
    try:
        report = apply_all(conn)
        from core import daily_record_originals
        with conn:
            daily_record_originals.prune(conn, daily_record_originals.load_pins())
    finally:
        conn.close()

    if report["applied"] or report["already_present"]:
        logger.info(
            "migrations: applied=%s detected-already-present=%s",
            report["applied"] or "none", report["already_present"] or "none",
        )


# ── Source lookup ─────────────────────────────────────────────────────────────

def get_source_id(slug: str) -> Optional[int]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id FROM sources WHERE slug = ?", (slug,)
        ).fetchone()
    return row["id"] if row else None


# ── Deduplication checks ──────────────────────────────────────────────────────

def url_exists(url: str) -> bool:
    with get_conn() as conn:
        # The collector's early dedup guard must treat retired exact URLs as
        # previously seen, even though their article rows no longer exist.
        if is_retired(conn, url):
            return True
        row = conn.execute(
            "SELECT 1 FROM articles WHERE url = ?", (url,)
        ).fetchone()
    return row is not None


def get_stored_titles_for_dates(dates) -> list:
    """
    (source slug, title_original, YYYY-MM-DD published date) for every stored
    article published on one of `dates`. Read-only; used by the catch-up
    set-aside (`processing.deduplicator.set_aside_stored_duplicates`), which
    ranks each row by its source's authority tier and hashes the titles with
    the same normalization as batch title dedup.
    """
    wanted = sorted({str(d)[:10] for d in dates if d})
    if not wanted:
        return []
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT s.slug, a.title_original, substr(a.published_date, 1, 10) "
            "FROM articles a JOIN sources s ON s.id = a.source_id "
            "WHERE a.title_original IS NOT NULL "
            "AND substr(a.published_date, 1, 10) IN (%s)"
            % ",".join("?" * len(wanted)),
            wanted,
        ).fetchall()
    return [(r[0], r[1], r[2]) for r in rows]


def get_stored_title_rows_for_dates(dates) -> list:
    """
    Every stored article published on one of `dates`, as dicts with the
    fields the cross-run China duplicate rule needs: id, url, source slug,
    title_original, YYYY-MM-DD published date, analyzed_at, body length
    (characters of text_original), passed_relevance and processing_state.
    Read-only; used by `processing.deduplicator.set_aside_stored_duplicates`.
    """
    wanted = sorted({str(d)[:10] for d in dates if d})
    if not wanted:
        return []
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT a.id, a.url, s.slug, a.title_original, "
            "substr(a.published_date, 1, 10) AS published, a.analyzed_at, "
            "length(COALESCE(a.text_original, '')) AS body_len, "
            "a.passed_relevance, a.processing_state "
            "FROM articles a JOIN sources s ON s.id = a.source_id "
            "WHERE a.title_original IS NOT NULL "
            "AND substr(a.published_date, 1, 10) IN (%s)"
            % ",".join("?" * len(wanted)),
            wanted,
        ).fetchall()
    return [{"id": r["id"], "url": r["url"], "slug": r["slug"],
             "title": r["title_original"], "published": r["published"],
             "analyzed_at": r["analyzed_at"], "body_len": r["body_len"],
             "passed_relevance": r["passed_relevance"],
             "processing_state": r["processing_state"]} for r in rows]


def dequeue_superseded_stub(article_id: int) -> bool:
    """
    Take a stored stub out of the automatic analysis queues because a fuller
    copy of the same document was stored this run (see
    `processing.deduplicator.apply_stub_supersessions`).

    Writes only `processing_state = 'terminal'` and `processing_reason =
    'superseded_by_fuller_copy'`, and only while the row is still queued:
    unanalyzed, relevance pending or passed, and not already paused or
    terminal. The row is never deleted; its relevance verdict, attempt count
    and failure timestamps are left as they are. Returns True when a row
    changed.
    """
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE articles SET processing_state = 'terminal', "
            "processing_reason = 'superseded_by_fuller_copy' "
            "WHERE id = ? AND analyzed_at IS NULL "
            "AND (passed_relevance IS NULL OR passed_relevance = 1) "
            "AND (processing_state IS NULL "
            "     OR processing_state NOT IN ('paused', 'terminal'))",
            (article_id,),
        )
        return cur.rowcount > 0


def mark_blank_bodies(article_ids, verdicts=None) -> int:
    """
    Record why a queued row has no body; returns rows changed.

    `verdicts` is {article id: adapter content verdict} for rows scraped this
    run. A verdict such as `media_only` is recorded as the terminal state it
    means. Without one the row becomes 'retriable' / 'empty_body_unconfirmed'.

    Writes only `processing_state` and `processing_reason`, and only on an
    unanalyzed row that has no state yet and whose stored body is blank. No
    attempt was made, so the attempt count and failure timestamps stay as they
    are. This does not recover the text: nothing in the pipeline stores a body
    on an existing row, so an unconfirmed row waits, unsent, for a manual
    re-extraction. A body withheld on purpose is not an extraction failure: it
    is NULL, or a Global Times row.
    """
    from core import processing_state as ps
    changes = []
    for article_id in article_ids:
        found = ps.classify(attempts_before=None, has_body=False,
                            failure=ps.ANALYSIS_INCOMPLETE,
                            content_verdict=(verdicts or {}).get(article_id))
        changes.append((found.state, found.reason, article_id))
    if not changes:
        return 0
    with get_conn() as conn:
        return conn.executemany(
            "UPDATE articles SET processing_state = ?, processing_reason = ? "
            "WHERE id = ? AND processing_state IS NULL AND analyzed_at IS NULL "
            "AND TRIM(text_original, ' ' || char(9, 10, 13, 160, 12288)) = '' "
            "AND source_id NOT IN (SELECT id FROM sources WHERE slug = 'global_times_mil')",
            changes,
        ).rowcount


def get_latest_retirement_date():
    """
    The latest `retired_at` date in the URL retirement ledger
    (`retired_article_urls`, migration 0009), or None when the ledger is
    absent or empty. Read-only.

    The ledger keeps no title or publication date for a retired article, so
    the catch-up set-aside (`processing.deduplicator.
    set_aside_stored_duplicates`) fails closed on this date instead. Raises
    ValueError on a `retired_at` that is not YYYY-MM-DD, so the caller can
    fail closed rather than read a malformed ledger as no retirement.
    """
    from datetime import date as _date
    with get_conn() as conn:
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='retired_article_urls'"
        ).fetchone():
            return None
        values = [r[0] for r in conn.execute(
            "SELECT DISTINCT retired_at FROM retired_article_urls")]
    if not values:
        return None
    dates = []
    for value in values:
        if not isinstance(value, str) or len(value) != 10:
            raise ValueError("retirement ledger date is not YYYY-MM-DD: %r"
                             % (value,))
        dates.append(_date.fromisoformat(value))
    return max(dates)


def hash_exists(content_hash: str) -> bool:
    """True if an article with this content hash is already stored."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM articles WHERE content_hash = ?", (content_hash,)
        ).fetchone()
    return row is not None


# ── Scrape run log ────────────────────────────────────────────────────────────

def start_scrape_run() -> int:
    with get_conn() as conn:
        context = current_database_context()
        if context and context.execution_id:
            row = conn.execute("SELECT native_run_id FROM ipr_custody_execution "
                               "WHERE execution_id=?", (context.execution_id,)).fetchone()
            if row is not None:
                return row[0]
        cur = conn.execute(
            "INSERT INTO scrape_runs (status) VALUES ('running')"
        )
        native_id = cur.lastrowid
        if context and context.execution_id:
            conn.execute("INSERT INTO ipr_custody_execution VALUES(?,?,?)",
                         (context.execution_id, context.logical_date, native_id))
        return native_id


def complete_scrape_run(
    run_id: int,
    articles_scraped: int,
    articles_new: int,
    articles_analyzed: int,
    errors: list[str],
    status: str = "completed",
) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE scrape_runs
               SET completed_at      = datetime('now'),
                   articles_scraped  = ?,
                   articles_new      = ?,
                   articles_analyzed = ?,
                   errors            = ?,
                   status            = ?
             WHERE id = ?
            """,
            (articles_scraped, articles_new, articles_analyzed,
             json.dumps(errors), status, run_id),
        )


# ── Article writes ────────────────────────────────────────────────────────────

def insert_article(article: dict, scrape_run_id: int) -> Optional[int]:
    """
    Insert a new article. Returns the new row id, or None if the URL
    already exists.
    """
    # Interim source-use hold (inert unless enabled). Raises: returning None
    # would be reported as a duplicate URL.
    from core.china_source_use_hold import assert_not_held
    assert_not_held(article["source_slug"])
    source_id = get_source_id(article["source_slug"])
    if source_id is None:
        logger.error("Unknown source slug: %s", article["source_slug"])
        return None

    try:
        with get_conn() as conn:
            # Lock the allocator BEFORE checking/choosing the next article id.
            # Two collectors must never assign the same published record route.
            conn.execute("BEGIN IMMEDIATE")
            # Check inside the same database transaction as the insert.
            # A retired URL is not a new article even if an old source emits
            # it again after the public corpus was physically reduced.
            if is_retired(conn, article["url"]):
                return None
            cur = conn.execute(
                """
                INSERT INTO articles
                    (id, url, content_hash, source_id, scrape_run_id,
                     title_original, text_original, published_date)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    next_available_article_id(conn),
                    article["url"],
                    article["content_hash"],
                    source_id,
                    scrape_run_id,
                    article.get("title_original"),
                    article.get("text_original"),
                    article.get("published_date"),
                ),
            )
            return cur.lastrowid
    except sqlite3.IntegrityError:
        logger.debug("Duplicate URL skipped: %s", article["url"])
        return None


def insert_articles_atomic(
    passed: list, rejected: list, run_id: int,
) -> list:
    """
    Insert one source's whole batch (both keyword-passed and keyword-rejected
    articles) as a single all-or-nothing transaction.

    `insert_article()` above deliberately commits each article on its own
    connection -- correct for sources that should tolerate losing only the
    one bad record in a batch (pipeline.py's Stage 3 comment explains why).
    This function exists for the opposite guarantee, for sources configured
    into `pipeline.py`'s `ATOMIC_BATCH_SLUGS`: if ANY insert in the batch
    hits a genuine, unexpected error, EVERY insert from this call is rolled
    back -- including ones that had already succeeded earlier in the same
    call -- so a mid-batch failure can never leave part of a batch committed
    and the rest lost. A duplicate URL is not such a failure: it is the same
    ordinary, expected outcome `insert_article()` already treats as "already
    present, nothing to do", and does not roll back the batch.

    Returns the `(article_id, article)` pairs actually inserted from `passed`
    (mirroring what the caller's own per-article loop would have collected).
    Raises on genuine failure -- the caller decides how to record that; this
    function's only job is the transaction boundary.
    """
    # Interim source-use hold (inert unless enabled). Checked for the whole
    # batch before any write connection or transaction is opened, so a held
    # batch never takes the write lock.
    from core.china_source_use_hold import assert_not_held
    for article in list(passed) + list(rejected):
        assert_not_held(article["source_slug"])
    conn = _open_connection(writing=True)
    conn.row_factory = sqlite3.Row
    inserted: list = []
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")

        def _insert_one(article: dict) -> Optional[int]:
            source_id = _get_source_id_on(conn, article["source_slug"])
            if source_id is None:
                raise ValueError(
                    "unknown source slug: %s" % article["source_slug"])
            # The atomic batch transaction must not bypass the same retirement
            # policy applied by individual inserts and url_exists().
            if is_retired(conn, article["url"]):
                return None
            try:
                cur = conn.execute(
                    """
                    INSERT INTO articles
                        (id, url, content_hash, source_id, scrape_run_id,
                         title_original, text_original, published_date)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        next_available_article_id(conn),
                        article["url"], article["content_hash"], source_id,
                        run_id, article.get("title_original"),
                        article.get("text_original"),
                        article.get("published_date"),
                    ),
                )
                return cur.lastrowid
            except sqlite3.IntegrityError:
                # Duplicate URL: the ordinary outcome insert_article() also
                # treats as "nothing to do", not a batch-breaking failure.
                return None

        for article in passed:
            aid = _insert_one(article)
            if aid is not None:
                inserted.append((aid, article))

        for article in rejected:
            aid = _insert_one(article)
            if aid is not None:
                conn.execute(
                    """
                    UPDATE articles
                       SET relevance_score     = ?,
                           relevance_reasoning = ?,
                           passed_relevance    = ?
                     WHERE id = ?
                    """,
                    (0.0, "failed keyword pre-filter", 0, aid),
                )

        conn.commit()
        return inserted
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _get_source_id_on(conn: sqlite3.Connection, slug: str) -> Optional[int]:
    row = conn.execute(
        "SELECT id FROM sources WHERE slug = ?", (slug,)
    ).fetchone()
    return row["id"] if row else None


def update_relevance(
    article_id: int,
    score: float,
    reasoning: str,
    passed: bool,
) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE articles
               SET relevance_score     = ?,
                   relevance_reasoning = ?,
                   passed_relevance    = ?
             WHERE id = ?
            """,
            (score, reasoning, int(passed), article_id),
        )


def update_analysis(
    article_id: int,
    title_english: str,
    text_english: str,
    summary_english: str,
    is_significant: bool,
    significance_reasoning: Optional[str],
    categories: list[str],
    model_id: str,
    prompt_version: str,
) -> None:
    """Persist full analysis results and category tags for a single article."""
    with get_conn() as conn:
        # Title-only completion/human edits may arrive while full analysis is
        # in flight. Serialize the check with its write and preserve valid titles.
        from core.title_translation import english_title
        from core.title_translation import receipts
        conn.execute("BEGIN IMMEDIATE")
        held = conn.execute(
            "SELECT a.id,a.title_original,a.title_english,s.desk_id,s.language_tag "
            "FROM articles a JOIN sources s ON s.id=a.source_id WHERE a.id=?",
            (article_id,)).fetchone()
        if held and held["desk_id"] == "china":
            current = dict(held)
            current.update(receipts(conn, metadata=True).get(article_id, {}))
            preserved_title = english_title(current)
            title_english = preserved_title or title_english
            if not preserved_title and current.get("title_translation_source_sha256"):
                # A full translation replaced a stale title-only result. Its
                # old receipt cannot describe the new full-analysis output.
                conn.execute("UPDATE articles SET title_translation_source_sha256=NULL, "
                    "title_translation_value_sha256=NULL,title_translation_model=NULL,title_translation_prompt=NULL, "
                    "title_translated_at=NULL WHERE id=?", (article_id,))
        conn.execute(
            """
            UPDATE articles
               SET title_english          = ?,
                   text_english           = ?,
                   summary_english        = ?,
                   is_significant         = ?,
                   significance_reasoning = ?,
                   analyzed_at            = datetime('now'),
                   model_id               = ?,
                   prompt_version         = ?
             WHERE id = ?
            """,
            (
                title_english, text_english, summary_english,
                int(is_significant), significance_reasoning,
                model_id, prompt_version, article_id,
            ),
        )
        # Upsert categories via join table
        for slug in categories:
            row = conn.execute(
                "SELECT id FROM categories WHERE slug = ?", (slug,)
            ).fetchone()
            if row:
                conn.execute(
                    "INSERT OR IGNORE INTO article_categories VALUES (?, ?)",
                    (article_id, row["id"]),
                )
            else:
                logger.warning(
                    "Category slug '%s' not in DB — skipping (check schema.sql seed data)",
                    slug,
                )


# ── Queries for pipeline resume ───────────────────────────────────────────────

def get_articles_pending_analysis() -> list[sqlite3.Row]:
    """
    Return articles that passed relevance but haven't been fully analyzed yet.
    Used to resume a pipeline that was interrupted after relevance scoring.

    Records dispositioned `paused` or `terminal` by `core.processing_state`
    are excluded. The two are not the same thing and must not be read as such:
    `terminal` is a statement about the document (its adapter found media and
    no prose), while `paused` only means the retry budget is spent and a human
    should look; only an owner grant buys a further attempt. Neither is
    deleted; the row keeps its reason, attempt count and both timestamps, so
    "why did this stop" always has an answer.
    """
    with get_conn() as conn:
        return conn.execute(
            """
            SELECT id, url, title_original, text_original,
                   processing_attempts
              FROM articles
             WHERE passed_relevance = 1
               AND analyzed_at IS NULL
               AND COALESCE(processing_state, '') NOT IN ('paused', 'terminal')
             ORDER BY id
            """
        ).fetchall()


def get_articles_unscored() -> list[sqlite3.Row]:
    """
    Return articles inserted by a prior run that never reached LLM relevance
    scoring (passed_relevance IS NULL).  This happens when the API was
    unavailable during the run that scraped them.

    `scraped_at` is selected so the caller can order this queue by editorial
    liveness rather than plain FIFO — see the live-window split in pipeline.py
    (DECISION_LOG 2026-08-02).
    """
    with get_conn() as conn:
        return conn.execute(
            """
            SELECT id, url, title_original, text_original, scraped_at,
                   processing_attempts
              FROM articles
             WHERE passed_relevance IS NULL
               AND COALESCE(processing_state, '') NOT IN ('paused', 'terminal')
             ORDER BY id
            """
        ).fetchall()


def get_article_ids_for_source(source_slug) -> set:
    """Source-specific processing holds must not inherit a whole desk."""
    with get_conn() as conn:
        return {r[0] for r in conn.execute(
            "SELECT a.id FROM articles a JOIN sources s ON s.id=a.source_id WHERE s.slug=?",
            (source_slug,))}


def get_article_desks(article_ids) -> dict:
    """
    `{article_id: desk_id}` for the given records, from each record's source.

    Kept apart from the two analysis-queue queries above so their SQL (and the
    China queue it builds) is untouched; pipeline.py uses this to route queued
    records by desk (processing/screening.py). A record whose source has no
    desk maps to None.
    """
    ids = list(article_ids)
    if not ids:
        return {}
    out: dict = {}
    with get_conn() as conn:
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            rows = conn.execute(
                "SELECT a.id, s.desk_id FROM articles a "
                "LEFT JOIN sources s ON s.id = a.source_id "
                "WHERE a.id IN (%s)" % ",".join("?" * len(chunk)),
                chunk,
            ).fetchall()
            out.update({r["id"]: r["desk_id"] for r in rows})
    return out


def record_processing_failure(article_id: int, disposition) -> None:
    """
    Record one observed analysis failure against a record.

    Writes the state, the reason, the running attempt count and both
    timestamps. `processing_first_failed_at` is set once and never overwritten,
    so the history survives however many failures follow.

    `disposition` is a `core.processing_state.Disposition`.
    """
    from core.processing_state import now_utc

    stamp = now_utc()
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE articles
               SET processing_state           = ?,
                   processing_reason          = ?,
                   processing_attempts        = ?,
                   processing_first_failed_at =
                       COALESCE(processing_first_failed_at, ?),
                   processing_last_failed_at  = ?
             WHERE id = ?
            """,
            (disposition.state, disposition.reason, disposition.attempts,
             stamp, stamp, article_id),
        )


def clear_processing_failure(article_id: int) -> None:
    """
    Forget a record's failure history once it has been analyzed successfully.

    A record that succeeds is not carrying a failure any more, and leaving a
    stale `retriable` state on it would misreport the corpus's health. Called
    only on success, so a terminal record — which by construction never reaches
    analysis again — keeps its history.
    """
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE articles
               SET processing_state           = NULL,
                   processing_reason          = NULL,
                   processing_attempts        = NULL,
                   processing_first_failed_at = NULL,
                   processing_last_failed_at  = NULL
             WHERE id = ?
            """,
            (article_id,),
        )


def get_articles_in_state(state: str) -> list:
    """
    Every record currently held in `state`, with its reason and history.

    This is the review queue: a human decides what to do, and until somebody
    does these sit here visibly rather than vanishing.
    """
    with get_conn() as conn:
        return conn.execute(
            """
            SELECT id, url, processing_state, processing_reason,
                   processing_attempts, processing_first_failed_at,
                   processing_last_failed_at
              FROM articles
             WHERE processing_state = ?
             ORDER BY id
            """,
            (state,),
        ).fetchall()


def get_terminal_articles() -> list:
    """Records whose content cannot be analyzed. Not reversible here."""
    return get_articles_in_state("terminal")


def get_paused_articles() -> list:
    """Records held for manual review: out of attempts, or a held summary."""
    return get_articles_in_state("paused")


def resume_paused_article(article_id: int) -> bool:
    """
    Return one paused record below its retry ceiling to the analysis queue.

    Attempt history is never reset: `processing_attempts`,
    `processing_reason` and both timestamps are **kept**, so the record still
    says it was paused once and when.

    Refuses, returning False rather than raising: a record that is not paused
    (a terminal record is a statement about its content and is not un-made by
    calling this; a never-failed record has nothing to resume), and a record
    whose count has reached RETRY_BUDGET. Resuming that one would buy a paid
    attempt beyond the ceiling every time it was called. This queue has no
    owner-grant path, so a further attempt needs an owner decision implemented
    in code.
    """
    from core.processing_state import resume

    with get_conn() as conn:
        row = conn.execute(
            "SELECT processing_state, processing_attempts FROM articles"
            " WHERE id = ?",
            (article_id,),
        ).fetchone()
        if row is None or row["processing_state"] != "paused":
            return False
        try:
            resume(row["processing_attempts"])
        except ValueError:
            return False
        conn.execute(
            """
            UPDATE articles
               SET processing_state = 'retriable'
             WHERE id = ?
            """,
            (article_id,),
        )
        return True


# ── Site-generation bulk fetch ────────────────────────────────────────────────

def get_all_analyzed_articles() -> list[sqlite3.Row]:
    """
    Return every fully analyzed article, newest first, with source info and
    a comma-separated category_slugs column pre-joined.  Used by the site
    generator to avoid N+1 category queries.
    """
    with get_conn() as conn:
        return conn.execute(
            """
            SELECT a.*,
                   s.slug          AS source_slug,
                   s.display_name  AS source_name,
                   s.language      AS source_language,
                   GROUP_CONCAT(c.slug) AS category_slugs
              FROM articles a
              JOIN sources s ON s.id = a.source_id
              LEFT JOIN article_categories ac ON ac.article_id = a.id
              LEFT JOIN categories c ON c.id = ac.category_id
             WHERE a.passed_relevance = 1
               AND a.analyzed_at IS NOT NULL
             GROUP BY a.id
             ORDER BY a.published_date DESC, a.is_significant DESC,
                      a.relevance_score DESC
            """
        ).fetchall()


# ── Aggregate counts ─────────────────────────────────────────────────────────

def get_total_analyzed_count() -> int:
    """Total articles with full analysis in DB (across all runs)."""
    with get_conn() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM articles WHERE analyzed_at IS NOT NULL"
        ).fetchone()[0]


# ── Site-generation queries ───────────────────────────────────────────────────

def get_articles_for_date(date_str: str) -> list[sqlite3.Row]:
    """Return all analyzed articles for a given date, significance-first."""
    with get_conn() as conn:
        return conn.execute(
            """
            SELECT a.*, s.display_name AS source_name, s.language AS source_language
              FROM articles a
              JOIN sources  s ON s.id = a.source_id
             WHERE a.published_date = ?
               AND a.passed_relevance = 1
               AND a.analyzed_at IS NOT NULL
             ORDER BY a.is_significant DESC, a.relevance_score DESC
            """,
            (date_str,),
        ).fetchall()


def get_article_categories(article_id: int) -> list[str]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT c.slug
              FROM article_categories ac
              JOIN categories c ON c.id = ac.category_id
             WHERE ac.article_id = ?
            """,
            (article_id,),
        ).fetchall()
    return [r["slug"] for r in rows]


def get_recent_dates(limit: int = 30) -> list[str]:
    """Return the most recent N distinct publication dates with analyzed articles."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT published_date
              FROM articles
             WHERE passed_relevance = 1
               AND analyzed_at IS NOT NULL
               AND published_date IS NOT NULL
             ORDER BY published_date DESC
             LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [r["published_date"] for r in rows]


def get_articles_for_date_range(start_date: str, end_date: str) -> list[sqlite3.Row]:
    """
    Return all analyzed articles published between start_date and end_date (inclusive).
    Used by the weekly PLA Watch generator. Read-only.

    Not desk-aware: it takes every source at once. Briefs select by desk with
    `get_articles_for_desks()`.
    """
    with get_conn() as conn:
        return conn.execute(
            """
            SELECT a.*,
                   s.slug          AS source_slug,
                   s.display_name  AS source_name,
                   GROUP_CONCAT(c.slug) AS category_slugs
              FROM articles a
              JOIN sources s ON s.id = a.source_id
              LEFT JOIN article_categories ac ON ac.article_id = a.id
              LEFT JOIN categories c ON c.id = ac.category_id
             WHERE a.passed_relevance = 1
               AND a.analyzed_at IS NOT NULL
               AND a.published_date >= ?
               AND a.published_date <= ?
             GROUP BY a.id
             ORDER BY a.published_date DESC, a.is_significant DESC,
                      a.relevance_score DESC
            """,
            (start_date, end_date),
        ).fetchall()


# ── Desk-aware compatibility accessors ────────────────────────────────────────
#
# Migration 0003 added desk metadata to `sources` alongside the original
# columns. Nothing was dropped: `language` ('zh'/'en') and `is_active` are still
# there and still written. These accessors read the NEW column and fall back to
# the legacy one, so callers can be migrated one at a time and a database that
# has not been migrated yet keeps answering correctly.
#
# Removing the legacy columns is a later, separately approved cleanup. Until
# then the fallback is the contract, not a temporary hack.

def _has_column(conn, table: str, column: str) -> bool:
    return any(r[1] == column for r in conn.execute(f"PRAGMA table_info({table})"))


def get_source_language_tag(slug: str) -> Optional[str]:
    """
    BCP 47 tag for a source, e.g. 'zh-Hans'.

    Falls back to widening the legacy bare code: 'zh' -> 'zh-Hans' is correct
    for every current source (all PRC simplified-script publications) and is
    recorded explicitly in the China manifest rather than inferred at runtime.
    """
    with get_conn() as conn:
        if _has_column(conn, "sources", "language_tag"):
            row = conn.execute(
                "SELECT language_tag, language FROM sources WHERE slug = ?", (slug,)
            ).fetchone()
            if row is None:
                return None
            if row["language_tag"]:
                return row["language_tag"]
            legacy = row["language"]
        else:
            row = conn.execute(
                "SELECT language FROM sources WHERE slug = ?", (slug,)
            ).fetchone()
            if row is None:
                return None
            legacy = row["language"]
    return {"zh": "zh-Hans", "en": "en"}.get(legacy, legacy)


def get_source_desk_id(slug: str) -> Optional[str]:
    """Desk owning a source, or None on an unmigrated database."""
    with get_conn() as conn:
        if not _has_column(conn, "sources", "desk_id"):
            return None
        row = conn.execute(
            "SELECT desk_id FROM sources WHERE slug = ?", (slug,)
        ).fetchone()
    return row["desk_id"] if row else None


def source_is_enabled(slug: str) -> bool:
    """`enabled` if migrated, else the legacy `is_active`."""
    with get_conn() as conn:
        has_enabled = _has_column(conn, "sources", "enabled")
        row = conn.execute(
            "SELECT %s AS enabled, is_active FROM sources WHERE slug = ?"
            % ("enabled" if has_enabled else "NULL"),
            (slug,),
        ).fetchone()
    if row is None:
        return False
    if row["enabled"] is not None:
        return bool(row["enabled"])
    return bool(row["is_active"])


def get_sources_with_desk_metadata() -> list:
    """All sources with whatever desk metadata exists. Read-only."""
    with get_conn() as conn:
        if not _has_column(conn, "sources", "desk_id"):
            return conn.execute(
                "SELECT slug, display_name, base_url, language, is_active "
                "FROM sources ORDER BY slug"
            ).fetchall()
        return conn.execute(
            """
            SELECT s.*, d.display_name AS desk_display_name,
                   i.display_name AS institution_display_name
              FROM sources s
              LEFT JOIN desks d ON d.desk_id = s.desk_id
              LEFT JOIN institutions i ON i.institution_id = s.institution_id
             ORDER BY s.slug
            """
        ).fetchall()


def get_articles_for_desks(start_date: str, end_date: str, desks,
                           conn: Optional[sqlite3.Connection] = None) -> list:
    """
    Every stored record from the named desks' sources published between
    start_date and end_date (inclusive), whatever its screening state.
    Read-only.

    The brief-authoring counterpart of `get_articles_for_date_range()`, which
    serves the predecessor weekly and takes analyzed records from every source
    at once. Here a desk contributes only if it is named. Each row carries the
    desk that owns its source (`desk_id`) and that source's language
    (`source_language_tag`, widening the legacy bare code exactly as
    `get_source_language_tag()` does). The two are independent: the China Desk
    collects two English-language sources.

    Screening state is carried, not filtered on. Desks do not share one
    pipeline — the Singapore records promoted on 2026-09-21 have never been
    relevance-screened — so the weekly generator's `passed_relevance = 1 AND
    analyzed_at IS NOT NULL` would silently drop a whole desk.

    `conn` lets a caller read through `scripts.reconcile_db.read_only()`, so an
    authoring run cannot leave `-wal`/`-shm` beside the tracked database.
    """
    desk_ids = sorted({str(d).strip() for d in (desks or ()) if str(d).strip()})
    if not desk_ids:
        raise ValueError("name at least one desk; selection is never unscoped")

    def run(c):
        if not _has_column(c, "sources", "desk_id"):
            raise RuntimeError(
                "sources has no desk_id (migration 0003 not applied): records "
                "cannot be selected by desk, and their desk is not guessed")
        legacy = "CASE s.language WHEN 'zh' THEN 'zh-Hans' ELSE s.language END"
        tag = ("COALESCE(NULLIF(s.language_tag, ''), %s)" % legacy
               if _has_column(c, "sources", "language_tag") else legacy)
        cur = c.cursor()
        cur.row_factory = sqlite3.Row
        return cur.execute(
            """
            SELECT a.*,
                   s.slug          AS source_slug,
                   s.display_name  AS source_name,
                   s.desk_id       AS desk_id,
                   %s AS source_language_tag
              FROM articles a
              JOIN sources s ON s.id = a.source_id
             WHERE s.desk_id IN (%s)
               AND a.published_date >= ?
               AND a.published_date <= ?
             ORDER BY s.desk_id, a.published_date DESC, a.id DESC
            """ % (tag, ",".join("?" * len(desk_ids))),
            (*desk_ids, start_date, end_date),
        ).fetchall()

    if conn is not None:
        return run(conn)
    with get_conn() as c:
        return run(c)


# ── Per-source collection results ─────────────────────────────────────────────

def record_source_run_result(run_id: int, result) -> None:
    """
    Persist one source's outcome for one run (upsert on (run, source)).

    `result` is a core.collection.contract.SourceRunResult. `is_failure` is
    stored rather than derived so that changing the status vocabulary later
    cannot retroactively rewrite what an old run reported.
    """
    with get_conn() as conn:
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='source_run_results'"
        ).fetchone():
            logger.warning(
                "source_run_results table missing — run migrations; "
                "skipping per-source result for %s", result.source_slug,
            )
            return
        conn.execute(
            """
            INSERT INTO source_run_results
                (scrape_run_id, source_slug, desk_id, status, is_failure,
                 started_at, completed_at, references_discovered, fetched,
                 extracted, duplicates, new_documents, relevance_rejected,
                 failed_fetches, text_unavailable, error_detail)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(scrape_run_id, source_slug) DO UPDATE SET
                status                = excluded.status,
                is_failure            = excluded.is_failure,
                completed_at          = excluded.completed_at,
                references_discovered = excluded.references_discovered,
                fetched               = excluded.fetched,
                extracted             = excluded.extracted,
                text_unavailable      = excluded.text_unavailable,
                duplicates            = excluded.duplicates,
                new_documents         = excluded.new_documents,
                relevance_rejected    = excluded.relevance_rejected,
                failed_fetches        = excluded.failed_fetches,
                error_detail          = excluded.error_detail
            """,
            (run_id, result.source_slug, result.desk_id, result.status,
             1 if result.is_failure else 0, result.started_at,
             result.completed_at, result.references_discovered, result.fetched,
             result.extracted, result.duplicates, result.new_documents,
             result.relevance_rejected, result.failed_fetches,
             result.text_unavailable, result.error_detail),
        )


def get_source_run_results(run_id: int) -> list:
    with get_conn() as conn:
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='source_run_results'"
        ).fetchone():
            return []
        return conn.execute(
            "SELECT * FROM source_run_results WHERE scrape_run_id = ? "
            "ORDER BY source_slug",
            (run_id,),
        ).fetchall()


#: Outcomes in which a source's listing was reached and read. A run with one
#: of these looked at what the source had listed; any other outcome did not.
CATCHUP_SUCCESS_STATUSES = ("ok", "ok_no_publications", "ok_all_duplicates")


def get_unread_pages(source_slug: str, max_days: int = CATCHUP_MAX_LOOKBACK_DAYS) -> list:
    """Pages this source's latest working run could not read and that are not
    stored or retired (`core.collection.unread_pages`). `max_days` is the
    source's catch-up bound. Read-only."""
    from core.collection.unread_pages import unread_pages
    with get_conn() as conn:
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='source_run_results'"
        ).fetchone():
            return []
        pages = unread_pages(conn.execute(
            "SELECT id, completed_at, error_detail FROM source_run_results "
            "WHERE source_slug = ? AND status LIKE 'ok%' "
            "AND completed_at IS NOT NULL ORDER BY id DESC", (source_slug,)), max_days)
    return [page for page in pages if not url_exists(page.address)]


def get_last_successful_collection_date(source_slug: str,
                                        max_days: int = CATCHUP_MAX_LOOKBACK_DAYS):
    """
    The date this source was last collected through, or None when it has no
    successful collection (or no `source_run_results` table). Read-only;
    used only by `pipeline.production_window`.

    Neither `scrape_runs` nor `source_run_results` stores a run's target
    date, so the UTC date of the latest successful `completed_at` stands in
    for it. That stamp is wrong in two known cases: an explicit `--date`
    backfill completes today but collected an earlier date, and a run that
    finishes after 00:00 UTC is stamped with the next day. Either would move
    the marker forward and shrink the next window over days never collected.
    So the marker is the EARLIER of that completion date and the latest
    publication date among this source's articles stored by its successful
    runs (`articles.scrape_run_id`). A run stores only items on or before its
    own target date, so that publication date never passes the latest
    target date actually collected: a backfill that collected an earlier
    date (or stored nothing) cannot move it, and a run finishing past
    midnight stored nothing dated the next day. Taking the earlier date can
    only widen the next window (still capped at `max_days`, the source's own
    catch-up bound), never narrow it. With no such
    dated article the completion date is used as before.

    While a page is still owed (`get_unread_pages`), only runs before the one
    that first failed to read it count, so the next window reaches back to it.
    A page is owed for at most `max_days` days; after that it
    no longer holds the marker, whatever it was. If the first run of all failed
    to read it, that run counts.
    """
    from datetime import date as _date
    owed = [page.first_run_id for page in get_unread_pages(source_slug, max_days)
            if page.owed]
    with get_conn() as conn:
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='source_run_results'"
        ).fetchone():
            return None
        params = (source_slug, *CATCHUP_SUCCESS_STATUSES)
        counted = ("source_slug = ? AND status IN (%s)"
                   % ",".join("?" * len(CATCHUP_SUCCESS_STATUSES)))
        latest_run = ("SELECT MAX(completed_at) FROM source_run_results "
                      "WHERE %s AND completed_at IS NOT NULL")
        if owed:
            first = min(owed)
            before = counted + " AND id < %d" % first
            counted = (before if conn.execute(latest_run % before, params).fetchone()[0]
                       else counted + " AND id <= %d" % first)
        stamp = conn.execute(latest_run % counted, params).fetchone()[0]
        if not stamp:
            return None
        latest = conn.execute(
            "SELECT MAX(substr(a.published_date, 1, 10)) FROM articles a "
            "JOIN sources s ON s.id = a.source_id WHERE s.slug = ? "
            "AND a.published_date GLOB "
            "'[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*' "
            "AND a.scrape_run_id IN (SELECT scrape_run_id FROM "
            "source_run_results WHERE " + counted + ")",
            (source_slug, *params),
        ).fetchone()[0]
    completed = _date.fromisoformat(str(stamp)[:10])
    try:
        published = _date.fromisoformat(latest) if latest else None
    except ValueError:
        published = None
    if published is not None and published < completed:
        return published
    return completed


def get_last_success_by_source() -> dict:
    """
    Most recent run in which each source produced a new document.

    Answers "when did this source last actually deliver?" — which a green run
    does not, and which is the question MOD China's four silent weeks needed
    someone to be asking.
    """
    with get_conn() as conn:
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='source_run_results'"
        ).fetchone():
            return {}
        rows = conn.execute(
            """
            SELECT source_slug,
                   MAX(CASE WHEN new_documents > 0 THEN completed_at END)
                       AS last_new_document,
                   MAX(CASE WHEN is_failure = 0 THEN completed_at END)
                       AS last_successful_collection
              FROM source_run_results
             GROUP BY source_slug
            """
        ).fetchall()
    return {r["source_slug"]: dict(r) for r in rows}
