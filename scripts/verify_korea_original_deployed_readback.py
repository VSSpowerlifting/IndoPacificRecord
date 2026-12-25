"""Independent, read-only deployed Korean original HTML readback.

Proves registered source UTF-8 SHA -> deterministic rendered HTML -> main
output -> gh-pages blob -> optional real HTTPS served bytes. Never uploads
source bodies, makes publication changes, or treats branch parity as HTTP proof.

An original exhibit that belongs to a Record carries one backlink to
record/<article id>.html. That Record page is read back too: it must be the
same bytes on main and gh-pages (and over HTTPS), link its exhibit, and, when
it is shown only for its released original (English held), state that
original's exact SHA-256. Expected bytes are always the committed output, not
a frozen hash list.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import re
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests

from core.korea_published_originals import (
    read_release_index, render_original_page, PublishedKoreaHold,
)
from core.record_corrections import load_withdrawals

SCHEMA = "ipr-korea-public-original-https-readback/1"
CANONICAL_HOST = "indopacificrecord.org"
MAX_HTML = 400_000
ROUTE = re.compile(r"korea-originals/[0-9]{9}[.]html\Z")
RECORD_ROUTE = re.compile(r"record/[0-9]+[.]html\Z")
BACKLINK = re.compile(
    r'<a class="korea-record-backlink" href="[.][.]/([^"]*)">')
ENGLISH_STATUS = "data-korea-english-status="
# Holds that mean only "these Pages bytes are not main HEAD's bytes". A merge
# that re-renders output/ on main (run 47551020709: #943 rewrote the site-wide
# "Last full update" line on 2,665 record pages, 45 of them Korea Records) is
# not on Pages until the next deploy, ~40 minutes later on 5 December 2026.
LAG_HOLDS = frozenset({
    "korea_desk_main_pages_bytes_differ",
    "korea_original_main_pages_bytes_differ",
    "korea_record_main_pages_bytes_differ",
})
REGISTRY = ("research/korea_published_original_texts.json",
            "research/korea_published_original_texts")
MAX_PINNED_HISTORY = 50
COMMIT = re.compile(r"[0-9a-f]{40}\Z")


class ReadbackHold(ValueError):
    """Safe fixed reason codes; never include source, page bodies or URLs."""


def need(ok, reason):
    if not ok:
        raise ReadbackHold(reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _html(path):
    need(path.is_file() and not path.is_symlink()
         and 1 <= path.stat().st_size <= MAX_HTML,
         "original_deployed_html_missing_or_oversize")
    return path.read_bytes()


def _routes(root):
    directory = root / "korea-originals"
    if not directory.exists():
        return set()
    need(directory.is_dir() and not directory.is_symlink(),
         "original_deployed_routes_unexpected")
    items = set()
    for p in directory.iterdir():
        need(p.is_file() and not p.is_symlink()
             and ROUTE.fullmatch("korea-originals/" + p.name) is not None,
             "original_deployed_routes_unexpected")
        items.add("korea-originals/" + p.name)
    return items


def validate_branch_parity(main_root, pages_root):
    main_root, pages_root = Path(main_root), Path(pages_root)
    index = main_root / "research/korea_published_original_texts.json"
    source_dir = main_root / "research/korea_published_original_texts"
    rows = read_release_index(index, source_dir)
    need(len(rows) > 0, "original_release_registry_still_empty")
    wanted = {row["route"] for row in rows}
    need(_routes(main_root / "output") == wanted,
         "main_published_original_route_inventory_drift")
    need(_routes(pages_root) == wanted,
         "pages_published_original_route_inventory_drift")

    main_desk = _html(main_root / "output/korea.html")
    pages_desk = _html(pages_root / "korea.html")
    # main holds the whole corpus; only the publisher leaves a withdrawn record
    # off Pages. So after a Korean withdrawal the two desk pages differ.
    withdrawn = load_withdrawals()
    hidden = main_desk != pages_desk and any(
        (urlsplit(url).hostname or "").endswith((".go.kr", "korea.kr")) for url in withdrawn)
    need(hidden or main_desk == pages_desk, "korea_desk_main_pages_bytes_differ")
    desk_text = pages_desk.decode("utf-8", "strict")
    if hidden:
        need(not any(url in desk_text or html.escape(url) in desk_text for url in withdrawn),
             "korea_desk_shows_a_withdrawn_record")
    listed = [r for r in rows if not (hidden and r["official_url"] in withdrawn)]
    need(desk_text.count("data-korea-original-text=") == len(listed),
         "korea_desk_original_links_count_drift")
    need((pages_root / "CNAME").read_text(encoding="utf-8").strip()
         == CANONICAL_HOST, "korea_pages_canonical_domain_changed")
    page_bytes = {}
    for row in listed:
        route = row["route"]
        main_file = _html(main_root / "output" / route)
        pages_file = _html(pages_root / route)
        need(main_file == pages_file,
             "korea_original_main_pages_bytes_differ")
        backlinks = BACKLINK.findall(main_file.decode("utf-8", "strict"))
        need(len(backlinks) <= 1
             and all(RECORD_ROUTE.fullmatch(b) for b in backlinks),
             "korea_original_record_backlink_invalid")
        record_route = backlinks[0] if backlinks else None
        rendered = render_original_page(
            row, record_route=record_route).encode("utf-8")
        need(main_file == rendered,
             "korea_original_rendered_bytes_differ_from_published")
        need(row["official_url"] in desk_text and route in desk_text,
             "korea_original_desk_link_missing")
        need(row["original_text_sha256"] in main_file.decode("utf-8", "strict"),
             "korea_original_page_source_sha_missing")
        page_bytes[route] = main_file
        if record_route is not None:
            need(record_route not in page_bytes,
                 "korea_record_shared_by_two_originals")
            main_record = _html(main_root / "output" / record_route)
            pages_record = _html(pages_root / record_route)
            need(main_record == pages_record,
                 "korea_record_main_pages_bytes_differ")
            record_text = main_record.decode("utf-8", "strict")
            need(("../" + route) in record_text,
                 "korea_record_original_link_missing")
            if ENGLISH_STATUS in record_text:
                need(("Source version SHA-256: <code>%s</code>"
                      % row["original_text_sha256"]) in record_text,
                     "korea_record_original_sha_missing")
            page_bytes[record_route] = main_record
    return rows, {"korea.html": pages_desk, **page_bytes}


def _git(main_root, *args, missing_ok=False):
    try:
        done = subprocess.run(["git", "-C", str(main_root), *args],
                              capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        raise ReadbackHold("korea_pinned_main_history_unavailable") from None
    if done.returncode != 0:
        if missing_ok:
            return None
        raise ReadbackHold("korea_pinned_main_history_unavailable")
    return done.stdout


def _extract(main_root, commit, paths, dest):
    raw = _git(main_root, "archive", "--format=tar", commit, "--", *paths,
               missing_ok=True)
    need(raw is not None, "korea_pinned_main_paths_missing")
    try:
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            tar.extractall(dest, filter="data")
    except tarfile.TarError:
        raise ReadbackHold("korea_pinned_main_paths_missing") from None


def _materialize(main_root, commit, dest):
    """Write the Korea readback inputs of one committed main state to dest."""
    _extract(main_root, commit, ["output/korea.html", "output/korea-originals",
                                 *REGISTRY], dest)
    records = set()
    for page in (Path(dest) / "output/korea-originals").iterdir():
        records.update(b for b in BACKLINK.findall(
            page.read_text(encoding="utf-8", errors="replace"))
            if RECORD_ROUTE.fullmatch(b))
    if records:
        _extract(main_root, commit, ["output/" + r for r in sorted(records)],
                 dest)


def pinned_branch_parity(main_root, pages_root, history):
    """Prove Pages against the newest committed main state it actually holds.

    Walks main's first-parent history below HEAD (at most ``history``
    commits) and stops at the first commit whose Korea source registry is
    not byte-identical to HEAD's, so every source HEAD lists is proved live.
    Returns ``(commit, rows, verified)`` for the newest commit whose complete
    Korea surface passes validate_branch_parity against Pages, else None.
    """
    need(type(history) is int and 1 <= history <= MAX_PINNED_HISTORY,
         "korea_pinned_history_budget_invalid")
    head = [_git(main_root, "rev-parse", "--verify", "HEAD:" + p)
            for p in REGISTRY]
    listed = _git(main_root, "rev-list", "--first-parent",
                  "--max-count=%d" % (history + 1), "HEAD")
    commits = listed.decode("ascii", "strict").split()[1:]
    for commit in commits:
        need(COMMIT.fullmatch(commit) is not None,
             "korea_pinned_main_history_unavailable")
        if [_git(main_root, "rev-parse", "--verify", commit + ":" + p,
                 missing_ok=True) for p in REGISTRY] != head:
            return None
        with tempfile.TemporaryDirectory() as tmp:
            try:
                _materialize(main_root, commit, tmp)
                rows, verified = validate_branch_parity(tmp, pages_root)
            except (ReadbackHold, PublishedKoreaHold):
                continue
        return commit, rows, verified
    return None


def _remote_once(url, expected, session):
    u = urlsplit(url)
    need(u.scheme == "https" and u.hostname == CANONICAL_HOST
         and u.path.startswith("/") and u.username is None
         and u.password is None and u.port is None,
         "korea_original_public_http_origin_changed")
    try:
        result = session.get(url, timeout=(8, 15), allow_redirects=False,
                             headers={"Cache-Control": "no-cache",
                                      "User-Agent": "IndoPacificRecord-Readback/1.0"})
    except requests.RequestException:
        return "korea_original_public_https_unreachable"
    if result.status_code != 200 or result.url != url or result.history:
        return "korea_original_public_https_status_or_origin_mismatch"
    content_type = result.headers.get("Content-Type", "").lower().split(";", 1)[0]
    if content_type not in ("text/html", "application/xhtml+xml"):
        return "korea_original_public_https_content_type_mismatch"
    data = result.content
    if len(data) != len(expected) or sha(data) != sha(expected):
        return "korea_original_public_https_content_sha_mismatch"
    return None


def verify_readback(main_root, pages_root, *, require_https=False,
                    session=None, attempts=1, sleep=None, pinned_history=0):
    """Branch parity (and optional HTTPS) readback.

    With ``pinned_history`` (the owner-draft pre-spend gate only), a Pages
    lag behind main HEAD is re-read at the newest earlier main commit that
    has HEAD's exact source registry and that Pages fully matches; HTTPS is
    then proved against those committed bytes. Publication workflows keep
    the default, exact main-HEAD parity.
    """
    need(type(pinned_history) is int
         and 0 <= pinned_history <= MAX_PINNED_HISTORY,
         "korea_pinned_history_budget_invalid")
    pinned = None
    try:
        rows, verified = validate_branch_parity(main_root, pages_root)
    except ReadbackHold as exc:
        if not pinned_history or str(exc) not in LAG_HOLDS:
            raise
        found = pinned_branch_parity(main_root, pages_root, pinned_history)
        if found is None:
            raise
        pinned, rows, verified = found
    result = {
        "schema": SCHEMA,
        "status": "GIT_BRANCH_READBACK_VERIFIED",
        "registered_originals": len(rows),
        "korea_html_paths_verified": len(verified),
        "korea_record_pages_verified": sum(
            1 for path in verified if path.startswith("record/")),
        "main_pages_exact_html_parity": True,
        "rendered_to_pages_exact_html_parity": True,
        "public_https_verified": False,
        "db_changed": False,
        "pages_written": False,
    }
    if pinned_history:
        result["main_head_pages_parity"] = pinned is None
        result["main_pinned_commit"] = pinned
    if require_https:
        need(type(attempts) is int and 1 <= attempts <= 12,
             "korea_http_retry_budget_invalid")
        sess = session if session is not None else requests.Session()
        wait = sleep if sleep is not None else time.sleep
        paths = sorted(verified)
        for attempt in range(attempts):
            holds = []
            for path in paths:
                url = "https://" + CANONICAL_HOST + "/" + path
                reason = _remote_once(url, verified[path], sess)
                if reason is not None:
                    holds.append(reason)
            if not holds:
                result["status"] = "PUBLIC_HTTPS_EXACT_BYTES_VERIFIED"
                result["public_https_verified"] = True
                break
            if attempt + 1 == attempts:
                raise ReadbackHold(holds[0])
            wait(15)
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--main-checkout", required=True)
    p.add_argument("--pages-checkout", required=True)
    p.add_argument("--require-https-readback", action="store_true")
    p.add_argument("--attempts", type=int, default=6)
    p.add_argument("--pinned-main-history", type=int, default=0,
                   help="pre-spend gates only: re-read a Pages lag at an "
                        "earlier main commit with HEAD's exact registry")
    args = p.parse_args(argv)
    try:
        out = verify_readback(args.main_checkout, args.pages_checkout,
                              require_https=args.require_https_readback,
                              attempts=args.attempts,
                              pinned_history=args.pinned_main_history)
    except (ReadbackHold, PublishedKoreaHold, UnicodeError,
            ValueError, OSError) as exc:
        # ReadbackHold/PublishedKoreaHold carry only fixed machine codes, so
        # the code is safe to emit and tells an operator which gate held
        # (run 43103658025 printed a bare HOLD for a lagging Pages build).
        # Any other exception may carry paths or bytes: emit its class only.
        if isinstance(exc, (ReadbackHold, PublishedKoreaHold)):
            reason = str(exc)
        else:
            reason = "unexpected_" + type(exc).__name__
        print(json.dumps({
            "schema": SCHEMA, "status": "HOLD", "reason": reason,
            "public_https_verified": False, "db_changed": False,
            "pages_written": False,
        }, sort_keys=True))
        return 2
    print(json.dumps(out, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
