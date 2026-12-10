"""Korea MND processing lane of the shared Daily.

Admitted Korean records (core/korea_corpus_bridge.py) are already rows of the
one `articles` corpus. This lane gives them the shared engine's Korea profile —
relevance, full line-aligned translation, summary and model flag
(analysis/korea_daily.py) — then the automatic QA gate
(processing/korea_translation_qa.py), and writes the result to the same
`articles` columns every desk uses. It is not a second corpus, renderer or
engine: it only selects, pre-checks, dispatches and records.

Properties the pipeline relies on:

  * Separate budget. It runs after the China/Singapore queue with its own cap
    (KOREA_DAILY_PROCESSING_CAP), so Korea can never take a China slot.
  * Free checks first. A record whose stored text or heading no longer matches
    its ledger pin, or that is too large for the translation ceiling, is held
    with a machine reason before any paid call.
  * Once per source version, with a bounded exception: a record held solely
    for unsupported agreement language under an old Korean translation prompt
    receives one corrective attempt after a prompt revision. QA remains
    unchanged; another hold is terminal. The nine kr-qa-v2 holds named in
    QA_V3_RERUN receive one owner-authorized attempt under kr-qa-v3; another
    hold is terminal. All other held, processed,
    not-relevant, and paused rows never receive another call. A crash between
    the articles write and ledger write is repaired without a call.
  * Isolated failures. One record's failure is recorded against that record
    and the lane continues; only an account-level block stops it.
  * Nothing private in logs: identities and machine codes only, never Korean
    text or model output.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from core import processing_state
from core.korea_corpus_bridge import document_heading
from processing import korea_translation_qa as qa

logger = logging.getLogger(__name__)

# Ledger processing states (migrations/versions/m0016_korea_corpus_admissions).
PENDING, RETRYABLE, QA_HELD = "pending", "retryable", "qa_held"
PROCESSED, NOT_RELEVANT, PAUSED = "processed", "not_relevant", "paused"
DISPATCHABLE = (PENDING, RETRYABLE)

# core.processing_state spells the retry state differently from the ledger.
_LEDGER_STATE = {processing_state.RETRIABLE: RETRYABLE,
                 processing_state.PAUSED: PAUSED}

# Owner-authorized (2026-11-01) one-time re-run under kr-qa-v3 of the nine
# production records held under kr-qa-v2: identity -> attempts at the hold.
QA_V3_RERUN = {
    "korea-policy:156785691": 3, "korea-policy:156785888": 3,
    "korea-policy:156786043": 1, "korea-policy:156786154": 1,
    "korea-policy:156786296": 1, "korea-policy:156786587": 1,
    "korea-policy:156786906": 1, "korea-policy:156786935": 1,
    "korea-policy:156786942": 1,
}

# Per-run monetary ceiling of this lane (K3): config/korea_daily_spend.json.
SPEND_CONFIG = Path(__file__).resolve().parent.parent / "config" / "korea_daily_spend.json"
SPEND_SCHEMA = "ipr-korea-daily-spend/1"
#: Slack added to every request-size bound (headers, tool framing, roles).
REQUEST_SLACK_BYTES = 2048

PIN_TEXT_MISMATCH = "pin_text_mismatch"
PIN_HEADING_MISMATCH = "pin_heading_mismatch"


@dataclass
class LaneReport:
    selected: int = 0
    deferred: int = 0
    processed: list = field(default_factory=list)
    not_relevant: list = field(default_factory=list)
    qa_held: list = field(default_factory=list)       # (identity, reasons)
    qa_located: dict = field(default_factory=dict)    # identity -> code@line, logs only
    retryable: list = field(default_factory=list)     # (identity, reason)
    paused: list = field(default_factory=list)
    repaired: list = field(default_factory=list)
    # D3: translation published, summary absent: (identity, summary state, reason)
    translation_only: list = field(default_factory=list)
    blocked: Optional[str] = None
    flagged: int = 0
    spend_capped: int = 0       # records stopped before any call by the ceiling
    reserved_usd: float = 0.0   # worst-case bound of what was dispatched


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _table_exists(conn) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' "
        "AND name='korea_corpus_admissions'").fetchone() is not None


def _has_stage_columns(conn) -> bool:
    """m0026 applied: per-stage accounting columns exist."""
    cols = {r[1] for r in conn.execute(
        "PRAGMA table_info(korea_corpus_admissions)")}
    return {"summary_state", "summary_attempts",
            "translation_original_sha256"} <= cols


def candidates(conn) -> list[dict]:
    """Admitted, still-dispatchable ledger rows with their corpus row, FIFO.

    First-seen order means a late admission is processed on a later Daily and
    no record is starved by newer ones.
    """
    if not _table_exists(conn):
        return []
    from analysis.korea_prompts import TRANSLATION_PROMPT_ID
    # Owner-authorized one-time QA-v3 re-run: each exact identity, only while
    # still held under kr-qa-v2 at its recorded attempt count. Any outcome
    # rewrites qa_version or attempts, so another hold is terminal.
    rerun = " OR ".join(["(k.source_identity = ? AND k.processing_attempts = ?)"]
                        * len(QA_V3_RERUN))
    staged = _has_stage_columns(conn)
    # D3 summary-only retry: the translation already passed and is published;
    # only the summary is still owed.
    stage_cols = ("k.summary_state, k.summary_attempts, "
                  "k.translation_original_sha256, " if staged else
                  "NULL AS summary_state, 0 AS summary_attempts, "
                  "NULL AS translation_original_sha256, ")
    summary_only = ("OR (k.processing_state = 'processed' "
                    "AND k.summary_state = 'retryable') " if staged else "")
    rows = conn.execute(
        "SELECT k.source_identity, k.article_id, k.original_text_sha256, "
        "k.document_heading_sha256, k.processing_state, k.processing_attempts, "
        + stage_cols +
        "a.title_original, a.text_original, a.content_hash, a.analyzed_at, "
        "a.passed_relevance, a.summary_english, a.prompt_version, "
        "a.title_english, a.text_english, a.model_id "
        "FROM korea_corpus_admissions k JOIN articles a ON a.id = k.article_id "
        "WHERE k.state = 'admitted' AND (k.processing_state IN (?, ?) "
        + summary_only +
        "OR (k.processing_state = ? AND k.processing_reason = ? "
        "AND k.processing_attempts = 1 "
        "AND (k.prompt_version IS NULL OR k.prompt_version NOT LIKE ?)) "
        "OR (k.processing_state = ? AND k.qa_version = ? AND (" + rerun + "))) "
        "ORDER BY k.first_seen_at_utc, k.source_identity",
        (PENDING, RETRYABLE, QA_HELD, "qa_agreement_unsupported",
         "%" + TRANSLATION_PROMPT_ID + "%",
         QA_HELD, "kr-qa-v2",
         *(v for pair in QA_V3_RERUN.items() for v in pair))
    ).fetchall()
    return [dict(r) for r in rows]


def pin_hold(row: dict) -> Optional[str]:
    """A reason the stored corpus row no longer matches its ledger pin."""
    text = row.get("text_original") or ""
    pin = row["original_text_sha256"]
    if _sha(text) != pin or row.get("content_hash") != pin:
        return PIN_TEXT_MISMATCH
    found = document_heading(text)
    if (found is None or _sha(found[1]) != row["document_heading_sha256"]
            or row.get("title_original") != found[1]):
        return PIN_HEADING_MISMATCH
    return None


def _set_ledger(conn, identity: str, expected: str, state: str, *,
                attempts: Optional[int] = None, reason: Optional[str] = None,
                versions: Optional[dict] = None) -> bool:
    """Conditional on the row still being admitted and in `expected`."""
    from core.processing_state import now_utc
    versions = versions or {}
    cur = conn.execute(
        "UPDATE korea_corpus_admissions SET processing_state = ?, "
        "processing_attempts = COALESCE(?, processing_attempts), "
        "processing_reason = ?, qa_version = COALESCE(?, qa_version), "
        "glossary_version = COALESCE(?, glossary_version), "
        "prompt_version = COALESCE(?, prompt_version), updated_at_utc = ? "
        "WHERE source_identity = ? AND state = 'admitted' "
        "AND processing_state = ?",
        (state, attempts, reason, versions.get("qa_version"),
         versions.get("glossary_version"), versions.get("prompt_version"),
         now_utc(), identity, expected))
    return cur.rowcount == 1


def _versions(result: Optional[dict]) -> dict:
    return {"qa_version": qa.QA_VERSION,
            "glossary_version": qa.glossary_version(),
            "prompt_version": (result or {}).get("prompt_version")}


# ── Per-run monetary ceiling (deterministic, before any call) ────────────────

def load_spend_ceiling_micro(path: Optional[Path] = None) -> Optional[int]:
    """The lane's per-run ceiling in integer micro-USD, or None (fail closed).

    No environment override: the tracked file is the only source, so raising
    KOREA_DAILY_PROCESSING_CAP can never raise what one run may spend.
    """
    try:
        data = json.loads(Path(path or SPEND_CONFIG).read_text(encoding="utf-8"))
        value = data["max_cost_usd_per_run"]
        if (data.get("schema") != SPEND_SCHEMA or isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value) or not 0 < value <= 25):
            return None
        return int(round(value * 1_000_000))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _call_bound_micro(model: str, request: object, extra_input_tokens: int,
                      max_tokens: int) -> Optional[int]:
    """Worst-case micro-USD of one request: every input byte as a token at
    the cache-write rate (the highest input rate), plus the full output
    ceiling. None for a model with no price on file."""
    from analysis.pricing import estimate_usage_cost_usd
    size = (len(json.dumps(request, ensure_ascii=False).encode("utf-8"))
            + REQUEST_SLACK_BYTES + extra_input_tokens)
    usd = estimate_usage_cost_usd(model, 0, max_tokens, size, 0)
    return None if usd is None else math.ceil(usd * 1_000_000)


def _routed_models(analyzer, task: str) -> list:
    """The models analysis.analyzer.task_route may call for one task."""
    from config import FALLBACK_MODEL
    primary = analyzer.task_model(task)
    return [primary] + ([FALLBACK_MODEL]
                        if FALLBACK_MODEL and FALLBACK_MODEL != primary else [])


def worst_case_record_micro(analyzer, title: str, body: str, profile, *,
                            stored_english: Optional[str] = None,
                            stored_heading: Optional[str] = None) -> Optional[int]:
    """Upper bound, in micro-USD, of every call one record can make.

    Relevance (500 output tokens), the line-aligned translation
    (TRANSLATION_MAX_TOKENS) and the summary, each priced once per model
    task_route may try (primary, then FALLBACK_MODEL). A first-run summary
    reads English the translation produced, bounded by twice the
    translation's output ceiling (heading plus text). A summary-only retry
    (``stored_english``) is priced alone on the exact stored English.
    """
    from analysis.korea_prompts import (
        TRANSLATION_SYSTEM, TRANSLATION_TOOL, translation_messages)
    from analysis.usage import TASK_RELEVANCE, TASK_SUMMARY, TASK_TRANSLATION
    from config import TRANSLATION_MAX_TOKENS
    from core.korea_corpus_bridge import source_lines
    calls = []
    summary_max = 2200 if profile.categories else 1000
    if stored_english is None:
        calls.append((TASK_RELEVANCE, [profile.build_messages(title, body),
                                       profile.system_prompt,
                                       getattr(analyzer, "_RELEVANCE_TOOL", None),
                                       getattr(analyzer, "_DESK_RELEVANCE_TOOL", None)],
                      0, 500))
        calls.append((TASK_TRANSLATION, [
            translation_messages(source_lines(body) or body.split("\n")),
            TRANSLATION_SYSTEM, TRANSLATION_TOOL], 0, TRANSLATION_MAX_TOKENS))
        calls.append((TASK_SUMMARY, [profile.build_analysis_messages("", ""),
                                     profile.analysis_system_prompt],
                      2 * TRANSLATION_MAX_TOKENS, summary_max))
    else:
        calls.append((TASK_SUMMARY, [profile.build_analysis_messages(
            stored_heading or "", stored_english), profile.analysis_system_prompt],
            0, summary_max))
    total = 0
    for task, request, extra, max_tokens in calls:
        for model in _routed_models(analyzer, task):
            bound = _call_bound_micro(model, request, extra, max_tokens)
            if bound is None:
                return None
            total += bound
    return total


def _record_bound(analyzer, row: dict, profile) -> Optional[int]:
    if _summary_only(row):
        return worst_case_record_micro(
            analyzer, row["title_original"], row["text_original"], profile,
            stored_english=row.get("text_english") or "",
            stored_heading=row.get("title_english") or "")
    return worst_case_record_micro(analyzer, row["title_original"],
                                   row["text_original"], profile)


def run(analyzer, *, cap: int, db, profile=None,
        max_output_tokens: Optional[int] = None,
        fatal_error: type = Exception,
        spend_ceiling_micro: Optional[int] = None) -> LaneReport:
    """Process up to `cap` dispatchable Korean records. Never raises for a
    per-record failure; an account-level block is returned in `blocked`.

    `db` is storage.db (its get_conn and article writers). `fatal_error` is
    the analyzer's FatalAPIError. `spend_ceiling_micro` overrides the tracked
    per-run ceiling (config/korea_daily_spend.json) for tests only.
    """
    from config import TRANSLATION_MAX_TOKENS
    from processing.screening import KOREA_PROFILE
    profile = profile or KOREA_PROFILE
    ceiling = max_output_tokens or TRANSLATION_MAX_TOKENS
    report = LaneReport()

    with db.get_conn() as conn:
        rows = candidates(conn)
        dispatch = []
        for row in rows:
            ident, state = row["source_identity"], row["processing_state"]
            # Repair a crash between the articles write and the ledger write:
            # the corpus row already carries the outcome, so no call is due.
            if row.get("analyzed_at") and (row.get("summary_english") or "").strip():
                if _set_ledger(conn, ident, state, PROCESSED, reason=None,
                               versions={"qa_version": qa.QA_VERSION,
                                         "glossary_version": qa.glossary_version(),
                                         "prompt_version": row.get("prompt_version")}):
                    _set_summary(conn, ident, PROCESSED, reason=None)
                    report.repaired.append(ident)
                continue
            if row.get("passed_relevance") == 0:
                if _set_ledger(conn, ident, state, NOT_RELEVANT, reason=None):
                    report.repaired.append(ident)
                continue
            hold = pin_hold(row) or qa.dispatch_hold(
                row["text_original"], max_output_tokens=ceiling)
            if not hold and _summary_only(row):
                hold = stored_translation_hold(row)
            if hold:
                if _set_ledger(conn, ident, state, QA_HELD, reason=hold,
                               versions=_versions(None)):
                    report.qa_held.append((ident, hold))
                continue
            dispatch.append(row)
        conn.commit()

    report.selected = min(len(dispatch), max(cap, 0))
    report.deferred = len(dispatch) - report.selected

    # K3: reserve each record's worst case before its first call; stop before
    # a record that would take the run over the tracked ceiling.
    ceiling_micro = (load_spend_ceiling_micro() if spend_ceiling_micro is None
                     else spend_ceiling_micro)
    reserved = 0
    planned = dispatch[:report.selected]
    for position, row in enumerate(planned):
        bound = (None if ceiling_micro is None
                 else _record_bound(analyzer, row, profile))
        if bound is None or reserved + bound > ceiling_micro:
            report.spend_capped = len(planned) - position
            report.selected = position
            report.deferred += report.spend_capped
            break
        reserved += bound
    report.reserved_usd = reserved / 1_000_000

    for row in planned[:report.selected]:
        ident = row["source_identity"]
        if _summary_only(row):
            if _retry_summary(analyzer, row, profile, db, report, fatal_error):
                break
            continue
        state = row["processing_state"]
        aid, body = row["article_id"], row["text_original"]
        attempts_before = row["processing_attempts"] or 0
        try:
            result = analyzer.analyze_record(row["title_original"], body, profile)
        except fatal_error as exc:
            report.blocked = type(exc).__name__
            # D3: a QA-passed translation made before the block is kept.
            kept = getattr(exc, "korea_translation", None)
            if kept is not None:
                _translation_outcome(db, row, kept, report,
                                     summary=(RETRYABLE, "summary_not_run",
                                              row.get("summary_attempts") or 0))
            break
        except Exception as exc:  # noqa: BLE001 — isolate one record
            logger.error("Korea lane: %s raised %s", ident, type(exc).__name__)
            result = None

        if result is None or (result.get("passed_relevance")
                              and "translation_qa" not in result
                              and not (result.get("text_english") or "").strip()):
            failure = (processing_state.ANALYSIS_FAILED if result is None
                       else processing_state.ANALYSIS_INCOMPLETE)
            disp = processing_state.classify(
                attempts_before=attempts_before, has_body=bool(body.strip()),
                failure=failure)
            ledger_state = _LEDGER_STATE[disp.state]   # never terminal here
            db.record_processing_failure(aid, disp)
            with db.get_conn() as conn:
                _set_ledger(conn, ident, state, ledger_state,
                            attempts=disp.attempts, reason=disp.reason,
                            versions=_versions(result))
            (report.paused if ledger_state == PAUSED
             else report.retryable).append((ident, disp.reason))
            continue

        if not result["passed_relevance"]:
            db.update_relevance(aid, score=result["relevance_score"],
                                reasoning=result["relevance_reasoning"],
                                passed=False)
            with db.get_conn() as conn:
                _set_ledger(conn, ident, state, NOT_RELEVANT, reason=None,
                            attempts=attempts_before + 1,
                            versions=_versions(result))
            report.not_relevant.append(ident)
            continue

        if result.get("summary_failed"):
            # The summary call failed; the translation alone is judged and,
            # if it passes, published without a summary (D3).
            disp = processing_state.classify(
                attempts_before=row.get("summary_attempts") or 0,
                has_body=True, failure=processing_state.ANALYSIS_INCOMPLETE)
            _translation_outcome(db, row, result, report, summary=(
                _LEDGER_STATE[disp.state], disp.reason, disp.attempts))
            continue
        _translation_outcome(db, row, result, report)

    _log(report)
    return report


def _summary_only(row: dict) -> bool:
    return (row.get("processing_state") == PROCESSED
            and row.get("summary_state") == RETRYABLE)


def stored_translation_hold(row: dict) -> Optional[str]:
    """Why a stored translation may not be reused for a summary-only retry.

    Free and fail closed: the translation must be bound to this exact
    original-text digest and must still pass the current translation QA.
    """
    if row.get("translation_original_sha256") != row["original_text_sha256"]:
        return PIN_TEXT_MISMATCH
    english = row.get("text_english") or ""
    if not english.strip():
        return "qa_schema"
    entries = [{"index": i, "text_en": line}
               for i, line in enumerate(english.split("\n"), 1)]
    found = document_heading(row["text_original"])
    checked = qa.check_translation_stage(
        row["text_original"], found[0] if found else -1,
        {"translation_entries": entries, "title_english": row.get("title_english"),
         "text_english": english, "relevance_score": 1.0})
    return None if checked.passed else checked.reason_string()


def _set_summary(conn, identity: str, state: str, *, reason: Optional[str],
                 attempts: Optional[int] = None,
                 translation_sha: Optional[str] = None) -> None:
    """Summary-stage accounting (m0026). No-op on an older schema."""
    from core.processing_state import now_utc
    if not _has_stage_columns(conn):
        return
    conn.execute(
        "UPDATE korea_corpus_admissions SET summary_state = ?, "
        "summary_reason = ?, summary_attempts = COALESCE(?, summary_attempts), "
        "translation_original_sha256 = COALESCE(?, translation_original_sha256), "
        "updated_at_utc = ? WHERE source_identity = ? AND state = 'admitted'",
        (state, reason, attempts, translation_sha, now_utc(), identity))


def _translation_outcome(db, row: dict, result: dict, report: LaneReport, *,
                         summary: Optional[tuple] = None) -> None:
    """Judge a relevant record's translation, then its summary, and store.

    A failed translation holds everything. A passed translation publishes
    (behind the publication gate's own recheck of the stored English) even
    when the summary failed (``summary`` = (state, reason, attempts)) or is
    held by the summary QA; the summary is then absent.
    """
    ident, state = row["source_identity"], row["processing_state"]
    aid, body = row["article_id"], row["text_original"]
    attempts = (row["processing_attempts"] or 0) + 1
    checked = result.get("translation_qa")
    if checked is None:
        checked = qa.check_translation_stage(
            body, result.get("heading_index", -1), result)
    if not checked.passed:
        reasons = checked.reason_string()
        with db.get_conn() as conn:
            _set_ledger(conn, ident, state, QA_HELD, reason=reasons,
                        attempts=attempts, versions=_versions(result))
        report.qa_held.append((ident, reasons))
        report.qa_located[ident] = checked.located_string()
        return

    summary_attempts = row.get("summary_attempts") or 0
    if summary is None:
        summary_qa = qa.check_summary_stage(body, result["text_english"], result)
        summary_attempts += 1
        if summary_qa.passed:
            _store_full(db, row, result, attempts=attempts,
                        summary_attempts=summary_attempts)
            report.processed.append(ident)
            report.flagged += bool(result["is_significant"])
            return
        summary = (QA_HELD, summary_qa.reason_string(), summary_attempts)
        report.qa_located[ident] = summary_qa.located_string()

    summary_state, summary_reason, summary_attempts = summary
    with db.get_conn() as conn:
        conn.execute(
            "UPDATE articles SET relevance_score = ?, relevance_reasoning = ?, "
            "passed_relevance = 1, title_english = ?, text_english = ?, "
            "summary_english = NULL, is_significant = 0, "
            "significance_reasoning = NULL, analyzed_at = NULL, model_id = ?, "
            "prompt_version = ? WHERE id = ?",
            (result["relevance_score"], result["relevance_reasoning"],
             result["title_english"], result["text_english"],
             result["model_id"], result["prompt_version"], aid))
        if _set_ledger(conn, ident, state, PROCESSED, reason=None,
                       attempts=attempts, versions=_versions(result)):
            _set_summary(conn, ident, summary_state, reason=summary_reason,
                         attempts=summary_attempts,
                         translation_sha=row["original_text_sha256"])
    report.translation_only.append((ident, summary_state, summary_reason))


def _store_full(db, row: dict, result: dict, *, attempts: int,
                summary_attempts: int) -> None:
    ident, state, aid = (row["source_identity"], row["processing_state"],
                         row["article_id"])
    db.update_relevance(aid, score=result["relevance_score"],
                        reasoning=result["relevance_reasoning"], passed=True)
    db.update_analysis(
        article_id=aid,
        title_english=result["title_english"],
        text_english=result["text_english"],
        summary_english=result["summary_english"],
        is_significant=result["is_significant"],
        significance_reasoning=result.get("significance_reasoning"),
        categories=[],
        model_id=result["model_id"],
        prompt_version=result["prompt_version"],
    )
    db.clear_processing_failure(aid)
    with db.get_conn() as conn:
        if _set_ledger(conn, ident, state, PROCESSED, reason=None,
                       attempts=attempts, versions=_versions(result)):
            _set_summary(conn, ident, PROCESSED, reason=None,
                         attempts=summary_attempts,
                         translation_sha=row["original_text_sha256"])


def _combined_model(stored: Optional[str], summary_model: Optional[str]) -> Optional[str]:
    """Provenance after a summary-only retry: the stored translation's model(s)
    and the summary model, in record_models' task=model form when mixed."""
    if not summary_model or summary_model == stored:
        return stored
    if not stored:
        return summary_model
    parts = set()
    for value, task in ((stored, "translation"), (summary_model, "summary")):
        parts.update(value.split(";") if "=" in value else [task + "=" + value])
    return ";".join(sorted(parts))


def _retry_summary(analyzer, row: dict, profile, db, report: LaneReport,
                   fatal_error: type) -> bool:
    """One summary-only call on the stored, rechecked translation.

    No relevance or translation call. Returns True on an account-level block.
    """
    from analysis.analyzer import record_models
    from analysis.korea_daily import summarize
    ident, aid = row["source_identity"], row["article_id"]
    heading, text = row["title_english"], row["text_english"]
    attempts_before = row.get("summary_attempts") or 0
    try:
        result = record_models(
            lambda self: summarize(self, heading, text, profile))(analyzer)
    except fatal_error as exc:
        report.blocked = type(exc).__name__
        return True
    except Exception as exc:  # noqa: BLE001 — isolate one record
        logger.error("Korea lane: %s summary raised %s", ident,
                     type(exc).__name__)
        disp = processing_state.classify(
            attempts_before=attempts_before, has_body=True,
            failure=processing_state.ANALYSIS_INCOMPLETE)
        ledger_state = _LEDGER_STATE[disp.state]
        with db.get_conn() as conn:
            _set_summary(conn, ident, ledger_state, reason=disp.reason,
                         attempts=disp.attempts)
        report.translation_only.append((ident, ledger_state, disp.reason))
        return False

    attempts = attempts_before + 1
    checked = qa.check_summary_stage(row["text_original"], text, result)
    if not checked.passed:
        with db.get_conn() as conn:
            _set_summary(conn, ident, QA_HELD, reason=checked.reason_string(),
                         attempts=attempts)
        report.translation_only.append((ident, QA_HELD, checked.reason_string()))
        report.qa_located[ident] = checked.located_string()
        return False
    with db.get_conn() as conn:
        cur = conn.execute(
            "UPDATE articles SET summary_english = ?, is_significant = ?, "
            "significance_reasoning = ?, analyzed_at = datetime('now'), "
            "model_id = ? WHERE id = ? AND text_english = ?",
            (result["summary_english"], int(result["is_significant"]),
             result.get("significance_reasoning"),
             _combined_model(row.get("model_id"), result.get("model_id")),
             aid, text))
        if cur.rowcount != 1:
            # The stored translation changed under the call: count the
            # attempt and hold, never report an unwritten summary as done.
            _set_summary(conn, ident, QA_HELD,
                         reason="summary_translation_changed", attempts=attempts)
    if cur.rowcount != 1:
        report.translation_only.append(
            (ident, QA_HELD, "summary_translation_changed"))
        return False
    with db.get_conn() as conn:
        _set_summary(conn, ident, PROCESSED, reason=None, attempts=attempts)
    db.clear_processing_failure(aid)
    report.processed.append(ident)
    report.flagged += bool(result["is_significant"])
    return False


def _log(report: LaneReport) -> None:
    logger.info(
        "Korea lane: %d dispatched (%d deferred by cap), %d processed "
        "(%d model-flagged), %d not relevant, %d QA-held, %d retryable, "
        "%d paused, %d repaired without a call, %d translation published "
        "without a summary, %d stopped by the per-run spend ceiling "
        "(worst case reserved $%.6f)%s",
        report.selected, report.deferred, len(report.processed), report.flagged,
        len(report.not_relevant), len(report.qa_held), len(report.retryable),
        len(report.paused), len(report.repaired), len(report.translation_only),
        report.spend_capped, report.reserved_usd,
        "; stopped: account-level block" if report.blocked else "")
    if report.spend_capped:
        logger.warning("Korea lane: per-run spend ceiling reached; %d record(s) "
                       "left for a later run without any call",
                       report.spend_capped)
    for ident, reasons in report.qa_held:
        logger.warning("Korea lane QA hold: %s %s", ident,
                       report.qa_located.get(ident, reasons))
    for ident, reason in report.retryable + report.paused:
        logger.warning("Korea lane failure: %s %s", ident, reason)
    for ident, summary_state, reason in report.translation_only:
        logger.warning("Korea lane summary %s: %s %s", summary_state, ident,
                       report.qa_located.get(ident, reason))
