"""Owner-approved corrections and withdrawals of published Records.

A correction replaces only the public explanation of one Record, under an
owner decision named in the entry. It is pinned to that Record's signed row
(evidence, quality and policy hashes) and to the SHA-256 of the superseded
machine summary. The signed row and its private envelope are never altered:
the superseded text stays in that history and is not republished. A Record with
a configured correction also publishes no second machine note about the same
text (``flag_reason``, or ``significance_reasoning`` for a stored article),
whether or not the correction applies: the note is left out, not rewritten, and
the stored copy is kept.

The corrected text must pass the same public-output contract as the machine
text it replaces (``validate_output``: length, source holds, word limit). If
any pin drifts, the Record withholds its explanation and falls back to its
metadata page at the same URL, so neither the superseded nor a new,
unreviewed explanation reappears for that identity.

An entry may instead name a stored article by ``article_id``. It replaces
the machine summary the site prints for that article and is pinned to the
article's ``content_hash`` and to the SHA-256 of the summary it supersedes.
The database row is not altered. If either pin no longer matches, or the new
text states an unattributed territorial claim, the correction is not applied:
no summary or second machine note is printed and the build logs which check
failed. The same rule is
applied to the ``data/articles.json`` export that the renderer carries forward.

A withdrawal takes one official URL off the public site. On the site it applies
only to the publisher (scripts/publish_site.py), the one writer of that site: its
readers skip the address and each page it had shows a dated notice. Brief drafting
reads the same list and does not offer a withdrawn Record. A plain render, the
tests, Daily's commit and the admission workflows see the whole corpus. No row,
text or history is deleted, so removing the entry restores the Record. This
hides a Record; it does not erase it from the public repository.
"""
import datetime
import hashlib
import json
import logging
import os
import re
import sqlite3
from collections import Counter
from pathlib import Path

from analysis.attribution import unattributed_sentences

logger = logging.getLogger(__name__)

PATH = Path(__file__).resolve().parent.parent / "config" / "record_corrections.json"
PINS = ("metadata_version_sha256", "content_sha256", "capture_sha256",
        "source_git_commit", "quality_sha256", "policy_sha256")
_FIELDS = {"source_family", "source_identity", "corrected_on", "decision", "pins",
           "superseded_summary_sha256", "summary", "notice"}
_ARTICLE_FIELDS = {"article_id", "corrected_on", "decision", "pins",
                   "superseded_summary_sha256", "summary", "notice"}


def _sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _entries(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))["corrections"]


def _is_article(c):
    return type(c) is dict and "article_id" in c


def _checked(c, fields, pins, not_text):
    if (type(c) is not dict or set(c) != fields or type(c["pins"]) is not dict
            or set(c["pins"]) != set(pins)
            or not all(type(c[k]) is str and c[k].strip() for k in fields - not_text)):
        raise ValueError("record_correction_schema_invalid")
    datetime.date.fromisoformat(c["corrected_on"])
    if not c["decision"].startswith("DECISION_LOG.md: "):
        raise ValueError("record_correction_decision_missing")


def load_corrections(path=PATH):
    """{(family, identity): entry}; a malformed file is an error, not a skip."""
    result = {}
    for c in _entries(path):
        if _is_article(c):
            continue
        _checked(c, _FIELDS, PINS, {"pins"})
        key = (c["source_family"], c["source_identity"])
        if key in result:
            raise ValueError("record_correction_duplicate")
        result[key] = c
    return result


def load_article_corrections(path=PATH):
    """{article id: entry} for the entries that name a stored article."""
    result = {}
    for c in _entries(path):
        if not _is_article(c):
            continue
        _checked(c, _ARTICLE_FIELDS, ("content_hash",), {"pins", "article_id"})
        if type(c["article_id"]) is not int:
            raise ValueError("record_correction_schema_invalid")
        if c["article_id"] in result:
            raise ValueError("record_correction_duplicate")
        result[c["article_id"]] = c
    return result


_WITHDRAWAL_FIELDS = {"source_url", "withdrawn_on", "decision", "notice"}
#: Set to "1" only by scripts/publish_site.py, for its render and its checks.
PUBLISHING = "IPR_APPLY_WITHDRAWALS"


def load_withdrawals(path=None):
    """{official URL: entry} as configured. A mistake is an error, not a skip."""
    path = Path(path or PATH)

    def refuse(what):
        raise ValueError("config/record_corrections.json: " + what)

    def once(pairs):
        for key, count in Counter(key for key, _ in pairs).items():
            if count > 1:
                refuse('"%s" is written twice in the same group, so one would be lost. '
                       "Join them into one." % key)
        return dict(pairs)

    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=once)
    except json.JSONDecodeError as error:
        refuse("the file is not valid JSON at line %d. Check the commas and quotation marks."
               % error.lineno)
    # A missing or misspelled list would otherwise put every withdrawn Record back.
    if type(data) is not dict or type(data.get("withdrawals")) is not list:
        refuse('"withdrawals" must be a list. Write [] when nothing is withdrawn.')
    result = {}
    for number, w in enumerate(data["withdrawals"], 1):
        where = "withdrawal %d: " % number
        if (type(w) is not dict or set(w) != _WITHDRAWAL_FIELDS
                or not all(type(v) is str and v and v == v.strip() for v in w.values())):
            refuse(where + "give exactly source_url, withdrawn_on, decision and notice, each "
                   "as text with no space at either end.")
        if not w["source_url"].startswith(("https://", "http://")):
            refuse(where + "source_url must be the official address, starting with http.")
        try:
            # Python also reads 20261225 and 2026-W52-4, which no page can print.
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", w["withdrawn_on"]):
                raise ValueError
            datetime.date.fromisoformat(w["withdrawn_on"])
        except ValueError:
            refuse(where + "write withdrawn_on as YYYY-MM-DD.")
        if not w["decision"].startswith("DECISION_LOG.md: "):
            refuse(where + "decision must be 'DECISION_LOG.md: ' followed by the heading.")
        notice = w["notice"]
        # A template mark, markup or a path in a notice holds the whole site.
        if not notice.isprintable() or set("{}<>/\\") & set(notice):
            refuse(where + "write the notice in plain words, with no line break or hidden "
                   "character and none of { } < > / \\ (so no web address).")
        if (len(notice) > 240 or not notice.endswith(".")
                or len(re.split(r"(?<=[.!?])\s+", notice)) > 2):
            refuse(where + "notice must be one or two short sentences (240 characters at "
                   "most) ending with a full stop.")
        if w["source_url"] in result:
            refuse(where + "this address already has an entry. Remove one.")
        result[w["source_url"]] = w
    return result


def publishing_withdrawals():
    """What this run leaves off: the configured list for the publisher, else nothing."""
    return load_withdrawals() if os.environ.get(PUBLISHING) == "1" else {}


def not_withdrawn(rows, field="source_url"):
    """``rows`` without those whose official URL this run leaves off."""
    withdrawn = publishing_withdrawals()
    return [r for r in rows if r[field] not in withdrawn]


def drop_from_export(path, withdrawn):
    """Take withdrawn entries out of a served copy of ``data/articles.json``.

    Only the publisher calls this, on its throwaway checkout. The committed
    export is never changed, so removing the withdrawal restores the entry.
    """
    path = Path(path)
    if not withdrawn or not path.exists():
        return
    entries = json.loads(path.read_text(encoding="utf-8"))
    kept = [e for e in entries if e["url"] not in withdrawn]
    if len(kept) != len(entries):
        path.write_text(json.dumps(kept, ensure_ascii=False, separators=(",", ":")),
                        encoding="utf-8")


def apply_to_article(rec, corrections):
    """Set the summary a page prints for one stored article, in place.

    ``rec`` carries ``id``, ``content_hash`` and the stored ``summary_english``.
    """
    c = corrections.get(rec["id"])
    if c is None:
        return
    # Left out whether or not the correction applies: the note can repeat the
    # wording the correction was meant to replace.
    if "significance_reasoning" in rec:
        rec["significance_reasoning"] = None
    failed = []
    if rec["content_hash"] != c["pins"]["content_hash"]:
        failed.append("the article content hash changed")
    if _sha256(rec["summary_english"] or "") != c["superseded_summary_sha256"]:
        failed.append("the stored summary changed")
    if unattributed_sentences(c["summary"]):
        failed.append("the corrected text states an unattributed territorial claim")
    if failed:
        logger.warning(
            "Correction for article %d was not applied (%s). No summary or "
            "machine note is printed for it; the record and its source link "
            "still publish. "
            "Re-check its entry in config/record_corrections.json.",
            rec["id"], "; ".join(failed))
        rec["summary_english"] = None
        rec["correction_withheld"] = True
        return
    rec["summary_english"] = c["summary"]
    rec["correction"] = {
        "date": c["corrected_on"], "notice": c["notice"], "decision": c["decision"],
        "superseded_summary_sha256": c["superseded_summary_sha256"]}


#: Stands in the export for a summary that may not be shown. The deployment
#: validator refuses an empty one, so the export states why there is none.
WITHHELD_SUMMARY = "Summary withheld pending correction."


def correct_carried_export(path, db_path, corrections=None):
    """Apply article corrections to the carried-forward ``data/articles.json``.

    The site renderer keeps that file as published and does not rebuild it, so
    a corrected summary has to be written into it. The pins are judged against
    the stored article, never against the export, so repeating this changes
    nothing. An entry whose article is missing or whose pins no longer match is
    given ``WITHHELD_SUMMARY``. Every configured entry, applied or not, has its
    ``significance_reason`` emptied. Returns the ids whose entry changed.
    """
    path = Path(path)
    corrections = load_article_corrections() if corrections is None else corrections
    if not corrections or not path.exists():
        return []
    entries = json.loads(path.read_text(encoding="utf-8"))
    changed = []
    con = sqlite3.connect("file:%s?mode=ro" % Path(db_path).resolve(), uri=True)
    try:
        for entry in entries:
            if entry["id"] not in corrections:
                continue
            row = con.execute("SELECT content_hash, summary_english FROM articles "
                              "WHERE id = ?", (entry["id"],)).fetchone()
            rec = {"id": entry["id"], "content_hash": row and row[0],
                   "summary_english": row and row[1]}
            apply_to_article(rec, corrections)
            summary = rec["summary_english"] or WITHHELD_SUMMARY
            drop_note = bool(entry.get("significance_reason"))
            if entry["summary"] != summary or drop_note:
                entry["summary"] = summary
                if drop_note:
                    entry["significance_reason"] = ""
                changed.append(entry["id"])
    finally:
        con.close()
    if changed:
        path.write_text(json.dumps(entries, ensure_ascii=False, separators=(",", ":")),
                        encoding="utf-8")
    return changed


def apply(row, corrections, validate):
    """The row as published: unchanged, corrected, or None (withhold).

    ``row`` has already passed ``validate`` as the signed machine output;
    ``validate(public_row)`` re-checks the corrected text under the same
    family policy and raises ``ValueError`` (including ``IntakeHold``) if it
    does not qualify.
    """
    c = corrections.get((row["source_family"], row["source_identity"]))
    if c is None:
        return row
    if (any(row[k] != c["pins"][k] for k in PINS)
            or _sha256(row["summary"]) != c["superseded_summary_sha256"]):
        return None
    corrected = {**row, "summary": c["summary"]}
    try:
        validate(corrected)
    except ValueError:
        # A correction that fails the family's public-output contract is a
        # withdrawal, never a site-render crash; tests require every
        # configured correction to apply.
        return None
    # Dropped only after the check above, which counts the note's words.
    corrected["flag_reason"] = None
    corrected["correction"] = {
        "date": c["corrected_on"], "notice": c["notice"], "decision": c["decision"],
        "superseded_summary_sha256": c["superseded_summary_sha256"]}
    return corrected
