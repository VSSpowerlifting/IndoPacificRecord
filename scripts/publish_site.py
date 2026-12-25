#!/usr/bin/env python3
"""Publish the whole site, rendered from the newest main. The only Pages writer.

    python scripts/publish_site.py --worktree DIR [--receipt FILE]

Every other workflow commits its rows to main and stops. This renders all of
main, checks the render and moves `gh-pages` to it, so a page, the Archive
index, the sitemap and the Records it lists can never be released separately.

Running it late, twice or at the same time as another run is safe:
  * the Pages tip is read first, main second, and the push is fast-forward
    only. A push that succeeds therefore carries a main at least as new as the
    one behind the tip it replaced. A push that loses the race starts again.
  * an identical tree is not published again, but every run also reads back
    what the publication before it changed. An interruption after the push is
    finished by the next run, and a change the host missed is reported again
    until it is served.
  * a failed check on the whole site leaves the published site as it was. A
    desk whose pages disagree with the database keeps its last published pages,
    without the rows the site has since withdrawn, corrected or relabelled,
    while every other desk goes out, and the run names it.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urldefrag, urljoin

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.record_corrections import (PUBLISHING, drop_from_export,  # noqa: E402
                                     load_withdrawals)
from core.viewmodel import DAILY_RUN_DATE_ENV, normalize_daily_run_date  # noqa: E402
from scripts.verify_regional_source_index_readback import https_fetcher  # noqa: E402

DOMAIN = "indopacificrecord.org"
LIVE_ORIGIN = "https://" + DOMAIN
PAGES = "refs/remotes/origin/gh-pages"
MAIN = "refs/remotes/origin/main"
MARKER = ".github/state/last_daily_run_date.txt"
BOT = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"
ATTEMPTS = 4
# Pages builds take 22-71 s; the same bounded wait the writers used.
LIVE_TRIES, LIVE_WAIT = 24, 10
# The largest file GitHub accepts, so nothing published can be too big to read back.
LIVE_LIMIT = 100_000_000
NESTED_SAMPLE = 150
INDEX = "archive-research-index.json"   # every item the site publishes
ALWAYS_LIVE = ("index.html", INDEX, "sitemap.xml")

# Run inside the checkout of the main being published, with its own code.
CORPUS = ["scripts/corpus_commit.py"]
RENDER = ["site/render.py"]
REGIONAL = ["-m", "scripts.verify_regional_source_index_readback", "--db",
            "pla_watch.db", "--site-dir", "output", "--only-desk"]
# Every row main has admitted, and no other, is on the desk page and its index.
DESK_GATES = {
    "indonesia": REGIONAL + ["indonesia"],
    "philippines": REGIONAL + ["philippines"],
    "vietnam": REGIONAL + ["vietnam"],
    "korea": ["-m", "scripts.verify_korea_official_link_index", "--db",
              "pla_watch.db", "--site-dir", "output"],
    "us-indopacific": ["-m", "scripts.verify_us_official_link_index", "--db",
                       "pla_watch.db", "--site-dir", "output"],
    "japan": ["-m", "scripts.verify_japan_mod_official_links"],
}
GATES = [
    ["scripts/validate_output.py"],
    ["scripts/verify_frontend_delivery.py", "--root", "output", "--receipt", os.devnull],
    ["-m", "scripts.guard_public_editorial_research", "--root", "output"],
    # Retired China records stay retired and every active record is present.
    ["-m", "scripts.verify_china_retirement_pages_readback", "--db", "pla_watch.db",
     "--expected-output", "output", "--pages-tree", "output"],
]


class PublishHold(RuntimeError):
    """The site was not changed, or could not be confirmed live."""


def git(repo, *args, env=None, ok=(0,)):
    run = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                         text=True, env=env)
    if run.returncode not in ok:
        raise PublishHold("git %s failed: %s" % (args[0], run.stderr.strip()[-400:]))
    return run.stdout.strip()


def fetch(repo, branch, ref):
    depth = (["--depth=1"] if git(repo, "rev-parse", "--is-shallow-repository") == "true"
             else [])
    git(repo, "fetch", "--quiet", "--no-tags", *depth, "origin",
        "+refs/heads/%s:%s" % (branch, ref))
    return git(repo, "rev-parse", ref)


def checkout(repo, worktree, commit):
    if (worktree / ".git").exists():
        git(worktree, "checkout", "--quiet", "--force", "--detach", commit)
        git(worktree, "clean", "-ffdq")
    else:
        git(repo, "worktree", "add", "--quiet", "--detach", str(worktree), commit)
    # Git leaves pla_watch.db alone, so an earlier attempt's copy is replaced here.
    if not passes(worktree, CORPUS + ["open", "--set-aside"], os.environ):
        raise PublishHold("held: main's corpus does not open; the published site is unchanged")


def run_date(worktree):
    """The newest full-update date main states: its marker or its own pages.

    Daily commits pages dated for its run, publishes, and writes the marker
    last. Reading only the marker in between would put yesterday's date back.
    """
    found = []
    marker = worktree / MARKER
    if marker.is_file():
        found.append(normalize_daily_run_date(marker.read_text("utf-8"), MARKER))
    home = worktree / "output/index.html"
    if home.is_file():
        shown = re.search(r"Last full update</dt>\s*<dd>(\d{4}-\d{2}-\d{2})</dd>",
                          home.read_text("utf-8"))
        if shown:
            found.append(normalize_daily_run_date(shown.group(1), "output/index.html"))
    return max(found, default=None)


def passes(worktree, command, env):
    return subprocess.run([sys.executable, *command], cwd=worktree, env=env).returncode == 0


#: Status wording that changed without changing what the row is, as (old, new).
#: Both sides of a comparison are read the new way, so a held desk keeps its rows.
REWORDED = ((" or machine explanation yet.", " or machine explanation."),
            (" Covers selected points only.", ""))


def shown_status(text):
    for old, new in REWORDED:
        text = (text or "").replace(old, new)
    return text


def published_items(index):
    """Each address the site gives an item, with the words, date and status it shows."""
    return {(urldefrag(link)[0], *(item.get(key) for key in
                                   ("title", "original_title", "date", "summary", "text")),
             shown_status(item.get("processing")))
            for item in json.loads(index)["records"]
            for link in (item.get("ipr_url"), item.get("source_url")) if link}


class ListRows(HTMLParser):
    """Where each <li> of a page lies, and the addresses it links itself."""

    def __init__(self, page, route):
        super().__init__()
        self.base = LIVE_ORIGIN + "/" + route
        self.lines = [0] + [end.end() for end in re.finditer("\n", page)]
        self.open, self.rows, self.links = [], [], set()
        self.feed(page)

    def position(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag, attrs):
        if tag == "li":
            self.open.append((self.position(), set()))
        elif tag == "a":
            link = urldefrag(urljoin(self.base, dict(attrs).get("href") or ""))[0]
            self.links.add(link)
            if self.open:
                self.open[-1][1].add(link)

    def handle_endtag(self, tag):
        if tag == "li" and self.open:
            start, links = self.open.pop()
            self.rows.append((start, self.position() + len("</li>"), links))


def without_rows(page, route, withdrawn):
    """`page` without the list rows that link a withdrawn address."""
    while True:
        listed = ListRows(page, route)
        left = listed.links & withdrawn
        if not left:
            return page
        row = next((row for row in listed.rows if row[2] & withdrawn), None)
        if row is None:
            raise PublishHold("held: the last published %s still links %s, which the site has "
                              "withdrawn; the published site is unchanged" % (route, min(left)))
        page = page[:row[0]] + page[row[1]:]


def desk_pages(site, desk):
    """The desk page and the pages of its official-link index, as (route, text)."""
    for path in [site / (desk + ".html"), site / (desk + "-official-links.html"),
                 *sorted((site / (desk + "-official-links")).glob("*.html"))]:
        if path.is_file():
            yield path.relative_to(site).as_posix(), path.read_bytes().decode("utf-8")


def keep_last_published(worktree, desk, before, hidden=()):
    """Put back the desk page and official-link index that `before` served.

    An item stays listed only if this render still publishes it with the same
    words, date and status, so a retired, withdrawn or held item does not come
    back. The status counts because it can be all that changes when a record's
    summary is withheld. A reworded status therefore drops rows until the desk
    passes. The index names a link that a Brief also cites only as a citation,
    so such a link stays only if this render's desk pages still show it.
    Returns how many rows were left out.
    """
    site = worktree / "output"
    linked = set().union(*(ListRows(page, route).links for route, page in desk_pages(site, desk)))
    for route in (desk + ".html", desk + "-official-links.html", desk + "-official-links"):
        path = site / route
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
        if git(worktree, "ls-tree", before, "--", route):
            git(site, "--work-tree=.", "restore", "--source=" + before, "--worktree",
                "--", route)
    if not (site / (desk + ".html")).is_file():
        raise PublishHold("held: %s failed its check and was never published" % desk)
    old, new = (published_items(index) for index in (
        git(worktree, "show", before + ":" + INDEX), (site / INDEX).read_text("utf-8")))
    cited = {urldefrag(item[link])[0]
             for item in json.loads((site / INDEX).read_text("utf-8"))["records"]
             if item["id"].startswith("cited:") for link in ("ipr_url", "source_url")}
    withdrawn = {item[0] for item in old - new} | (cited - linked) | set(hidden)
    left_out = 0
    for route, page in dict(desk_pages(site, desk)).items():
        kept = without_rows(page, route, withdrawn)
        left_out += page.count("<li") - kept.count("<li")
        (site / route).write_bytes(kept.encode("utf-8"))
    return left_out


def render(worktree, before):
    """Render and check output/. Returns each desk held at its last pages, with
    the number of rows left out of them."""
    # Only this render and its checks leave the withdrawn records off.
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **{PUBLISHING: "1"})
    env.pop(DAILY_RUN_DATE_ENV, None)
    date = run_date(worktree)
    if date:
        env[DAILY_RUN_DATE_ENV] = date
    if not passes(worktree, RENDER, env):
        raise PublishHold("held: the site did not render; the published site is unchanged")
    # The renderer carries data/articles.json forward, so a withdrawn entry is
    # taken out of this throwaway copy only (core/record_corrections.py).
    config = worktree / "config/record_corrections.json"
    hidden = load_withdrawals(config) if config.is_file() else {}
    drop_from_export(worktree / "output/data/articles.json", hidden)
    held = {desk: 0 for desk, gate in DESK_GATES.items() if not passes(worktree, gate, env)}
    for desk in held:
        held[desk] = keep_last_published(worktree, desk, before, hidden)
    for gate in GATES:
        if not passes(worktree, gate, env):
            raise PublishHold("held: %s failed; the published site is unchanged"
                              % " ".join(gate[:2]))
    if not passes(worktree, CORPUS + ["unchanged"], env):
        raise PublishHold("held: rendering changed the database")
    output = worktree / "output"
    if ((output / "CNAME").read_text("utf-8").strip() != DOMAIN
            or not (output / ".nojekyll").is_file()):
        raise PublishHold("held: the render lost its domain or .nojekyll")
    return held


def commit_tree(repo, tree, parent, message):
    env = dict(os.environ, GIT_AUTHOR_NAME=BOT, GIT_AUTHOR_EMAIL=BOT_EMAIL,
               GIT_COMMITTER_NAME=BOT, GIT_COMMITTER_EMAIL=BOT_EMAIL)
    return git(repo, "commit-tree", tree, "-p", parent, "-m", message, env=env)


def output_tree(worktree):
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        site = worktree / "output"
        git(site, "--work-tree=.", "add", "--all", "--force", ".", env=env)
        return git(site, "write-tree", env=env)


def push(repo, commit):
    """True when gh-pages is now `commit`; False when another publisher won."""
    run = subprocess.run(["git", "-C", str(repo), "push", "--quiet", "origin",
                          commit + ":refs/heads/gh-pages"], capture_output=True, text=True)
    if run.returncode == 0:
        return True
    sys.stderr.write(run.stderr)
    return fetch(repo, "gh-pages", PAGES) == commit


def changes(repo, before, after):
    """{route: "A", "M" or "D"} between two states of the site."""
    lines = git(repo, "diff-tree", "-r", "--no-renames", "--name-status", "-z",
                before, after).split("\0")
    return dict(zip(lines[1::2], lines[0::2]))


def last_changes(repo, tip):
    """What the newest publication behind `tip` changed; a rebuild changes nothing."""
    known = 0
    while True:
        history = [line.split() for line in git(
            repo, "log", "--first-parent", "--format=%H %T", tip).splitlines()]
        for commit, tree in history:
            if tree != history[0][1]:
                return changes(repo, commit, tip)
        if len(history) == known or git(repo, "rev-parse", "--is-shallow-repository") != "true":
            return {}
        known = len(history)
        git(repo, "fetch", "--quiet", "--no-tags", "--depth=%d" % (2 * known), "origin", tip)


def live_routes(repo, before, after):
    """(route, expected) pairs to read back: None means it must be gone."""
    listed = set(git(repo, "ls-tree", "--name-only", after).splitlines())
    routes = dict.fromkeys((r for r in ALWAYS_LIVE if r in listed), True)
    own = changes(repo, before, after)
    # The run that published `before` may have found it stale or been stopped,
    # so what that publication changed is read back as well.
    earlier = {r: s for r, s in last_changes(repo, before).items() if r not in own}
    for changed in (own, earlier):
        # Withdrawals, top-level pages, new pages and index months are read back.
        # The rest of a full Daily redeploy is thousands of pages and is sampled.
        removed = [r for r, status in changed.items() if status == "D"]
        top = [r for r, status in changed.items() if status != "D" and "/" not in r]
        nested = sorted((status != "A", "-official-links/" not in r, r)
                        for r, status in changed.items() if status != "D" and "/" in r)
        routes.update(dict.fromkeys(top + [r for _, _, r in nested[:NESTED_SAMPLE]], True))
        routes.update(dict.fromkeys(removed[:NESTED_SAMPLE]))
    return [(r, live) for r, live in routes.items() if r not in {"CNAME", ".nojekyll"}]


def serves(worktree, route, expected, get):
    from urllib.error import HTTPError
    try:
        body = get(LIVE_ORIGIN + "/" + route)
    except HTTPError as error:
        return expected is None and error.code == 404
    except (OSError, ValueError):
        return False
    return expected is not None and body == (worktree / "output" / route).read_bytes()


def wait_live(repo, worktree, commit, routes, *, get, sleep):
    """'live', 'superseded' by a newer publication, or the stale routes."""
    for attempt in range(LIVE_TRIES):
        # In order, stopping at the first stale page: a build lands whole.
        while routes and serves(worktree, *routes[0], get):
            routes = routes[1:]
        if not routes:
            return "live"
        if fetch(repo, "gh-pages", PAGES) != commit:
            return "superseded"
        if attempt + 1 < LIVE_TRIES:
            sleep(LIVE_WAIT)
    return [r for r, _ in routes]


def confirm(repo, worktree, before, commit, *, get, sleep):
    routes = live_routes(repo, before, commit)
    state = wait_live(repo, worktree, commit, routes, get=get, sleep=sleep)
    if not isinstance(state, list):
        return state, commit
    # The branch is right but the host did not build it. One empty commit asks
    # for a new build; a second failure is reported, never retried in a loop.
    again = commit_tree(repo, git(repo, "rev-parse", commit + "^{tree}"), commit,
                        "Rebuild the site: the last Pages build was not served")
    if not push(repo, again):
        return "superseded", commit
    state = wait_live(repo, worktree, again, routes, get=get, sleep=sleep)
    if isinstance(state, list):
        raise PublishHold("published but not live after a rebuild: " + ", ".join(state[:10]))
    return state, again


def publish(repo, worktree, *, get=None, sleep=time.sleep):
    repo, worktree = Path(repo), Path(worktree)
    get = get or https_fetcher("publish_site", LIVE_LIMIT)
    for attempt in range(1, ATTEMPTS + 1):
        before = fetch(repo, "gh-pages", PAGES)   # before main: see the docstring
        source = fetch(repo, "main", MAIN)
        checkout(repo, worktree, source)
        held = render(worktree, before)
        tree = output_tree(worktree)
        if tree == git(repo, "rev-parse", before + "^{tree}"):
            commit = before
        else:
            commit = commit_tree(repo, tree, before, "Publish main %s\n\nRun: %s" % (
                source, os.environ.get("GITHUB_RUN_ID", "local")))
            if not push(repo, commit):
                print("gh-pages moved during attempt %d; starting again" % attempt)
                continue
        counts = {"A": 0, "M": 0, "D": 0}
        if commit != before:
            for line in git(repo, "diff-tree", "-r", "--no-renames", "--name-status",
                            before, commit).splitlines():
                counts[line[0]] = counts.get(line[0], 0) + 1
        state, final = confirm(repo, worktree, before, commit, get=get, sleep=sleep)
        return {"main": source, "pages_before": before, "pages": final,
                "published": commit != before, "attempt": attempt, "state": state,
                "held_desks": list(held), "held_rows_left_out": held,
                "added": counts["A"], "changed": counts["M"], "removed": counts["D"]}
    raise PublishHold("gh-pages kept moving; the next run publishes the newest main")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--worktree", type=Path, required=True,
                        help="disposable checkout of main to render in")
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--fail-on-held-desk", action="store_true",
                        help="after publishing, exit 1 if a desk was held back")
    args = parser.parse_args(argv)
    try:
        result = publish(ROOT, args.worktree.resolve())
    except PublishHold as hold:
        print("::error title=Site not published::%s" % hold)
        return 1
    text = json.dumps(result, indent=2, sort_keys=True)
    print(text)
    if args.receipt:
        args.receipt.write_text(text + "\n", encoding="utf-8")
    for desk in result["held_desks"]:
        print("::error title=Desk held at its last published pages::%s: the new pages "
              "do not match the database; every other page was published. %d of its rows "
              "were left out because the site has withdrawn, corrected or relabelled them"
              % (desk, result["held_rows_left_out"][desk]))
    return 1 if result["held_desks"] and args.fail_on_held_desk else 0


if __name__ == "__main__":
    raise SystemExit(main())
