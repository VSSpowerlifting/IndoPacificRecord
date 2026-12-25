"""Governed bridge from released Korean MND originals into the shared corpus.

The bridge is the only writer of Korean MND rows in `articles`. It crawls
nothing and reads no private package: its inputs are the already-public,
SHA-pinned KOGL Type 1 release index (core.korea_published_originals) and the
production metadata admission in `korea_official_source_records`. A record is
admitted only when both agree on identity, official URL, posting date and
original-text digest, the record is MND (never DAPA), and it is not one of
the excluded identities.

Rights authority: permission to carry the original text comes only from the
release-index row itself — its KOGL Type 1 release decision and policy digests
(`release_decision_sha256`, `policy_sha256`), which are pinned in the ledger.
The metadata row's `public_scope == 'official_link_only'` is an identity
cross-check (the same record was admitted as an official link), not a text
licence; a mismatch is held as `korea_metadata_scope_mismatch`.

Excluded identities:

  * the 14 frozen historical references (scripts.admit_korea_standing_original_texts.baseline);
  * the standing research hold (core.korea_private_research_candidates.HOLD_NEWS_IDS);
  * any identity with a reviewed English release, so a reviewed page never
    gets a competing machine version. An English draft handoff receipt alone
    excludes nothing: the draft is unreviewed and unpublished, so it must not
    strand an eligible release. If a reviewed release is published later, the
    machine record is withdrawn (`superseded_by_reviewed_english`).

`title_original` is the document's own headline in the released text, not the
private portal listing title, which has no public release. The headline starts
on the first line after the `배포` distribution timestamp; if that structure is
absent the record is held, never guessed. A headline printed over several lines
is taken whole when the SHA-256 of the official listing title
(`korea_official_source_records.original_title_sha256`) shows which lines it
covers. When the listing words the title differently, nothing in the text says
whether the next line continues the headline or is a subtitle, so only the
first line is taken.

Exactly once per source version: `korea_corpus_admissions` (migration 0016)
pins each admitted identity to its text, release-decision and policy digests.
A replay writes nothing. A later change to an admitted source (digest drift,
removal from the release index, revoked release) withdraws the record from
rendering rather than overwriting it. Hold reasons are fixed machine codes;
no Korean text is ever logged or written to a receipt.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from core.record_corrections import publishing_withdrawals
from core.korea_published_originals import (
    INDEX, ORIGINAL_DIR, is_pdf_derived, read_release_index,
)

ROOT = Path(__file__).resolve().parents[1]
BRIDGE_VERSION = "kr-corpus-bridge-v1"
SOURCE_SLUG = "kr_policy_mnd_releases"
DESK_ID = "korea"
ENGLISH_INDEX = ROOT / "research" / "korea_english_publications.json"
MAX_ADMISSIONS_PER_RUN = 10
HEADING_SEARCH_LINES = 12
HEADING_MAX_CHARS = 200

_DIST_LABEL = "배포"
# MND prints both "2026.10.28.(수)" and "2026.10.29(목)". The final
# date dot is punctuation; the distribution label, weekday and time still
# anchor the heading. Do not infer a heading from an unheaded statement.
_TIMESTAMP = re.compile(
    r"(?:19|20)[0-9]{2}\.\s*[0-9]{1,2}\.\s*[0-9]{1,2}\.?\s*"
    r"\([월화수목금토일]\)\s*[0-9]{1,2}:[0-9]{2}\Z")
_HANGUL = re.compile(r"[가-힣]")
_NOT_HEADING = ("-", "□", "○", "※", "▲", "◆", "■", "*", "<", "[")
# How the portal listing prints a title that the document writes differently:
# straight quotes, and one kind of mark dropped or replaced. Used only to
# compare digests; the stored headline keeps the document's own characters.
_STRAIGHT_QUOTES = str.maketrans("“”‘’", "\"\"''")
_LISTING_MARKS = (("·", ""), ("·", "-"), (",", ""), ("!", ""))
_IDENTITY = re.compile(r"korea-policy:[0-9]{9}\Z")


class BridgeHold(ValueError):
    """Whole-run refusal. Static machine codes only, never source content."""


def _require(ok: bool, reason: str) -> None:
    if not ok:
        raise BridgeHold(reason)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# Every Korea consumer splits a released text the same way: the bridge's
# heading index, the line-numbered translation payload, the QA gate and the
# benchmark. Plain "\n" only. str.splitlines() also breaks on \r, \x0b, \x85,
# \u2028 and others, which would silently shift line numbers between those
# consumers, so a text containing one is refused rather than guessed at.
_OTHER_SEPARATORS = re.compile("[\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]")


def source_lines(text: str):
    """The document's lines (0-based list), or None for unsupported breaks."""
    if not isinstance(text, str) or _OTHER_SEPARATORS.search(text):
        return None
    return text.split("\n")


def headline_runs(text: str):
    """[(line numbers, their lines)] the headline can cover, first line first.

    Every run of whole lines between the distribution timestamp and the first
    blank line or line opening with a bullet. Empty when the text has no
    identifiable headline.
    """
    lines = source_lines(text)
    if lines is None:
        return []
    window = [line.strip() for line in lines[:HEADING_SEARCH_LINES]]
    try:
        label = window.index(_DIST_LABEL)
    except ValueError:
        return []
    if label + 1 >= len(window) or not _TIMESTAMP.fullmatch(window[label + 1]):
        return []
    start = label + 2
    while start < len(window) and not window[start]:
        start += 1
    end = start
    while (end < len(window) and window[end]
           and not window[end].startswith(_NOT_HEADING)):
        end += 1
    runs = [(range(first, last), window[first:last])
            for first in range(start, end) for last in range(first + 1, end + 1)]
    usable = [run for run in runs if _HANGUL.search(" ".join(run[1]))
              and len(" ".join(run[1])) <= HEADING_MAX_CHARS]
    # Without a usable first line the record is held, as an unheaded statement.
    return usable if usable and usable[0][0] == range(start, start + 1) else []


def _listing_digests(lines: List[str]):
    """SHA-256 of each way the portal listing prints a title of these lines."""
    for joint in (" ", "  "):
        title = joint.join(lines)
        for spelling in (title, title.translate(_STRAIGHT_QUOTES)):
            yield _sha(spelling)
            for mark, shown in _LISTING_MARKS:
                yield _sha(spelling.replace(mark, shown))


def listed_run(runs, title_sha256: Optional[str]):
    """The run whose lines are the official listing title, or None."""
    return next((run for run in runs if title_sha256 is not None
                 and title_sha256 in _listing_digests(run[1])), None)


def document_heading(text: str, title_sha256: Optional[str] = None):
    """(line_index, heading) of the released document, or None.

    Anchored on the exact `배포` label, not the first timestamp: the 보도시점
    embargo line can carry its own timestamp (e.g. 156785286). The index is
    0-based into source_lines(); translation entries are 1-based (index + 1).

    `title_sha256` is the digest of the official listing title. The heading is
    the lines it matches, joined by a space, or else the first line alone.
    """
    runs = headline_runs(text)
    if not runs:
        return None
    at, lines = listed_run(runs, title_sha256) or runs[0]
    return at[0], " ".join(lines)


def heading_lines(text: str, heading: Optional[str]) -> Optional[range]:
    """The 0-based line numbers a stored heading was taken from, or None."""
    return next((at for at, lines in headline_runs(text)
                 if " ".join(lines) == heading), None)


# ── excluded identities ───────────────────────────────────────────────────────

def _english_identities(english_index: Path) -> set:
    """Published reviewed English releases. Unreadable → refuse."""
    found = set()
    for path, key in ((english_index, "releases"),):
        _require(path.is_file() and not path.is_symlink(),
                 "korea_english_registry_unavailable")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise BridgeHold("korea_english_registry_invalid") from None
        rows = payload.get(key) if isinstance(payload, dict) else None
        _require(isinstance(rows, list), "korea_english_registry_invalid")
        for row in rows:
            ident = row.get("source_identity") if isinstance(row, dict) else None
            _require(isinstance(ident, str), "korea_english_registry_invalid")
            found.add(ident)
    return found


def excluded_identities(*, english_index: Path = ENGLISH_INDEX,
                        frozen: Optional[Iterable[str]] = None) -> Dict[str, str]:
    """{identity: exclusion code}; never bridged, never ledgered."""
    from core.korea_private_research_candidates import HOLD_NEWS_IDS
    if frozen is None:
        from scripts.admit_korea_standing_original_texts import baseline
        frozen = baseline()
    out = {ident: "excluded_frozen_baseline" for ident in frozen}
    for ident in _english_identities(english_index):
        out.setdefault(ident, "excluded_reviewed_english")
    for news_id in HOLD_NEWS_IDS:
        out["korea-policy:" + news_id] = "excluded_research_hold"
    return out


# ── activation gates ──────────────────────────────────────────────────────────

def source_row(conn: sqlite3.Connection):
    return conn.execute(
        "SELECT id, desk_id, enabled, access_method FROM sources WHERE slug=?",
        (SOURCE_SLUG,)).fetchone()


def check_gates(conn: sqlite3.Connection, *, registry=None) -> int:
    """Return the source id, or refuse unless the Korea desk is activated.

    Activation is the owner-approved desks/korea manifest (synced into
    `sources` by the migration runner) plus a live registry entry. Neither
    exists before the activation change, so the bridge cannot write.
    """
    _require(conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' "
        "AND name='korea_corpus_admissions'").fetchone() is not None,
        "korea_corpus_ledger_missing")
    row = source_row(conn)
    _require(row is not None, "korea_source_not_registered")
    _require(row[1] == DESK_ID and row[2] == 1 and row[3] == "manual",
             "korea_source_not_activated")
    if registry is None:
        from core.desk_registry import get_desk_registry
        registry = get_desk_registry()
    entry = registry.get(DESK_ID)
    _require(entry is not None and entry.status == "live"
             and bool(entry.manifest_path), "korea_desk_not_live")
    return row[0]


# ── planning ──────────────────────────────────────────────────────────────────

def _db_records(conn: sqlite3.Connection) -> Dict[str, sqlite3.Row]:
    cur = conn.execute(
        "SELECT source_identity, canonical_official_url, publisher_posted_date, "
        "original_text_sha256, original_title_sha256, official_issuer, "
        "public_scope FROM korea_official_source_records")
    cols = [c[0] for c in cur.description]
    return {r[0]: dict(zip(cols, r)) for r in cur.fetchall()}


def _ledger(conn: sqlite3.Connection) -> Dict[str, dict]:
    cur = conn.execute("SELECT * FROM korea_corpus_admissions")
    cols = [c[0] for c in cur.description]
    return {r[0]: dict(zip(cols, r)) for r in cur.fetchall()}


def _candidate_hold(rec: dict, db: Optional[dict]) -> Optional[str]:
    if db is None:
        return "korea_metadata_admission_missing"
    if db["official_issuer"] != "kr_mnd":
        return "korea_issuer_not_mnd"
    if db["public_scope"] != "official_link_only":
        return "korea_metadata_scope_mismatch"
    if db["canonical_official_url"] != rec["official_url"]:
        return "korea_official_url_mismatch"
    if db["publisher_posted_date"] != rec["publisher_posted_date"]:
        return "korea_posted_date_mismatch"
    if db["original_text_sha256"] != rec["original_text_sha256"]:
        return "korea_original_text_digest_mismatch"
    if document_heading(rec["text_original"]) is None:
        return "korea_heading_unidentifiable"
    return None


def plan(conn: sqlite3.Connection, *, index=INDEX, original_dir=ORIGINAL_DIR,
         excluded: Optional[Dict[str, str]] = None) -> List[dict]:
    """Pure decision list. Reads only; the index failing closed raises."""
    released = read_release_index(index=index, original_dir=original_dir)
    if excluded is None:
        excluded = excluded_identities()
    db = _db_records(conn)
    ledger = _ledger(conn)
    by_id = {r["source_identity"]: r for r in released}
    decisions = []

    for ident, row in sorted(ledger.items()):
        if row["state"] != "admitted":
            continue
        rec, meta = by_id.get(ident), db.get(ident)
        reason = None
        if rec is None:
            reason = "source_withdrawn_from_release_index"
        elif excluded.get(ident) == "excluded_reviewed_english":
            reason = "superseded_by_reviewed_english"
        elif meta is None or meta["public_scope"] != "official_link_only":
            reason = "source_release_revoked"
        elif (rec["original_text_sha256"] != row["original_text_sha256"]
              or meta["original_text_sha256"] != row["original_text_sha256"]
              or rec["release_decision_sha256"] != row["release_decision_sha256"]
              or rec["policy_sha256"] != row["policy_sha256"]):
            reason = "source_version_changed"
        elif _sha(rec["text_original"]) != row["original_text_sha256"]:
            reason = "source_version_changed"
        decisions.append({"source_identity": ident,
                          "action": "withdraw" if reason else "unchanged",
                          "reason": reason, "article_id": row["article_id"]})

    for rec in sorted(released, key=lambda r: r["source_identity"]):
        ident = rec["source_identity"]
        prior = ledger.get(ident)
        if prior is not None and prior["state"] in ("admitted", "withdrawn"):
            continue
        if ident in excluded:
            decisions.append({"source_identity": ident, "action": "excluded",
                              "reason": excluded[ident]})
            continue
        if is_pdf_derived(rec):
            # Founder decision 2: bridged rows feed the shared model queue;
            # an original extracted from an MND PDF never does.
            decisions.append({"source_identity": ident, "action": "excluded",
                              "reason": "excluded_pdf_derived_original"})
            continue
        if not _IDENTITY.fullmatch(ident):
            decisions.append({"source_identity": ident, "action": "excluded",
                              "reason": "excluded_not_mnd_identity"})
            continue
        meta = db.get(ident)
        reason = _candidate_hold(rec, meta)
        decision = {"source_identity": ident,
                    "action": "hold" if reason else "admit",
                    "reason": reason, "_record": {
                        **rec, "original_title_sha256":
                        meta["original_title_sha256"] if meta else None}}
        decisions.append(decision)
    return decisions


# ── applying ──────────────────────────────────────────────────────────────────

def _ledger_values(rec: dict, now: str) -> dict:
    found = document_heading(rec["text_original"], rec["original_title_sha256"])
    return {
        "source_identity": rec["source_identity"],
        "canonical_official_url": rec["official_url"],
        "publisher_posted_date": rec["publisher_posted_date"],
        "original_text_sha256": rec["original_text_sha256"],
        "document_heading_sha256": _sha(found[1]) if found else None,
        "release_decision_sha256": rec["release_decision_sha256"],
        "policy_sha256": rec["policy_sha256"],
        "bridge_version": BRIDGE_VERSION,
        "updated_at_utc": now,
    }


def _upsert_hold(conn, rec: dict, reason: str, now: str) -> None:
    vals = _ledger_values(rec, now)
    conn.execute(
        "INSERT INTO korea_corpus_admissions (source_identity, "
        "canonical_official_url, publisher_posted_date, original_text_sha256, "
        "document_heading_sha256, release_decision_sha256, policy_sha256, "
        "bridge_version, state, hold_reason, first_seen_at_utc, updated_at_utc) "
        "VALUES (:source_identity, :canonical_official_url, "
        ":publisher_posted_date, :original_text_sha256, "
        ":document_heading_sha256, :release_decision_sha256, :policy_sha256, "
        ":bridge_version, 'held', :reason, :updated_at_utc, :updated_at_utc) "
        "ON CONFLICT(source_identity) DO UPDATE SET "
        "canonical_official_url=excluded.canonical_official_url, "
        "publisher_posted_date=excluded.publisher_posted_date, "
        "original_text_sha256=excluded.original_text_sha256, "
        "document_heading_sha256=excluded.document_heading_sha256, "
        "release_decision_sha256=excluded.release_decision_sha256, "
        "policy_sha256=excluded.policy_sha256, "
        "bridge_version=excluded.bridge_version, hold_reason=excluded.hold_reason, "
        "updated_at_utc=CASE WHEN korea_corpus_admissions.hold_reason IS "
        "excluded.hold_reason AND korea_corpus_admissions.original_text_sha256 = "
        "excluded.original_text_sha256 THEN korea_corpus_admissions.updated_at_utc "
        "ELSE excluded.updated_at_utc END "
        "WHERE korea_corpus_admissions.state = 'held'",
        {**vals, "reason": reason})


def _admit(conn, rec: dict, source_id: int, run_id: Optional[int], now: str):
    from core.retired_article_urls import is_retired, next_available_article_id
    url = rec["official_url"]
    if is_retired(conn, url):
        return None, "korea_url_retired"
    if conn.execute("SELECT 1 FROM articles WHERE url=?", (url,)).fetchone():
        return None, "korea_url_already_in_corpus"
    _, heading = document_heading(rec["text_original"],
                                  rec["original_title_sha256"])
    article_id = next_available_article_id(conn)
    conn.execute(
        "INSERT INTO articles (id, url, content_hash, source_id, scrape_run_id, "
        "title_original, text_original, published_date) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (article_id, url, rec["original_text_sha256"], source_id, run_id,
         heading, rec["text_original"], rec["publisher_posted_date"]))
    vals = _ledger_values(rec, now)
    conn.execute(
        "INSERT INTO korea_corpus_admissions (source_identity, article_id, "
        "canonical_official_url, publisher_posted_date, original_text_sha256, "
        "document_heading_sha256, release_decision_sha256, policy_sha256, "
        "bridge_version, state, first_seen_at_utc, updated_at_utc) "
        "VALUES (:source_identity, :article_id, :canonical_official_url, "
        ":publisher_posted_date, :original_text_sha256, "
        ":document_heading_sha256, :release_decision_sha256, :policy_sha256, "
        ":bridge_version, 'admitted', :updated_at_utc, :updated_at_utc) "
        "ON CONFLICT(source_identity) DO UPDATE SET "
        "article_id=excluded.article_id, state='admitted', hold_reason=NULL, "
        "original_text_sha256=excluded.original_text_sha256, "
        "document_heading_sha256=excluded.document_heading_sha256, "
        "release_decision_sha256=excluded.release_decision_sha256, "
        "policy_sha256=excluded.policy_sha256, "
        "bridge_version=excluded.bridge_version, "
        "updated_at_utc=excluded.updated_at_utc "
        "WHERE korea_corpus_admissions.state = 'held'",
        {**vals, "article_id": article_id})
    return article_id, None


def apply(conn: sqlite3.Connection, *, run_id: Optional[int] = None,
          index=INDEX, original_dir=ORIGINAL_DIR,
          excluded: Optional[Dict[str, str]] = None, registry=None,
          max_admissions: int = MAX_ADMISSIONS_PER_RUN) -> dict:
    """One all-or-nothing transaction. Returns a receipt with no source text."""
    source_id = check_gates(conn, registry=registry)
    decisions = plan(conn, index=index, original_dir=original_dir,
                     excluded=excluded)
    now = _now()
    receipt = {"bridge_version": BRIDGE_VERSION, "admitted": [], "held": [],
               "withdrawn": [], "excluded": [], "unchanged": [], "deferred": []}
    conn.execute("BEGIN IMMEDIATE")
    try:
        for d in decisions:
            ident, action = d["source_identity"], d["action"]
            if action == "unchanged":
                receipt["unchanged"].append(ident)
            elif action == "excluded":
                receipt["excluded"].append({"source_identity": ident,
                                            "reason": d["reason"]})
            elif action == "withdraw":
                conn.execute(
                    "UPDATE korea_corpus_admissions SET state='withdrawn', "
                    "hold_reason=?, updated_at_utc=? WHERE source_identity=? "
                    "AND state='admitted'", (d["reason"], now, ident))
                receipt["withdrawn"].append({"source_identity": ident,
                                             "article_id": d["article_id"],
                                             "reason": d["reason"]})
            elif action == "hold":
                _upsert_hold(conn, d["_record"], d["reason"], now)
                receipt["held"].append({"source_identity": ident,
                                        "reason": d["reason"]})
            elif action == "admit":
                if len(receipt["admitted"]) >= max_admissions:
                    # Bounded per run; the next Daily continues.
                    receipt["deferred"].append(ident)
                    continue
                article_id, reason = _admit(conn, d["_record"], source_id,
                                            run_id, now)
                if reason:
                    _upsert_hold(conn, d["_record"], reason, now)
                    receipt["held"].append({"source_identity": ident,
                                            "reason": reason})
                else:
                    receipt["admitted"].append({"source_identity": ident,
                                                "article_id": article_id})
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return receipt


def renderable_article_ids(conn: sqlite3.Connection) -> set:
    """Korea corpus rows that may render: admitted and still pinned."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                    "AND name='korea_corpus_admissions'").fetchone() is None:
        return set()
    return {r[0] for r in conn.execute(
        "SELECT article_id FROM korea_corpus_admissions "
        "WHERE state='admitted' AND article_id IS NOT NULL")}


def withdrawn_article_ids(conn: sqlite3.Connection) -> set:
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                    "AND name='korea_corpus_admissions'").fetchone() is None:
        return set()
    return {r[0] for r in conn.execute(
        "SELECT article_id FROM korea_corpus_admissions "
        "WHERE state='withdrawn' AND article_id IS NOT NULL")}


# Ledger processing states whose English (machine) fields a reader may see.
# Everything else - pending, retryable, QA-held, paused - would render with the
# generic "awaiting screening" label, which is not what happened to it.
PUBLISHABLE_PROCESSING = ("processed", "not_relevant")

# Honest reader labels for an admitted row whose released original is shown
# but whose English is not (yet) publishable.
ENGLISH_STATUS_LABELS = {
    "pending": "English pending",
    "retryable": "English retrying",
    "qa_held": "English held for QA",
    "paused": "English paused",
}

# The page knows only the ledger state, not whether the model ever screened the
# release (pre-dispatch holds never reach it; post-model QA holds did), so
# neither text makes a screening claim in either direction.
ENGLISH_WITHHELD_NOTE = ("The official Korean release is preserved; no English "
                         "for it has passed IPR checks, so none is published.")
_NOTHING_PUBLISHED = (" No machine screening result, translation, summary or "
                      "analysis is published for this record.")
ENGLISH_STATUS_DEFINITIONS = {
    "pending": "English processing of this release has not yet produced a result."
               + _NOTHING_PUBLISHED,
    "retryable": "English processing of this release did not complete and will "
                 "be retried." + _NOTHING_PUBLISHED,
    "qa_held": "IPR's translation checks are holding the English for this "
               "release, so it is not published." + _NOTHING_PUBLISHED,
    "paused": "English processing of this release did not complete and is "
              "paused." + _NOTHING_PUBLISHED,
}
assert set(ENGLISH_STATUS_DEFINITIONS) == set(ENGLISH_STATUS_LABELS)


def released_original_digests() -> Dict[str, str]:
    """``{source_identity: original_text_sha256}`` of the released originals.

    ``read_release_index`` re-hashes every released ``.txt`` against its
    index row, so a digest returned here is the hash of bytes actually on
    disk. Fails closed: an unreadable or drifted registry releases nothing.
    """
    try:
        return {r["source_identity"]: r["original_text_sha256"]
                for r in read_release_index()}
    except ValueError:
        return {}


def english_recheck_failures(rows, article_ids) -> set:
    """Article ids whose stored English no longer passes the translation QA.

    ``rows`` is publication_gate_detail's positional query helper. Missing or
    misaligned English fails closed.
    """
    if not article_ids:
        return set()
    # A schema with no stored English columns can carry no English to show,
    # so there is nothing for this gate to hold.
    cols = {r[1] for r in rows("PRAGMA table_info(articles)")}
    if not {"text_original", "text_english"} <= cols:
        return set()
    from processing import korea_translation_qa as qa
    failed = set(article_ids)
    for aid, original, english in rows(
            "SELECT id, text_original, text_english FROM articles "
            "WHERE id IN (%s)" % ",".join(str(int(i)) for i in article_ids)):
        if not (original or "").strip() or not (english or "").strip():
            continue
        entries = [{"index": i, "text_en": line}
                   for i, line in enumerate(english.split("\n"), 1)]
        if qa.check_translation(original, entries).passed:
            failed.discard(aid)
    return failed


def publication_gate_detail(conn: sqlite3.Connection, released=None,
                            excluded=None):
    """``(publishable, hidden, english_held)`` for the Korea desk.

    ``publishable``: ``{article_id: source_identity}`` for admitted, pinned
    rows that either finished processing or whose released KOGL original
    (same identity AND same original-text digest) exists. ``english_held``:
    ``{article_id: processing_state}`` for the latter group that has NOT
    finished processing - they render a Record around the released original
    and never show English machine fields. An excluded identity (frozen
    baseline, reviewed English, research hold) never enters that second
    group; a FINISHED excluded row still reaches ``publishable`` so the
    renderer's excluded-identity refusal keeps firing. ``released`` and
    ``excluded`` override the registries for tests.

    A withdrawn record (core/record_corrections.py) of ANY desk is hidden
    too: every reader of stored articles already subtracts ``hidden``.
    """
    def rows(sql, params=()):
        # Positional rows whatever row factory the caller's connection uses
        # (the renderer reads through a dict factory).
        cur = conn.cursor()
        cur.row_factory = None
        return cur.execute(sql, params).fetchall()

    withdrawn = tuple(publishing_withdrawals())
    gone = {r[0] for r in rows(
        "SELECT id FROM articles WHERE url IN (%s)" % ",".join("?" * len(withdrawn)),
        withdrawn)} if withdrawn else set()
    korea = {r[0] for r in rows(
        "SELECT a.id FROM articles a JOIN sources s ON s.id = a.source_id "
        "WHERE s.desk_id = ? OR s.slug = ?", (DESK_ID, SOURCE_SLUG))}
    if not korea:
        return {}, gone, {}
    publishable, english_held = {}, {}
    if rows("SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='korea_corpus_admissions'"):
        # A ledger without the digest column (an older schema) cannot prove
        # a released original matches, so its unfinished rows stay hidden.
        cols = {r[1] for r in rows("PRAGMA table_info(korea_corpus_admissions)")}
        digest_col = ("original_text_sha256" if "original_text_sha256" in cols
                      else "NULL")
        admitted = [r for r in rows(
            "SELECT article_id, source_identity, processing_state, "
            + digest_col + " FROM korea_corpus_admissions "
            "WHERE state = 'admitted' AND article_id IS NOT NULL")
            if r[0] in korea]
        # Publish gate on the stored English itself (D4): a "processed" row
        # publishes only while its stored line-aligned translation still passes
        # the current QA gate. Anything else (a crash-repaired row, a row
        # written outside the lane, a stricter gate) is held as qa_held.
        recheck = english_recheck_failures(
            rows, [r[0] for r in admitted if r[2] == "processed"])
        # A stored translation bound (m0026) to a different original-text
        # digest than the row's pin is never shown, whatever its QA says.
        if {"translation_original_sha256", "original_text_sha256"} <= cols:
            recheck |= {r[0] for r in rows(
                "SELECT article_id FROM korea_corpus_admissions "
                "WHERE translation_original_sha256 IS NOT NULL "
                "AND translation_original_sha256 != original_text_sha256 "
                "AND article_id IS NOT NULL")}
        admitted = [(aid, ident, "qa_held" if aid in recheck else proc, digest)
                    for aid, ident, proc, digest in admitted]
        unfinished = any(r[2] not in PUBLISHABLE_PROCESSING for r in admitted)
        if released is None and unfinished:
            released = released_original_digests()
        if excluded is None and unfinished:
            # The frozen baseline straight from the two public registries
            # (what scripts.admit_korea_standing_original_texts.baseline
            # reads) so every gate consumer, including light verifiers, avoids
            # importing the KOGL replay stack.
            from core.korea_additional_public_links import (
                load_additional_korea_official_links)
            from core.korea_public_bibliography import load_public_korea_links
            previous = (load_public_korea_links()
                        + load_additional_korea_official_links())
            frozen = {row["source_identity"] for row in previous}
            # Same drift guard as baseline(): exactly the 14 frozen references.
            _require(len(previous) == len(frozen) == 14,
                     "historical_korea_original_frontier_drift")
            excluded = excluded_identities(frozen=frozen)
        released, excluded = released or {}, excluded or {}
        for aid, ident, proc, digest in admitted:
            if proc in PUBLISHABLE_PROCESSING:
                publishable[aid] = ident
            elif (proc in ENGLISH_STATUS_LABELS and ident not in excluded
                    and digest and released.get(ident) == digest):
                publishable[aid] = ident
                english_held[aid] = proc
    for aid in gone:
        publishable.pop(aid, None)
        english_held.pop(aid, None)
    return publishable, (korea - set(publishable)) | gone, english_held


def publication_gate(conn: sqlite3.Connection, released=None, excluded=None):
    """Which Korea-desk corpus rows a renderer may show.

    Returns ``(publishable, hidden)``: ``{article_id: source_identity}`` for
    rows that are admitted, still pinned and either finished processing or
    backed by a released, hash-matching original, and the set of every other
    Korea-desk article id. Fail closed: a Korea-desk row with no ledger entry
    (one that bypassed the bridge) is hidden, not shown. Other desks are
    untouched; with no Korea rows ``hidden`` is empty.
    """
    publishable, hidden, _ = publication_gate_detail(conn, released, excluded)
    return publishable, hidden


def hidden_predicate(hidden, alias: str = "a") -> str:
    """SQL that keeps an `articles` row unless the gate hides it.

    Article ids are integers from the database itself, so they are inlined;
    with nothing hidden the predicate is the constant ``1=1`` and every other
    desk's query is unchanged in effect.
    """
    if not hidden:
        return "1=1"
    return "%s.id NOT IN (%s)" % (
        alias, ",".join(str(int(i)) for i in sorted(hidden)))
