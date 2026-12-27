"""
The contract an Indo-Pacific Record Brief satisfies before approval, and the
rule that gives it a stable issue number.

What a brief is (DECISION_LOG 2026-09-23)
-----------------------------------------
A brief starts from one concrete Indo-Pacific development and compares how the
relevant governments or institutions officially describe or respond to it, in
the existing article anatomy. It draws evidence from at least two live desks by
default; a single-desk brief exists only as an explicitly approved exception.
No brief has to include every desk.

What this module enforces, and what it cannot
---------------------------------------------
Mechanically, here:

  * every declared desk is live with production records and contributes at
    least one source-trail entry, and every trail entry belongs to a declared
    desk;
  * two or more desks, or one desk plus a recorded exception naming who
    approved it, when, and why;
  * every trail entry keeps its record's own desk and language —
    `title_original` with `lang`, never `title_zh`, because a desk's sources are
    not all in one language (the China Desk collects two in English);
  * every cross-desk claim cites at least one trail entry from each desk it
    compares, and a claim worded as coordination names the cited record that
    states it (`basis: "stated_in_record"`, `stated_in`) — it never rests on
    similar timing;
  * a draft carries no issue number; an approved brief carries one, with its
    approval, and keeps it — but no brief may carry one while an existing
    issue's publication status is unreconciled (`UNRECONCILED_ISSUES`), and
    never one an existing issue already holds, whether it was assigned by
    `approve` or written by hand.

Editorially, in `EDITORIAL_QA_CHECKLIST.md`: whether the development is
concrete, whether each claim says only what its citations support, whether each
institution is described fairly. The coordination check below is a tripwire,
not a proof: passing it does not make an inference sound.

Numbering
---------
A number is assigned at approval: one more than the highest number already
assigned anywhere in the collection, never a rank by the week an issue covers.
A retrospective brief approved later takes a later number and states the week
it covers. An approved number is never reassigned. And no number is assigned
while an existing issue's publication status is unreconciled — see
`UNRECONCILED_ISSUES`.

`validate_brief` holds the same line for a number that arrived any other way,
because it is what `scripts/author_brief.py check` runs: a hand-numbered brief
is refused while the gate is in force, and refused for any number an existing
issue holds. The caller supplies the existing issues as `collection`.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from typing import Iterable, Mapping
from urllib.parse import urlsplit

from core.brief_external_evidence import validate_external_evidence
from core.brief_source_linked import (
    CHANGED_PREDATES, fingerprint, is_source_linked, validate_source_linked)

from core.edition_identity import (
    COLLECTION_NAME, SERIES_NAME, IdentityError, is_brief,
)

BRIEF_SCHEMA = 1

#: Live desks a brief draws evidence from unless an exception is approved.
MIN_DESKS = 2

STATUS_DRAFT = "draft"
STATUS_APPROVED = "approved"
EDITORIAL_STATUSES = (STATUS_DRAFT, STATUS_APPROVED)

#: How a cross-desk claim is supported. `comparison` sets what two or more
#: institutions published side by side. `stated_in_record` is required for any
#: claim of coordination, and names the cited record that states it.
BASIS_COMPARISON = "comparison"
BASIS_STATED = "stated_in_record"
CLAIM_BASES = (BASIS_COMPARISON, BASIS_STATED)

#: Record processing states, using the codes the site already publishes
#: (`site/preview/generate_preview.py` PROCESSING_STATES). Carried per record,
#: never filtered on: desks do not share one pipeline.
SCREENING_ANALYZED = "analyzed"
SCREENING_NOT_SELECTED = "not_selected"
SCREENING_AWAITING = "awaiting_screening"
SCREENING_INCOMPLETE = "analysis_incomplete"

#: The standing anatomy an approved brief fills, as the existing issues do.
REQUIRED_SECTIONS = ("title", "dek", "opening_note", "what_stood_out",
                     "why_it_matters", "what_was_routine",
                     "what_im_watching_next")

#: Existing issues whose editorial record and deployed status disagree.
#: No. 14 was served from 2026-09-05 without recorded approval. The owner
#: approved its reviewed corrections on 2026-10-03 (DECISION_LOG), retaining
#: its number and historical publication metadata. That ruling reconciles
#: No. 14; it does not backdate approval. Any future unresolved issue listed
#: here still blocks numbering until an owner ruling is recorded.
UNRECONCILED_ISSUES = frozenset()

#: How a refused correction begins. A Brief approved before fingerprints says CHANGED_PREDATES.
CHANGED_AFTER_APPROVAL = "the Brief changed after it was approved: "

#: Every record-backed approval stores a fingerprint, except these three, which
#: were recorded before `approve()` stored one. The list is closed. Each value is
#: `approval_fingerprint` of the approval as it was recorded, so a change to the
#: text, the number, or the approval details of these three is refused too.
APPROVALS_WITHOUT_FINGERPRINT = {
    15: "fc0574804c4607eea7288c614690bbd1c790000e8373cc7e0f14d84f21a8da55",  # maritime-cooperation-2026
    16: "81789356b1722a418db885dc258ae0aecc0607a78ccc352db80c3333d5ef6f2a",  # xiangshan-security-frames-defense-ties
    17: "145eefba0ba35a6a9dc392ddc7c8a627e8520ed3bfceb99de5ed6b2842f95d28",  # trident-resolve-regional-scale-specific-chinese-tasks
}


def _unreconciled(value) -> frozenset:
    """
    The issues whose status blocks numbering. `None` means the module's ruling,
    read when called, so `UNRECONCILED_ISSUES` stays the one switch; a caller
    may name another set to simulate a ruling that has not been made.
    """
    return UNRECONCILED_ISSUES if value is None else frozenset(value)

#: Wording that asserts coordination between institutions. A tripwire only.
_COORDINATION = re.compile(
    r"\b(coordinat\w*|concerted|in concert|in tandem|lockstep|"
    r"synchroni[sz]\w*|orchestrat\w*|choreograph\w*)\b", re.IGNORECASE)

_LANG_TAG = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{1,8})*$")

PREDECESSOR_AUTHORING_CLOSED = (
    "No new issue is authored or published as %s (DECISION_LOG 2026-09-23). "
    "Existing issues re-render from their sidecars with "
    "scripts/rerender_pla_watch.py; new issues are %s, scaffolded with "
    "scripts/author_brief.py." % (SERIES_NAME, COLLECTION_NAME))


class BriefContractError(ValueError):
    """A brief that does not satisfy the contract. Carries every problem."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


class NumberingBlocked(RuntimeError):
    """No issue number may be assigned yet."""


def refuse_predecessor_authoring():
    """Stop any path that would author a new issue as The PLA Watch."""
    raise SystemExit("REFUSED: " + PREDECESSOR_AUTHORING_CLOSED)


# ── Desks ─────────────────────────────────────────────────────────────────────

def eligible_desks(registry) -> list:
    """Desks a brief may draw evidence from: live, with production records."""
    return [d.slug for d in registry
            if d.is_collecting and d.has_production_records]


# ── Records → source trail ────────────────────────────────────────────────────

def screening_state(record) -> str:
    """A record's processing state, from its stored columns."""
    if record["analyzed_at"]:
        return SCREENING_ANALYZED
    passed = record["passed_relevance"]
    if passed is None:
        return SCREENING_AWAITING
    return SCREENING_INCOMPLETE if passed else SCREENING_NOT_SELECTED


def trail_entry(record) -> dict:
    """
    One source-trail entry from a `storage.db.get_articles_for_desks()` row.

    It keeps the record's actual desk and its source's language. The original
    title is stored verbatim under `title_original`, whatever its language, and
    `lang` says which. `title` is the stored English title: the machine
    translation where one exists, or the original itself when the source
    publishes in English. A non-English record with no stored English title
    gets an empty `title`, never a composed one. `is_significant` is the
    model-flag and exists only for an analyzed record; elsewhere it is None,
    because the stored zero means "never assessed" as often as "not flagged".
    """
    lang = record["source_language_tag"] or ""
    original = record["title_original"] or ""
    english = record["title_english"] or ""
    if not english and lang.split("-")[0] == "en":
        english = original
    state = screening_state(record)
    return {
        "record_id": record["id"],
        "desk": record["desk_id"],
        "source_id": record["source_slug"],
        "source": record["source_name"],
        "lang": lang,
        "title_original": original,
        "title": english,
        "url": record["url"],
        "date": record["published_date"],
        "screening": state,
        "is_significant": (bool(record["is_significant"])
                           if state == SCREENING_ANALYZED else None),
    }


def coverage_by_desk(records, desks=()) -> dict:
    """
    Per-desk counts for a brief's coverage snapshot, keyed by desk and never
    pooled: desks differ in volume and in how far their records have been
    screened, so a sum across them describes nothing. A declared desk with no
    record in the window appears with zero records rather than vanishing.
    `model_flagged` counts analyzed records only.
    """
    acc = {d: {"records": 0, "by_screening": {}, "model_flagged": 0,
               "sources": set(), "languages": set(), "dates": set()}
           for d in desks}
    for r in records:
        c = acc.setdefault(r["desk_id"], {
            "records": 0, "by_screening": {}, "model_flagged": 0,
            "sources": set(), "languages": set(), "dates": set()})
        state = screening_state(r)
        c["records"] += 1
        c["by_screening"][state] = c["by_screening"].get(state, 0) + 1
        if state == SCREENING_ANALYZED and r["is_significant"]:
            c["model_flagged"] += 1
        c["sources"].add(r["source_name"])
        c["languages"].add(r["source_language_tag"])
        if r["published_date"]:
            c["dates"].add(r["published_date"])
    return {
        desk: {
            "records": c["records"],
            "by_screening": dict(sorted(c["by_screening"].items())),
            "model_flagged": c["model_flagged"],
            "days_with_records": len(c["dates"]),
            "sources": sorted(c["sources"]),
            "languages": sorted(c["languages"]),
        }
        for desk, c in sorted(acc.items())
    }


# ── The contract ──────────────────────────────────────────────────────────────

def _text(value) -> str:
    return str(value or "").strip()


def _iso_date(value):
    try:
        return date.fromisoformat(_text(value))
    except ValueError:
        return None


def _exception_ok(exception) -> bool:
    return (isinstance(exception, dict)
            and bool(_text(exception.get("approved_by")))
            and bool(_text(exception.get("reason")))
            and _iso_date(exception.get("approved_on")) is not None)


def validate_brief(sidecar: Mapping, registry, *,
                   collection: Iterable[Mapping] = (),
                   unreconciled=None) -> list:
    """
    Every way `sidecar` breaks the brief contract. Empty means it holds.

    `collection` is the existing issues' sidecars: a number one of them holds is
    refused. `unreconciled` defaults to `UNRECONCILED_ISSUES`; while it names
    any issue, no brief may carry a number, however it got there.
    """
    collection = list(collection)
    try:
        if not is_brief(sidecar):
            return ["not a brief: it names no collection, so it reads as an "
                    "issue published as %s" % SERIES_NAME]
    except IdentityError as exc:
        return [str(exc)]

    problems = []
    if sidecar.get("brief_schema") != BRIEF_SCHEMA:
        problems.append("brief_schema must be %d" % BRIEF_SCHEMA)
    status = sidecar.get("editorial_status")
    if status not in EDITORIAL_STATUSES:
        problems.append("editorial_status must be one of: %s"
                        % ", ".join(EDITORIAL_STATUSES))
    approved = status == STATUS_APPROVED
    if approved:
        # Release requires a Sunday reconciliation of the complete week,
        # whatever labels did or did not survive in the returned DOCX.
        from core.brief_editorial_cycle import receipt_problems
        problems += receipt_problems(sidecar)

    # Role-specific credits remain separate from the byline and publication citation.
    # These two roles never confer authorship or imply approval of source claims.
    credits = sidecar.get("editorial_credits")
    if credits is not None:
        roles_seen = set()
        if (not is_source_linked(sidecar) or not isinstance(credits, list)
                or len(credits) > 2):
            problems.append("editorial_credits requires a source-linked Brief and at most two roles")
        else:
            for credit in credits:
                if (not isinstance(credit, Mapping) or set(credit) != {"role", "name"}
                        or credit.get("role") not in ("Editing", "Research and analysis")
                        or not isinstance(credit.get("name"), str)
                        or not credit["name"].strip() or len(credit["name"]) > 120
                        or credit["name"] != credit["name"].strip()
                        or credit["role"] in roles_seen):
                    problems.append("invalid or duplicate editorial credit")
                    continue
                roles_seen.add(credit["role"])

    # Legacy contributor credits keep the original narrow schema and limits.
    # A source-linked Brief alone may recognize an explicit co-author credit,
    # including a longer bio and an email. All evidence/release gates remain.
    credit = sidecar.get("research_contributor")
    if credit is not None:
        fields = {"name", "title", "bio", "linkedin"}
        coauthor_fields = fields | {"email", "credit_role"}
        coauthor = (is_source_linked(sidecar) and isinstance(credit, Mapping)
                    and credit.get("credit_role") == "co-author"
                    and set(credit) == coauthor_fields)
        if not isinstance(credit, Mapping) or (set(credit) != fields and not coauthor):
            problems.append("research_contributor needs name, title, bio and linkedin")
        else:
            for field, limit in (("name", 120), ("title", 120), ("bio", 700 if coauthor else 360)):
                value = credit[field]
                if (not isinstance(value, str) or not value.strip()
                        or value != value.strip() or len(value) > limit):
                    problems.append("research_contributor.%s is invalid" % field)
            link = credit["linkedin"]
            if (not isinstance(link, str) or len(link) > 350
                    or not re.fullmatch(
                        r"https://(?:www\.)?linkedin\.com/in/[A-Za-z0-9._-]+/?",
                        link)):
                problems.append("research_contributor.linkedin must be a LinkedIn HTTPS profile")
            if coauthor:
                email = credit["email"]
                if (not isinstance(email, str) or len(email) > 254
                        or not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", email)):
                    problems.append("research_contributor.email must be a valid email address")

    if _text(sidecar.get("title")).lower().startswith(SERIES_NAME.lower()):
        problems.append("the title begins %r; no new issue is published as %s"
                        % (SERIES_NAME, SERIES_NAME))

    if sidecar.get("evidence_type") not in (None, "source-linked-editorial-v1"):
        return problems + ["unknown evidence_type"]
    if is_source_linked(sidecar):
        return (problems + validate_source_linked(sidecar, release=approved)
                + _validate_numbering(sidecar, collection, unreconciled))

    # Desks, and the default of two.
    desks = sidecar.get("desks")
    if (not isinstance(desks, list) or not desks
            or not all(isinstance(d, str) and d.strip() for d in desks)):
        problems.append("desks must be a non-empty list of desk slugs")
        desks = ([d for d in desks if isinstance(d, str)]
                 if isinstance(desks, list) else [])
    declared = set(desks)
    if len(declared) != len(desks):
        problems.append("desks names a desk twice")
    live = set(eligible_desks(registry))
    for d in desks:
        if d not in live:
            problems.append("desk %r is not a live desk with production "
                            "records" % d)
    exception = sidecar.get("single_desk_exception")
    if len(declared) < MIN_DESKS:
        if not _exception_ok(exception):
            problems.append(
                "a brief draws evidence from at least %d live desks; a "
                "single-desk brief needs single_desk_exception with "
                "approved_by, approved_on and reason" % MIN_DESKS)
    elif exception:
        problems.append("single_desk_exception is recorded, but the brief "
                        "draws on %d desks" % len(declared))

    # Source trail: each entry keeps its own desk and language.
    trail = sidecar.get("source_trail")
    if not isinstance(trail, list):
        problems.append("source_trail must be a list")
        trail = []
    entries = {}
    for i, e in enumerate(trail):
        at = "source_trail[%d]" % i
        if not isinstance(e, dict):
            problems.append(at + " is not an object")
            continue
        rid = e.get("record_id")
        if not isinstance(rid, int) or isinstance(rid, bool):
            problems.append(at + " has no record_id")
        elif rid in entries:
            problems.append("%s repeats record %d" % (at, rid))
        else:
            entries[rid] = e
        if e.get("desk") not in declared:
            problems.append("%s is from desk %r, which the brief does not "
                            "declare" % (at, e.get("desk")))
        if not _LANG_TAG.match(_text(e.get("lang"))):
            problems.append(at + " records no language tag")
        if "title_zh" in e:
            problems.append(at + " uses title_zh; a brief records "
                                 "title_original with its lang")
        if not _text(e.get("url")):
            problems.append(at + " has no url")
    for d in desks:
        if not any(e.get("desk") == d for e in entries.values()):
            problems.append("desk %r is declared but no source-trail entry "
                            "comes from it" % d)

    # Human-reviewed publisher links may support analysis without being
    # misrepresented as production-backed, archived source-trail records.
    # They never count toward the two-live-desk requirement above.
    problems.extend(validate_external_evidence(sidecar, registry))

    # The development the brief begins with.
    development = sidecar.get("development")
    if not isinstance(development, dict):
        problems.append("development must be an object with summary and "
                        "citations")
        development = {}
    dev_cites = development.get("citations") or []
    for ref in dev_cites:
        if ref not in entries:
            problems.append("development cites record %r, which is not in "
                            "the source trail" % (ref,))
    if approved:
        if not _text(development.get("summary")):
            problems.append("an approved brief begins with a concrete "
                            "development: development.summary is empty")
        if not dev_cites:
            problems.append("development cites no source-trail entry")

    # Cross-desk claims: each desk compared is cited.
    claims = sidecar.get("cross_desk_claims") or []
    for i, claim in enumerate(claims):
        at = "cross_desk_claims[%d]" % i
        text = _text(claim.get("claim"))
        if not text:
            problems.append(at + " has no claim text")
        compared = claim.get("desks") or []
        if len(set(compared)) < 2:
            problems.append(at + " compares fewer than two desks")
        for d in sorted(set(compared) - declared):
            problems.append("%s names desk %r, which the brief does not "
                            "declare" % (at, d))
        cited = claim.get("citations") or []
        for ref in cited:
            if ref not in entries:
                problems.append("%s cites record %r, which is not in the "
                                "source trail" % (at, ref))
        covered = {entries[r].get("desk") for r in cited if r in entries}
        for d in compared:
            if d not in covered:
                problems.append("%s makes a claim about desk %r without "
                                "citing any of its entries" % (at, d))
        basis = claim.get("basis")
        if basis not in CLAIM_BASES:
            problems.append("%s basis must be one of: %s"
                            % (at, ", ".join(CLAIM_BASES)))
        if basis == BASIS_STATED:
            stated = claim.get("stated_in") or []
            if not stated or any(r not in cited for r in stated):
                problems.append(at + " rests on a stated record but "
                                     "stated_in names no cited record")
        elif _COORDINATION.search(text):
            problems.append(
                "%s is worded as coordination but rests on comparison; "
                "coordination must be stated in a cited record, never "
                "inferred from similar timing" % at)
    if approved and len(declared) >= MIN_DESKS and not claims:
        problems.append("an approved multi-desk brief makes at least one "
                        "cross-desk comparison")

    # Anatomy, and a term's language.
    if approved:
        for field_name in REQUIRED_SECTIONS:
            if not _text(sidecar.get(field_name)):
                problems.append("an approved brief has the standing anatomy: "
                                "%s is empty" % field_name)
    if (_text(sidecar.get("term_to_know_term"))
            and not _LANG_TAG.match(_text(sidecar.get("term_to_know_lang")))):
        problems.append("term_to_know_term is set but term_to_know_lang is "
                        "not; a term's language is recorded, not assumed")

    problems.extend(_validate_numbering(sidecar, collection, unreconciled))
    return problems


def _validate_numbering(sidecar, collection, unreconciled):
    problems = []
    approved = sidecar.get("editorial_status") == STATUS_APPROVED
    # Numbering: none in a draft, one with its approval once approved.
    if not approved and sidecar.get("issue_number") is not None:
        problems.append("a draft carries no issue number; numbers are "
                        "assigned at approval")
    if approved:
        number = assigned_number(sidecar)
        if number is None:
            problems.append("an approved brief carries its issue number")
        else:
            blocked = _unreconciled(unreconciled)
            if blocked:
                problems.append(
                    "an approved brief carries No. %d, but No. %s has an "
                    "unreconciled publication status, so no issue number may "
                    "be assigned yet; writing one by hand does not assign it. "
                    "Clearing that is the owner's ruling, recorded in "
                    "DECISION_LOG and by clearing UNRECONCILED_ISSUES"
                    % (number, ", ".join(str(n) for n in sorted(blocked))))
            if number in {assigned_number(issue) for issue in collection}:
                problems.append("issue number %d is already assigned to an "
                                "existing issue" % number)
        approval = sidecar.get("approval") or {}
        if not isinstance(approval, Mapping):
            approval = {}
        if (not _text(approval.get("approved_by"))
                or _iso_date(approval.get("approved_on")) is None):
            problems.append("an approved brief records approval.approved_by "
                            "and approval.approved_on")
        problems += approval_binding_problems(sidecar)
    return problems


def approval_fingerprint(sidecar: Mapping) -> str:
    """One digest of what was approved: the text, the number, and every field of
    the approval record other than the digest itself."""
    approval = sidecar.get("approval")
    record = dict(approval) if isinstance(approval, Mapping) else {}
    record.pop("fingerprint", None)
    payload = [fingerprint(sidecar), sidecar.get("issue_number"), record]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def approval_binding_problems(sidecar: Mapping) -> list:
    """
    Why an approved Brief is no longer the one that was approved. A
    record-backed approval must store the digest. A source-linked approval is
    held to it where it stores one; its text is also bound by its review and
    ruling.
    """
    approval = sidecar.get("approval")
    current = approval_fingerprint(sidecar)
    if isinstance(approval, Mapping) and "fingerprint" in approval:
        recorded = approval["fingerprint"]
    elif is_source_linked(sidecar):
        return []
    else:
        recorded = APPROVALS_WITHOUT_FINGERPRINT.get(assigned_number(sidecar))
        if recorded is None:
            return ["a record-backed approval stores approval.fingerprint; restore it, or "
                    "obtain a new reply and record it with scripts/author_brief.py approve"]
    if recorded == current:
        return []
    if predates_fingerprint(sidecar):
        return [CHANGED_PREDATES]
    return [CHANGED_AFTER_APPROVAL + "its text, number, or approval record "
            "no longer matches (recorded %.12s, current %.12s); restore what was approved, or "
            "prepare a new preview and obtain a new reply" % (recorded, current)]


def predates_fingerprint(sidecar: Mapping) -> bool:
    """
    True for an approval recorded before approvals stored a fingerprint: any
    source-linked approval without one, and the closed record-backed list. A
    record-backed Brief outside that list has lost its fingerprint instead, and
    `approve` can record a new one.
    """
    approval = sidecar.get("approval")
    return (sidecar.get("editorial_status") == STATUS_APPROVED
            and isinstance(approval, Mapping) and "fingerprint" not in approval
            and (is_source_linked(sidecar)
                 or assigned_number(sidecar) in APPROVALS_WITHOUT_FINGERPRINT))


def predating_correction(sidecar: Mapping):
    """CHANGED_PREDATES when such a Brief no longer reads as approved, else None."""
    if not predates_fingerprint(sidecar):
        return None
    if is_source_linked(sidecar):     # its text is bound by the review and ruling
        attested = (sidecar.get("editorial_review"), sidecar.get("policy_ruling"))
        changed = any(not isinstance(a, Mapping) or a.get("fingerprint") != fingerprint(sidecar)
                      for a in attested)
    else:
        changed = bool(approval_binding_problems(sidecar))
    return CHANGED_PREDATES if changed else None


def unapproved_correction(sidecar: Mapping):
    """
    For the private checks of one named Brief only. When an approved Brief no
    longer matches its approval, return (the unapproved draft it now is, the
    notice to show), else None. The public build, the loader, approval, and
    every publisher keep refusing it.
    """
    if (sidecar.get("editorial_status") != STATUS_APPROVED
            or assigned_number(sidecar) is None
            or predates_fingerprint(sidecar)    # no draft of it can be approved
            or not approval_binding_problems(sidecar)):
        return None
    draft = dict(sidecar, editorial_status=STATUS_DRAFT, issue_number=None)
    draft.pop("approval", None)
    return draft, ("NOTE: this is not the approved text of No. %s. It no longer matches its "
                   "approval and is not published. It is checked here as an unapproved draft."
                   % sidecar.get("issue_number"))


def _words(value) -> str:
    return " ".join(str(value or "").split())


def _body(sidecar: Mapping) -> str:
    """A Brief's body text with whitespace normalized."""
    if is_source_linked(sidecar):
        return _words(" ".join("".join(str(run.get("text", "")) for run in paragraph)
                               for paragraph in sidecar.get("body_paragraphs") or ()))
    return _words(" ".join(str(sidecar.get(k) or "") for k in REQUIRED_SECTIONS
                           if k not in ("title", "dek")))


def repeated_work(sidecar: Mapping, others: Mapping[str, Mapping]) -> list:
    """Approved Briefs in `others` ({slug: sidecar}) that are the same work."""
    def keys(value):
        title = _words(value.get("title")).casefold()
        found = {"manuscript": value.get("manuscript_sha256"),
                 "title and week": title and (title, value.get("week_ending")),
                 "body text": _body(value)}
        return {(name, key) for name, key in found.items() if key}

    mine = keys(sidecar)
    problems = []
    for slug, other in sorted(others.items()):
        if other.get("editorial_status") != STATUS_APPROVED:
            continue
        shared = sorted({name for name, _ in mine & keys(other)})
        if shared:
            problems.append("briefs/%s.json is already approved with the same %s; one work "
                            "is one edition" % (slug, ", ".join(shared)))
    return problems


def validate_readiness(sidecar, registry, *, collection=()) -> list:
    """Release content checks, without assigning a number or asserting approval."""
    problems = validate_brief(sidecar, registry, collection=collection)
    from core.brief_editorial_cycle import receipt_problems
    problems += [p for p in receipt_problems(sidecar) if p not in problems]
    if is_source_linked(sidecar):
        return list(dict.fromkeys(problems + validate_source_linked(sidecar, release=True)))
    for field in REQUIRED_SECTIONS:
        if not isinstance(sidecar.get(field), str) or not sidecar[field].strip():
            problems.append("release readiness: %s is empty; finish the prose" % field)
    development = sidecar.get("development") or {}
    if not _text(development.get("summary")) or not development.get("citations"):
        problems.append("release readiness: document the development and its citations")
    if len(sidecar.get("desks") or []) >= MIN_DESKS and not sidecar.get("cross_desk_claims"):
        problems.append("release readiness: add the cross-desk comparison and citations")
    start, end = (_iso_date(sidecar.get(k)) for k in ("week_start", "week_ending"))
    if not start or not end or start > end or end.weekday() != 5:
        problems.append("release readiness: use an ordered ISO reporting window ending Saturday")
    if _text(sidecar.get("edition_type")).lower() not in ("routine", "significant"):
        problems.append("release readiness: edition_type must be Routine or Significant")
    if len(_text(sidecar.get("signal")).split()) > 28:
        problems.append("release readiness: signal exceeds 28 words")
    if sidecar.get("term_to_know_term") and not _text(sidecar.get("term_to_know_explanation")):
        problems.append("release readiness: explain the term or omit it")
    if not _text(sidecar.get("author_name")):
        problems.append("release readiness: name the author")
    trail = sidecar.get("source_trail") or []
    ids = {e.get("record_id") for e in trail if isinstance(e, dict)}
    for e in trail:
        if not isinstance(e, dict):
            continue
        at = "record %s" % e.get("record_id")
        for field in ("title_original", "source", "source_id", "date", "screening"):
            if not _text(e.get(field)):
                problems.append("release readiness: %s lacks %s" % (at, field))
        url = urlsplit(_text(e.get("url")))
        if url.scheme not in ("http", "https") or not url.netloc:
            problems.append("release readiness: %s needs an HTTP(S) source URL" % at)
        day = _iso_date(e.get("date"))
        if not day or (start and end and not start <= day <= end):
            problems.append("release readiness: %s date is outside the reporting window" % at)
    prose = [(field, sidecar.get(field)) for field in REQUIRED_SECTIONS +
             ("term_to_know_explanation", "signal")]
    prose.append(("development.summary", development.get("summary")))
    prose.extend(("cross_desk_claims[%d]" % i, claim.get("claim"))
                 for i, claim in enumerate(sidecar.get("cross_desk_claims") or [])
                 if isinstance(claim, Mapping))
    for field, text in prose:
        for marker in re.findall(r"\[Records? ([^\]]+)\]", _text(text)):
            refs = [r.strip() for r in marker.split(",")]
            if any(not r.isdigit() or int(r) not in ids for r in refs):
                problems.append("release readiness: %s cites a record absent from the trail: %s" % (field, marker))
    return list(dict.fromkeys(problems))


# ── Numbering ─────────────────────────────────────────────────────────────────

def assigned_number(sidecar: Mapping):
    """The issue number a sidecar carries, or None."""
    number = sidecar.get("issue_number")
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        return None
    return number


def check_numbering(collection: Iterable[Mapping]) -> list:
    """Numbers across the whole collection, predecessor issues included."""
    seen, problems = set(), []
    for sidecar in collection:
        number = assigned_number(sidecar)
        if number is None:
            continue
        if number in seen:
            problems.append("issue number %d is assigned twice" % number)
        seen.add(number)
    return problems


def next_issue_number(collection: Iterable[Mapping], *,
                      unreconciled=None) -> int:
    """
    The number the next approved issue takes: one more than the highest number
    assigned anywhere in the collection. Dates play no part.
    """
    blocked = _unreconciled(unreconciled)
    if blocked:
        raise NumberingBlocked(
            "No. %s has an unreconciled publication status, so the next issue "
            "number is not known. Assigning one needs the owner's ruling, "
            "recorded in DECISION_LOG and by clearing UNRECONCILED_ISSUES."
            % ", ".join(str(n) for n in sorted(blocked)))
    collection = list(collection)
    problems = check_numbering(collection)
    if problems:
        raise BriefContractError(problems)
    return max((n for n in map(assigned_number, collection) if n is not None),
               default=0) + 1


def approve(draft: Mapping, *, collection: Iterable[Mapping], registry,
            approved_by: str, approved_on: str,
            unreconciled=None, reference=None, cover=None, others=None) -> dict:
    """
    A copy of `draft` as an approved brief carrying its number. The draft and
    the collection are not modified. Refuses a brief that already has a number
    — an approved number is never reassigned — and one that breaks the
    contract, or that repeats the work of an approved Brief in `others`
    ({slug: sidecar}). `cover` is what readers are shown for its cover.
    """
    if (draft.get("editorial_status") == STATUS_APPROVED
            or draft.get("issue_number") is not None):
        raise BriefContractError([
            "this brief already carries No. %s; an approved number is never "
            "reassigned" % draft.get("issue_number")])
    repeats = repeated_work(draft, others or {})
    if repeats:
        raise BriefContractError(repeats)
    collection = list(collection)
    number = next_issue_number(collection, unreconciled=unreconciled)
    approved = dict(draft)
    approved.update({
        "editorial_status": STATUS_APPROVED,
        "issue_number": number,
        "approval": {"approved_by": approved_by, "approved_on": approved_on,
                     "cover": cover},
    })
    if reference is not None:
        approved["approval"]["reference"] = reference
    approved["approval"]["fingerprint"] = approval_fingerprint(approved)
    problems = validate_brief(approved, registry, collection=collection,
                              unreconciled=unreconciled)
    if problems:
        raise BriefContractError(problems)
    return approved


def numbers_changed(before: Mapping[str, Mapping],
                    after: Mapping[str, Mapping]) -> list:
    """Every issue whose assigned number moved or vanished between two views."""
    problems = []
    for key, sidecar in before.items():
        number = assigned_number(sidecar)
        if number is None:
            continue
        if key not in after:
            problems.append("%s (No. %d) is gone" % (key, number))
        elif assigned_number(after[key]) != number:
            problems.append("%s changed from No. %d to %r"
                            % (key, number, after[key].get("issue_number")))
    return problems
