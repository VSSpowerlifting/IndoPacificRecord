"""Withdrawing one published Record: off the public site, deleted nowhere.

See core/record_corrections.py. The configured list is checked here, so a bad
entry fails in its own pull request. One planted entry per record kind is then
built as the publisher builds. The tracked database is only read.
"""
import contextlib
import hashlib
import html
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "site" / "preview"))

import generate_preview as gp  # noqa: E402
from core import daily_machine_records as dmr  # noqa: E402
from core import record_corrections as rc  # noqa: E402
from core.cited_source_records import cited_path, url_key  # noqa: E402
from scripts.reconcile_db import _read_only  # noqa: E402

TRACKED_DB = REPO_ROOT / "pla_watch.db"
ORIGIN = "https://indopacificrecord.org"
NOTICE = "IPR took this record off the site."
DECISION = "DECISION_LOG.md: 2099-01-01 — Test only"
#: A stored URL column per table: every address the database can publish.
URL_TABLES = (
    ("articles", "url"),
    ("regional_official_source_links", "canonical_official_url"),
    ("korea_official_source_records", "canonical_official_url"),
    ("singapore_mindef_source_records", "canonical_official_url"),
    ("japan_jcg_source_records", "canonical_official_url"),
    ("uscc_press_source_records", "canonical_official_url"),
    ("uscc_official_source_records", "canonical_official_url"),
    ("treasury_official_source_records", "canonical_official_url"),
    ("bis_authenticated_official_source_records", "canonical_official_url"),
)


def entry(url, **changes):
    return dict({"source_url": url, "withdrawn_on": "2099-01-02",
                 "decision": DECISION, "notice": NOTICE}, **changes)


@contextlib.contextmanager
def configured(entries, publishing=False):
    """A scratch list, seen as the publisher sees it when ``publishing``."""
    with tempfile.TemporaryDirectory() as tmp:
        data = json.loads(rc.PATH.read_text(encoding="utf-8"))
        path = Path(tmp) / "record_corrections.json"
        path.write_text(json.dumps(dict(data, withdrawals=entries)), encoding="utf-8")
        with mock.patch.object(rc, "PATH", path), \
                mock.patch.dict(os.environ, {rc.PUBLISHING: "1" if publishing else ""}):
            yield


def names(url):
    """The address as a page or its source can write it, and no longer address."""
    forms = {url, urllib.parse.unquote(url),
             urllib.parse.quote(url, safe=":/?&=#%+,;@!$'()*")}
    forms |= {html.escape(f, quote=q) for f in forms for q in (False, True)}
    end = r"""(?=[.,;:!?)\]}]*(?:$|[\s"'<>#`\\]|&(?:quot|lt|gt|#)))"""
    # As the value of another address's query, where "&" ends it.
    whole = re.escape(urllib.parse.quote(url, safe=""))
    pattern = "(?:%s)%s|%s(?=$|[\\s\"'<>#&])" % (
        "|".join(map(re.escape, sorted(forms))), end, whole)
    # Percent codes may be written in either case.
    return re.compile(re.sub(r"%([0-9A-F]{2})", r"%(?i:\1)", pattern))


#: Hand-written sources the public build puts into pages. Briefs, editions,
#: Dossiers and timelines have their own rule, and the record lists that the
#: publisher filters are not here.
PAGE_SOURCES = ("site/preview/templates/**/*.html", "site/preview/*.py",
                "site/preview/*.js", "site/preview/staff.json", "desks/**/*.json",
                "research/approved_desk_research.json", "site/assets/**/*.json")
#: In an image manifest only these fields reach a page.
CREDIT_FIELD = re.compile(r'"(?:source_page|original_url|license_url)":')


def typed_into(url, root=REPO_ROOT):
    """["file line N", ...] wherever a page source spells the address out."""
    found, pattern = [], names(url)
    for source in PAGE_SOURCES:
        for path in sorted(root.glob(source)):
            name = path.relative_to(root).as_posix()
            lines = path.read_text(encoding="utf-8").splitlines()
            found += ["%s line %d" % (name, number)
                      for number, line in enumerate(lines, 1)
                      if pattern.search(line) and (not name.startswith("site/assets/")
                                                   or CREDIT_FIELD.search(line))]
    return found


def brief_urls():
    urls = []
    for path in sorted((REPO_ROOT / "briefs").glob("*.json")):
        sidecar = json.loads(path.read_text(encoding="utf-8"))
        if sidecar.get("editorial_status") == "approved":
            urls += [r["url"] for r in sidecar.get("publisher_references") or []]
    return urls


def evidence_ids():
    """{stored record id: the approved Dossier or timeline that cites it}."""
    cited = {}
    for folder in ("dossiers", "timelines"):
        for path in sorted((REPO_ROOT / folder).glob("*.json")):
            sidecar = json.loads(path.read_text(encoding="utf-8"))
            if sidecar.get("editorial_status") != "approved":
                continue
            refs = sidecar.get("sources") if folder == "dossiers" else [
                e for item in sidecar["entries"] for e in item["evidence"]]
            for ref in refs:
                cited.setdefault(ref["record_id"], "%s/%s" % (folder, path.name))
    return cited


def counted_links():
    """The fixed link lists whose desk page states how many links it has."""
    from core.indonesia_official_index import load as indonesia
    from core.indonesia_press_index import load as press
    from core.korea_additional_public_links import load_additional_korea_official_links
    from core.korea_public_bibliography import load_public_korea_links
    from core.us_pacom_official_links import load_us_pacom_official_links
    return [r["source_url"] for r in
            indonesia() + press() + load_us_pacom_official_links()
            + load_public_korea_links() + load_additional_korea_official_links()]


def static_links():
    from core.korea_published_originals import read_release_index
    from core.reviewed_source_links import load_public_desk_references
    references = [r["source_url"] for desk in ("philippines", "indonesia", "vietnam")
                  for r in load_public_desk_references(desk)]
    return (counted_links() + references
            + [r["official_url"] for r in read_release_index()])


def published_urls():
    with _read_only(str(TRACKED_DB)) as con:
        stored = [r[0] for table, column in URL_TABLES
                  for r in con.execute("SELECT %s FROM %s" % (column, table))]
    return set(stored) | set(static_links()) | set(brief_urls())


def withdrawal_problems(withdrawn, root=REPO_ROOT):
    """Why a configured withdrawal cannot be published, in plain words."""
    if not withdrawn:
        return []
    problems = []
    known = published_urls()
    cited = evidence_ids()
    log = (REPO_ROOT / "DECISION_LOG.md").read_text(encoding="utf-8").splitlines()
    headings = {line.lstrip("# ").strip() for line in log if line.startswith("#")}
    for url, item in withdrawn.items():
        typed = typed_into(url, root)
        if typed:
            problems.append(
                "%s is typed by hand at %s. Delete that item in this pull request and "
                "correct any count in the sentences around it. %s"
                % (url, ", ".join(typed), "Keep the list entry." if url in known else
                   "The address belongs to no record, so no list entry is needed: remove "
                   "its entry too."))
        elif url not in known:
            problems.append("%s matches no record. Copy the exact official address." % url)
        heading = item["decision"].split(": ", 1)[1]
        if heading not in headings:
            problems.append("%s: DECISION_LOG.md has no heading '%s'. Record the owner's "
                            "decision there first." % (url, heading))
        with _read_only(str(TRACKED_DB)) as con:
            ids = [r[0] for r in con.execute("SELECT id FROM articles WHERE url=?", (url,))]
        for record_id in ids:
            if record_id in cited:
                problems.append(
                    "%s is record %d, which %s cites. The editor must revise it first."
                    % (url, record_id, cited[record_id]))
    return problems


def publisher_hold(entries):
    """Why the publisher would hold a desk or the site with this list, or None.

    Its own render and gates run on a throwaway copy of this checkout, so
    nothing is pushed, fetched or written here. An empty list costs nothing.
    """
    if not entries:
        return None
    from scripts import publish_site
    said = []

    def passes(worktree, command, env):
        run = subprocess.run([sys.executable, *command], cwd=worktree, env=env,
                             capture_output=True, text=True, errors="replace")
        if run.returncode:
            said.extend((run.stdout + run.stderr).strip().splitlines()[-12:])
        return run.returncode == 0

    def held(worktree, desk, *_):
        # The publisher would keep this desk's last pages; here that is a failure.
        raise publish_site.PublishHold("held: %s failed its check" % desk)

    with tempfile.TemporaryDirectory(prefix="ipr-hold-") as tmp:
        tree = Path(tmp) / "tree"
        # The publisher opens the committed corpus. A copied working database has
        # no .git state beside it, so the corpus guard rightly refuses one that
        # differs from the commit, as it does under the growth canary.
        shutil.copytree(REPO_ROOT, tree, symlinks=True,
                        ignore=shutil.ignore_patterns(
                            ".git", "__pycache__", ".venv", "venv", "cache", "worktrees",
                            "pla_watch.db*"))
        with configured(entries):
            shutil.copyfile(rc.PATH, tree / "config" / rc.PATH.name)
        with mock.patch.object(publish_site, "passes", passes), \
                mock.patch.object(publish_site, "keep_last_published", held):
            try:
                publish_site.render(tree, None)
            except (publish_site.PublishHold, ValueError) as error:
                return "\n".join([str(error), *said])
    return None


#: Where hand-written and already issued pages live. A withdrawal edits none.
HUMAN_PAGES = ("output/the-pla-watch/**/*.html", "output/the-pla-watch/**/*.xml",
               "briefs/*.json", "dossiers/*.json", "timelines/*.json")


def other_places(withdrawn):
    """What a withdrawal leaves showing, for the owner to decide."""
    notes = []
    if not withdrawn:
        return notes
    pages = [(path.relative_to(REPO_ROOT).as_posix(), path.read_text(encoding="utf-8"))
             for pattern in HUMAN_PAGES for path in sorted(REPO_ROOT.glob(pattern))]
    with _read_only(str(TRACKED_DB)) as con:
        items = con.execute("SELECT url, title_original, published_date FROM articles").fetchall()
    index = json.loads((REPO_ROOT / "output/archive-research-index.json").read_text("utf-8"))
    items += [(r.get("source_url"), r.get("original_title") or r.get("title"), r.get("date"))
              for r in index["records"]]
    copies = {}
    for url, title, day in items:
        # A title IPR made up from the source and date identifies no document.
        if url and title and day and day not in title and "official source —" not in title:
            copies.setdefault((title.strip(), day[:10]), set()).add(url)
    counted = set(counted_links())
    for url in withdrawn:
        if url in counted:
            notes.append("%s is in a fixed link list whose desk page states the number of "
                         "links. That number will be one too high; ask an engineer to reword "
                         "it." % url)
        for name, text in pages:
            if names(url).search(text):
                notes.append("%s is still shown by %s, which a person wrote. It is not "
                             "edited; the owner decides." % (url, name))
        same = sorted({other for urls in copies.values() if url in urls
                       for other in urls} - set(withdrawn))
        for other in same:
            notes.append("%s has the same original title and date as %s. If it is the same "
                         "document, it needs its own entry." % (other, url))
    return notes


class Configuration(unittest.TestCase):
    def test_shipped_list_is_publishable(self):
        self.assertIn("withdrawals", json.loads(rc.PATH.read_text(encoding="utf-8")))
        withdrawn = rc.load_withdrawals()
        for note in other_places(withdrawn):
            print("\n::warning title=Withdrawal::%s" % note)
        self.assertEqual(withdrawal_problems(withdrawn), [])
        self.assertIsNone(publisher_hold(list(withdrawn.values())))

    def test_the_publisher_hold_is_reported(self):
        # A well formed entry the publisher cannot publish: a Dossier needs the record.
        with _read_only(str(TRACKED_DB)) as con:
            url = con.execute("SELECT url FROM articles WHERE id=?",
                              (min(evidence_ids()),)).fetchone()[0]
        with configured([entry(url)]):
            self.assertEqual(set(rc.load_withdrawals()), {url})
        self.assertRegex(publisher_hold([entry(url)]) or "", r"(?s)^held: .*ineligible_source")

    def test_only_the_publisher_applies_the_list(self):
        with configured([entry("https://example.gov/a")]):
            self.assertEqual(rc.publishing_withdrawals(), {})
        with configured([entry("https://example.gov/a")], publishing=True):
            self.assertEqual(set(rc.publishing_withdrawals()), {"https://example.gov/a"})

    def test_a_malformed_entry_says_what_to_do(self):
        good = entry("https://example.gov/a")
        bad = [
            ([dict(good, reviewer="someone")], "give exactly"),
            ([{k: v for k, v in good.items() if k != "notice"}], "give exactly"),
            ([dict(good, source_url="record/1.html")], "official address"),
            ([dict(good, withdrawn_on="2 January")], "YYYY-MM-DD"),
            ([dict(good, withdrawn_on="20261225")], "YYYY-MM-DD"),
            ([dict(good, withdrawn_on="2026-W52-4")], "YYYY-MM-DD"),
            ([dict(good, withdrawn_on="2026-02-30")], "YYYY-MM-DD"),
            ([dict(good, decision=DECISION + " ")], "give exactly"),
            ([dict(good, notice="")], "give exactly"),
            ([list(good)], "give exactly"),
            ([dict(good, notice="One.\nTwo.")], "plain words"),
            ([dict(good, notice="The record quoted a template mark {{ in error.")], "plain words"),
            ([dict(good, notice="The record gave 40%} in error.")], "plain words"),
            ([dict(good, notice="See assets/editorial/x.webp for this.")], "plain words"),
            ([dict(good, notice="The record gave \ud83d in error.")], "plain words"),
            ([dict(good, notice="See https://example.gov/a instead.")], "plain words"),
            ([dict(good, notice="No full stop")], "one or two short sentences"),
            ([dict(good, decision="the owner said so")], "DECISION_LOG.md: "),
            ([dict(good, notice="One. Two. Three.")], "one or two short sentences"),
            ([dict(good, notice="x" * 300 + ".")], "one or two short sentences"),
            ([good, good], "already has an entry"),
        ]
        for entries, words in bad:
            with self.subTest(words=words), configured(entries):
                with self.assertRaisesRegex(ValueError, "record_corrections.json.*" + words):
                    rc.load_withdrawals()
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "c.json"
            broken.write_text('{"withdrawals": [,]}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "not valid JSON at line 1"):
                rc.load_withdrawals(broken)
            broken.write_text('{"withdrawals": [%s], "withdrawals": []}' % json.dumps(good),
                              encoding="utf-8")
            with self.assertRaisesRegex(ValueError, '"withdrawals" is written twice'):
                rc.load_withdrawals(broken)
            for text in ("{}", '{"withdrawal": []}', '{"withdrawals": {}}',
                         '{"withdrawals": null}', "[]"):
                with self.subTest(text=text):
                    broken.write_text(text, encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, '"withdrawals" must be a list'):
                        rc.load_withdrawals(broken)

    def test_bad_entries_get_a_plain_message(self):
        cited_id = min(evidence_ids())
        with _read_only(str(TRACKED_DB)) as con:
            cited_url = con.execute("SELECT url FROM articles WHERE id=?",
                                    (cited_id,)).fetchone()[0]
        unrecorded = "DECISION_LOG.md: 2099-01-01 — No such heading"
        with configured([entry("https://example.gov/no-such-page", decision=unrecorded),
                         entry(cited_url)]):
            text = " ".join(withdrawal_problems(rc.load_withdrawals()))
        self.assertIn("matches no record", text)
        self.assertIn("The editor must revise it first", text)
        self.assertIn("has no heading", text)

    def test_human_pages_and_second_copies_are_named(self):
        edition = next(iter(sorted((REPO_ROOT / "output/the-pla-watch/posts").glob("*.html"))))
        cited = re.search(r'href="(http://www\.81\.cn/[^"]+)"',
                          edition.read_text(encoding="utf-8")).group(1)
        with _read_only(str(TRACKED_DB)) as con:
            first, second = con.execute(
                "SELECT MIN(url), MAX(url) FROM articles WHERE title_original != '' "
                "GROUP BY title_original, published_date HAVING COUNT(DISTINCT url) > 1 "
                "LIMIT 1").fetchone()
        notes = "\n".join(other_places({cited: {}, first: {}, counted_links()[0]: {}}))
        self.assertIn(edition.relative_to(REPO_ROOT).as_posix(), notes)
        self.assertIn(second + " has the same original title and date", notes)
        self.assertIn("states the number of links", notes)


class TypedAddresses(unittest.TestCase):
    """An address written by hand is out of the list's reach, so the check fails."""

    def test_the_item_has_to_be_deleted_first(self):
        desk = "site/preview/templates/desk.html"
        text = (REPO_ROOT / desk).read_text(encoding="utf-8")
        hrefs = re.findall(r'href="(https://[^"{}]+)"', text)
        known, cited = published_urls(), evidence_ids()
        with _read_only(str(TRACKED_DB)) as con:
            cited_urls = {url for record_id, url in con.execute("SELECT id, url FROM articles")
                          if record_id in cited}
        record = next(u for u in hrefs if u in known and u not in cited_urls)
        other = next(u for u in hrefs if u not in known)
        log = (REPO_ROOT / "DECISION_LOG.md").read_text(encoding="utf-8")
        decision = "DECISION_LOG.md: " + re.search(r"^## (.+?)\s*$", log, re.M).group(1)
        for url, ending in ((record, "Keep the list entry."),
                            (other, "so no list entry is needed: remove its entry too.")):
            number = next(n for n, line in enumerate(text.splitlines(), 1) if url in line)
            [problem] = withdrawal_problems({url: entry(url, decision=decision)})
            self.assertIn("%s line %d" % (desk, number), problem)
            self.assertIn("Delete that item in this pull request and correct any count",
                          problem)
            self.assertTrue(problem.endswith(ending), problem)
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / desk
            copy.parent.mkdir(parents=True)
            copy.write_text("\n".join(line for line in text.splitlines() if record not in line),
                            encoding="utf-8")
            self.assertEqual(withdrawal_problems(
                {record: entry(record, decision=decision)}, Path(tmp)), [])

    def test_every_page_source_and_written_form_is_searched(self):
        url = "https://example.gov/a b?x=1&y=2"
        lines = [  # (file, line, found)
            ("site/preview/templates/deep/x.html", '<a href="%s">' % url, True),
            ("site/preview/templates/x.html", '<a href="%s">' % html.escape(url), True),
            ("site/preview/x.py", "See %s." % url.replace(" ", "%20"), True),
            ("site/preview/x.js", "?u=" + urllib.parse.quote(url, safe="") + "&z=1", True),
            ("site/preview/staff.json", '"%s"' % url, True),
            ("desks/x/manifest.json", '"%s#top"' % url, True),
            ("research/approved_desk_research.json", '"%s",' % url, True),
            ("site/assets/x/manifest.json", '"source_page": "%s"' % url, True),
            ("site/assets/y/manifest.json", '"article_urls": ["%s"]' % url, False),
            ("site/preview/templates/long.html",
             '"%s0" "%s/b" "%s.pdf" "%s&amp;z=3"' % (url, url, url, url), False),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for name, line, _found in lines:
                path = Path(tmp) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("first\n" + line + "\n", encoding="utf-8")
            self.assertEqual(sorted(typed_into(url, Path(tmp))),
                             sorted(name + " line 2" for name, _, found in lines if found))


def _pick():
    """One published address per record kind, chosen from the tracked data."""
    cited = evidence_ids()
    briefs = {url_key(u) for u in brief_urls()}
    with configured([]):
        records = dmr.load_all(TRACKED_DB)
    machine = {r["url"]: r for r in records}
    with _read_only(str(TRACKED_DB)) as con:
        def first(sql, *args, keep=lambda row: True):
            for row in con.execute(sql, args):
                if row[0] not in cited and url_key(row[1]) not in briefs and keep(row):
                    return row[1]
            raise AssertionError("no example of this record kind: " + sql)

        article = ("SELECT a.id, a.url FROM articles a JOIN sources s ON s.id=a.source_id "
                   "WHERE a.analyzed_at IS NOT NULL AND a.passed_relevance=1 AND ")
        link = "SELECT 0, canonical_official_url FROM %s "
        regional = link % "regional_official_source_links" + "WHERE source_family=?"

        def explained(family, only):
            return next(r["url"] for r in records
                        if r["source_family"] == family and bool(r.get("metadata_only")) != only
                        and url_key(r["url"]) not in briefs)

        from core.korea_published_originals import read_release_index
        originals = {r["official_url"] for r in read_release_index()}
        picks = {
            "china_article": first(article + "s.slug='pla_daily' ORDER BY a.id DESC"),
            "mindef_article": first(article + "s.slug='sg_mindef_releases' ORDER BY a.id DESC"),
            "mindef_explanation": explained("sg_mindef_releases", True),
            "vietnam_article": first(
                article + "s.desk_id='vietnam' AND a.url IN (SELECT canonical_official_url "
                "FROM regional_official_source_links) ORDER BY a.id"),
            "korea_article": first(
                "SELECT k.article_id, a.url FROM korea_corpus_admissions k "
                "JOIN articles a ON a.id=k.article_id WHERE k.processing_state='processed' "
                "AND a.url IN (SELECT canonical_official_url FROM "
                "korea_official_source_records) ORDER BY a.id DESC",
                keep=lambda r: r[1] in originals),
            "afp_explanation": explained("ph_afp_articles", True),
            "kemhan_explanation": explained("id_kemhan_news", True),
            "metadata_only": explained("id_kemhan_news", False),
            "jcg": explained("jp_jcg_press_en", True),
            "treasury_link": first(link % "treasury_official_source_records"),
            "uscc_link": first(link % "uscc_official_source_records"),
            "bis_link": first(link % "bis_authenticated_official_source_records"),
            "japan_mod_link": first(regional, "jp_mod_news_ja"),
            "vietnam_link": first(regional + " AND canonical_official_url NOT IN "
                                  "(SELECT url FROM articles)", "vn_mps_foreign_affairs_vi"),
            "korea_link": first(
                link % "korea_official_source_records" + "WHERE canonical_official_url "
                "NOT IN (SELECT url FROM articles) ORDER BY publisher_posted_date DESC",
                keep=lambda r: r[1] not in originals),
        }
    from core.indonesia_official_index import load as indonesia
    from core.us_pacom_official_links import load_us_pacom_official_links
    picks["pacom_link"] = next(r["source_url"] for r in load_us_pacom_official_links()
                               if url_key(r["source_url"]) not in briefs)
    picks["static_list"] = next(r["source_url"] for r in indonesia()
                                if url_key(r["source_url"]) not in briefs)
    from core.korea_english_publication import public_registry
    from core.korea_additional_public_links import load_additional_korea_official_links
    from core.korea_public_bibliography import load_public_korea_links
    # A licensed original with reviewed English pages, and a fixed-list link.
    picks["korea_english"] = public_registry()[0][2]["official_url"]
    picks["korea_fixed_link"] = next(
        r["source_url"]
        for r in load_public_korea_links() + load_additional_korea_official_links()
        if r["source_url"] not in set(picks.values()))
    # A Brief cites it and IPR holds no other record of it.
    cited_pages = sorted((REPO_ROOT / "output" / "record").glob("cited-*.html"))
    held = {p.name for p in cited_pages
            if 'http-equiv="refresh"' not in p.read_text(encoding="utf-8")}
    picks["brief_cited"] = next(u for u in brief_urls()
                                if cited_path(u).split("/")[1] in held)
    return picks


def _build(out):
    gp.build(out, "Indo-Pacific Record", TRACKED_DB,
             snapshot=gp.snapshot_from_corpus(TRACKED_DB), legacy_routes=True,
             site_origin=ORIGIN, daily_run_date="2099-01-03")


class PlantedWithdrawals(unittest.TestCase):
    """The same entries, built plainly and then as the publisher builds."""

    @classmethod
    def setUpClass(cls):
        tmp = Path(tempfile.mkdtemp(prefix="ipr-withdrawal-"))
        cls.addClassCleanup(shutil.rmtree, tmp, True)
        cls.picks = _pick()
        cls.entries = [entry(u) for u in sorted(set(cls.picks.values()))]
        cls.db_before = hashlib.sha256(TRACKED_DB.read_bytes()).hexdigest()
        with configured(cls.entries):
            cls.records_before = {r["url"]: r for r in dmr.load_all(TRACKED_DB)}
            _build(tmp / "plain")
        cls.plain = cls._read(tmp / "plain")
        cls.pages_before = cls._record_pages(cls.plain, cls.picks.values())
        cls.site = tmp / "published"
        with configured(cls.entries, publishing=True):
            _build(cls.site)
        cls.text = cls._read(cls.site)

    @staticmethod
    def _read(site):
        return {p.relative_to(site).as_posix(): p.read_text(encoding="utf-8")
                for pattern in ("*.html", "*.json", "*.xml") for p in site.rglob(pattern)}

    @classmethod
    def _record_pages(cls, site, urls):
        """{address: {route: page}} for the record pages each address had."""
        with _read_only(str(TRACKED_DB)) as con:
            stored = con.execute("SELECT id, url FROM articles").fetchall()
        routes = {url: [cited_path(url)] for url in urls}
        for record_id, url in stored:
            if url in routes:
                routes[url].append("record/%d.html" % record_id)
        for url, record in cls.records_before.items():
            if url in routes:
                routes[url].append(record["record_path"])
        return {url: {r: site[r] for r in found if r in site}
                for url, found in routes.items()}

    def _notice(self, route):
        page = self.text[route]
        self.assertIn(NOTICE, page)
        self.assertIn("2 January 2099", page)
        self.assertIn('content="noindex', page)
        self.assertNotIn("/%s</loc>" % route, self.text["sitemap.xml"])
        self.assertNotIn(route, self.text["archive-research-index.json"])

    def _gone(self, kind, *, own_page=True):
        url = self.picks[kind]
        pages = self.pages_before[url]
        self.assertEqual(bool(pages), own_page, pages.keys())
        # A plain render still has it. Only an approved Brief's own words may
        # still give the address on the published one.
        self.assertTrue(any(names(url).search(t) for t in self.plain.values()), url)
        self.assertEqual(sorted(
            name for name, text in self.text.items()
            if not name.startswith("briefs/") and names(url).search(text)), [])
        for route, old in pages.items():
            self.assertNotIn(NOTICE, old)
            self._notice(route)
            title = re.search(r"<h1[^>]*>(.*?)</h1>", old, re.S)
            if title and 'http-equiv="refresh"' not in old:
                self.assertNotIn(title.group(1).strip(), self.text[route])
        record = self.records_before.get(url)
        if record and record.get("summary"):
            opening = record["summary"][:60]
            self.assertFalse([n for n, t in self.text.items()
                              if opening in t or html.escape(opening) in t])

    def _article(self, kind):
        with _read_only(str(TRACKED_DB)) as con:
            record_id = con.execute("SELECT id FROM articles WHERE url=?",
                                    (self.picks[kind],)).fetchone()[0]
        self._gone(kind)
        index = json.loads(self.text["corpus-index.json"])
        self.assertNotIn(record_id, [r[0] for r in index["records"]])
        self.assertIn("../record/%d.html" % record_id,
                      self.text["article/%d.html" % record_id])

    def test_china_article(self):
        self._article("china_article")

    def test_mindef_article(self):
        self._article("mindef_article")

    def test_mindef_explanation(self):
        self._gone("mindef_explanation")

    def test_vietnam_article_and_its_link(self):
        self._article("vietnam_article")

    def test_korea_article_link_and_original_text(self):
        self._article("korea_article")
        news_id = self.picks["korea_article"].rstrip("/").split("=")[-1][-9:]
        route = "korea-originals/%s.html" % news_id
        self._notice(route)

    def test_korea_reviewed_english_pages(self):
        number = self.picks["korea_english"][-9:]
        for folder in ("korea-originals", "korea-translations", "korea-analysis"):
            route = "%s/%s.html" % (folder, number)
            with self.subTest(route=route):
                self._notice(route)
        self._gone("korea_english", own_page=bool(self.pages_before[self.picks["korea_english"]]))

    def test_afp_explanation_does_not_fall_back_to_metadata(self):
        self._gone("afp_explanation")

    def test_kemhan_explanation(self):
        self._gone("kemhan_explanation")

    def test_metadata_only_record(self):
        self._gone("metadata_only")

    def test_japan_coast_guard_record(self):
        self._gone("jcg")

    def test_us_links(self):
        for kind in ("treasury_link", "uscc_link", "bis_link", "pacom_link"):
            with self.subTest(kind=kind):
                self._gone(kind, own_page=False)

    def test_regional_korea_and_static_links(self):
        for kind in ("japan_mod_link", "vietnam_link", "korea_link", "korea_fixed_link"):
            with self.subTest(kind=kind):
                self._gone(kind, own_page=False)

    def test_checked_static_link_list(self):
        # Most of these releases also have a metadata Record of their own.
        url = self.picks["static_list"]
        self._gone("static_list", own_page=bool(self.pages_before[url]))

    def test_brief_cited_address_mints_no_page(self):
        route = cited_path(self.picks["brief_cited"])
        self.assertNotIn(NOTICE, self.plain[route])
        self._notice(route)
        for name, text in self.text.items():
            if name.startswith("briefs/"):
                self.assertNotIn(route.split("/")[1], text)

    def test_nothing_is_deleted(self):
        self.assertEqual(hashlib.sha256(TRACKED_DB.read_bytes()).hexdigest(), self.db_before)

    def test_desk_gates_and_retirement_gate_accept_the_withdrawals(self):
        from scripts import (verify_japan_mod_official_links as japan,
                             verify_korea_official_link_index as korea,
                             verify_regional_source_index_readback as regional,
                             verify_us_official_link_index as us)
        with configured(self.entries, publishing=True):
            for desk in ("indonesia", "philippines", "vietnam"):
                regional.verify(TRACKED_DB, self.site, only_desk=desk)
            korea.verify(TRACKED_DB, self.site)
            us.verify(TRACKED_DB, self.site)
            japan.verify(TRACKED_DB, self.site / "japan.html")
            self._retirement_gate()

    def test_korea_readback_accepts_a_publisher_built_pages_tree(self):
        """main keeps the whole corpus; Pages is what the publisher built."""
        from scripts import verify_korea_original_deployed_readback as readback
        (self.site / "CNAME").write_text("indopacificrecord.org", encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "research").symlink_to(REPO_ROOT / "research")
            (Path(tmp) / "output").symlink_to(self.site.parent / "plain")
            with configured(self.entries):
                readback.validate_branch_parity(tmp, self.site)
            # With nothing listed, the same difference is still a failure.
            with configured([]), self.assertRaisesRegex(Exception, "differ"):
                readback.validate_branch_parity(tmp, self.site)

    def _retirement_gate(self):
        from scripts.verify_china_retirement_pages_readback import verify
        for name, text in (("CNAME", "indopacificrecord.org"), (".nojekyll", "")):
            (self.site / name).write_text(text, encoding="utf-8")
        return verify(self.site, self.site, TRACKED_DB)

    def test_an_unlisted_missing_record_still_fails(self):
        # The same pages with no list: the missing records are unexplained.
        with configured([], publishing=True), self.assertRaisesRegex(ValueError, "do not match"):
            self._retirement_gate()
        # A listed record does not excuse any other missing one.
        path = self.site / "corpus-index.json"
        original = path.read_bytes()
        index = json.loads(original)
        index["records"].pop()
        try:
            path.write_text(json.dumps(index), encoding="utf-8")
            with configured(self.entries, publishing=True), self.assertRaisesRegex(ValueError, "do not match"):
                self._retirement_gate()
        finally:
            path.write_bytes(original)


class Replay(unittest.TestCase):
    """The next admission does not bring a withdrawn record back."""

    def test_a_re_admitted_row_stays_hidden_and_readable_to_admission(self):
        from core.regional_official_link_render import load_admitted_links, read_live_links
        from core.us_bis_authenticated_metadata import load_public_links as bis
        from core.korea_corpus_bridge import publication_gate
        with _read_only(str(TRACKED_DB)) as con:
            old_id, article = con.execute(
                "SELECT a.id, a.url FROM articles a JOIN sources s ON s.id=a.source_id "
                "WHERE s.slug='pla_daily' ORDER BY a.id DESC").fetchone()
            link = con.execute(
                "SELECT canonical_official_url FROM regional_official_source_links "
                "WHERE source_family='vn_mps_foreign_affairs_vi'").fetchone()[0]
            bis_url = con.execute("SELECT canonical_official_url FROM "
                                  "bis_authenticated_official_source_records").fetchone()[0]
        entries = [entry(article), entry(link), entry(bis_url)]
        with tempfile.TemporaryDirectory() as tmp, configured(entries, publishing=True):
            db = Path(tmp) / "pla_watch.db"
            shutil.copy2(TRACKED_DB, db)
            con = sqlite3.connect(db)
            try:
                # A later collection can store the same address under a new id.
                con.execute("UPDATE articles SET id=999999 WHERE id=?", (old_id,))
                con.commit()
                self.assertIn(999999, publication_gate(con)[1])
                self.assertIn(link, [r["canonical_official_url"]
                                     for r in read_live_links(con, "vietnam")])
            finally:
                con.close()
            self.assertNotIn(link, [r["canonical_official_url"]
                                    for r in load_admitted_links(db, "vietnam")])
            self.assertIn(bis_url, [r["source_url"] for r in bis(db)])


class PublishedExport(unittest.TestCase):
    """data/articles.json is carried forward, so only the served copy changes."""

    def test_publisher_drops_the_entry_from_its_throwaway_copy(self):
        from scripts import publish_site
        rows = [{"id": 1, "url": "http://example.cn/1", "title_en": "Gone"},
                {"id": 2, "url": "http://example.cn/2", "title_en": "Kept"}]
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp)
            (tree / "config").mkdir()
            (tree / "config/record_corrections.json").write_text(json.dumps(
                {"corrections": [], "withdrawals": [entry(rows[0]["url"])]}), encoding="utf-8")
            (tree / "output/data").mkdir(parents=True)
            (tree / "output/data/articles.json").write_text(json.dumps(rows), encoding="utf-8")
            (tree / "output/CNAME").write_text(publish_site.DOMAIN, encoding="utf-8")
            (tree / "output/.nojekyll").write_text("", encoding="utf-8")
            with mock.patch.object(publish_site, "passes", return_value=True) as ran:
                publish_site.render(tree, None)
            # The render and every check are asked to leave the list off.
            self.assertEqual({call.args[2][rc.PUBLISHING] for call in ran.call_args_list
                              if call.args[2] is not None}, {"1"})
            served = json.loads((tree / "output/data/articles.json").read_text("utf-8"))
        self.assertEqual(served, rows[1:])

    def test_a_held_desk_cannot_bring_a_withdrawn_row_back(self):
        from scripts import publish_site
        url = "https://example.gov/gone"
        page = '<ul><li><a href="%s">Gone</a></li><li><a href="/x">Kept</a></li></ul>' % url
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "output"
            site.mkdir()
            (site / publish_site.INDEX).write_text('{"records": []}', encoding="utf-8")

            def fake_git(repo, *args, **kwargs):
                if args[0] == "show":
                    return '{"records": []}'
                if args[0] == "ls-tree":
                    return "listed" if args[-1] == "korea.html" else ""
                (site / "korea.html").write_text(page, encoding="utf-8")
                return ""

            (site / "korea.html").write_text("", encoding="utf-8")
            with mock.patch.object(publish_site, "git", fake_git):
                publish_site.keep_last_published(Path(tmp), "korea", "tip", {url: {}})
            kept = (site / "korea.html").read_text(encoding="utf-8")
        self.assertNotIn(url, kept)
        self.assertIn("Kept", kept)


if __name__ == "__main__":
    unittest.main()
