"""Delegated review of the private Korea MND English drafts (no spend, no publish).

Engineering support for the founder to hand claim-by-claim and translation
review of the owner-delivered English drafts to named research-team members
without forwarding email:

* ``verify``      reviewer check that a private draft file is exactly the draft
                  recorded in the public delivery ledger (``draft_sha256``),
                  made from the Korean original now on the site, still
                  ``machine_unreviewed``, plus the Python-filled lines to check.
* ``deposit``     copy verified drafts, byte for byte, into a checkout of the
                  founder-designated PRIVATE review repository. Used once by the
                  founder for drafts that exist only as email attachments, and
                  by the owner-draft workflow for future drafts when configured.
* ``assignments`` print the pending-draft assignment sheet (identifiers, sizes
                  and hashes only) in date order, batched by paragraph workload.
* ``check-stamp`` say whether a completed review stamp would be accepted by the
                  release verifier under the committed reviewer delegation.

Nothing here calls a model, sends mail, approves, publishes, regenerates or
alters a draft, or prints draft text. Output is identifiers, hashes, counts,
paragraph indices and fixed reason codes only. This repository is public:
draft files are only ever read from, and written to, paths outside it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from core.korea_english_publication import (
    KoreaEnglishHold, SOURCE_RE, load_review_delegation, public_registry,
    verify_review,
)
from core.korea_full_content_rehearsal import original_paragraphs
from core.korea_published_originals import read_release_index
from scripts.draft_korea_english_analysis import (
    FOOTER_TEXT_EN, copy_disclosure, footer_disclosure,
)
from scripts.send_korea_english_owner_drafts import RECEIPT_PATH, read_receipts

ROOT = Path(__file__).resolve().parents[1]
DRAFT_DIR = "korea-english-drafts"
MAX_DRAFT_BYTES = 1_000_000
OWNER = "VSSpowerlifting"
# The public site repository under its current and former names. A review
# copy must never be deposited into either.
PUBLIC_REPOSITORIES = {"indopacificrecord", "china-mil-watch"}
# The private source-evidence repository is not a review repository either:
# reviewer copies must never be deposited into it.
FORBIDDEN_REPOSITORIES = PUBLIC_REPOSITORIES | {"ipr-source-evidence-private"}
GITHUB_API_REPO = "https://api.github.com/repos/%s/%s"
REMOTE = re.compile(
    r"(?:https://github\.com/|git@github\.com:)" + OWNER
    + r"/([A-Za-z0-9._-]{1,100}?)(?:\.git)?\Z")
DEFAULT_BATCH_PARAGRAPHS = 100
DEFAULT_BATCH_DRAFTS = 4


def need(ok, reason):
    if not ok:
        raise KoreaEnglishHold(reason)


def canonical_sha256(packet):
    """The ledger's draft hash: canonical JSON, not the indented file bytes."""
    return hashlib.sha256(json.dumps(
        packet, ensure_ascii=False, sort_keys=True,
        separators=(",", ":")).encode("utf-8")).hexdigest()


def _originals(originals):
    rows = read_release_index() if originals is None else originals
    return {row["source_identity"]: row for row in rows}


def _published(published):
    rows = public_registry() if published is None else published
    return {row["source_identity"] for row, _, _ in rows}


def disclosure_check(packet, source):
    """Indices only: which lines Python (not the model) filled, and whether the
    draft carries them as the current rules would. Drafts delivered before a
    rule existed can legitimately differ; the reviewer checks those lines."""
    ko = original_paragraphs(source["text_original"])
    text = {pair["index"]: pair["text_en"] for pair in packet["translations"]}
    result = {"footer_placeholder_indices": [],
              "footer_placeholder_consistent": None,
              "numeric_copied_indices": [],
              "repeat_reused_pairs": [],
              "python_fill_consistent": None,
              "translation_calls": 1}
    footer = footer_disclosure(source)
    if footer is not None:
        span = list(range(footer["first_index"], footer["last_index"] + 1))
        result["footer_placeholder_indices"] = span
        result["footer_placeholder_consistent"] = all(
            text.get(i) == FOOTER_TEXT_EN for i in span)
    copies = copy_disclosure(source)
    if copies is not None:
        result["translation_calls"] = len(copies["calls"])
        result["numeric_copied_indices"] = list(copies["numeric_indices"])
        result["repeat_reused_pairs"] = [list(p) for p in copies["repeat_pairs"]]
        result["python_fill_consistent"] = (
            all(text.get(i) == ko[i - 1].strip()
                for i in copies["numeric_indices"])
            and all(text.get(i) == text.get(f)
                    for i, f in copies["repeat_pairs"]))
    return result


def inspect_draft(raw, *, ledger=RECEIPT_PATH, originals=None, published=None):
    """Bind one private draft file to the public ledger; return metadata only."""
    need(type(raw) is bytes and 0 < len(raw) <= MAX_DRAFT_BYTES,
         "korea_english_draft_file_invalid")
    try:
        packet = json.loads(raw.decode("utf-8", "strict"))
    except (ValueError, UnicodeError):
        raise KoreaEnglishHold("korea_english_draft_file_invalid") from None
    need(type(packet) is dict and type(packet.get("source_identity")) is str
         and SOURCE_RE.fullmatch(packet["source_identity"]) is not None,
         "korea_english_draft_identity_invalid")
    identity = packet["source_identity"]
    known = _originals(originals)
    need(identity in known, "korea_english_draft_source_not_public")
    source = known[identity]
    receipt = verify_review(packet, source, allow_machine=True)
    need(receipt["machine_only"], "korea_english_draft_not_machine_unreviewed")
    draft_sha = canonical_sha256(packet)
    need(draft_sha == receipt["review_sha256"],
         "korea_english_draft_digest_inconsistent")
    receipts, _ = read_receipts(ledger)
    rows = [r for r in receipts["delivered"]
            if r["source_identity"] == identity
            and r["source_sha256"] == source["original_text_sha256"]
            and r["draft_sha256"] == draft_sha]
    need(len(rows) == 1, "korea_english_draft_not_in_delivery_ledger")
    return {
        "source_identity": identity,
        "news_id": identity.split(":")[1],
        "draft_sha256": draft_sha,
        "source_sha256": source["original_text_sha256"],
        "official_url": source["official_url"],
        "model_id": rows[0]["model_id"],
        "delivered_at_utc": rows[0]["delivered_at_utc"],
        "paragraphs": receipt["paragraphs"],
        "claims": receipt["claims"],
        "already_published": identity in _published(published),
        "python_filled_lines": disclosure_check(packet, source),
        "editorial_meaning_verified_by_code": False,
    }


def _inside_public_repo(path):
    resolved = Path(path).resolve(strict=False)
    return resolved == ROOT or ROOT in resolved.parents


def _checkout_and_repo(path, remote_url=None):
    """Validate a review checkout; return (path, repository name)."""
    p = Path(path).expanduser()
    need(p.is_absolute() and p.is_dir() and not p.is_symlink()
         and (p / ".git").exists() and not _inside_public_repo(p),
         "korea_english_review_checkout_invalid")
    if remote_url is None:
        try:
            remote_url = subprocess.run(
                ["git", "-C", str(p), "remote", "get-url", "origin"],
                check=True, capture_output=True, text=True,
                timeout=30).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            raise KoreaEnglishHold("korea_english_review_checkout_invalid") from None
    match = REMOTE.fullmatch(remote_url) if type(remote_url) is str else None
    need(match is not None
         and match.group(1).lower() not in FORBIDDEN_REPOSITORIES,
         "korea_english_review_remote_not_private_owner_repo")
    return p, match.group(1)


def private_checkout(path, *, remote_url=None):
    """A git checkout of a private review repository, never this one."""
    return _checkout_and_repo(path, remote_url)[0]


def github_repo_is_private(repo, *, token=None, opener=urllib.request.urlopen):
    """True only if the GitHub API says OWNER/<repo> exists and is private.

    Fails closed: a missing token, an HTTP/network error, a malformed answer, a
    repository the token cannot see, or a redirect to another repository all
    return False. The token is read from GH_TOKEN and is never logged.
    """
    token = os.environ.get("GH_TOKEN", "") if token is None else token
    if not token:
        return False
    request = urllib.request.Request(
        GITHUB_API_REPO % (OWNER, repo),
        headers={"Authorization": "Bearer " + token,
                 "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28",
                 "User-Agent": "ipr-korea-review-deposit"})
    try:
        with opener(request, timeout=30) as response:
            if getattr(response, "status", 200) != 200:
                return False
            body = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError, urllib.error.URLError):
        return False
    return (type(body) is dict and body.get("private") is True
            and type(body.get("full_name")) is str
            and body["full_name"].lower() == (OWNER + "/" + repo).lower())


def deposit(files, checkout, *, ledger=RECEIPT_PATH, originals=None,
            published=None, remote_url=None, repo_is_private=None):
    """Copy exact draft bytes to <checkout>/korea-english-drafts/<newsId>.json.

    Every file is verified before anything is written. Re-depositing the same
    bytes is a no-op; different bytes for an existing draft are a hold (the
    delivered draft is immutable; reviewed versions belong elsewhere).

    The target repository must also be confirmed private by the GitHub API
    (``repo_is_private(name) -> bool``; default reads GH_TOKEN). Any doubt
    holds before a file is read or written.
    """
    root, repo = _checkout_and_repo(checkout, remote_url)
    check = github_repo_is_private if repo_is_private is None else repo_is_private
    need(check(repo) is True, "korea_english_review_repo_not_confirmed_private")
    published_ids = _published(published)
    planned, seen = [], set()
    for f in files:
        path = Path(f)
        need(path.is_file() and not path.is_symlink()
             and not _inside_public_repo(path)
             and path.stat().st_size <= MAX_DRAFT_BYTES,
             "korea_english_draft_file_invalid")
        raw = path.read_bytes()
        meta = inspect_draft(raw, ledger=ledger, originals=originals,
                             published=[])
        need(meta["source_identity"] not in published_ids,
             "korea_english_draft_already_published")
        need(meta["news_id"] not in seen, "korea_english_draft_duplicate_input")
        seen.add(meta["news_id"])
        planned.append((meta, raw))
    folder = root / DRAFT_DIR
    need(not folder.is_symlink() and (not folder.exists() or folder.is_dir()),
         "korea_english_review_checkout_invalid")
    folder.mkdir(exist_ok=True)
    results = []
    for meta, raw in planned:
        dest = folder / (meta["news_id"] + ".json")
        need(not dest.is_symlink(), "korea_english_review_copy_conflict")
        if dest.exists():
            need(dest.read_bytes() == raw, "korea_english_review_copy_conflict")
            status = "ALREADY_PRESENT"
        else:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            with os.fdopen(os.open(dest, flags, 0o644), "wb") as stream:
                stream.write(raw)
            status = "DEPOSITED"
        results.append({"source_identity": meta["source_identity"],
                        "draft_sha256": meta["draft_sha256"],
                        "path": DRAFT_DIR + "/" + dest.name,
                        "status": status})
    return results


def pending_drafts(*, ledger=RECEIPT_PATH, originals=None, published=None):
    """Delivered, unpublished drafts whose source is unchanged, oldest first."""
    receipts, _ = read_receipts(ledger)
    known = _originals(originals)
    done = _published(published)
    rows = []
    for item in receipts["delivered"]:
        identity = item["source_identity"]
        if identity in done:
            continue
        source = known.get(identity)
        if source is None or source["original_text_sha256"] != item["source_sha256"]:
            continue  # a superseded source version is not a review assignment
        ko = original_paragraphs(source["text_original"])
        footer = footer_disclosure(source)
        copies = copy_disclosure(source)
        rows.append({
            "source_identity": identity,
            "news_id": identity.split(":")[1],
            "publisher_posted_date": source["publisher_posted_date"],
            "official_url": source["official_url"],
            "paragraphs": len(ko),
            "footer_lines": 0 if footer is None else footer["line_count"],
            # A footer block carries one fixed placeholder line, checked once.
            "review_paragraphs": len(ko) if footer is None
            else len(ko) - footer["line_count"] + 1,
            "python_filled_lines": 0 if copies is None else (
                len(copies["numeric_indices"]) + len(copies["repeat_pairs"])),
            "draft_sha256": item["draft_sha256"],
            "delivered_at_utc": item["delivered_at_utc"],
        })
    rows.sort(key=lambda r: (r["publisher_posted_date"], r["source_identity"]))
    return rows


def batches(rows, *, paragraphs=DEFAULT_BATCH_PARAGRAPHS,
            drafts=DEFAULT_BATCH_DRAFTS):
    """Consecutive date-ordered batches bounded by paragraph workload.

    Workload is ``review_paragraphs`` (an excluded publisher contact block
    counts as one line). A draft larger than the budget is a batch on its own.
    """
    need(type(paragraphs) is int and paragraphs >= 1
         and type(drafts) is int and drafts >= 1,
         "korea_english_review_batch_size_invalid")
    out, current, load = [], [], 0
    for row in rows:
        if current and (load + row["review_paragraphs"] > paragraphs
                        or len(current) >= drafts):
            out.append(current)
            current, load = [], 0
        current.append(row)
        load += row["review_paragraphs"]
    if current:
        out.append(current)
    return out


def assignment_sheet(groups, *, as_of):
    total = sum(len(g) for g in groups)
    lines = [
        "| Batch | # | Draft | Posted | Paragraphs | To review"
        " | Footer placeholder lines | Python-filled lines"
        " | Draft SHA-256 (first 16) | Delivered (UTC)"
        " | Assignee | Priority | Status |",
        "| --- | ---: | --- | --- | ---: | ---: | ---: | ---: | --- | --- "
        "| --- | --- | --- |",
    ]
    n = 0
    for b, group in enumerate(groups, 1):
        for row in group:
            n += 1
            lines.append(
                "| %s | %d | [`%s`](%s) | %s | %d | %d | %d | %d | `%s` | %s "
                "|  |  | open |"
                % ("B%02d" % b, n, row["news_id"], row["official_url"],
                   row["publisher_posted_date"], row["paragraphs"],
                   row["review_paragraphs"], row["footer_lines"], row["python_filled_lines"],
                   row["draft_sha256"][:16], row["delivered_at_utc"]))
    summary = ["| Batch | Drafts | Paragraphs to review | Posted dates |",
               "| --- | ---: | ---: | --- |"]
    for b, group in enumerate(groups, 1):
        summary.append("| B%02d | %d | %d | %s to %s |" % (
            b, len(group), sum(r["review_paragraphs"] for r in group),
            group[0]["publisher_posted_date"], group[-1]["publisher_posted_date"]))
    return "\n".join([
        "Generated %s by `python -m scripts.korea_english_review_delegation "
        "assignments` from the delivery ledger, the published-originals index "
        "and the English publication registry: %d delivered drafts awaiting "
        "review in %d batches." % (as_of, total, len(groups)),
        "", *summary, "", *lines, ""])


def _print(payload):
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)
    v = sub.add_parser("verify")
    v.add_argument("files", nargs="+")
    d = sub.add_parser("deposit")
    d.add_argument("--private-checkout", required=True)
    group = d.add_mutually_exclusive_group(required=True)
    group.add_argument("--files", nargs="+")
    group.add_argument("--from-dir")
    a = sub.add_parser("assignments")
    a.add_argument("--as-of", required=True)
    a.add_argument("--batch-paragraphs", type=int,
                   default=DEFAULT_BATCH_PARAGRAPHS)
    a.add_argument("--batch-drafts", type=int, default=DEFAULT_BATCH_DRAFTS)
    c = sub.add_parser("check-stamp")
    c.add_argument("file")
    args = p.parse_args(argv)
    try:
        if args.command == "verify":
            failed = 0
            for f in args.files:
                path = Path(f)
                try:
                    need(path.is_file() and not path.is_symlink()
                         and not _inside_public_repo(path),
                         "korea_english_draft_file_invalid")
                    _print({"file": path.name, "status": "VERIFIED_DELIVERED_DRAFT",
                            **inspect_draft(path.read_bytes())})
                except KoreaEnglishHold as exc:
                    failed += 1
                    _print({"file": path.name, "status": "HOLD",
                            "reason_code": str(exc)})
            return 2 if failed else 0
        if args.command == "deposit":
            files = ([str(f) for f in sorted(Path(args.from_dir).glob("*.json"))]
                     if args.from_dir else args.files)
            results = deposit(files, args.private_checkout) if files else []
            _print({"status": "OK", "deposited": results,
                    "draft_text_logged": False})
            return 0
        if args.command == "assignments":
            groups = batches(pending_drafts(), paragraphs=args.batch_paragraphs,
                             drafts=args.batch_drafts)
            print(assignment_sheet(groups, as_of=args.as_of))
            return 0
        path = Path(args.file)
        need(path.is_file() and not path.is_symlink()
             and not _inside_public_repo(path)
             and path.stat().st_size <= MAX_DRAFT_BYTES,
             "korea_english_draft_file_invalid")
        try:
            packet = json.loads(path.read_text(encoding="utf-8", errors="strict"))
        except (ValueError, UnicodeError):
            raise KoreaEnglishHold("korea_english_draft_file_invalid") from None
        need(type(packet) is dict and type(packet.get("source_identity")) is str,
             "korea_english_draft_identity_invalid")
        source = _originals(None).get(packet["source_identity"])
        need(source is not None, "korea_english_draft_source_not_public")
        reviewers, sufficient = load_review_delegation()
        receipt = verify_review(packet, source)
        _print({"status": "STAMP_ACCEPTED_BY_RELEASE_VERIFIER",
                "source_identity": receipt["identity"],
                "reviewed_packet_sha256": receipt["review_sha256"],
                "delegated_reviewers_configured": len(reviewers),
                "delegated_review_sufficient_for_publication": sufficient,
                "release_dispatch": "owner_only"})
        return 0
    except KoreaEnglishHold as exc:
        _print({"status": "HOLD", "reason_code": str(exc),
                "draft_text_logged": False})
        return 2
    except Exception:
        _print({"status": "HOLD",
                "reason_code": "korea_english_review_delegation_failed",
                "draft_text_logged": False})
        return 2


if __name__ == "__main__":
    sys.exit(main())
