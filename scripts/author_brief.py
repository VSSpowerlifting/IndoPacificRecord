"""Author an Indo-Pacific Record Brief without API calls.

scaffold: source candidates and per-desk coverage from a read-only corpus copy.
check: schema/collection validity; empty drafts may pass and remain withheld.
ready: complete prose, citations, chronology and parity with preserved records.
For an approved Brief whose text or cover changed, check and ready both run
everything approve would, short of the owner's reply, and write nothing.
approve: record explicit human authorization and assign the next collection
number, atomically under a local lock. Repeating the same approval is a no-op;
a different approval, conflicting collection or existing scaffold is refused.
The one exception: when a Brief or its cover no longer matches what its approval
recorded, a new approval reference for the current version is recorded. The
number stays and the earlier approval is kept under `replaces`. approve also
refuses a work that is already approved under another file name. A Brief whose
approval stores no fingerprint predates it, and its correction needs an engineer.
approve first compares the number with the current main on the remote and with
Briefs on other branches and local checkouts, and refuses one already taken;
check repeats that comparison for a numbered Brief. An unpushed Brief in another
person's clone cannot be seen, so push an approval's branch promptly.

Canonical source is briefs/<slug>.json. Nothing here writes generated output,
merges, deploys, or establishes editorial approval on the owner's behalf.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from config import DB_PATH                                     # noqa: E402
from core.brief_contract import (                              # noqa: E402
    BRIEF_SCHEMA, MIN_DESKS, SCREENING_NOT_SELECTED, STATUS_DRAFT,
    coverage_by_desk, eligible_desks, screening_state, trail_entry,
    validate_brief, validate_readiness, approve, NumberingBlocked,
    approval_binding_problems, approval_fingerprint, repeated_work,
    check_numbering, unapproved_correction, predates_fingerprint, predating_correction,
    BriefContractError, CHANGED_AFTER_APPROVAL)
from core import brief_cover
from core.article_media import cover_view
from core.brief_collection import CollectionError, load_briefs, SLUG_RE, RESERVED_SLUGS
from core.brief_source_linked import (                     # noqa: E402
    CHECKS, PREDATES, fingerprint, is_source_linked)
from core.desk_registry import load_registry                   # noqa: E402
from core.record_corrections import load_withdrawals            # noqa: E402
from core.edition_identity import (                            # noqa: E402
    TIMING_REGULAR, TIMING_RETROSPECTIVE, brief_identity_fields)
from scripts.reconcile_db import read_only                     # noqa: E402
from storage.db import get_articles_for_desks                  # noqa: E402

OUTPUT_DIR = REPO_ROOT / "output"
POSTS_DIR = OUTPUT_DIR / "the-pla-watch" / "posts"
BRIEFS_DIR = REPO_ROOT / "briefs"
ONE_CORRECTION_AT_A_TIME = (
    "correct one approved Brief at a time: save a copy of the other change, restore that Brief "
    "as it is on main, finish this one, then make the other change again")


def existing_issues(exclude=None, *, unread=False) -> list:
    """Validate/read the whole collection; exclude the file being checked.

    `unread` leaves that file out of validation too, so a Brief held for a
    changed text does not stop its own new approval.
    """
    historical = [json.loads(p.read_text(encoding="utf-8"))
                  for p in sorted(POSTS_DIR.glob("*.json"))]
    with tempfile.TemporaryDirectory() as others:
        directory = BRIEFS_DIR
        if unread:
            directory = Path(others)
            for path in BRIEFS_DIR.glob("*.json"):
                if path.resolve() != exclude:
                    (directory / path.name).write_bytes(path.read_bytes())
        try:
            published, _ = load_briefs(directory, load_registry(), historical_numbers=[
                s["issue_number"] for s in historical])
        except CollectionError as exc:
            if not unread:
                raise
            # The way out fits only a second changed Brief, not a broken file.
            waiting = any(CHANGED_AFTER_APPROVAL in problem for problem in exc.problems)
            raise CollectionError(["another Brief stops this one: %s" % exc]
                                  + [ONE_CORRECTION_AT_A_TIME] * waiting) from exc
    return historical + [s for slug, s in published
                         if exclude is None or (BRIEFS_DIR / (slug + ".json")).resolve() != exclude]


class _FieldProbe(dict):
    """Stands in for a cover entry and notes every field asked of it."""

    def __init__(self):
        super().__init__()
        self.read = set()

    def __getitem__(self, key):
        self.read.add(key)
        return "photograph"             # any field; also a known treatment

    def get(self, key, default=None):
        return self[key]


def _cover_fields() -> list:
    """The cover fields a reader is shown: what the Brief page's own view asks
    for, so a field added to the page is recorded too, and what the catalogue
    card also prints. `focal` only places the crop, and `id` only names the
    files, whose digests are recorded.
    """
    probe, blank = _FieldProbe(), {"route": "", "width": 0, "height": 0}
    cover_view({"entry": probe, "src": blank, "webp": []}, "")
    return sorted((probe.read | {"creator", "creator_native", "source_label"}) - {"focal", "id"})


def shown_cover(manifest, slug):
    """What a reader is shown for one Brief's cover; None when it has none."""
    fields = _cover_fields()
    shown = [{"source_sha256": e.get("sha256"),
              "image_sha256": [d.get("sha256") for d in e.get("derivatives") or ()],
              **{k: e.get(k) for k in fields}}
             for e in brief_cover.cover_entries(manifest, slug)]
    return shown or None


def _other_briefs(path) -> dict:
    """Every other Brief beside `path`, held ones included, as {slug: sidecar}."""
    return {p.stem: json.loads(p.read_text(encoding="utf-8"))
            for p in BRIEFS_DIR.glob("*.json") if p.resolve() != path}


def _git(*args, given=None) -> str:
    """Read-only git in the checkout that holds BRIEFS_DIR; never prompts."""
    try:
        done = subprocess.run(["git", "-C", str(BRIEFS_DIR.parent), *args], input=given,
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=300,
                              env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except subprocess.TimeoutExpired as exc:
        raise OSError("git %s did not finish" % args[0]) from exc
    if done.returncode:
        raise OSError("git %s failed: %s" % (args[0], done.stderr.strip() or "no reason given"))
    return done.stdout


def _numbers(texts) -> dict:
    """{slug: issue number} for the numbered Briefs among (slug, JSON text) pairs.

    An unreadable Brief is kept with the number None: it may hold any number.
    """
    found = {}
    for slug, text in texts:
        try:
            number = json.loads(text).get("issue_number")
        except (ValueError, AttributeError):
            found[slug] = None
            continue
        if number is not None:
            found[slug] = number
    return found


def _files(directory) -> list:
    return [(p.stem, p.read_text(encoding="utf-8", errors="replace"))
            for p in sorted(directory.glob("*.json"))]


def numbers_elsewhere() -> tuple:
    """(Briefs on the remote main, {place: Briefs there}) as {slug: issue number}.

    Places are the remote's branches, this clone's branches and its other
    checkouts, saved files included. OSError when the remote cannot be read.
    The published-site branch is skipped: it holds no Brief sources.
    """
    heads = {name.removeprefix("refs/heads/"): sha for sha, name in (
        line.split("\t") for line in _git("ls-remote", "--heads", "origin").splitlines())}
    heads.pop("gh-pages", None)
    if "main" not in heads:
        raise OSError("the remote has no main branch")
    def missing():
        held = _git("cat-file", "--batch-check=%(objectname)", given="\n".join(heads.values()))
        return {line.split()[0] for line in held.splitlines() if line.endswith(" missing")}

    absent = missing()
    if absent:
        _git("fetch", "--quiet", "--no-tags", "origin",
             *("refs/heads/" + name for name, sha in heads.items() if sha in absent))
        if missing():       # rewritten since it was listed, so what it holds is unknown
            raise OSError("a branch on the remote changed while it was being read")
    revisions = {"branch %s on the remote" % name: sha for name, sha in heads.items()}
    for line in _git("for-each-ref", "--format=%(objectname) %(refname:short)",
                     "refs/heads").splitlines():
        sha, name = line.split(" ", 1)
        revisions["local branch " + name] = sha
    # Hundreds of branches share a few versions of briefs/, so read each once.
    trees = _git("cat-file", "--batch-check=%(objectname)",
                 given="\n".join(sha + ":briefs" for sha in revisions.values())).splitlines()
    read = {}
    for tree in {t for t in trees if not t.endswith(" missing")}:
        entries = [line.split("\t") for line in _git("ls-tree", tree).splitlines()]
        read[tree] = _numbers((name[:-5], _git("cat-file", "blob", meta.split()[2]))
                              for meta, name in entries if name.endswith(".json"))
    places = {place: read.get(tree, {}) for place, tree in zip(revisions, trees)}
    for line in _git("worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            checkout = Path(line[len("worktree "):])
            if checkout.resolve() != BRIEFS_DIR.parent.resolve():
                places["the checkout at %s" % checkout] = _numbers(_files(checkout / "briefs"))
    return places.pop("branch main on the remote"), places


def number_conflicts(slug, number) -> list:
    """Why ``slug`` may not take ``number``, given Briefs outside this checkout."""
    main_numbers, places = numbers_elsewhere()
    here = _numbers(_files(BRIEFS_DIR))
    if main_numbers.get(slug) == number == here.get(slug):
        return []               # already issued; an old branch cannot dispute it
    behind = ["main already has %s as No. %s, and this checkout does not; bring the current main "
              "into this checkout first" % (other, taken)
              for other, taken in sorted(main_numbers.items(), key=lambda item: str(item[1]))
              if taken is not None and here.get(other) != taken]
    if behind:
        return behind
    unreadable = {}
    for place, numbers in [("branch main on the remote", main_numbers), *places.items()]:
        for other, taken in numbers.items():
            # A Brief that main has numbered keeps that number, so a broken copy
            # of it elsewhere cannot hold another one.
            if taken is None and other != slug and main_numbers.get(other) is None:
                unreadable.setdefault(other, []).append(place)
    if unreadable:
        return [
            "briefs/%s.json on %s cannot be read as a Brief, so it is not known whether it "
            "already holds No. %s. Nothing was changed. If that branch or checkout is abandoned, "
            "ask the engineer to delete it; otherwise repair the named file there. Then run the "
            "command again" % (other, ", ".join(where[:3]) + (
                " and %d more" % (len(where) - 3) if where[3:] else ""), number)
            for other, where in sorted(unreadable.items())]
    claims = {}
    for place, numbers in places.items():
        for other, taken in numbers.items():
            if taken == number and other != slug:
                claims.setdefault(other, []).append(place)
    return ["No. %s is already taken by %s (%s); publish that Brief first and bring main into this "
            "checkout, or withdraw its number there" % (
                number, other, where[0] + (" and %d more" % (len(where) - 1) if where[1:] else ""))
            for other, where in sorted(claims.items())]


def _approval_lock() -> Path:
    """One lock for every checkout of this clone, in the Git directory they share."""
    try:
        shared = _git("rev-parse", "--git-common-dir").strip()
    except OSError:     # no repository: number_conflicts will refuse the approval anyway
        return BRIEFS_DIR / ".approval.lock"
    return (BRIEFS_DIR.parent / shared).resolve() / "brief-approval.lock"


def readiness_problems(sidecar, issues, db):
    problems = validate_readiness(sidecar, load_registry(), collection=issues)
    from core.brief_editorial_cycle import KEY, receipt_problems
    if KEY in sidecar and not receipt_problems(sidecar):
        # The Sunday receipt binds a week inventory and the source/policy
        # files; anything changed since then must be reconciled again.
        from scripts.weekly_briefs_saturday_audit import inventory_sha256
        if sidecar[KEY]["inventory_sha256"] != inventory_sha256(sidecar["week_ending"], database=db):
            problems.append("Sunday source inventory or rights/policy files changed; reconcile again")
    from core.brief_source_linked import is_source_linked
    if is_source_linked(sidecar):
        return problems
    with read_only(Path(db)) as conn:
        records = get_articles_for_desks(sidecar["week_start"], sidecar["week_ending"],
                                         sidecar["desks"], conn=conn)
    current = {r["id"]: trail_entry(r) for r in records}
    for entry in sidecar.get("source_trail") or []:
        rid = entry.get("record_id")
        if rid not in current:
            problems.append("record %s is absent from this corpus/window" % rid)
        elif entry != current[rid]:
            changed = sorted(k for k in current[rid] if entry.get(k) != current[rid][k])
            problems.append("record %s conflicts with stored source state (%s); review a fresh scaffold" % (rid, ", ".join(changed)))
    if sidecar.get("coverage_by_desk") != coverage_by_desk(records, sidecar["desks"]):
        problems.append("coverage_by_desk conflicts with this corpus; review a fresh scaffold")
    return problems


def _private_view(path):
    """(the Brief as saved, what to check, the other issues) for check and ready.

    A changed approved Brief is checked as the unapproved draft it now is. A
    changed Brief that predates the fingerprint is refused in approve's words.
    """
    path = path.resolve()
    recorded = json.loads(path.read_text(encoding="utf-8"))
    engineer = predating_correction(recorded)
    if engineer:
        raise BriefContractError([engineer])
    if predates_fingerprint(recorded):
        print("NOTE: No. %s %s. It still reads as approved."
              % (recorded.get("issue_number"), PREDATES), file=sys.stderr)
    correction = unapproved_correction(recorded)
    if correction is None:
        return recorded, recorded, existing_issues(path)
    print(correction[1], file=sys.stderr)
    return recorded, correction[0], existing_issues(path, unread=True)


def _report(path, problems):
    if problems:
        print("%s is not ready:" % path, file=sys.stderr)
        for problem in problems:
            print("  - " + problem, file=sys.stderr)
        return 1
    return 0


def _misplaced(path):
    """Why approve cannot take this file, or None."""
    if path.parent != BRIEFS_DIR.resolve() or not SLUG_RE.fullmatch(path.stem) or path.stem in RESERVED_SLUGS:
        return "approve a canonical briefs/<slug>.json source, never output/ or another directory"
    return None


def _cover_now(slug):
    return shown_cover(brief_cover.load_manifest(BRIEFS_DIR.parent), slug)


def _changed(sidecar, cover) -> bool:
    """True when an approved Brief or its cover differs from what was approved."""
    recorded = sidecar.get("approval") or {}
    return (bool(approval_binding_problems(sidecar))
            or ("cover" in recorded and recorded["cover"] != cover))


def _corrected(sidecar, given, cover) -> dict:
    """The Brief as approve would save it over an earlier approval."""
    result = dict(sidecar, approval=dict(given, cover=cover, replaces=sidecar.get("approval") or {}))
    result["approval"]["fingerprint"] = approval_fingerprint(result)
    return result


def _number_refused(path, number) -> int:
    try:
        conflicts = number_conflicts(path.stem, number)
    except OSError as exc:
        return _refuse("No. %s could not be compared with the current main and other Brief "
                       "branches (%s). Nothing was changed; run approve again, and check "
                       "the connection to the remote if it keeps failing." % (number, exc))
    if conflicts:
        return _refuse("%s was not approved or numbered:\n  - %s" % (path, "\n  - ".join(conflicts)))
    return 0


def _correction_refused(path, saved, result, db, *, awaiting_reply=False) -> int:
    """Everything approve holds against saving `result` over `saved`, printed in
    its words; 0 when nothing. approve, check and ready all come through here.
    """
    issues = existing_issues(path, unread=True)
    clash = check_numbering(issues + [saved])
    if clash:
        raise BriefContractError(clash)
    if _report(path, repeated_work(result, _other_briefs(path))
               + readiness_problems(result, issues, db)):
        return 1
    # Before the reply the layout is rightly a draft; approve needs it approved.
    if _report(path, presentation_problems(
            path, dict(result, editorial_status=STATUS_DRAFT), release=not awaiting_reply)):
        return 1
    return _number_refused(path, result["issue_number"])


def _dry_run(path, sidecar, cover, db) -> int:
    """approve for a changed, approved Brief, short of the owner's reply.

    The reply, its approver and its date are stood in for in memory only, and
    nothing is written. A review or ruling already recorded for the current
    text is judged as it stands.
    """
    misplaced = _misplaced(path)
    if misplaced:
        return _refuse(misplaced)
    recorded = sidecar.get("approval") or {}
    day = max(date.today().isoformat(), str(recorded.get("approved_on") or ""))
    pending = "(owner reply pending)"
    replied = dict(sidecar)
    if is_source_linked(sidecar):
        for key in ("editorial_review", "policy_ruling"):
            held = sidecar.get(key)
            if not isinstance(held, dict) or held.get("fingerprint") != fingerprint(sidecar):
                replied[key] = {"reviewed_by": pending, "reviewed_on": day, "reference": pending,
                                "fingerprint": fingerprint(sidecar)}
                if key == "editorial_review":
                    replied[key]["checks"] = {name: True for name in CHECKS}
    given = {"approved_by": pending, "approved_on": day, "reference": pending}
    return _correction_refused(path, sidecar, _corrected(replied, given, cover), db,
                               awaiting_reply=True)


def _awaiting_correction(path, recorded):
    """The cover to record when check or ready face a changed approved Brief, else None."""
    if recorded.get("editorial_status") != "approved" or predates_fingerprint(recorded):
        return None
    cover = _cover_now(path.stem)
    return (cover,) if _changed(recorded, cover) else None


def _passes_dry_run(path, recorded):
    print("%s: approve has nothing against No. %s except the owner's reply, which is not "
          "recorded yet." % (path, recorded.get("issue_number")))


def build_draft(records, *, desks, week_start: str, week_ending: str,
                timing: str = TIMING_REGULAR, exception=None,
                include_not_selected: bool = False) -> dict:
    """
    The draft sidecar for `records`. Reads only the withdrawals list; every
    analyst field is empty.

    Coverage counts every record the desks hold in the window. The candidate
    trail leaves out records that were screened and not selected — a judgement
    was made about those — unless `include_not_selected`; records never
    screened stay in, because no judgement was made about them, and leaving
    them out would silently drop a desk whose records are not screened yet.
    A withdrawn record is never a candidate, though coverage still counts it.
    """
    withdrawn = load_withdrawals()
    candidates = [r for r in records if r["url"] not in withdrawn
                  and (include_not_selected
                       or screening_state(r) != SCREENING_NOT_SELECTED)]
    draft = brief_identity_fields(timing)
    draft.update({
        "brief_schema": BRIEF_SCHEMA,
        "editorial_status": STATUS_DRAFT,
        "issue_number": None,
        "desks": list(desks),
        "week_start": week_start,
        "week_ending": week_ending,
        "development": {"summary": "", "citations": []},
        "title": "",
        "dek": "",
        "signal": "",
        "edition_type": "",
        "opening_note": "",
        "what_stood_out": "",
        "why_it_matters": "",
        "what_was_routine": "",
        "term_to_know_term": "",
        "term_to_know_lang": "",
        "term_to_know_explanation": "",
        "what_im_watching_next": "",
        "cross_desk_claims": [],
        "coverage_by_desk": coverage_by_desk(records, desks),
        "source_trail": [trail_entry(r) for r in candidates],
    })
    if exception:
        draft["single_desk_exception"] = exception
    return draft


def _refuse(message: str) -> int:
    print("REFUSED: " + message, file=sys.stderr)
    return 2


def _iso(value, flag):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise SystemExit("REFUSED: %s must be YYYY-MM-DD, got %r" % (flag, value))


def cmd_scaffold(args) -> int:
    registry = load_registry()
    desks = list(dict.fromkeys(d.strip() for d in args.desks.split(",")
                               if d.strip()))
    live = sorted(eligible_desks(registry))
    not_live = [d for d in desks if d not in live]
    if not desks or not_live:
        return _refuse("%s. Live desks with production records: %s." % (
            "not live: " + ", ".join(not_live) if not_live else "no desk named",
            ", ".join(live)))

    exception = None
    if len(desks) < MIN_DESKS:
        given = (args.exception_approved_by, args.exception_approved_on,
                 args.exception_reason)
        if not all(v and v.strip() for v in given):
            return _refuse(
                "a brief draws on at least %d live desks. A single-desk brief "
                "needs its approved exception recorded: --exception-approved-by, "
                "--exception-approved-on and --exception-reason." % MIN_DESKS)
        exception = {
            "approved_by": args.exception_approved_by.strip(),
            "approved_on": _iso(args.exception_approved_on,
                                "--exception-approved-on").isoformat(),
            "reason": args.exception_reason.strip(),
        }

    week_ending = _iso(args.week_ending, "--week-ending")
    week_start = (_iso(args.week_start, "--week-start") if args.week_start
                  else week_ending - timedelta(days=6))
    if week_start > week_ending:
        return _refuse("--week-start is after --week-ending")

    out = Path(args.out).resolve() if args.out else None
    if out is not None and (out == OUTPUT_DIR or OUTPUT_DIR in out.parents):
        return _refuse("never write inside output/: it is generated, and a "
                       "brief sidecar is source, kept in briefs/")

    with read_only(Path(args.db)) as conn:
        records = get_articles_for_desks(week_start.isoformat(),
                                         week_ending.isoformat(), desks,
                                         conn=conn)
    draft = build_draft(
        records, desks=desks, week_start=week_start.isoformat(),
        week_ending=week_ending.isoformat(),
        timing=TIMING_RETROSPECTIVE if args.retrospective else TIMING_REGULAR,
        exception=exception, include_not_selected=args.include_not_selected)

    text = json.dumps(draft, ensure_ascii=False, indent=2) + "\n"
    if out is None:
        sys.stdout.write(text)
    else:
        with out.open("x", encoding="utf-8") as stream:
            stream.write(text)
        print("Wrote %s" % out, file=sys.stderr)
    for desk, cov in draft["coverage_by_desk"].items():
        states = ", ".join("%s %d" % kv for kv in cov["by_screening"].items())
        offered = sum(1 for e in draft["source_trail"] if e["desk"] == desk)
        print("  %-12s %4d record(s) in window%s; %d offered as candidates" % (
            desk, cov["records"], " (%s)" % states if states else "", offered),
            file=sys.stderr)
    print("Draft only: no issue number. Keep the trail entries the brief "
          "cites, write the prose, then run `check`.", file=sys.stderr)
    return 0


def cmd_check(args) -> int:
    path = Path(args.path).resolve()
    recorded, sidecar, issues = _private_view(path)
    awaiting = _awaiting_correction(path, recorded)
    if awaiting:
        refused = _dry_run(path, recorded, awaiting[0], args.db)
        if not refused:
            _passes_dry_run(path, recorded)
        return refused
    number = recorded.get("issue_number")
    if number is not None and not issues:
        # A number cannot be checked against issues that cannot be read; say so
        # rather than pass it. An unnumbered draft never needs them.
        return _refuse("%s carries an issue number, but no existing issue "
                       "sidecar was found under %s to check it against."
                       % (path, POSTS_DIR))
    problems = validate_brief(sidecar, load_registry(), collection=issues)
    if problems:
        print("%s breaks the brief contract:" % path)
        for problem in problems:
            print("  - " + problem)
        return 1
    if number is not None:
        try:
            conflicts = number_conflicts(path.stem, number)
        except OSError as exc:
            conflicts = []
            print("NOTE: No. %s was compared only with this checkout; other branches could not be "
                  "read (%s)." % (number, exc))
        if conflicts:
            print("%s has a conflicting issue number:" % path)
            for conflict in conflicts:
                print("  - " + conflict)
            return 1
    print("%s satisfies the brief contract (%s)."
          % (path, sidecar.get("editorial_status")))
    print("Schema validity is not release readiness or editorial approval.")
    return 0


def cmd_ready(args):
    path = Path(args.path).resolve()
    recorded, sidecar, issues = _private_view(path)
    awaiting = _awaiting_correction(path, recorded)
    if awaiting:
        refused = _dry_run(path, recorded, awaiting[0], args.db)
        if not refused:
            _passes_dry_run(path, recorded)
        return refused
    problems = readiness_problems(sidecar, issues, args.db)
    problems += presentation_problems(path, sidecar)
    if _report(path, problems):
        return 1
    print("%s passes release readiness. Editorial approval and rendered review remain separate." % path)
    return 0


def presentation_problems(path, sidecar, *, release=False):
    """New source-linked approvals require an explicit reviewed reading layout.

    Existing numbered publications retain the legacy fallback and approvals.
    A single section is permitted, but must be deliberately supplied/reviewed.
    """
    from core.brief_source_linked import is_source_linked
    if not is_source_linked(sidecar) or sidecar.get("editorial_status") == "approved":
        return []
    from core.brief_presentation import load_presentation
    from scripts.brief_presentation import check_media
    try:
        manifest = load_presentation(path.parent / "presentation" / (path.stem + ".json"),
                                     sidecar, slug=path.stem, review=True)
        check_media(manifest, sidecar, path.stem, root=path.parent.parent)
        if release and manifest["status"] != "approved":
            return ["presentation needs separate exact-content owner approval before numbering"]
    except (ValueError, OSError) as exc:
        return [str(exc)]
    return []


def cmd_approve(args):
    path = Path(args.path).resolve()
    if not args.approved_by.strip() or not args.approval_reference.strip():
        return _refuse("name the approving human and the actual approval reference")
    misplaced = _misplaced(path)
    if misplaced:
        return _refuse(misplaced)
    # ponytail: one lock per clone; separate clones need a shared transaction.
    with _approval_lock().open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        sidecar = json.loads(path.read_text(encoding="utf-8"))
        given = {"approved_by": args.approved_by.strip(), "approved_on": args.approved_on,
                 "reference": args.approval_reference.strip()}
        cover = _cover_now(path.stem)
        if sidecar.get("editorial_status") == "approved":
            engineer = predating_correction(sidecar)
            if engineer:
                raise BriefContractError([engineer])
            recorded = sidecar.get("approval") or {}
            changed = _changed(sidecar, cover)
            if {k: str(recorded.get(k) or "").strip() for k in given} == given:
                issues = existing_issues(path)
                if _report(path, validate_brief(sidecar, load_registry(), collection=issues)):
                    return 1
                print("Already approved as No. %s; unchanged." % sidecar["issue_number"])
                return 0
            if not changed:
                return _refuse("already approved; approval evidence and number cannot be overwritten"
                               + (". This Brief " + PREDATES if predates_fingerprint(sidecar) else ""))
            used, earlier = set(), recorded
            while earlier:
                used.add(str(earlier.get("reference") or "").strip())
                earlier = earlier.get("replaces")
            if given["reference"] in used or args.approved_on < str(recorded.get("approved_on")):
                return _refuse("the Brief or its cover changed after approval, so it needs a new reply: give its "
                               "own --approval-reference and a date no earlier than the recorded one")
            result = _corrected(sidecar, given, cover)
            refused = _correction_refused(path, sidecar, result, args.db)
            if refused:
                return refused
        else:
            issues = existing_issues(path)
            if _report(path, readiness_problems(sidecar, issues, args.db)):
                return 1
            if _report(path, presentation_problems(path, sidecar, release=True)):
                return 1
            result = approve(sidecar, collection=issues, registry=load_registry(),
                             cover=cover, others=_other_briefs(path), **given)
            refused = _number_refused(path, result["issue_number"])
            if refused:
                return refused
        pending = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                             prefix=".approval-", delete=False) as stream:
                pending = Path(stream.name)
                json.dump(result, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(pending, path)
        finally:
            if pending and pending.exists():
                pending.unlink()
        print("Approved No. %s in %s. Render and validate before release." % (result["issue_number"], path))
        print("Commit and push this branch now, so another checkout can see that No. %s is taken; "
              "run `check` again before merging." % result["issue_number"])
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Scaffold, check, review readiness, or record authorized Brief approval.")
    sub = parser.add_subparsers(dest="command", required=True)

    scaffold = sub.add_parser(
        "scaffold", help="draft a brief from the named desks' records")
    scaffold.add_argument("--desks", required=True,
                          help="comma-separated live desks, e.g. china,singapore")
    scaffold.add_argument("--week-ending", required=True, help="YYYY-MM-DD")
    scaffold.add_argument("--week-start",
                          help="YYYY-MM-DD; default six days before --week-ending")
    scaffold.add_argument("--retrospective", action="store_true",
                          help="the brief is prepared after its week")
    scaffold.add_argument("--include-not-selected", action="store_true",
                          help="also offer records screened and not selected")
    scaffold.add_argument("--exception-approved-by",
                          help="single-desk brief only: who approved it")
    scaffold.add_argument("--exception-approved-on",
                          help="single-desk brief only: YYYY-MM-DD")
    scaffold.add_argument("--exception-reason",
                          help="single-desk brief only: why one desk suffices")
    scaffold.add_argument("--out",
                          help="write the draft here, never inside output/ "
                               "(default: stdout)")
    scaffold.add_argument("--db", default=str(DB_PATH),
                          help="database to read, through a scratch copy")

    check = sub.add_parser("check", help="validate a brief against the contract")
    check.add_argument("path")

    check.add_argument("--db", default=str(DB_PATH), help="read only to check a changed approved Brief")

    ready = sub.add_parser("ready", help="check complete prose, citations and stored source state; no approval")
    ready.add_argument("path")
    ready.add_argument("--db", default=str(DB_PATH))
    approval = sub.add_parser("approve", help="record explicit owner approval and assign the next collection number")
    approval.add_argument("path")
    approval.add_argument("--approved-by", required=True)
    approval.add_argument("--approved-on", required=True, type=lambda v: _iso(v, "--approved-on").isoformat())
    approval.add_argument("--approval-reference", required=True, help="location of the actual human approval")
    approval.add_argument("--db", default=str(DB_PATH))

    args = parser.parse_args(argv)
    try:
        return {"scaffold": cmd_scaffold, "check": cmd_check, "ready": cmd_ready,
                "approve": cmd_approve}[args.command](args)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, NumberingBlocked) as exc:
        return _refuse(str(exc))


if __name__ == "__main__":
    sys.exit(main())
