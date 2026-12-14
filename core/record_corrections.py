"""Owner-approved corrections of released shared-Daily machine explanations.

A correction replaces only the public explanation of one Record, under an
owner decision named in the entry. It is pinned to that Record's signed row
(evidence, quality and policy hashes) and to the SHA-256 of the superseded
machine summary. The signed row and its private envelope are never altered:
the superseded text stays in that history and is not republished.

The corrected text must pass the same public-output contract as the machine
text it replaces (``validate_output``: length, source holds, word limit). If
any pin drifts, the Record withholds its explanation and falls back to its
metadata page at the same URL, so neither the superseded nor a new,
unreviewed explanation reappears for that identity.
"""
import datetime
import hashlib
import json
from pathlib import Path

PATH = Path(__file__).resolve().parent.parent / "config" / "record_corrections.json"
PINS = ("metadata_version_sha256", "content_sha256", "capture_sha256",
        "source_git_commit", "quality_sha256", "policy_sha256")
_FIELDS = {"source_family", "source_identity", "corrected_on", "decision", "pins",
           "superseded_summary_sha256", "summary", "notice"}


def _sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_corrections(path=PATH):
    """{(family, identity): entry}; a malformed file is an error, not a skip."""
    entries = json.loads(Path(path).read_text(encoding="utf-8"))["corrections"]
    result = {}
    for c in entries:
        if (type(c) is not dict or set(c) != _FIELDS or type(c["pins"]) is not dict
                or set(c["pins"]) != set(PINS)
                or not all(type(c[k]) is str and c[k].strip() for k in _FIELDS - {"pins"})):
            raise ValueError("record_correction_schema_invalid")
        datetime.date.fromisoformat(c["corrected_on"])
        if not c["decision"].startswith("DECISION_LOG.md: "):
            raise ValueError("record_correction_decision_missing")
        key = (c["source_family"], c["source_identity"])
        if key in result:
            raise ValueError("record_correction_duplicate")
        result[key] = c
    return result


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
    corrected["correction"] = {
        "date": c["corrected_on"], "notice": c["notice"], "decision": c["decision"],
        "superseded_summary_sha256": c["superseded_summary_sha256"]}
    return corrected
