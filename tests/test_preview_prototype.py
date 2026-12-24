"""
The private regional prototype must not be able to touch production.

Screenshots prove a page looked right once. These prove the properties that
would still hold after someone edits the generator six months from now: that
production `output/` and the tracked database cannot change, that a desk with no
data cannot grow statistics, and that the rendered pages keep the structure the
accessibility specification depends on.

Offline. Renders into a temporary directory, never `preview/` and never
`output/`.
"""

from __future__ import annotations

import ast
import hashlib
import inspect
import json
import re
import shutil
import sqlite3
import sys
import tempfile
import textwrap
import unittest
from unittest import mock
import urllib.parse
from collections import Counter, defaultdict
from pathlib import Path

import markupsafe

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

sys.path.insert(0, str(REPO_ROOT / "site" / "preview"))
import generate_preview as gp                                    # noqa: E402
from core.desk_registry import load_registry                     # noqa: E402
from migrations.runner import apply_all, connect                 # noqa: E402
from tests.test_migrations import build_legacy_db                # noqa: E402
from core.mindef_permissions import MINDEF_SOURCE_SLUG, source_link_approved  # noqa: E402
from tests.rendered_text import assert_rendered                  # noqa: E402

TRACKED_DB = REPO_ROOT / "pla_watch.db"
PRODUCTION_OUT = REPO_ROOT / "output"

#: Institutions whose OWN NAME is spelled the British way. American spelling is
#: house style for the publication's own prose; an institution's name is not
#: the publication's prose, and Americanising it would be an edit to the
#: record. The exemption covers the name only — the sentence around it is still
#: checked — and the list stays short and explicit so it cannot drift into a
#: general licence.
OFFICIAL_NAMES_WITH_BRITISH_SPELLING = (
    "Singapore Ministry of Defence",
    "Ministry of Defence, Singapore",
    "Ministry of National Defence",
    "National Defence Journal",
)


# ── House-style guard scope ──────────────────────────────────────────────────
#
# House vocabulary and spelling rules govern what the publication says in its
# OWN voice. They must not be applied to stored source text or stored model
# output: DECISION_LOG 2026-08-16 §4 requires quotations, source titles and
# published artifacts to be preserved verbatim. A PRC outlet writing "Ministry
# of National Defence", or a model summarising an article as carrying no "order
# of battle" detail, is record data — not the prototype adopting that
# vocabulary. Excluding it is not endorsing it: the page labels it, marks it
# slate-blue, and states it is unreviewed.
#
# The exclusion removes EXACT STORED VALUES, never their containers. An earlier
# implementation stripped whole `<title>`, `<h1>`, `.interpretation` and
# `article.record` blocks, which silently un-guarded authored headings, the
# "Machine summary" label, the summary caveat, "Source record" and every
# processing-state label. Container removal cannot tell authored prose from
# stored data when both sit in one element, so it is not used.
#
# Short controlled tokens — `language_tag`, `model_id`, `prompt_version`,
# source slugs — are deliberately NOT excluded. They are closed vocabularies
# that cannot carry prose, and removing a two-character value like "en" from a
# whole page would gut authored text. Leaving them guarded is strictly safer
# and costs nothing.

#: Per-record stored values rendered as complete text nodes.
_RECORD_VALUE_FIELDS = ("title_english", "title_original", "summary_english",
                        "url")

#: Source-supplied names, from the small closed set of configured sources.
_SOURCE_NAME_FIELDS = ("display_name", "institution", "name_original")

_CORPUS_CACHE: dict = {}


def _corpus_index() -> dict:
    """Stored values, loaded once per process, read-only."""
    if not _CORPUS_CACHE:
        data = gp.load_corpus(TRACKED_DB)
        from core.daily_machine_records import load_all as load_daily_records
        names = set()
        for source in data["sources"]:
            for field in _SOURCE_NAME_FIELDS:
                if source.get(field):
                    names.add(str(source[field]))
        _CORPUS_CACHE.update(
            by_id={r["id"]: r for r in data["corpus"]},
            machine_by_path={r["record_path"]: r
                             for r in load_daily_records(TRACKED_DB)},
            names=sorted(names, key=len, reverse=True))
    return _CORPUS_CACHE


def _record_literals(record: dict, include_body: bool) -> list:
    """Every stored value this record renders as its own text node."""
    values = [str(record[f]) for f in _RECORD_VALUE_FIELDS if record.get(f)]
    if include_body:
        # record.html renders the body one paragraph per line, so each stripped
        # line — not the whole column — is what appears in the markup.
        values += [line.strip()
                   for field in ("text_original", "text_english")
                   for line in (record.get(field) or "").split("\n")
                   if line.strip()]
    return values


def _authored_text(html: str, path: str = "", literals=None) -> str:
    """`html` with stored source and model values removed.

    Everything the publication authored survives, including labels and caveats
    that sit inside the same element as a stored value. `literals` is injectable
    so the exclusion contract can be tested without depending on which strings
    the live corpus happens to contain.
    """
    if literals is None:
        index = _corpus_index()
        literals = list(index["names"])
        referenced = {int(m) for m in
                      re.findall(r'(?:record|article)/(\d+)\.html', html)}
        own = re.search(r'(?:record|article)/(\d+)\.html$', path.replace(
            "\\", "/"))
        if own:
            record = index["by_id"].get(int(own.group(1)))
            if record:
                literals += _record_literals(record, include_body=True)
        for rec_id in referenced:
            record = index["by_id"].get(rec_id)
            if record:
                literals += _record_literals(record, include_body=False)
        # Released regional machine explanations share the publication but
        # live outside the original-document corpus. Exclude only an exact
        # stored summary on its record page or a page linking that record.
        machine_paths = set(re.findall(
            r'href="(record/source-[0-9a-f]{24}\.html)"', html))
        machine_paths.add(path.replace("\\", "/"))
        for machine_path in machine_paths:
            record = index.get("machine_by_path", {}).get(machine_path)
            if record and record.get("summary"):
                literals.append(record["summary"])
                # Home quotes its first sentence, cut by the same function.
                literals.append(gp.summary_lead(record["summary"]) or "")
            # A metadata-only citation and provenance panel preserve the
            # publisher's URL-derived identifier. Keep all adjacent prose.
            if record and record.get("metadata_only") and machine_path == path:
                literals.append(record["source_identity"])

    # Longest first, so a value that contains another is removed as a whole.
    for value in sorted(set(literals), key=len, reverse=True):
        if len(value) < 4:
            continue
        # markupsafe is Jinja's own escaper, so the escaped form matches the
        # renderer's output exactly. It is already a dependency of the
        # generator; nothing new is introduced for this helper.
        html = html.replace(str(markupsafe.escape(value)), " ")
        html = html.replace(value, " ")
    return html


#: Claims Indo-Pacific Record may never make about its own corpus or service.
#: The words themselves are not forbidden — a source may use any of them, and a
#: machine summary may report that it did.
_COVERAGE_CLAIMS = ("comprehensive coverage", "all chinese military",
                    "complete picture", "real-time intelligence")


def _own_coverage_claims(html: str, path: str = "", literals=None) -> list:
    """The banned coverage claims a page makes *in the publication's voice*.

    The rule this enforces is about ownership, not vocabulary: Indo-Pacific
    Record must not tell a reader that its own coverage is comprehensive. The
    same English words legitimately occur in a stored source text, and in a
    machine summary reporting what that source said — a PLA Daily essay on
    全面从严治党 lists "comprehensive coverage" as a pillar of party governance,
    and a summary of that essay repeats it. Neither is this project describing
    itself.

    `_authored_text` already draws exactly that line for the intelligence
    vocabulary guard: it removes stored source values and model output and
    leaves what the publication wrote, chrome and caveats included. Scoping
    this guard the same way means a record page is never exempt — only the
    stored values on it are — and no record id, filename, source name or
    remembered sentence is needed to keep the guard honest.
    """
    text = _authored_text(html, path, literals).lower()
    # Explicit denials are not IPR claims of comprehensive source coverage.
    text = re.sub(r"\bnot comprehensive coverage\b", "", text)
    return [claim for claim in _COVERAGE_CLAIMS if claim in text]


def _tree_digest(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(root)).encode())
            h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


#: The governed collection outage, as recorded in PROJECT_STATE.md. Written
#: here as data rather than imported so the expectation below is derived
#: independently of the generator; `test_the_governed_outage_window_has_not_drifted`
#: pins the two copies together, so a change to either is caught rather than
#: silently absorbed.
GOVERNED_OUTAGE_START, GOVERNED_OUTAGE_END = "2026-07-17", "2026-07-24"


def weeks_from_sql(db_path):
    """
    The publication weeks, derived from the database by SQL alone.

    This deliberately does **not** call `generate_preview`. An expectation
    computed by the code under test proves only that the code agrees with
    itself; these tests exist to check the rendered page against the corpus,
    so the corpus has to be read independently.

    Monday bucketing is done in SQL — `weekday 0` moves to that week's Sunday
    and six days back lands on its Monday — and the run-date count is assembled
    in Python from a separate `DISTINCT` query. Ordering is newest-first, which
    is the order the archive table renders.

    Opened `mode=ro&immutable=1`: no lock is taken and no `-wal` or `-shm` can
    appear beside the tracked database.
    """
    from datetime import date, timedelta
    uri = "file:%s?mode=ro&immutable=1" % urllib.parse.quote(str(db_path))
    con = sqlite3.connect(uri, uri=True)
    try:
        # Reproduce the release eligibility rule independently in SQL.
        # Korea's admitted-but-unfinished rows count only when a released,
        # hash-matching original backs them (tests/korea_release_rule.py).
        from tests.korea_release_rule import public_filter
        korea_filter = public_filter(con)
        rows = con.execute(
            "SELECT date(a.published_date,'weekday 0','-6 days') AS start, "
            "       COUNT(*) AS n "
            "  FROM articles a JOIN sources s ON s.id = a.source_id "
            " WHERE " + korea_filter +
            " GROUP BY start ORDER BY start DESC").fetchall()
        run_days = {r[0] for r in con.execute(
            "SELECT DISTINCT substr(started_at,1,10) FROM scrape_runs")}
    finally:
        con.close()

    weeks = []
    for start, count in rows:
        y, m, d = (int(part) for part in start.split("-"))
        monday = date(y, m, d)
        days = [(monday + timedelta(days=i)).isoformat() for i in range(7)]
        weeks.append({"start": start, "end": days[-1], "count": count,
                      "run_dates": sum(1 for day in days if day in run_days)})
    return weeks


def governed_annotations(weeks):
    """
    Which weeks the policy says must carry an annotation, and which one.

    The rule (`generate_preview.week_annotation`, ruled 2026-08-16 §6a): a week
    is annotated only when the reason is independently governed — it overlaps
    the recorded outage, or it sits at an edge of the snapshot. Nothing else
    may be.

    Both halves are derived, not listed. The outage window is governed data;
    the boundary is whichever weeks are currently first and last, so it **moves
    every time the corpus grows a week**. That movement is the whole reason the
    frozen version of this expectation had to be replaced.
    """
    starts = [w["start"] for w in weeks]
    first, last = min(starts), max(starts)
    expected = {}
    for week in weeks:
        if (week["start"] <= GOVERNED_OUTAGE_END
                and week["end"] >= GOVERNED_OUTAGE_START):
            expected[week["start"]] = "Known collection interruption"
        elif week["start"] in (first, last):
            expected[week["start"]] = "Snapshot boundary"
    return expected


def snapshot_of(db_path):
    """
    A declared snapshot describing the corpus as it actually is right now.

    The prototype's real `DECLARED_SNAPSHOT` is hand-advanced release metadata:
    it names one frozen corpus and the build refuses to publish any other under
    that name. That guard is correct for a release, and fatal for a test suite
    that runs in the daily production workflow against a corpus which advances
    every time collection succeeds.

    It was fatal, on 2026-08-21 and 2026-08-22. `SnapshotMismatch` subclasses
    `SystemExit`, so an unexpected raise inside `setUpClass` did not fail a
    test — it terminated the whole unittest process, aborting the offline suite
    and blocking the daily run before it could collect anything.

    So the structural tests below build against a snapshot derived from the
    database they are handed. What they assert — every record has a page, every
    link resolves, no heading level is skipped — is true of any corpus, and was
    never really a claim about 3,388 in particular. The declared constant is
    still asserted, by `TestDeclaredSnapshot`, which needs no build to do it.
    """
    return gp.snapshot_from_corpus(db_path)


class PreviewCase(unittest.TestCase):
    """Builds once per test into a throwaway directory."""

    @classmethod
    def setUpClass(cls):
        if not TRACKED_DB.exists():
            raise unittest.SkipTest("production database not present")
        cls.tmp = Path(tempfile.mkdtemp(prefix="preview-test-"))
        # Registered at once so the directory is removed even if setUpClass fails later.
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.out = cls.tmp / "build"
        # This prototype snapshot exercises the predecessor issue collection.
        # Native publication has separate fixtures; a real approved Brief must
        # not silently change this snapshot's lead, routes or issue set.
        # Dossiers depending on those native Briefs are likewise absent here.
        cls.briefs = cls.tmp / "briefs"
        cls.briefs.mkdir()
        cls.snapshot = snapshot_of(TRACKED_DB)
        cls.corpus_size = cls.snapshot["expected_records"]
        cls.corpus_edge = cls.snapshot["date"]
        _data = gp.load_corpus(TRACKED_DB)
        cls.latest_run = _data["latest_run"]["id"] if isinstance(
            _data["latest_run"], dict) else _data["latest_run"]
        # Derived, never pinned. These counts changed the moment `xinhua_mil`
        # stopped being a stub and started collecting (run 141, 2026-09-17),
        # and a literal "4 collectors executed" turned the whole Daily red for
        # two days. What the strip must protect is that the four states stay
        # apart -- not any particular number of them.
        cls.run_status = gp.run_status_summary(
            _data["latest_run"], _data["run_results"],
            _data["collecting_desks"], _data["unmapped_executed"])
        cls.analyzed_count = sum(
            1 for r in _data["corpus"] if r.get("analyzed_at"))
        cls.week_count = len(_data["weeks"])
        cls.result = gp.build(cls.out, "Test Title", TRACKED_DB,
                              snapshot=cls.snapshot, briefs_dir=cls.briefs,
                              dossiers_dir=cls.tmp / "no-dossiers")
        # Measured from the built tree, so necessarily after the build.
        cls.shard_count = len(list(cls.out.glob("week-*.html")))
        cls.source_count = len(list(cls.out.glob("source/*.html")))
        cls.file_count = sum(1 for q in cls.out.rglob("*") if q.is_file())

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def page(self, name: str) -> str:
        return (self.out / name).read_text(encoding="utf-8")

    def state_has_records_or_exact_zero(self, state: str) -> bool:
        """Require correct nonnegative processing counts after the China cutover.

        The state classification remains defined even when nobody currently
        occupies it; a zero-row state must not require a fabricated record page.
        """
        data = getattr(self, "data", None)
        if data is None:
            data = gp.load_corpus(TRACKED_DB)
        counts = {item["code"]: item["count"] for item in data["state_counts"]}
        live_count = sum(r["state"] == state for r in data["corpus"])
        if state not in gp.STATE_ORDER[:4] and not live_count:
            # Only the four general states are listed while empty.
            self.assertNotIn(state, counts)
            return False
        self.assertEqual(counts[state], live_count)
        return live_count > 0

    def css_for(self, route="corpus.html") -> str:
        """Read the complete styles delivered to this route, after the split."""
        from core.frontend_budget import measure_page
        dependencies = measure_page(self.out / route, self.out)["css"]
        return "\n".join((self.out / path).read_text(encoding="utf-8")
                         for path in dependencies)


class TestProductionIsUntouchable(PreviewCase):

    def test_building_does_not_alter_the_tracked_database(self):
        before = hashlib.sha256(TRACKED_DB.read_bytes()).hexdigest()
        gp.build(self.tmp / "again", "Test Title", TRACKED_DB,
                 snapshot=snapshot_of(TRACKED_DB))
        self.assertEqual(hashlib.sha256(TRACKED_DB.read_bytes()).hexdigest(),
                         before)

    def test_building_does_not_alter_production_output(self):
        if not PRODUCTION_OUT.exists():
            self.skipTest("no output/ in this tree")
        before = _tree_digest(PRODUCTION_OUT)
        gp.build(self.tmp / "again2", "Test Title", TRACKED_DB,
                 snapshot=snapshot_of(TRACKED_DB))
        self.assertEqual(_tree_digest(PRODUCTION_OUT), before,
                         "the prototype modified the published site")

    def test_writing_into_production_output_is_refused(self):
        with self.assertRaises(SystemExit) as ctx:
            gp.build(PRODUCTION_OUT, "Test Title", TRACKED_DB,
                     snapshot=snapshot_of(TRACKED_DB))
        self.assertIn("refusing", str(ctx.exception).lower())

    def test_writing_below_production_output_is_refused(self):
        with self.assertRaises(SystemExit):
            gp.build(PRODUCTION_OUT / "nested", "Test Title", TRACKED_DB,
                     snapshot=snapshot_of(TRACKED_DB))

    def test_two_builds_are_byte_identical(self):
        """
        Determinism is what makes 'production output unchanged' checkable at
        all — a wall-clock timestamp in the render would make every comparison
        meaningless.
        """
        a = self.tmp / "d1"
        b = self.tmp / "d2"
        snap = snapshot_of(TRACKED_DB)
        gp.build(a, "Test Title", TRACKED_DB, snapshot=snap)
        gp.build(b, "Test Title", TRACKED_DB, snapshot=snap)
        self.assertEqual(_tree_digest(a), _tree_digest(b))

    def test_no_wall_clock_timestamp_is_rendered(self):
        from datetime import date
        today = date.today().isoformat()
        for name in ("index.html", "coverage.html", "about.html"):
            body = self.page(name)
            generated = re.findall(r"[Gg]enerated[^<]{0,40}", body)
            self.assertEqual(
                generated, [],
                "%s renders a generation timestamp: %s" % (name, generated))
            # The corpus date may legitimately equal today; a *build* time must not
            # appear in prose next to words implying render time.
            self.assertNotIn("built at", body.lower())
            self.assertNotIn("last updated %s" % today, body.lower())


class TestNoFabricatedCoverage(PreviewCase):
    """
    The single most important property of this prototype. A regional shell over
    China-only data is only honest while the empty desks stay visibly empty.
    """

    def test_only_one_desk_is_marked_live(self):
        """
        Renamed in effect, not in name: China and Singapore are live,
        and Korea joins upon the owner's merged activation package.
        Historical test name is retained for compatibility.
        """
        live = [e for e in load_registry() if e.is_collecting]
        self.assertEqual(sorted(e.slug for e in live), ["china", "korea", "singapore", "vietnam"])

    def test_non_collecting_desks_are_labelled_and_carry_no_record_count(self):
        """
        Every public desk is rendered. Internal-only desks have no public
        route and must not appear here. A desk outside the corpus may never
        show an archive-record figure; what it does publish is counted under
        its own name (tests/test_desk_availability.py).
        """
        html = self.page("desks.html")
        # One block per desk section, so the status marker that precedes the
        # desk name stays inside the block being checked.
        blocks = {}
        for chunk in html.split('<section class="desk')[1:]:
            body = chunk.split("</section>", 1)[0]
            for entry in load_registry().public_entries:
                if entry.name in body:
                    blocks.setdefault(entry.slug, body)
                    break
        for entry in load_registry().public_entries:
            if entry.is_collecting:
                continue
            with self.subTest(desk=entry.slug):
                self.assertIn(entry.name, html)
                block = blocks[entry.slug]
                self.assertNotRegex(
                    block, r"\b\d[\d,]*\s+(records|runs|articles)\b",
                    "%s must not show a public corpus count" % entry.name)
                self.assertNotIn("<dt>Archive record", block)
                self.assertNotIn("Live — collecting", block)

    def test_desk_directory_states_the_live_count_honestly(self):
        from bs4 import BeautifulSoup
        from core.viewmodel import PublicView
        desks = PublicView(TRACKED_DB).desk_directory()
        soup = BeautifulSoup(self.page('index.html'), 'html.parser')
        # One row per desk in the home page's newest section, the desk name
        # and count where a dated list puts the day.
        shown = soup.select('.home-newest .records-desks > .records-day')
        self.assertTrue(shown)
        # Exactly the desks with published material, in directory order, each
        # under its own name and with its own counts. A desk with nothing to
        # show is absent rather than listed with a zero.
        rows = json.loads(self.page('archive-research-index.json'))['records']
        held = [d for d in desks if any(
            d.slug in r['desks'] and r['record_type'] in (
                'archive_record', 'preserved_original', 'machine_explanation',
                'official_link') for r in rows)]
        self.assertEqual(
            [li.select_one('.desk-cell a')['href'] for li in shown],
            [d.route for d in held])
        for item, desk in zip(shown, held):
            name = item.select_one('.desk-cell')
            self.assertEqual(name.a.get_text(strip=True), desk.name)
            count = '{:,} archive record'.format(desk.record_count or 0)
            (self.assertIn if desk.record_count else self.assertNotIn)(
                count, name.span.get_text(strip=True))
            self.assertNotIn('None collected', item.get_text())
        # The concentration is disclosed where the desks are listed, and it is
        # measured here rather than taken on trust.
        # The clause is printed only while China holds a majority (home.html),
        # which the eight-desk growth is meant to end.
        note = soup.select_one('.home-desks-note')
        corpus_total = len(gp.load_corpus(TRACKED_DB)['corpus'])
        self.assertEqual(corpus_total, sum(d.record_count or 0 for d in held))
        majority = desks.get('china').record_count * 2 > corpus_total
        clause = '; most of the archive records come from Chinese sources'
        text = ' '.join(note.get_text().split())
        self.assertIn('%d of %d desks have published official material%s.'
                      % (len(held), len(desks), clause if majority else ''), text)
        if not majority:
            self.assertNotIn(clause, text)
        self.assertEqual(note.a['href'], 'coverage.html')
        self.assertIn('Coverage is selective.',
                      soup.select_one('footer.site .footer-standing').get_text())
        directory = self.page('desks.html')
        for desk in desks:
            self.assertIn(desk.name, directory)

    def test_home_page_discloses_single_desk_coverage(self):
        """
        The counting rule lives on the desk directory, which is where a reader
        goes to ask the question, and the qualification gate lives on the desk
        it governs.
        """
        desks = self.page("desks.html")
        self.assertIn("Every count is taken from the Archive as published. "
                      "Originals held privately are left out",
                      " ".join(desks.split()))
        self.assertIn("Consecutive days required</dt><dd>30",
                      self.page("singapore.html"))
        self.assertIn("Desks", self.page("index.html"))

    def test_explicit_comprehensive_coverage_denial_is_not_an_own_claim(self):
        self.assertEqual(_own_coverage_claims("<p>This is not comprehensive coverage.</p>"), [])
        self.assertEqual(_own_coverage_claims("<p>Our comprehensive coverage is unmatched.</p>"),
                         ["comprehensive coverage"])

    def test_no_page_claims_comprehensive_coverage(self):
        """
        Scoped to the publication's own voice, like its sibling above. The
        corpus quotes official Chinese doctrine, and that doctrine uses this
        vocabulary; reading stored text as our own claim made the guard fire
        on a machine summary of a PLA Daily essay. What may never appear is
        Indo-Pacific Record saying it about itself — see `_own_coverage_claims`.
        """
        for p in sorted(self.out.rglob("*.html")):
            rel = str(p.relative_to(self.out))
            found = _own_coverage_claims(p.read_text(encoding="utf-8"), rel)
            self.assertEqual(found, [], "%s: %r" % (p.name, found))

    def test_intelligence_vocabulary_is_absent(self):
        """House doctrine: never 'OSINT tool' or intelligence cosplay.

        Scoped to the publication's own voice. A machine summary reporting that
        a source article carries no "order of battle" detail is describing the
        record, not adopting the vocabulary — see `_authored_text`.
        """
        for p in sorted(self.out.rglob("*.html")):
            rel = str(p.relative_to(self.out))
            text = _authored_text(
                p.read_text(encoding="utf-8"), rel).lower()
            for banned in ("osint", "threat intelligence", "target package",
                           "order of battle", "war room"):
                self.assertNotIn(banned, text, "%s: %r" % (p.name, banned))


class TestCoverageClaimOwnership(unittest.TestCase):
    """
    What the coverage guard is actually for, pinned in isolation.

    The rule is about *whose voice* makes the claim, not about which words
    appear on a page. Indo-Pacific Record may never tell a reader that its own
    corpus or service is comprehensive. A PLA Daily essay on 全面从严治党, and a
    machine summary reporting what that essay said, may both use the same
    English words — they are describing the source's doctrine, not this
    project's reach.

    These cases run on synthetic markup with injected literals, so they pin the
    contract without depending on what the live corpus happens to contain
    today.
    """

    CHROME = ('<footer><p>coverage is selective. publication records what an '
              'institution said.</p></footer>')

    def test_a_machine_summary_may_report_a_sources_own_doctrine(self):
        summary = ("the essay is structured around four pillars: party "
                   "leadership, comprehensive coverage, primacy of "
                   "strictness, and governance through accountability.")
        html = '<div class="interpretation"><p>%s</p></div>%s' % (
            summary, self.CHROME)
        self.assertEqual(
            _own_coverage_claims(html, literals=[summary]), [],
            "a model summary describing a source was read as our own claim")

    def test_stored_source_text_may_contain_the_vocabulary(self):
        body = ("the party requires comprehensive coverage of every "
                "organisation and a complete picture of discipline work.")
        html = '<div class="original-text"><p>%s</p></div>%s' % (
            body, self.CHROME)
        self.assertEqual(_own_coverage_claims(html, literals=[body]), [])

    def test_a_first_party_claim_is_caught_beside_the_very_same_words(self):
        """
        The discriminating case. Both sentences contain the phrase; only one
        is ours, and removing the stored value must not take our claim with
        it.
        """
        stored = ("the essay lists comprehensive coverage as the second "
                  "pillar of party governance.")
        html = ('<div class="interpretation"><p>%s</p></div>'
                '<p>our comprehensive coverage of the pla is unmatched.</p>%s'
                % (stored, self.CHROME))
        self.assertEqual(
            _own_coverage_claims(html, literals=[stored]),
            ["comprehensive coverage"])

    def test_every_banned_claim_is_caught_in_our_own_voice(self):
        for claim in _COVERAGE_CLAIMS:
            with self.subTest(claim=claim):
                html = '<p>indo-pacific record offers %s.</p>' % claim
                self.assertEqual(_own_coverage_claims(html, literals=[]),
                                 [claim])

    @staticmethod
    def _logic(*objects) -> str:
        """Source with docstrings and comments removed — the executable part.

        Prose may name the record that motivated a rule; logic may not. Only
        the second would forgive that record next time.
        """
        out = []
        for obj in objects:
            tree = ast.parse(textwrap.dedent(inspect.getsource(obj)))
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                     ast.ClassDef, ast.Module)):
                    doc = ast.get_docstring(node, clean=False)
                    if doc and node.body and isinstance(node.body[0], ast.Expr):
                        node.body.pop(0)
            out.append(ast.unparse(tree))
        return "\n".join(out)

    def test_the_guard_carries_no_allow_list(self):
        """
        Scoping is by ownership, and by nothing else. A record id, a filename,
        a source name or a remembered sentence would each turn this guard into
        a list of things already forgiven, and would go stale the moment the
        corpus quoted the vocabulary somewhere new.
        """
        logic = self._logic(
            _own_coverage_claims,
            TestNoFabricatedCoverage.test_no_page_claims_comprehensive_coverage)
        # `*.html` is how the guard enumerates pages, not a page it forgives.
        # Everything else naming a file, a record or a section would be.
        enumerated = logic.replace("'*.html'", "").replace('"*.html"', "")
        self.assertNotRegex(enumerated, r"\b\d{3,}\b", "a record id appears")
        for token in (".html", "pla daily", "pla_daily", "解放军报", "record/",
                      "summary", "interpretation", "doctrin", "pillar",
                      "skip", "exempt", "allow", "ignore", "continue"):
            with self.subTest(token=token):
                self.assertNotIn(token, enumerated.lower())
        # The vocabulary itself is a policy list, not an exemption list: it
        # says what may not be claimed, never who is forgiven for saying it.
        self.assertEqual(len(_COVERAGE_CLAIMS), 4)


class TestCoverageClaimScopeOnTheRealTree(PreviewCase):
    """The same rule, against the tree the guard actually scans."""

    def _record_pages_quoting_a_claim(self):
        """
        Record pages whose *stored* values carry a banned phrase, found from
        the corpus rather than named here, so this keeps working when the
        corpus changes and never becomes a list of forgiven records.
        """
        index = _corpus_index()
        hits = []
        for path in sorted(self.out.rglob("record/*.html")):
            own = re.search(r"(\d+)\.html$", path.name)
            if not own:
                continue
            record = index["by_id"].get(int(own.group(1)))
            if not record:
                continue
            stored = " ".join(_record_literals(record, True)).lower()
            if any(c in stored for c in _COVERAGE_CLAIMS):
                hits.append(path)
        return hits

    def test_a_record_quoting_the_vocabulary_is_not_read_as_our_claim(self):
        pages = self._record_pages_quoting_a_claim()
        if not pages:
            self.skipTest("no stored record currently quotes the vocabulary")
        for path in pages:
            with self.subTest(page=path.name):
                html = path.read_text(encoding="utf-8")
                rel = str(path.relative_to(self.out))
                self.assertTrue(
                    any(c in html.lower() for c in _COVERAGE_CLAIMS),
                    "fixture no longer contains the phrase it exists to test")
                self.assertEqual(_own_coverage_claims(html, rel), [])

    def test_a_first_party_claim_on_a_record_page_is_still_caught(self):
        """
        Record pages are not exempt. Only the stored values on them are.
        """
        pages = sorted(self.out.rglob("record/*.html"))
        self.assertTrue(pages, "no record pages were built")
        path = pages[0]
        rel = str(path.relative_to(self.out))
        html = path.read_text(encoding="utf-8").replace(
            "<footer", '<p>our comprehensive coverage of the pla.</p><footer', 1)
        self.assertEqual(_own_coverage_claims(html, rel),
                         ["comprehensive coverage"])

    def test_a_first_party_claim_in_chrome_or_editorial_copy_is_still_caught(self):
        for name in ("index.html", "methodology.html", "about.html",
                     "coverage.html"):
            with self.subTest(page=name):
                html = self.page(name).replace(
                    "<footer",
                    '<p>indo-pacific record provides comprehensive coverage.'
                    '</p><footer', 1)
                self.assertEqual(_own_coverage_claims(html, name),
                                 ["comprehensive coverage"])


class TestCoverageHealthIsRendered(PreviewCase):
    """The differentiating surface must actually carry the stored record."""

    def test_every_source_in_the_run_has_a_row(self):
        html = self.page("coverage.html")
        data = gp.load_corpus(TRACKED_DB)
        self.assertTrue(data["run_results"], "no per-source results to render")
        for r in data["run_results"]:
            self.assertIn(r["source_slug"], html)

    def test_not_implemented_is_not_shown_as_healthy_silence(self):
        html = self.page("coverage.html")
        self.assertIn("Not implemented", html)
        # The stub's prose must not be the same as a source that published nothing
        self.assertNotEqual(
            gp.STATUS_PROSE["not_implemented"],
            gp.STATUS_PROSE["ok_no_publications"])

    def test_failure_and_silence_have_different_prose(self):
        self.assertNotEqual(gp.STATUS_PROSE["listing_failure"][0],
                            gp.STATUS_PROSE["ok_no_publications"][0])

    def test_collection_gaps_are_published(self):
        """
        The 2026-07-17→24 outage is real and has never appeared on a public
        surface. If the corpus has a gap, the page must show it.
        """
        gaps = gp.collection_gaps(gp.load_corpus(TRACKED_DB)["run_days"])
        html = self.page("coverage.html")
        if not gaps:
            self.skipTest("corpus currently has no multi-day gap")
        self.assertIn("Gaps in collection", html)
        self.assertIn(gaps[0]["from"], html)

    def test_gap_detection_finds_a_known_shaped_outage(self):
        days = ["2026-07-16", "2026-07-17", "2026-07-25", "2026-07-26"]
        gaps = gp.collection_gaps(days)
        self.assertEqual(gaps, [{"from": "2026-07-18", "to": "2026-07-24",
                                 "days": 7}])

    def test_a_single_missing_day_is_not_reported_as_an_outage(self):
        self.assertEqual(gp.collection_gaps(["2026-07-01", "2026-07-03"]), [])


class TestPlaWatchContinuity(PreviewCase):
    """
    The acceptance review found the candidate had no path at all to the 13
    published editions — a continuity gap in the surface whose central claim is
    that the archive survives a masthead change. It has survived one: the
    editions were published under China Mil Watch and are preserved under that
    name, with their issue numbers, titles, dates and URLs untouched.
    """

    def editions(self):
        return gp.load_editions(REPO_ROOT)

    def test_every_published_edition_is_listed(self):
        html = self.page("pla-watch.html")
        eds = self.editions()
        self.assertGreaterEqual(len(eds), 13, "expected the published editions")
        for e in eds:
            with self.subTest(edition=e["slug"]):
                self.assertIn(e["url"], html)

    def test_edition_links_point_at_the_live_archive(self):
        html = self.page("pla-watch.html")
        self.assertIn(gp.LIVE_BASE + "/the-pla-watch/archive.html", html)

    def test_every_linked_edition_actually_exists(self):
        """
        The URLs are external, so they are verified against the rendered pages
        this repository already publishes rather than over the network.
        """
        posts = REPO_ROOT / "output" / "the-pla-watch" / "posts"
        for e in self.editions():
            with self.subTest(edition=e["slug"]):
                self.assertTrue(
                    (posts / (e["slug"] + ".html")).is_file(),
                    "linked edition has no rendered page in output/")

    def test_editions_are_not_duplicated_into_the_preview(self):
        """Linking, not copying: a second rendered copy would drift."""
        copied = list(self.out.rglob("*the-pla-watch*"))
        self.assertEqual(copied, [], "the prototype copied edition pages")

    def test_no_edition_metadata_is_invented(self):
        """Every rendered figure must come from the edition's own sidecar."""
        import json
        posts = REPO_ROOT / "output" / "the-pla-watch" / "posts"
        for e in self.editions():
            data = json.loads((posts / (e["slug"] + ".json")).read_text("utf-8"))
            with self.subTest(edition=e["slug"]):
                self.assertEqual(e["issue"], data.get("issue_number"))
                self.assertEqual(e["articles"], data.get("n_articles"))
                self.assertEqual(e["flagged"], data.get("n_significant"))
                self.assertEqual(e["title"], data.get("title") or "")

    def test_a_missing_sidecar_field_renders_a_dash_not_a_number(self):
        """An absent figure must read as absent, never as zero."""
        html = self.page("pla-watch.html")
        for e in self.editions():
            if e["flagged"] is None:
                self.assertIn("—", html,
                              "an edition with no count must show a dash")

    def test_the_series_survives_as_a_desk_level_publication(self):
        """
        Tranche 1 deleted the prose that argued the brand case: explaining your
        own brand architecture to a reader is internal governance content, not
        journalism. What must survive is the *structure* the argument described
        — the series named, placed under its desk, and reachable.
        """
        html = self.page("pla-watch.html")
        self.assertIn("The PLA Watch", html)
        # Named as the China Desk's series, and reachable from the Analysis
        # index rather than being the Analysis index.
        self.assertIn("China Desk", html)
        self.assertIn('href="analysis.html"', html)
        # Since 2026-09-30 nothing links to this compatibility page.
        index = self.page("analysis.html")
        self.assertNotIn('href="pla-watch.html"', index)
        # And the argument itself must be gone, not merely moved.
        for governance in ("predates", "Proposed hierarchy",
                           "does not make the parent product China-only"):
            with self.subTest(governance=governance):
                self.assertNotIn(governance, html)

    def test_no_edition_is_created_renumbered_or_relabelled(self):
        """
        Every canonical edition is read from its sidecar and linked to the live
        archive. A prototype that invented, renumbered or relabelled one would
        corrupt the citation record.

        The expected set is derived from the sidecars rather than pinned to a
        count, so adding a legitimate edition does not require editing a
        literal here, and inventing one still fails.
        """
        canonical = gp.load_editions(REPO_ROOT)
        expected_issues = [e["issue"] for e in canonical]
        expected_urls = {e["url"] for e in canonical}

        # The issues are browsed, and so linked, on Analysis (2026-09-30); the
        # compatibility page links none of them and only cites them.
        html = self.page("analysis.html")
        links = re.findall(r'href="(https://[^"]*?/the-pla-watch/posts/[^"]+)"',
                           html)
        # The lead is linked again from its own heading and button.
        self.assertEqual(len(set(links)), len(canonical))
        self.assertEqual(set(links), expected_urls,
                         "a linked edition is not a canonical sidecar")
        # Issue numbers descend with nothing inserted or skipped.
        numbers = [int(n) for n in re.findall(r'class="issue-no">No\. (\d+)<',
                                              html)]
        self.assertEqual(numbers, expected_issues)
        self.assertEqual(numbers, sorted(numbers, reverse=True))
        self.assertEqual(len(set(numbers)), len(numbers), "duplicate issue number")

        # Preservation is scoped through the identity contract: editions at or
        # below the boundary must still resolve historical, and No. 14 onward
        # must resolve current. Neither claim weakens the other.
        from core.edition_identity import LAST_HISTORICAL_ISSUE
        historical = [e for e in canonical
                      if e["issue"] <= LAST_HISTORICAL_ISSUE]
        current = [e for e in canonical if e["issue"] > LAST_HISTORICAL_ISSUE]
        self.assertGreaterEqual(len(historical), 13)
        for e in historical:
            with self.subTest(issue=e["issue"]):
                self.assertEqual(e["era"], "historical")
                self.assertEqual(e["publication"], "China Mil Watch")
        for e in current:
            with self.subTest(issue=e["issue"]):
                self.assertEqual(e["era"], "current")
                self.assertEqual(e["publication"], "Indo-Pacific Record")
        # edition_label is the analyst's field and is rendered verbatim
        # (DECISION_LOG 2026-07-17 §2).
        for label in ("Significant", "Routine", "Pilot edition"):
            with self.subTest(label=label):
                self.assertIn(label, html)


class TestEvidenceHierarchyIsHonest(PreviewCase):
    """
    The IA document specifies eight levels; three are implemented. The prototype
    must say so rather than imply the other five exist.
    """

    def test_implemented_levels_are_present(self):
        joined = "\n".join(p.read_text(encoding="utf-8")
                            for p in self.out.rglob("*.html"))
        for label in ("Source record", "Official claim", "Model-flagged"):
            self.assertIn(label, joined)

    def test_unimplemented_levels_are_not_rendered_as_empty_badges(self):
        joined = "\n".join(p.read_text(encoding="utf-8")
                            for p in self.out.rglob("*.html"))
        for absent in ("evidence--verified", "evidence--inference",
                       "evidence--confidence", "evidence--baseline"):
            self.assertNotIn(absent, joined,
                             "an unimplemented evidence level was rendered")

    def test_methodology_documents_only_labels_a_reader_can_encounter(self):
        """
        The planned eight-level taxonomy is internal design, not reader
        documentation. Publishing the five unbuilt levels invited readers to
        look for labels that do not exist.
        """
        html = self.page("methodology.html")
        for label in ("Source record", "Official claim", "Model-flagged",
                      "Significant", "Routine"):
            with self.subTest(label=label):
                self.assertIn(label, html)
        self.assertNotIn("specified in the design but not implemented", html)
        self.assertNotIn("verified fact", html.lower())

    def test_documentation_and_prototype_agree(self):
        """
        The evidence hierarchy is public doctrine, so the public operator
        document is what the prototype is held against.
        """
        ia = (REPO_ROOT / "docs" / "SITE_MODES.md").read_text(encoding="utf-8")
        self.assertIn("not demonstrated", ia,
                      "the document must mark the unimplemented levels")
        self.assertIn("Three of these eight are implemented", ia)


class TestRenderedStructure(PreviewCase):
    """Properties the accessibility specification depends on."""

    def pages(self):
        return sorted(self.out.rglob("*.html"))

    def test_exactly_one_h1_per_page(self):
        for p in self.pages():
            with self.subTest(page=p.name):
                self.assertEqual(
                    len(re.findall(r"<h1[ >]", p.read_text(encoding="utf-8"))), 1)

    def test_no_heading_level_is_skipped(self):
        for p in self.pages():
            levels = [int(m) for m in
                      re.findall(r"<h([1-6])[ >]", p.read_text(encoding="utf-8"))]
            for a, b in zip(levels, levels[1:]):
                with self.subTest(page=p.name):
                    self.assertLessEqual(b - a, 1, "h%d -> h%d" % (a, b))

    def test_landmarks_and_skip_link_present(self):
        for p in self.pages():
            html = p.read_text(encoding="utf-8")
            with self.subTest(page=p.name):
                for tag in ("<header", "<nav", "<main", "<footer"):
                    self.assertIn(tag, html)
                self.assertIn('class="skip"', html)
                self.assertIn('lang="en"', html)
                self.assertIn('name="viewport"', html)

    def test_every_table_can_scroll_without_moving_the_page(self):
        for p in self.pages():
            html = p.read_text(encoding="utf-8")
            for m in re.finditer(r"<table", html):
                before = html[:m.start()]
                with self.subTest(page=p.name):
                    self.assertGreater(
                        before.rfind('<div class="table-scroll">'),
                        before.rfind("</div>"),
                        "a table outside .table-scroll will force the page to "
                        "scroll horizontally on mobile")

    def test_focus_outline_is_never_removed(self):
        css = self.css_for()
        self.assertNotIn("outline: none", css)
        self.assertNotIn("outline:none", css)
        self.assertIn(":focus-visible", css)

    def test_reduced_motion_is_honoured(self):
        css = self.css_for()
        self.assertIn("prefers-reduced-motion", css)

    def test_all_internal_links_resolve(self):
        """Both halves of a link: the file, and the fragment inside it.

        `path#fragment` previously failed outright, because the fragment was
        left on the path being resolved. Stripping it is only half the fix — a
        deep link into the Corpus Guide is broken in exactly the way a reader
        notices when the file exists and the anchor does not, so the target id
        is checked too. Query strings select an Atlas filter; they are not part
        of the filename to resolve.
        """
        ids = {}

        def anchors(path: Path) -> set:
            key = str(path)
            if key not in ids:
                body = path.read_text(encoding="utf-8")
                ids[key] = set(re.findall(r'\bid="([^"]+)"', body))
            return ids[key]

        broken = []
        for p in self.pages():
            for href in re.findall(r'href="([^"]+)"',
                                   p.read_text(encoding="utf-8")):
                if href.startswith(("http", "#", "mailto:")):
                    continue
                parts = urllib.parse.urlsplit(href)
                target = (p.parent / parts.path).resolve()
                if not target.exists():
                    broken.append("%s -> %s" % (p.name, href))
                elif parts.fragment and parts.fragment not in anchors(target):
                    broken.append("%s -> %s (no such anchor)" % (p.name, href))
        self.assertEqual(broken, [])

    def test_record_pages_expose_provenance_and_its_gaps(self):
        """Field names are the governed STOP 2 set; the intent is unchanged —
        provenance is exposed, and a gap is named rather than omitted."""
        corpus = gp.load_corpus(TRACKED_DB)["corpus"]
        gapped = next(r for r in corpus
                      if r["model_id"] and not r["prompt_version"])
        page = (self.out / "record" / ("%d.html" % gapped["id"])).read_text(
            encoding="utf-8")
        for field in ("Original URL", "Collected at", "Collection run",
                      "Content fingerprint", "Source language"):
            self.assertIn(field, page)
        self.assertIn("Prompt version is unavailable for this record.", page,
                      "a missing provenance field must be shown as missing, "
                      "not silently omitted")

    def test_model_output_is_labelled_as_model_output(self):
        corpus = gp.load_corpus(TRACKED_DB)["corpus"]
        analyzed = next((r for r in corpus
                         if r["state"] == "analyzed"
                         and r.get("summary_english")
                         and r.get("title_english")
                         and r.get("title_original")
                         and r["title_english"] != r["title_original"]), None)
        if analyzed is None:
            self.skipTest("active corpus has no machine-translated analyzed title")
        page = (self.out / "record" / ("%d.html" % analyzed["id"])).read_text(
            encoding="utf-8")
        self.assertIn("Machine summary", page)
        self.assertIn("Machine translation", page)
        self.assertIn("Machine assessment", page)
        self.assertIn("Not reviewed by a human", page)

    def test_archive_is_readable_without_javascript(self):
        """
        The browser is an enhancement. If the script never runs, the archive
        must still lead to every record — now through the week-shard path
        rather than through inline cards, and with no control left operative.
        """
        html = self.page("archive.html")
        self.assertIn('href="corpus.html"', html)
        self.assertIn("No JavaScript required", html)
        browse = html.split('id="browse"', 1)[1].split(">", 1)[0]
        self.assertIn("hidden", browse)
        controls = html.split('id="controls"', 1)[1].split(">", 1)[0]
        self.assertIn("hidden", controls)

    def test_the_title_is_configurable_and_the_build_names_itself(self):
        """
        The masthead chip is gone — it shouted a caveat on every page. The
        caveat that replaced it is gone too, as of 2026-08-27: it said the
        build was a release candidate that had not been published, and PR #32
        published it. The footer now states what the publication is instead.

        The build mode is still in a meta tag, so a stray copy of this
        directory identifies itself without being read — that one is a fact
        about the artifact rather than a claim about the world, and it does not
        expire.
        """
        html = self.page("index.html")
        self.assertIn("Test Title", html)
        self.assertNotIn("working title — not adopted", html)
        self.assertNotIn("is a working name", html)
        self.assertNotIn("Release candidate", html)
        self.assertNotIn("not published", html)
        self.assertIn("is an independent research project founded by",
                      html)
        self.assertIn('name="generator" content="Test Title '
                      '— indo-pacific-record build"', html)
        # The predecessor name is archival, never chrome. It may appear in the
        # body where it labels the legacy series — that is the honest thing to
        # say about issues published under it — but never in the masthead, the
        # document title, or the footer.
        header = html.split("<header", 1)[1].split("</header>", 1)[0]
        footer = html.split("<footer", 1)[1].split("</footer>", 1)[0]
        title = html.split("<title>", 1)[1].split("</title>", 1)[0]
        for region, name in ((header, "masthead"), (footer, "footer"),
                             (title, "document title")):
            with self.subTest(region=name):
                self.assertNotIn("China Mil Watch", region)
                self.assertNotIn("The Declared Record", region)


class TestTrancheOneIdentityAndStructure(PreviewCase):
    """
    Properties introduced by the approved revision brief. These exist so a
    later edit cannot quietly undo the reasons for the redesign.
    """

    def _all_html(self):
        """Keyed by path relative to the build root.

        Not `p.name`: `record/3252.html` and `article/3252.html` share a
        basename, so a name-keyed dict dropped one of every colliding
        pair and left those pages unchecked.
        """
        return {str(p.relative_to(self.out)): p.read_text(encoding="utf-8")
                for p in sorted(self.out.rglob("*.html"))}

    # ── Status strip ────────────────────────────────────────────────────

    def test_status_strip_keeps_the_four_states_apart(self):
        """
        Four different things, never merged: a collector that executed, one
        that failed, a configured source with no collector at all, and a desk
        that actually collected.

        The third is rendered only when such a source exists. Asserting it
        unconditionally asserted that the project always has a broken source,
        which stopped being true when `xinhua_mil` was implemented.

        The failure count's grammar is checked against the actual run, not
        asserted as a fixed plural: a real run with exactly one execution
        failure correctly renders "1 execution failure", not "...failures",
        and a stale unconditional plural check would flag that as broken.
        """
        html = self.page("coverage.html")
        executed = self.run_status["executed"]
        match = re.search(r"<b>(\d+)</b> collector(s?) executed</li>", html)
        self.assertIsNotNone(match, "collector count line not found")
        self.assertEqual(int(match.group(1)), executed)
        self.assertEqual(match.group(2), "" if executed == 1 else "s",
                         "collector grammar does not match its count")
        failed = self.run_status["failed"]
        match = re.search(r"<b>(\d+)</b> execution failure(s?)</li>", html)
        self.assertIsNotNone(match, "execution-failure count line not found")
        self.assertEqual(int(match.group(1)), failed,
                         "rendered failure count does not match the run")
        self.assertEqual(match.group(2), "" if failed == 1 else "s",
                         "execution-failure grammar does not match its count")
        self.assertIn("collecting desk", html)
        if self.run_status["unimplemented"]:
            self.assertIn("unimplemented adapter", html)
        else:
            self.assertNotIn("unimplemented adapter", html)

    def test_status_strip_shows_no_collector_denominator(self):
        """
        "N of M collectors executed" asserts that M collectors exist. When a
        configured source has no adapter, this project's own vocabulary calls
        that "no working collector", so the denominator was false.

        The invariant is the absent denominator, not the numerator. The
        numerator is read from the run.
        """
        html = self.page("coverage.html")
        executed = self.run_status["executed"]
        noun = "collector" if executed == 1 else "collectors"
        self.assertIn("<b>%d</b> %s executed</li>" % (executed, noun), html)
        self.assertNotRegex(html, r"\d+\s+of\s+\d+\s+collectors?")

    def test_status_counts_are_derived_from_the_stored_run_record(self):
        data = gp.load_corpus(TRACKED_DB)
        summary = gp.run_status_summary(
            data["latest_run"], data["run_results"],
            data["collecting_desks"], data["unmapped_executed"])
        not_run = ("not_implemented", "skipped_disabled")
        expected_executed = sum(1 for r in data["run_results"]
                                if r["status"] not in not_run)
        expected_unimpl = sum(1 for r in data["run_results"]
                              if r["status"] == "not_implemented")
        self.assertEqual(summary["executed"], expected_executed)
        self.assertEqual(summary["unimplemented"], expected_unimpl)

    def test_collecting_desk_count_comes_from_stored_source_desk_mapping(self):
        """
        Not from the DESKS presentation constant. A rename or a new entry in
        that literal must not be able to change what the strip reports.

        Built on an isolated, from-scratch database -- migrations.runner's
        apply_all() over build_legacy_db()'s legacy schema, the same fixture
        pattern tests/test_singapore_scheduled_production.py already uses --
        rather than the tracked pla_watch.db. That tracked file is a live
        production artifact, and this repository's pull_request CI jobs
        check out a merge of the PR head with the current base branch, so
        even which copy of it a given run sees is outside this branch's
        control. A correctness check has no business depending on whichever
        scrape run happens to be latest in whatever database a checkout
        happens to present; requiring China and merely allowing Singapore
        already let a missing Singapore mapping through unnoticed once.
        """
        tmp = Path(tempfile.mkdtemp(prefix="collecting-desk-"))
        try:
            db_path = tmp / "fixture.db"
            build_legacy_db(db_path)
            conn = connect(db_path)
            apply_all(conn)  # real migrations, including desk-config sync

            china = conn.execute(
                "SELECT desk_id FROM sources WHERE slug = 'pla_daily'"
            ).fetchone()
            singapore = conn.execute(
                "SELECT desk_id FROM sources WHERE slug = 'sg_mindef_releases'"
            ).fetchone()
            self.assertEqual(china[0], "china")
            self.assertEqual(singapore[0], "singapore",
                             "desk-config sync did not map Singapore's own "
                             "source; the fixture no longer represents the "
                             "governed activation this test depends on")

            # A third, genuinely mapped desk that never collects in this run
            # -- proving an inactive mapping is excluded, not merely absent
            # from the fixture.
            conn.execute(
                "INSERT INTO sources (slug, display_name, base_url, "
                "language, desk_id) VALUES "
                "('test_never_runs', 'Never Runs', "
                "'https://never-runs.invalid', 'en', 'test_never_runs_desk')")

            conn.execute(
                "INSERT INTO scrape_runs (id, started_at, status) "
                "VALUES (999, '2026-09-22 00:00:00', 'completed')")
            conn.executemany(
                "INSERT INTO source_run_results "
                "(scrape_run_id, source_slug, status) VALUES (999, ?, ?)",
                [("pla_daily", "ok"),
                 ("sg_mindef_releases", "ok"),
                 ("test_never_runs", "not_implemented")])
            conn.commit()
            conn.close()

            data = gp.load_corpus(db_path)
            summary = gp.run_status_summary(
                data["latest_run"], data["run_results"],
                data["collecting_desks"], data["unmapped_executed"])

            self.assertEqual(sorted(data["collecting_desks"]),
                             ["china", "singapore"])
            self.assertEqual(summary["desks"], 2)
            self.assertNotIn("test_never_runs_desk", data["collecting_desks"])

            # Removing Singapore's own mapping removes Singapore, and only
            # Singapore, from the result -- the derivation reacts to the
            # stored mapping itself, not to a slug it happens to recognise.
            conn = sqlite3.connect(str(db_path))
            conn.execute("UPDATE sources SET desk_id = NULL "
                        "WHERE slug = 'sg_mindef_releases'")
            conn.commit()
            conn.close()

            data_after = gp.load_corpus(db_path)
            self.assertEqual(sorted(data_after["collecting_desks"]),
                             ["china"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_desk_count_is_not_a_source_count(self):
        """
        Five sources map to one desk. If the derivation ever counts sources
        instead of distinct desks, this catches it.
        """
        with tempfile.TemporaryDirectory(prefix="desk-source-count-") as tmp:
            db_path = Path(tmp) / "fixture.db"
            build_legacy_db(db_path)
            conn = connect(db_path)
            try:
                apply_all(conn)
                slugs = ("pla_daily", "china_mil_online", "mod_china",
                         "global_times_mil", "xinhua_mil")
                for slug in slugs:
                    row = conn.execute(
                        "SELECT desk_id FROM sources WHERE slug = ?",
                        (slug,)).fetchone()
                    self.assertIsNotNone(row)
                    self.assertEqual(row[0], "china")
                conn.execute(
                    "INSERT INTO scrape_runs (id, started_at, status) "
                    "VALUES (999, '2026-09-22 00:00:00', 'completed')")
                conn.executemany(
                    "INSERT INTO source_run_results "
                    "(scrape_run_id, source_slug, status) VALUES (999, ?, 'ok')",
                    [(slug,) for slug in slugs])
                conn.commit()
            finally:
                conn.close()
            data = gp.load_corpus(db_path)

        executed = [r for r in data["run_results"]
                    if r["status"] not in ("not_implemented",
                                           "skipped_disabled")]
        by_desk = {s["desk_id"] for s in data["sources"]
                   if s["slug"] in {r["source_slug"] for r in executed}}
        self.assertEqual(len(executed), 5)
        self.assertEqual(by_desk, {"china"})
        self.assertGreater(len(executed), len(by_desk),
                           "fixture must have several sources sharing a desk "
                           "for this test to mean anything")
        self.assertEqual(set(data["collecting_desks"]), by_desk)

    def test_desk_count_is_withheld_when_a_source_cannot_be_mapped(self):
        """An unmappable source means the count is unknown, not smaller."""
        s = gp.run_status_summary({"id": 1, "started_at": "2026-01-01"},
                                  [{"status": "ok", "is_failure": 0}],
                                  [], unmapped_executed=1)
        self.assertIsNone(s["desks"])
        self.assertEqual(s["desks_unmapped"], 1)

    def test_no_run_renders_no_strip_rather_than_a_reassuring_zero(self):
        self.assertIsNone(gp.run_status_summary(None, [], []))
        self.assertIsNone(gp.run_status_summary({"id": 1}, [], []))

    # ── Accent discipline ───────────────────────────────────────────────

    def test_slate_blue_is_reserved_for_machine_generated_material(self):
        """
        --machine-ink may only style model output. If it leaks onto callouts or
        decoration, the reader loses the one colour that means 'a model wrote
        this'.
        """
        css = self.css_for()
        users = re.findall(r'([^{}]+)\{[^{}]*var\(--machine-ink\)[^{}]*\}', css)
        selectors = " ".join(users)
        self.assertIn("--machine-ink", css)
        for banned in (".notice", ".working-title-flag", ".status--fail"):
            with self.subTest(banned=banned):
                self.assertNotIn(banned, selectors)

    def test_the_masthead_chip_is_gone_from_every_page(self):
        for name, html in self._all_html().items():
            with self.subTest(page=name):
                self.assertNotIn("working-title-flag", html)

    def test_callouts_are_rationed(self):
        """
        At most two on the whole site. The ration is what keeps a callout
        meaning "stop and read this"; a desk page that boxed its own limits
        would spend the treatment four times over for nothing.
        """
        total = sum(html.count('class="notice"')
                    for html in self._all_html().values())
        self.assertLessEqual(total, 2, "callout treatment has crept back")

    def test_a_desk_states_its_limits_without_a_callout(self):
        """The limits are still on the page — only their rendering changed."""
        for route in ("china.html", "singapore.html", "japan.html",
                      "vietnam.html", "us-indopacific.html"):
            with self.subTest(page=route):
                html = self.page(route)
                self.assertIn("Limits of this desk, stated plainly", html)
                block = html.split("Limits of this desk", 1)[1]
                self.assertNotIn('class="notice"', block)

    def test_internal_governance_prose_is_not_reader_facing(self):
        for name, html in self._all_html().items():
            for governance in ("Proposed hierarchy",
                               "Why the empty desks are shown at all",
                               "Why the name on this prototype is provisional"):
                with self.subTest(page=name, phrase=governance):
                    self.assertNotIn(governance, html)

    # ── Snapshot identity and citation ──────────────────────────────────

    def test_citation_uses_snapshot_date_and_total_count_not_an_id_range(self):
        data = gp.load_corpus(TRACKED_DB)
        html = self.page("about.html")
        self.assertIn("Snapshot — %s" % data["totals"]["last_date"],
                      html)
        self.assertIn("{:,} records".format(data["totals"]["articles"]), html)
        # Ids are not contiguous, so a range would be a false claim.
        self.assertNotIn("records 1", html)
        self.assertNotRegex(html, r"records\s+\d+[–-]\d+")

    def test_no_semantic_version_is_invented(self):
        for name, html in self._all_html().items():
            with self.subTest(page=name):
                self.assertNotRegex(html, r"\bv0\.\d+\b")

    # ── Desks ───────────────────────────────────────────────────────────

    def test_japan_scope_is_pre_registered_with_verified_figures(self):
        """
        The figures come from the desk registry, verbatim. A figure typed into
        a template could drift from the research that produced it; one read
        from configuration cannot.
        """
        html = self.page("japan.html")
        self.assertIn("Pre-registered source universe", html)
        research = load_registry().get("japan").research
        for _label, figure in research["observed_volume"]:
            with self.subTest(figure=figure):
                self.assertIn(figure, html)
        self.assertIn("PDF text extraction wired to a collector", html)

    def test_japan_heading_is_not_repeated(self):
        """
        The desk directory entry and the scope section both said "Japan Desk",
        so the page appeared to introduce the same desk twice.
        """
        html = self.page("desks.html")
        headings = re.findall(r"<h[123][^>]*>(.*?)</h[123]>", html, re.S)
        text = [re.sub(r"<[^>]+>", "", h).strip() for h in headings]
        self.assertEqual(sum(1 for t in text if t.startswith("Japan Desk")), 1)

    def test_japan_repeated_title_claim_keeps_its_qualifiers(self):
        """
        The research says 27 occurrences *on the 2026 listing*, and that a
        title-only rule would collapse 26 of them. Dropping either qualifier
        overstates or vagues out a precise finding.
        """
        html = self.page("japan.html")
        self.assertIn("On the 2026 listing", html)
        self.assertIn("appears 27", html)
        self.assertIn("collapse 26 of those 27", html)

    def test_japan_scope_omits_internal_history_and_raw_field_names(self):
        html = self.page("japan.html") + self.page("desks.html")
        # The durable claim: these figures describe the ministry's output, not
        # this project's holdings. Whether anything has yet been collected into
        # the public record is a separate sentence, because Japan is now in
        # shadow testing and that fact changes.
        self.assertIn("They are not a record count", html)
        for internal in ("earlier reading", "corrected count",
                         "expected_cadence_days", "silence_threshold_days",
                         "15–25", "15-25", "Chief of Staff"):
            with self.subTest(internal=internal):
                self.assertNotIn(internal, html)

    def test_japan_scope_claims_no_coverage(self):
        japan = self.page("japan.html")
        self.assertIn("Shadow preservation does not enter the public corpus", japan)
        self.assertIn("No source is fetched in production.", japan)
        self.assertIn("Corpus records</dt><dd>Not admitted", japan)
        # The directory must carry the claim too, not defer all of it.
        desks = self.page("desks.html")
        plate = desks.split('id="desk-japan"', 1)[1].split("</section>", 1)[0]
        self.assertIn("Publishing official links and machine explanations", plate)
        self.assertNotIn("Archive record", plate)
        self.assertNotIn("Live — collecting", plate)

    def test_us_reference_desk_distinguishes_live_congressional_metadata_from_pacom_hold(self):
        """USCC metadata is collected; direct PACOM source access remains blocked."""
        directory = self.page("desks.html")
        block = [b.split("</section>", 1)[0]
                 for b in directory.split('<section class="desk')[1:]
                 if "US Indo-Pacific Reference Desk" in b][0]
        self.assertIn("Publishing official links and machine explanations", block)
        self.assertIn("U.S. Pacific Command (pacom.mil): access refused by the publisher.", block)
        self.assertRegex(block, r"Official links</dt><dd>[1-9]")
        self.assertNotIn("Archive record", block)
        self.assertNotIn("Access blocked", block)
        self.assertNotIn("Live — collecting", block)
        self.assertNotIn("desk--live", block)

        page = self.page("us-indopacific.html")
        self.assertIn("Official USCC, Treasury and BIS link metadata feeds live — PACOM collection blocked", page)
        self.assertIn("It is not a feed of US defense releases.", page)
        self.assertIn("Collected official congressional metadata links", page)
        self.assertIn("BIS official press reference", page)
        self.assertIn("Direct PACOM command collection", page)
        self.assertIn("Admitted U.S. source-body articles", page)
        self.assertNotIn("Nothing has been configured, enabled or collected.", page)

    # ── Maintainer ──────────────────────────────────────────────────────

    def test_the_maintainer_is_named_with_a_route_to_reach_them(self):
        html = self.page("about.html")
        self.assertIn(gp.MAINTAINER["name"], html)
        self.assertIn('href="team.html"', html)
        self.assertIn(gp.MAINTAINER["email"], html)
        profile = self.page("authors/benjamin-yang.html")
        self.assertIn("Founder &amp; Executive Director", profile)
        self.assertIn(gp.MAINTAINER["linkedin"], profile)

    def test_the_lead_edition_carries_a_byline(self):
        from bs4 import BeautifulSoup
        from core.edition_identity import resolve_identity
        lead = gp.load_editions(REPO_ROOT)[0]
        original = json.loads((REPO_ROOT / "output/the-pla-watch/posts" /
                               (lead["slug"] + ".json")).read_text())
        identity = resolve_identity(original)
        byline = BeautifulSoup(self.page("analysis.html"), "html.parser").select_one(
            ".briefs-lead-byline").get_text()
        self.assertEqual(byline, identity["author_name"])
        self.assertNotIn(identity["author_title"], byline)
        self.assertNotIn(gp.MAINTAINER["role"], byline)

    # ── Typography ──────────────────────────────────────────────────────

    def test_table_figures_are_tabular(self):
        css = self.css_for()
        self.assertRegex(
            css, r"table\s*\{[^{}]*font-variant-numeric:\s*tabular-nums")

    def test_the_type_ladder_declares_six_levels(self):
        css = self.css_for()
        for step in ("--step-wordmark", "--step-display", "--step-deck",
                     "--step-section", "--step-body", "--step-meta"):
            with self.subTest(step=step):
                self.assertIn(step, css)

    # ── Home is analysis-led ────────────────────────────────────────────

    def test_home_orders_purpose_records_desks_analysis_coverage(self):
        html = self.page('index.html')
        # The search now sits in the opening beside the claim (2026-11-14);
        # the order a reader meets is otherwise the one this test always held.
        # Since the parallel-text redesign (2026-11-16) the desks are the
        # newest-records section itself: one row per desk, then the desk note.
        markers = ('id="home-title"', 'id="home-q"', 'id="latest-title"',
                   'class="home-desks-note"', 'id="latest-analysis"', 'id="home-method-title"')
        positions = [html.index(marker) for marker in markers]
        self.assertEqual(positions, sorted(positions))

    def test_the_lead_record_opening_does_not_reorder_desks_and_analysis(self):
        html = self.page('index.html')
        self.assertLess(html.index('id="latest-title"'), html.index('class="home-desks-note"'))
        self.assertLess(html.index('class="home-desks-note"'), html.index('id="latest-analysis"'))
        self.assertNotIn('class="section-index"', html)
        self.assertNotRegex(html, r'<p[^>]*aria-hidden="true"[^>]*>\s*0\d\s*</p>')

    def test_home_leads_with_the_publication_not_a_readme_heading(self):
        html = self.page('index.html')
        first_h = re.search(r'<h1[^>]*>(.*?)</h1>', html, re.S)
        self.assertIn('The region,', first_h.group(1))
        self.assertIn('aria-label="Test Title home"', html)
        self.assertNotIn('What this is', first_h.group(1))

    def test_home_does_not_lead_with_a_cross_desk_total(self):
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(self.page('index.html'), 'html.parser')
        total = '{:,}'.format(self.corpus_size)
        # Neither the claim nor its dek leads with the figure ...
        for selector in ('h1.claim', '.home-dek'):
            self.assertNotIn(total, soup.select_one(selector).get_text())
        # ... it is stated where it is used, beside the search it scopes ...
        note = ' '.join(soup.select_one('.home-open-note').get_text().split())
        self.assertIn(total + ' records.', note)
        # ... and the dateline ties the same figure to the snapshot's date.
        status = ' '.join(soup.select_one('.masthead .publication-status').get_text(' ').split())
        self.assertIn('%s records, as of %s' % (
            total, gp.reader_date(self.snapshot['date'])), status)

    # ── Corpus counts and labels ────────────────────────────────────────

    def test_sources_and_institutions_are_counted_separately(self):
        """
        Five sources belong to four institutions: pla_daily and
        china_mil_online share cn_cmc_political_work. The page previously
        called the source count an institution count. Scoped to China's own
        sources: `data["sources"]`/`data["institutions"]` are corpus-wide and
        now also carry Singapore's one source and one institution.
        """
        data = gp.load_corpus(TRACKED_DB)
        china_sources = [s for s in data["sources"] if s["desk_id"] == "china"]
        china_institutions = {s["institution_id"] for s in china_sources
                              if s["institution_id"]}
        self.assertEqual(len(china_sources), 5)
        self.assertEqual(len(china_institutions), 4)
        self.assertNotEqual(len(china_sources), len(china_institutions))
        html = self.page("china.html")
        self.assertIn("5 sources across\n4 institutions", html)
        self.assertNotIn("from 5 institutions", html)
        # And the desk view derives both rather than being handed either.
        from core.viewmodel import PublicView
        desk = PublicView(TRACKED_DB).desk_directory().get("china")
        self.assertEqual(desk.configured_source_count, 5)
        self.assertEqual(desk.institution_count, 4)

    def test_institution_count_is_derived_not_hardcoded(self):
        data = gp.load_corpus(TRACKED_DB)
        distinct = {s["institution_id"] for s in data["sources"]
                    if s["institution_id"]}
        self.assertEqual(data["institutions"], len(distinct))

    def test_analysis_labels_describe_the_stored_condition(self):
        """
        totals.analyzed is `articles.analyzed_at IS NOT NULL`. It says nothing
        about publication, and all records are part of the published corpus,
        so "Analyzed and published" conflated two different claims.
        """
        html = self.page("china.html")
        for label in ("Source records", "Analyzed records",
                      "Not analyzed"):
            with self.subTest(label=label):
                self.assertIn(label, html)
        self.assertNotIn("Analysed and published", html)
        self.assertNotIn("Analyzed and published", html)
        self.assertIn("Counts reflect the stored corpus at this snapshot.",
                      html)
        self.assertIn("includes records awaiting screening, screened out, and "
                      "incomplete analysis;",
                      html)
        self.assertIn("it is not an analysis queue.", html)

    def test_reader_facing_counts_reflect_current_corpus_exactly(self):
        data = gp.load_corpus(TRACKED_DB)
        total = data["totals"]["articles"]
        self.assertEqual(total, self.corpus_size)
        self.assertGreater(total, 0)
        for page in ("china.html", "about.html"):
            with self.subTest(page=page):
                html = self.page(page)
                # Publishing must reflect the active post-retirement corpus;
                # 873 has no separator; 1,234 must have one when it grows.
                self.assertIn("{:,}".format(total), html)
                if total >= 1000:
                    self.assertNotRegex(html, r">\s*%d\s*<" % total)

    def test_ids_dates_and_hashes_are_not_comma_formatted(self):
        """Run ids, dates and hashes are identifiers, not quantities."""
        corpus = _corpus_index()["by_id"]
        record = next(r for r in corpus.values() if r["scrape_run_id"] is not None)
        article = self.page("record/%d.html" % record["id"])
        self.assertNotRegex(article, r"\b\d{1,3},\d{3}-\d{2}-\d{2}\b")
        run = re.search(r"Collection run</th><td[^>]*>([^<]+)</td>", article)
        self.assertIsNotNone(run)
        self.assertEqual(run.group(1), str(record["scrape_run_id"]))

    # ── Lead edition count ──────────────────────────────────────────────

    def test_lead_edition_count_uses_the_governed_field_meaning(self):
        """
        `n_articles` is compute_stats()['total_articles'], the week's
        relevance-passing collected articles. The edition's citations are its
        `source_trail`, which is a different and smaller number, so "records
        cited" would be false.

        The lead edition and its figure are read from whichever sidecar
        actually leads, rather than pinned to one edition's numbers.
        """
        import json
        lead = gp.load_editions(REPO_ROOT)[0]
        sidecar = json.loads(
            (PRODUCTION_OUT / "the-pla-watch" / "posts"
             / ("%s.json" % lead["slug"])).read_text(encoding="utf-8"))

        n_articles = sidecar["n_articles"]
        trail = len(sidecar["source_trail"])
        self.assertEqual(lead["articles"], n_articles)
        self.assertGreater(n_articles, 0)
        self.assertGreater(trail, 0)
        self.assertNotEqual(n_articles, trail,
                            "the two fields must stay distinguishable")

        # Neither Analysis nor the compatibility page restates the count as a
        # citation figure, and the trail count is never offered as it.
        for name in ("pla-watch.html", "analysis.html"):
            page = self.page(name)
            with self.subTest(page=name):
                self.assertNotIn("records cited", page)
                self.assertNotIn("%d records" % n_articles, page)
                self.assertNotIn("%d articles" % trail, page)

    def test_latest_records_blurb_does_not_deny_translation(self):
        from bs4 import BeautifulSoup
        html = self.page('index.html')
        newest = BeautifulSoup(html, 'html.parser').select_one('.home-newest')
        # The list names its two columns: the English beside the title as the
        # institution published it. Neither is presented as the other.
        #
        # Which rows lead is corpus data: a desk's newest record can be one
        # whose title is not yet translated (Daily 46578435703: China's newest,
        # record 6899, awaited title translation and the home list held no
        # title pair). So the expectation follows the template's own rule
        # (_records.html desk_front/records_key) over the rows actually listed,
        # and test_desk_front_key_follows_the_listed_rows below pins both
        # branches on fixed records, so neither branch depends on the corpus.
        by_id = {r['id']: r for r in gp.load_corpus(TRACKED_DB)['corpus']}
        listed = []
        for row in newest.select('.record-row'):
            route = re.fullmatch(r'record/(\d+)\.html', row.select_one('h3 a')['href'])
            if not route:  # a machine explanation or licensed original leads
                continue
            record = by_id[int(route.group(1))]
            listed.append(record)
            # Since the parallel-text redesign no row repeats the disclosure.
            self.assertNotIn('Machine-translated title', row.get_text(), record['id'])
        self.assertTrue(listed)
        paired = [r['id'] for r in listed
                  if r['title_english'] and r['title_original']
                  and r['title_original'].strip()
                  and r['title_original'].strip() != r['title_english'].strip()]
        machine = [r['id'] for r in listed if gp.title_kind(r) == 'machine_translation']
        key = newest.select('.records-key > span')
        if paired:
            self.assertEqual(
                [k.find(string=True, recursive=False).strip() for k in key],
                ['In English', 'As published'])
            self.assertTrue(newest.select('.record-row p.original[lang]'))
        else:
            self.assertEqual(newest.select('.records-key'), [],
                             'no listed row has a title pair')
        # The translation disclosure is stated once, at the head of the English
        # column, whenever a listed row with a pair is a machine translation.
        note = newest.select_one('.records-key .key-note')
        if paired and machine:
            self.assertIsNotNone(note)
            self.assertEqual(' '.join(note.get_text().split()),
                             'Machine translations of the published titles. '
                             'Human review is not recorded.')
            self.assertIn('Machine translation', html)
        else:
            self.assertIsNone(note)
        self.assertNotIn('in the language they were published in', html)

    def test_desk_front_key_follows_the_listed_rows(self):
        """Both branches of the home key on fixed records, independent of
        which records happen to lead the tracked corpus."""
        from bs4 import BeautifulSoup
        from jinja2 import Environment, FileSystemLoader
        env = Environment(loader=FileSystemLoader(str(gp.TEMPLATES)), autoescape=True)
        macro = env.from_string(
            '{% from "_records.html" import desk_front %}{{ desk_front(front) }}')
        desk = {'name': 'China Desk', 'route': 'china.html', 'availability': {
            'components': [{'kind': 'archive_record', 'count': 2, 'label': 'archive records'}]}}

        def record(rid, english, original, lang):
            row = {'id': rid, 'title_english': english, 'title_original': original,
                   'language_tag': lang, 'source_slug': 'xinhua_mil',
                   'published_date': '2026-12-01', 'record_path': 'record/%d.html' % rid,
                   'institution': 'Xinhua News Agency', 'source_name': 'Xinhua',
                   'language_label': '', 'state': 'not_selected',
                   'state_label': 'Not selected for analysis', 'in_trails': []}
            row['title_kind'] = gp.title_kind(row)
            return row

        translated = record(1, "Iran's official warns of crisis", '伊朗高官：警告', 'zh-Hans')
        untranslated = record(2, None, '一如既往的坚守', 'zh-Hans')

        soup = BeautifulSoup(macro.render(front=[{'desk': desk, 'record': translated}]),
                             'html.parser')
        self.assertEqual(
            [k.find(string=True, recursive=False).strip()
             for k in soup.select('.records-key > span')],
            ['In English', 'As published'])
        self.assertEqual(' '.join(soup.select_one('.records-key .key-note').get_text().split()),
                         'Machine translations of the published titles. '
                         'Human review is not recorded.')
        self.assertTrue(soup.select('.record-row p.original[lang="zh-Hans"]'))

        soup = BeautifulSoup(macro.render(front=[{'desk': desk, 'record': untranslated}]),
                             'html.parser')
        self.assertEqual(soup.select('.records-key'), [])
        self.assertIsNone(soup.select_one('.key-note'))

    def test_home_as_published_records_match_focus_and_show_actual_state(self):
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(self.page('index.html'), 'html.parser')
        # Rows led by an archive record. A desk whose newest readable item is
        # a machine explanation or licensed original leads with that instead
        # (tests/test_desk_availability.py).
        cards = {}
        for cell in soup.select('.home-newest .records-desks > .records-day'):
            link = cell.select_one('.record-row h3 a')
            route = link and re.fullmatch(r'record/(\d+)\.html', link['href'])
            if route:
                cards[cell.select_one('.desk-cell a')['href']] = (
                    int(route.group(1)), cell.select_one('.record-row'))
        data = gp.load_corpus(TRACKED_DB)
        # Match the builder's citation-enriched discovery focus, not an
        # unenriched load_corpus() result. Brief source-trail membership is
        # an intentional focus-ranking input; omitting it changes which
        # legitimate China record appears fourth as the corpus advances.
        editions = gp.load_editions(REPO_ROOT)
        collection = gp.load_collection(
            editions, gp.load_registry(), briefs_dir=self.briefs)
        trails, _ = gp.trail_citations(REPO_ROOT, editions, collection)
        for row in data["corpus"]:
            row["in_trails"] = trails.get(row["url"], [])
        focused = gp.build_focus(data["corpus"])["rows"]
        # Each is the first row that desk's own page lists, which is the desk's
        # first row of the discovery focus (Vietnam lists its QA-published rows),
        # unless the desk holds a record dated later than that selected one.
        from core.viewmodel import PublicView
        held = [d for d in PublicView(TRACKED_DB).desk_directory() if d.record_count]
        vietnam = gp.vietnam_published_rows(data["corpus"])
        expected = {}
        for desk in held:
            if desk.slug == "vietnam" and vietnam:
                expected[desk.route] = vietnam[0]["id"]
            else:
                selected, newest = (next(r for r in rows if r.get("desk_id") == desk.slug)
                                    for rows in (focused, data["corpus"]))
                expected[desk.route] = (
                    newest if newest["published_date"] > selected["published_date"]
                    else selected)["id"]
        self.assertIn("china.html", cards)
        self.assertEqual({route: rid for route, (rid, _card) in cards.items()},
                         {route: expected[route] for route in cards})
        by_id = {r['id']: r for r in data['corpus']}
        for rid, card in cards.values():
            badges = card.select('.state')
            self.assertEqual(len(badges), 1)
            self.assertIn('state--' + by_id[rid]['state'], badges[0].get('class', []))
            self.assertEqual(badges[0].get_text(strip=True), by_id[rid]['state_label'])
        # The opening shows no record (founder direction, 2026-11-16): its
        # photograph is illustrative, and every record on the page is a desk row.
        self.assertEqual(soup.select('.home-open a[href^="record/"]'), [])

    def test_the_layer_explainer_claims_only_what_holds(self):
        flat = ' '.join(re.sub(r'<[^>]+>', ' ', self.page('index.html')).split())
        self.assertIn('Human-controlled analysis', flat)
        from bs4 import BeautifulSoup
        legend = BeautifulSoup(self.page('index.html'), 'html.parser').select(
            'dl.home-legend > div')
        # Three kinds of text, each under the mark it carries everywhere else.
        self.assertEqual(
            [(d.dt.span['class'][-1], d.dt.get_text(strip=True)) for d in legend],
            [('evidence--record', 'Source record'),
             ('evidence--model', 'Machine output'),
             ('evidence--analysis', 'Human-controlled analysis')])
        machine = ' '.join(legend[1].dd.get_text().split())
        self.assertIn('published without human review and can be wrong', machine)
        analysis = ' '.join(legend[2].dd.get_text().split())
        self.assertIn('People make the judgments, and each one shows the '
                      'sources it rests on.', analysis)
        for claim in ('No model writes it', 'no script derives it', 'written by a person', 'never reviewed by a human'):
            self.assertNotIn(claim, flat)

    # ── Reader-facing language ──────────────────────────────────────────

    def test_no_repository_language_reaches_the_reader(self):
        banned = ("configuration rather than code",
                  "does not exist in this codebase",
                  "specified in the design but not implemented",
                  "does not host a second copy",
                  "production database at build time",
                  "documented stub", "legacy flagship",
                  "expected_cadence_days", "silence_threshold_days")
        for name, html in self._all_html().items():
            for phrase in banned:
                with self.subTest(page=name, phrase=phrase):
                    self.assertNotIn(phrase, html)

    def test_reader_facing_copy_uses_american_spelling(self):
        """American English in the publication's own prose.

        Scoped to authored copy. Source titles and machine output are preserved
        verbatim by ruling (DECISION_LOG 2026-08-16 §4) — a PRC outlet's
        "Ministry of National Defence" is the record, and Americanising it would
        be an edit to quoted material.
        """
        british = re.compile(
            r"\b(analysed|labelled|labelling|summarised|organised|"
            r"behaviour|colour|defence|centre|programme|judgement)\b",
            re.I)
        # Owner-reviewed, immutable bilingual source/analysis fields are
        # editorial payloads, not the site's template/chrome copy. Never
        # silently modify those SHA-pinned payloads to satisfy this site
        # style guard. Remove only the *exact* registered approved values;
        # unregistered machine drafts receive no exemption.
        from core.korea_english_publication import public_registry
        reviewed = {
            row["source_identity"].split(":")[1]: packet
            for row, packet, _ in public_registry()
        }
        for name, html in self._all_html().items():
            own = _authored_text(html, name)
            match = re.fullmatch(
                r"korea-(analysis|translations)/([0-9]{9})\.html", name)
            if match and match.group(2) in reviewed:
                packet = reviewed[match.group(2)]
                if match.group(1) == "analysis":
                    analysis = packet["analysis"]
                    values = [
                        analysis["heading_en"], analysis["thesis_en"],
                        analysis["limitations_en"],
                    ]
                    for claim in analysis["claims"]:
                        values.extend((claim["heading_en"], claim["analysis_en"]))
                else:
                    values = [p["text_en"] for p in packet["translations"]]
                for value in sorted(set(values), key=len, reverse=True):
                    own = own.replace(str(markupsafe.escape(value)), " ")
                    own = own.replace(value, " ")
            text = re.sub(r"<[^>]+>", " ", own)
            for proper_noun in OFFICIAL_NAMES_WITH_BRITISH_SPELLING:
                text = text.replace(proper_noun, " ")
            with self.subTest(page=name):
                self.assertIsNone(british.search(text),
                                  "British spelling in %s" % name)

    def test_the_proper_noun_carve_out_is_narrow(self):
        """
        The spelling rule governs the publication's own prose, so an
        institution whose own name is spelled the British way is exempt — but
        only the name itself, never the sentence around it. Keeping the list
        short and explicit is what stops the exemption becoming a loophole.
        """
        for name in OFFICIAL_NAMES_WITH_BRITISH_SPELLING:
            with self.subTest(name=name):
                # Each entry must be a full institution name, not a bare word.
                self.assertGreaterEqual(len(name.split()), 3)
        self.assertLessEqual(len(OFFICIAL_NAMES_WITH_BRITISH_SPELLING), 4)

    def test_source_types_render_human_readable_labels(self):
        html = self.page("sources.html")
        for raw, label in gp.SOURCE_TYPE_LABELS.items():
            with self.subTest(raw=raw):
                self.assertNotIn(raw, html)
                self.assertIn(label, html)

    def test_unknown_source_type_falls_back_to_its_raw_value(self):
        f = gp.SOURCE_TYPE_LABELS
        self.assertEqual(f.get("nonexistent_type", "nonexistent_type"),
                         "nonexistent_type")

    def test_footer_does_not_repeat_the_intelligence_denial(self):
        """
        Denying it on every page introduces the association on every page.
        """
        for name, html in self._all_html().items():
            with self.subTest(page=name):
                self.assertNotIn("not an intelligence service", html)
        from bs4 import BeautifulSoup
        # The standing qualification opens the colophon of every page.
        for name in ("index.html", "archive.html", "china.html",
                     "methodology.html"):
            with self.subTest(colophon=name):
                standing = BeautifulSoup(
                    self.page(name), "html.parser").select_one(
                        "footer.site .footer-standing")
                self.assertEqual(
                    " ".join(standing.get_text().split()),
                    "Coverage is selective. A record shows what an institution "
                    "published, not whether its claims are true or its "
                    "capabilities exist.")

    def test_coverage_note_is_reader_language(self):
        """
        The not-implemented gloss is reader language when it appears. It
        appears only when a configured source has no working collector, which
        is a state the project is trying to leave, not to preserve.
        """
        html = self.page("coverage.html")
        self.assertIn("Every source the daily run handles has a result row.",
                      html)
        if self.run_status["unimplemented"]:
            self.assertIn("Configured, but no working collector exists.", html)

    # ── Callouts and citations ──────────────────────────────────────────

    def test_only_one_boxed_treatment_renders_site_wide(self):
        """
        Counting `.notice` alone missed three citation blocks that were also
        boxed. This counts every element carrying a boxed visual treatment.
        """
        boxed = 0
        for html in self._all_html().values():
            boxed += html.count('class="notice"')
            boxed += html.count('class="citation"')
        # One, since 2026-11-14: the Earlier Briefs page states its note as a
        # plain section. The single box left is Coverage's run notice.
        self.assertEqual(boxed, 1)
        self.assertEqual(self.page("coverage.html").count('class="notice"'), 1)

    def test_no_duplicate_corpus_citation_blocks(self):
        for page in ("index.html", "china.html"):
            with self.subTest(page=page):
                html = self.page(page)
                self.assertNotIn("Cite as:", html)
        about = self.page("about.html")
        self.assertEqual(about.count("Cite as:"), 1)
        self.assertIn('class="cite-line"', about)
        self.assertNotIn('class="citation"', about)

    def test_the_citation_carries_no_boxed_styling(self):
        css = self.css_for()
        block = re.search(r"\.cite-line\s*\{([^{}]*)\}", css)
        self.assertIsNotNone(block)
        self.assertNotIn("background", block.group(1))
        self.assertNotIn("border", block.group(1))

    # ── Mobile treatments ───────────────────────────────────────────────

    def test_the_compatibility_page_carries_no_edition_table(self):
        # Replaced 2026-09-30: the editions table is gone from this page; the
        # catalog on Analysis is the one place the issues are listed.
        html = self.page("pla-watch.html")
        self.assertNotIn("<table", html)
        self.assertNotIn('class="editions"', html)
        self.assertIn('class="cite-list"', html)

    def test_edition_label_is_rendered_once_visually(self):
        """Emitted twice, but exactly one is display:none at any width."""
        css = self.css_for()
        self.assertIn(".ed-label-inline { display: none; }", css)
        self.assertIn(".editions .ed-label-wide { display: none; }", css)

    def test_provenance_has_no_generic_value_pseudo_labels(self):
        corpus_id = min(_corpus_index()["by_id"])
        article = self.page("record/%d.html" % corpus_id)
        self.assertNotIn('data-label="Value"', article)
        self.assertNotIn('data-label="Field"', article)
        self.assertIn('<table class="provenance">', article)
        self.assertIn('scope="row"', article)

    def test_status_facts_compact_to_two_columns_at_narrow_widths(self):
        """
        Six wrapped lines made the "quiet" strip 80px tall on a 320px screen,
        giving back most of the masthead saving. Two columns x three rows keeps
        every fact and its wording while halving the band.
        """
        css = self.css_for()
        narrow = css.split("@media (max-width: 600px)", 1)[1].split("\n}\n", 1)[0]
        self.assertIn("display: grid", narrow)
        self.assertIn("repeat(2, minmax(0, 1fr))", narrow)
        # Separator dots are redundant once the grid separates the items.
        self.assertIn(".status-facts li + li::before { content: none;", narrow)
        # Tighter leading is allowed; a smaller font is not.
        self.assertNotIn("font-size", narrow.split(".status-facts", 1)[1]
                         .split("}", 1)[0])

    def test_every_status_fact_survives_the_compaction(self):
        """
        No fact hidden, abbreviated, truncated or merged.

        These moved from the strip above every page to Coverage on 2026-08-27,
        which is where the per-source detail they summarise already lived. The
        guard follows them: it never cared which page carried the facts, only
        that none of them was lost on the way. The compact bar that replaced
        the strip carries the three freshness dates and links here.
        """
        html = self.page("coverage.html")
        st = self.run_status
        expected = ["Run <b>%s</b>" % self.latest_run, self.corpus_edge,
                    "<b>%d</b> collector%s executed"
                    % (st["executed"], "" if st["executed"] == 1 else "s"),
                    "<b>%d</b> execution failure%s"
                    % (st["failed"], "" if st["failed"] == 1 else "s")]
        # These two render only when the run actually has them. A fact that
        # does not exist cannot be lost in the compaction.
        for key, noun in (("unimplemented", "unimplemented adapter"),
                          ("disabled", "disabled source")):
            if st[key]:
                expected.append("<b>%d</b> %s%s"
                                % (st[key], noun,
                                   "" if st[key] == 1 else "s"))
        if st["desks"] is not None:
            expected.append("<b>%d</b> collecting desk" % st["desks"])
        for phrase in expected:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, html)
        self.assertIn('<ul class="status-facts">', html)
        strip = html.split('<ul class="status-facts">', 1)[1].split("</ul>", 1)[0]
        self.assertEqual(strip.count("<li>"), len(expected))
        self.assertNotRegex(html, r"\d+\s+of\s+\d+\s+collectors")

    def test_about_does_not_claim_translation_for_every_text(self):
        """
        "texts alongside translations" asserted a translation exists for every
        record. It does not; the claim is now scoped.
        """
        html = self.page("about.html")
        self.assertIn("preserves official defense and security texts, with "
                      "translations where available, and\nrecords what "
                      "collection found, missed, or could not retrieve.", html)
        self.assertNotIn("alongside translations", html)
        self.assertIn("Collection gaps are published because", html)

    def test_japan_directory_note_avoids_implementation_vocabulary(self):
        html = self.page("desks.html")
        entry = load_registry().get("japan")
        # The directory entry is the registry's own words, not a second copy.
        # The registry's operating note moved, verbatim, to the desk page's
        # closed Collection notes (2026-11-16); the directory no longer carries it.
        self.assertIn(entry.scope, html)
        self.assertNotIn(entry.status_explanation, html)
        desk_page = self.page("japan.html")
        notes = desk_page.split('<details class="collection-notes">', 1)[1].split("</details>", 1)[0]
        self.assertIn(str(markupsafe.escape(entry.status_explanation)), notes)
        # The map's accessible label and selected-scope preview also name
        # Japan. Inspect its actual registry entry rather than the first name.
        japan = html.split('id="desk-japan"', 1)[1].split("</section>", 1)[0]
        for word in ("adapter", "no data has been collected"):
            with self.subTest(word=word):
                self.assertNotIn(word, japan)

    def test_provenance_values_wrap_rather_than_clip(self):
        css = self.css_for()
        rule = re.search(r"\.token,\s*\.prov-value\s*\{([^{}]*)\}", css)
        self.assertIsNotNone(rule)
        self.assertIn("overflow-wrap", rule.group(1))


# ── Tranche 2, commit 2: full-corpus query layer ─────────────────────────────

class CorpusCase(unittest.TestCase):
    """Loads the corpus once. Read-only; asserts the database is untouched."""

    @classmethod
    def setUpClass(cls):
        if not TRACKED_DB.exists():
            raise unittest.SkipTest("production database not present")
        cls.before = hashlib.sha256(TRACKED_DB.read_bytes()).hexdigest()
        cls.data = gp.load_corpus(TRACKED_DB)
        cls.corpus = cls.data["corpus"]
        cls.snapshot = gp.snapshot_from_corpus(TRACKED_DB)

    def test_loading_the_corpus_does_not_alter_the_tracked_database(self):
        after = hashlib.sha256(TRACKED_DB.read_bytes()).hexdigest()
        self.assertEqual(self.before, after)

    def test_the_whole_corpus_is_loaded_not_only_analyzed_records(self):
        self.assertEqual(len(self.corpus),
                         self.data["totals"]["articles"])
        analyzed = [r for r in self.corpus if r["state"] == "analyzed"]
        self.assertLess(len(analyzed), len(self.corpus),
                        "corpus must be larger than the analyzed subset")

    def test_the_states_are_exhaustive_and_mutually_exclusive(self):
        codes = {s["code"] for s in gp.PROCESSING_STATES}
        self.assertEqual(len(codes), len(gp.PROCESSING_STATES))
        for rec in self.corpus:
            self.assertIn(rec["state"], codes)
        # Exclusivity: each record carries exactly one state, so the per-state
        # counts must partition the corpus with nothing double-counted.
        total = sum(s["count"] for s in self.data["state_counts"])
        self.assertEqual(total, len(self.corpus))

    def test_state_counts_sum_to_the_snapshot_count(self):
        self.assertEqual(
            sum(s["count"] for s in self.data["state_counts"]),
            self.snapshot["expected_records"])

    def test_processing_chart_rejects_a_nonpartition_of_the_corpus(self):
        states = [dict(state) for state in self.data["state_counts"]]
        states[0]["count"] += 1
        with self.assertRaisesRegex(ValueError, "do not sum"):
            gp.processing_state_bars(states, len(self.corpus))

    def test_every_state_is_reported_even_when_small(self):
        """A state must not vanish from the vocabulary for being rare."""
        labels = {s["label"] for s in self.data["state_counts"]}
        # The Korean English states are offered only while a record is in one.
        self.assertEqual(labels, {"Analyzed", "Not selected for analysis",
                                  "Awaiting screening", "Analysis incomplete"}
                         | {r["korea_english_status"] for r in self.corpus
                            if r.get("korea_english_state")}
                         | {r["state_label"] for r in self.corpus
                            if r["state"] in ("no_text", "stopped")})

    def test_state_derivation_matches_the_stored_columns(self):
        for rec in self.corpus:
            if rec.get("korea_english_state"):
                # Its own ledger says what happened; the columns cannot.
                expected = "english_" + rec["korea_english_state"]
            elif (rec["analyzed_at"] is None
                  and rec["text_original"] is not None
                  and not rec["text_original"].strip()):
                # Whatever the screen stored: it had no text to read.
                expected = "no_text"
            elif (rec["passed_relevance"] != 0 and rec["analyzed_at"] is None
                  and rec["processing_state"] in ("paused", "terminal")):
                expected = "stopped"
            elif rec["passed_relevance"] is None:
                expected = "awaiting_screening"
            elif rec["passed_relevance"] == 0:
                expected = "not_selected"
            elif rec["analyzed_at"] is not None:
                expected = "analyzed"
            else:
                expected = "analysis_incomplete"
            self.assertEqual(rec["state"], expected, "record %d" % rec["id"])

    def test_machine_flag_is_never_exposed_outside_the_analyzed_set(self):
        """`is_significant` is NOT NULL DEFAULT 0.

        Its zero conflates "assessed and not flagged" with "never assessed",
        so outside the analyzed set it must be None — not False.
        """
        for rec in self.corpus:
            if rec["state"] != "analyzed":
                self.assertIsNone(rec["model_flagged"], "record %d" % rec["id"])
            else:
                self.assertIsInstance(rec["model_flagged"], bool)

    def test_facets_offer_only_values_with_records(self):
        for dimension, values in self.data["facets"].items():
            for value in values:
                with self.subTest(dimension=dimension, value=value):
                    self.assertGreater(value["count"], 0)

    def test_a_configured_source_with_no_records_is_not_a_facet_value(self):
        """
        A facet value a reader can select must return something.

        `xinhua_mil` was the standing example: configured, declared, and
        holding nothing. It stopped being one on 2026-09-17 when it collected
        its first 24 records, so the test now states the rule instead of
        naming the source that happened to illustrate it. Pinning the example
        rather than the rule is what turned this test red.
        """
        keys = {f["key"] for f in self.data["facets"]["source"]}
        with_records = {r["source_slug"] for r in self.corpus
                        if r.get("source_slug")}
        configured = {s["slug"] for s in self.data["sources"]}
        self.assertTrue(keys <= with_records,
                        "facet offers sources that hold no record: %s"
                        % sorted(keys - with_records))
        for empty in sorted(configured - with_records):
            self.assertNotIn(empty, keys, empty)

    def test_source_and_institution_are_separate_dimensions(self):
        sources = self.data["facets"]["source"]
        institutions = self.data["facets"]["institution"]
        self.assertNotEqual(len(sources), len(institutions))
        # At least one institution aggregates more than one source, which is
        # exactly why the two dimensions cannot be collapsed.
        by_inst = defaultdict(set)
        for rec in self.corpus:
            if rec["institution_id"]:
                by_inst[rec["institution_id"]].add(rec["source_slug"])
        self.assertTrue(any(len(v) > 1 for v in by_inst.values()))

    def test_language_comes_from_the_source_not_the_article(self):
        by_source = defaultdict(set)
        for rec in self.corpus:
            by_source[rec["source_slug"]].add(rec["language_tag"])
        for slug, tags in by_source.items():
            with self.subTest(source=slug):
                self.assertEqual(len(tags), 1,
                                 "language is a source attribute")

    def test_ordering_is_deterministic_and_total(self):
        keys = [(r["published_date"], r["id"]) for r in self.corpus]
        self.assertEqual(keys, sorted(keys, reverse=True))
        self.assertEqual(len(set(keys)), len(keys), "ordering must be total")

    def test_id_gaps_are_preserved_and_never_filled(self):
        ids = [r["id"] for r in self.corpus]
        self.assertEqual(len(set(ids)), len(ids))
        highest = max(ids)
        self.assertGreater(highest, len(ids),
                           "this corpus is known to have id gaps")
        missing = set(range(1, highest + 1)) - set(ids)
        self.assertTrue(missing, "gaps must remain absent, not be synthesised")

    def test_weeks_partition_the_corpus_exactly(self):
        self.assertEqual(sum(w["count"] for w in self.data["weeks"]),
                         len(self.corpus))
        seen = [r["id"] for w in self.data["weeks"] for r in w["records"]]
        self.assertEqual(sorted(seen), sorted(r["id"] for r in self.corpus))

    def test_weeks_start_on_monday_and_run_newest_first(self):
        from datetime import date
        starts = [w["start"] for w in self.data["weeks"]]
        self.assertEqual(starts, sorted(starts, reverse=True))
        for start in starts:
            y, m, d = (int(p) for p in start.split("-"))
            self.assertEqual(date(y, m, d).weekday(), 0, start)

    def test_run_dates_are_utc_context_never_a_seven_day_denominator(self):
        for week in self.data["weeks"]:
            with self.subTest(week=week["start"]):
                self.assertLessEqual(week["run_dates"], 7)
                self.assertGreaterEqual(week["run_dates"], 0)


# ── Tranche 2, commit 3: the full snapshot record set ────────────────────────

class TestRecordPages(PreviewCase):
    """One prototype page per stored record — all 3,250, and no more."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.data = gp.load_corpus(TRACKED_DB)
        cls.ids = sorted(r["id"] for r in cls.data["corpus"])
        cls.by_id = {r["id"]: r for r in cls.data["corpus"]}

    def record(self, rec_id: int) -> str:
        return (self.out / "record" / ("%d.html" % rec_id)).read_text(
            encoding="utf-8")

    def first_in_state(self, state: str) -> int:
        for rec in self.data["corpus"]:
            if rec["state"] == state:
                return rec["id"]
        self.fail("no record in state %s" % state)

    def analyzed_translation_record(self) -> int:
        # "Analyzed" alone does not mean a translation exists. English-source
        # analyses and rights-held translations are legitimate live records.
        for rec in self.data["corpus"]:
            if (rec["state"] == "analyzed"
                    and rec.get("summary_english")
                    and rec.get("title_original")
                    and rec.get("title_english")
                    and rec["title_original"] != rec["title_english"]):
                return rec["id"]
        self.skipTest("active corpus contains no translated analyzed title")

    def first_without_machine_text(self, state: str) -> int:
        """
        The first record in `state` that carries no machine text at all.

        The historical China title backfill (2026-10-18) gives unanalyzed
        records a labelled machine title translation, so the newest record in
        a state is no longer guaranteed to be free of machine output. Tests
        about records with no English claim need a record that has none.
        """
        for rec in self.data["corpus"]:
            if rec["state"] == state and not any(
                    rec.get(key) for key in ("title_english", "summary_english",
                                             "model_id", "title_translation_model")):
                return rec["id"]
        self.skipTest("every %s record now carries machine text" % state)

    def test_page_count_equals_the_database_count(self):
        pages = [p for p in (self.out / "record").glob("*.html")
                 if p.stem.isdigit()]
        self.assertEqual(len(pages), len(self.ids))
        self.assertEqual(len(pages), self.snapshot["expected_records"])

    def test_page_ids_equal_the_database_ids(self):
        on_disk = sorted(int(p.stem)
                         for p in (self.out / "record").glob("*.html")
                         if p.stem.isdigit())
        self.assertEqual(on_disk, self.ids)

    def test_missing_ids_have_no_page(self):
        missing = set(range(1, max(self.ids) + 1)) - set(self.ids)
        self.assertTrue(missing, "this corpus is known to have id gaps")
        for gap in missing:
            with self.subTest(id=gap):
                self.assertFalse((self.out / "record"
                                  / ("%d.html" % gap)).exists())

    def test_production_article_routes_still_cover_exactly_what_was_public(self):
        """
        `/article/` is a compatibility namespace, and its shape is the promise.
        One address per analyzed article — the rule the legacy renderer used —
        so it neither loses an address that was cited nor invents one that
        never existed.
        """
        live = PRODUCTION_OUT / "article"
        self.assertTrue(live.is_dir())
        expected = {r["id"] for r in self.data["corpus"] if r["state"] == "analyzed"}
        compat = self.tmp / "compat"
        gp.build(compat, "Test Title", TRACKED_DB, snapshot=self.snapshot,
                 legacy_routes=True, briefs_dir=self.briefs,
                 dossiers_dir=self.tmp / "no-dossiers")
        generated = {int(p.stem) for p in (compat / "article").glob("*.html")}
        self.assertEqual(generated, expected)
        # Tracked output is the last deployed artifact; a failed Daily can
        # admit records without completing its render. Preserve every old URL.
        self.assertLessEqual({int(p.stem) for p in live.glob("*.html")}, generated)
        for rec_id in generated:
            self.assertIn('../record/%d.html' % rec_id,
                          (compat / "article" / ("%d.html" % rec_id)).read_text())

    def test_no_public_canonical_and_no_production_sitemap_entry(self):
        for rec_id in (self.ids[0], self.ids[-1]):
            html = self.record(rec_id)
            with self.subTest(id=rec_id):
                self.assertNotIn('rel="canonical"', html)
                self.assertIn('content="noindex, nofollow"', html)
        self.assertFalse((self.out / "sitemap.xml").exists())

    def test_the_published_sitemap_lists_records_and_not_their_redirects(self):
        """
        The inverse of what this asserted before the launch, when `/record/`
        appearing in the production sitemap would have meant an unpublished
        prototype had leaked into it. Now the records are the publication, and
        the thing that must not appear is the compatibility namespace: a
        redirect stub competing in the index with the page it points at is the
        duplicate-content problem the stubs carry `noindex` to avoid.
        """
        sitemap = (PRODUCTION_OUT / "sitemap.xml").read_text(encoding="utf-8")
        self.assertIn("/record/", sitemap)
        self.assertNotIn("/article/", sitemap)

    def test_the_route_is_described_as_a_prototype_path(self):
        flat = re.sub(r"\s+", " ", self.record(self.ids[-1]))
        self.assertIn("this record path are locators inside", flat)
        for denial in ("DOI", "accession number", "permanent identifier",
                       "public permalink", "published route"):
            with self.subTest(denial=denial):
                self.assertIn(denial, flat)

    def test_every_processing_state_has_a_rendered_page(self):
        for state in gp.STATE_ORDER:
            with self.subTest(state=state):
                if not self.state_has_records_or_exact_zero(state):
                    # No analysis_incomplete record exists after cutover;
                    # the zero-state label remains in the structured index.
                    index = json.loads((self.out / "corpus-index.json").read_text())
                    self.assertIn({"code": state, "count": 0,
                                   "label": gp.STATE_LABELS[state]},
                                  index["states"])
                    continue
                # A Korean Record shown only for its released original states
                # its English status (e.g. "English held for QA") instead of
                # the generic stored-state label; it is checked on its own.
                rid = next((r["id"] for r in self.data["corpus"]
                            if r["state"] == state
                            and not r.get("korea_english_status")), None)
                if rid is None:
                    rid = self.first_in_state(state)
                    rec = next(r for r in self.data["corpus"] if r["id"] == rid)
                    self.assertIn('<p class="record-state">%s</p>'
                                  % rec["korea_english_status"], self.record(rid))
                    continue
                html = self.record(rid)
                self.assertIn(gp.STATE_LABELS[state], html)

    def test_records_without_english_claim_no_translation_or_summary(self):
        for state in ("awaiting_screening", "not_selected",
                      "analysis_incomplete"):
            if not self.state_has_records_or_exact_zero(state):
                continue
            with self.subTest(state=state):
                html = self.record(self.first_without_machine_text(state))
                self.assertNotIn("Machine translation", html)
                self.assertNotIn("Machine summary", html)

    def test_an_unanalyzed_record_is_never_called_not_flagged(self):
        for state in ("awaiting_screening", "not_selected",
                      "analysis_incomplete"):
            if not self.state_has_records_or_exact_zero(state):
                continue
            html = self.record(self.first_in_state(state))
            with self.subTest(state=state):
                self.assertNotIn("Model-flagged", html)
                self.assertNotIn("did not\nflag it", html)
                self.assertNotIn("not flagged", html)

    def test_an_analyzed_record_distinguishes_translation_from_summary(self):
        rec_id = self.analyzed_translation_record()
        html = self.record(rec_id)
        self.assertIn("Machine translation", html)
        self.assertIn("Machine summary", html)
        self.assertIn("distinct from the", html)

    def test_original_title_and_translation_notice_follow_record_heading(self):
        rec_id = self.analyzed_translation_record()
        html = self.record(rec_id)
        self.assertLess(html.index('</h1>'), html.index('class="record-source-line"'))
        self.assertLess(html.index('class="record-source-line"'), html.index('class="record-title-pair"'))
        # The desk line no longer runs on record pages (2026-09-27); the
        # custody line is what now follows the title pair.
        self.assertLess(html.index('class="record-title-pair"'),
                        html.index('class="custody"'))
        self.assertLess(html.index("Machine translation"),
                        html.index('aria-label="On this record page"'))

        no_translation = self.record(
            self.first_without_machine_text("awaiting_screening"))
        self.assertNotIn('class="record-title-pair"', no_translation)

    def test_prompt_version_is_shown_when_stored(self):
        rec = next(r for r in self.data["corpus"] if r["prompt_version"])
        html = self.record(rec["id"])
        self.assertIn("Prompt version", html)
        self.assertIn(rec["prompt_version"], html)
        self.assertNotIn("Prompt version is unavailable", html)

    def test_missing_prompt_version_says_only_that_it_is_unavailable(self):
        rec = next(r for r in self.data["corpus"]
                   if r["model_id"] and not r["prompt_version"])
        html = self.record(rec["id"])
        self.assertIn("Prompt version is unavailable for this record.", html)

    def test_model_fields_are_absent_when_not_stored(self):
        rec = next(r for r in self.data["corpus"] if not r["model_id"])
        html = self.record(rec["id"])
        self.assertNotIn("Analysis model", html)
        self.assertNotIn("Prompt version", html)

    def test_empty_original_text_is_disclosed_without_a_permanence_claim(self):
        """The disclosure must not foreclose later recovery or re-capture.

        Scoped to the original-text section: the page footer legitimately says
        the record path is "not a permanent identifier", which is a different
        ruling and must not be caught here.
        """
        rec = next(r for r in self.data["corpus"] if not r["has_text"]
                   and r["source_slug"] != MINDEF_SOURCE_SLUG
                   and not r.get("korea_identity")
                   and not r.get("vietnam", {}).get("original_withheld")
                   and not r.get("china_text_withheld"))
        html = self.record(rec["id"])
        self.assertIn("Original text is unavailable in this stored record.",
                      html)
        section = html.split(
            '<h2 id="record-text">Stored source text</h2>', 1)[1].split(
                "<h2", 1)[0]
        for word in ("permanent", "permanently", "never", "irrecoverable",
                     "cannot be recovered"):
            with self.subTest(word=word):
                self.assertNotIn(word, section)

    def test_no_fabricated_blank_field_substitutions(self):
        """A missing value is omitted or named — never invented."""
        rec = next(r for r in self.data["corpus"] if not r["model_id"])
        html = self.record(rec["id"])
        for bogus in ("N/A", "n/a", "unknown", "null", "None", "TBD"):
            with self.subTest(token=bogus):
                self.assertNotIn(">%s<" % bogus, html)

    def test_display_title_falls_back_to_the_original(self):
        """
        The expected fragment is escaped the way the template escapes it.

        The raw comparison held for as long as no untranslated title contained
        a character Jinja escapes. On 2026-08-29 record 3679 arrived carrying
        Chinese typographic quotes around 强军杯, autoescape rendered them as
        `&#34;`, and the raw substring stopped matching — a test failing on
        correctly rendered output. `test_all_record_pages_carry_the_source_text_citation`
        already escapes for this reason; this one now does too.
        """
        rec = next(r for r in self.data["corpus"] if not r["title_english"])
        html = self.record(rec["id"])
        # The heading falls back to the title as published and says so in
        # its own language attribute (a styling class may follow it).
        self.assertRegex(html, r'<h1 lang="%s"[ >]' % re.escape(rec["language_tag"] or "zh"))
        self.assertIn(str(markupsafe.escape(rec["title_original"][:20])), html)

    def test_exactly_one_h1_per_record_page(self):
        for state in gp.STATE_ORDER:
            if not self.state_has_records_or_exact_zero(state):
                continue
            html = self.record(self.first_in_state(state))
            with self.subTest(state=state):
                self.assertEqual(len(re.findall(r"<h1(?:\s[^>]*)?>", html)), 1)

    def test_heading_levels_are_not_skipped(self):
        html = self.record(self.first_in_state("analyzed"))
        levels = [int(m) for m in re.findall(r"<h([1-6])[ >]", html)]
        self.assertEqual(levels[0], 1)
        for previous, current in zip(levels, levels[1:]):
            self.assertLessEqual(current - previous, 1)

    def test_provenance_rows_use_semantic_headers(self):
        html = self.record(self.ids[-1])
        table = html.split('class="provenance"', 1)[1].split("</table>", 1)[0]
        self.assertIn('<th scope="row">', table)
        self.assertNotIn("<td><b>", table)

    def test_the_original_source_link_is_keyboard_reachable(self):
        # MINDEF links are deliberately limited to two exact URLs; their
        # presence/absence is asserted in TestMindefRecordPages.
        rec = self.by_id[max(i for i in self.ids
                             if self.by_id[i]["source_slug"] != MINDEF_SOURCE_SLUG)]
        html = self.record(rec["id"])
        self.assertIn('<a href="%s"' % markupsafe.escape(rec["url"]), html)
        self.assertNotIn("tabindex=\"-1\"", html)

    def test_urls_and_hashes_can_wrap_at_320px(self):
        css = self.css_for("record/%d.html" % self.ids[0])
        rule = re.search(r"\.token,\s*\.prov-value\s*\{([^{}]*)\}", css)
        self.assertIsNotNone(rule)
        self.assertIn("overflow-wrap", rule.group(1))

    def test_no_new_boxed_callouts_were_added(self):
        html = self.record(self.first_in_state("analyzed"))
        self.assertNotIn('class="callout', html)

    def test_citation_controls_ship_hidden_and_the_text_does_not(self):
        """STOP 4 replaces the STOP 3 marker that reserved this for commit 8.

        The property that matters is not that controls exist — it is that the
        citation reads without them. Text visible, buttons `hidden` until a
        script reveals them.
        """
        html = self.record(self.first_in_state("analyzed"))
        for button in re.findall(r"<button[^>]*data-copy[^>]*>", html):
            with self.subTest(button=button[:60]):
                self.assertIn("hidden", button)
        for anchor in ("cite-source-text", "cite-as-held"):
            with self.subTest(block=anchor):
                self.assertRegex(
                    html, r'<p class="cite-text" id="%s">[^<]+</p>' % anchor)

    def test_slate_blue_marks_only_machine_generated_material(self):
        # A record with ID 1 was retired in the authorized China cutover.
        # Exercise the delivered CSS of a currently rendered analyzed record.
        css = self.css_for("record/%d.html" % self.first_in_state("analyzed"))
        # The slate-blue family moved with the palette; what may not move is the
        # discipline. One token, reserved for machine output.
        self.assertIn("--machine-ink:       #446C79", css)
        html = self.record(self.first_without_machine_text("not_selected"))
        # A record with no machine output must carry no machine-output marker.
        self.assertNotIn("evidence--model", html)


# ── Tranche 2, commit 4: week-sharded no-JavaScript browsing ─────────────────

class TestMindefRecordPagesAreMetadataOnly(PreviewCase):
    """Singapore MINDEF: all stored identities stay, no expression is published.

    The written permission covers two exact hyperlinks and nothing else, so a
    MINDEF record page carries identity, dates and historical provenance, an
    IPR-authored label in place of the headline, and a link only for the two
    approved URLs. Every other record keeps its ordinary evidence layout.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.data = gp.load_corpus(TRACKED_DB)
        cls.mindef = [r for r in cls.data["corpus"]
                      if r["source_slug"] == MINDEF_SOURCE_SLUG]
        cls.other = [r for r in cls.data["corpus"]
                     if r["source_slug"] != MINDEF_SOURCE_SLUG]
        from scripts.reconcile_db import read_only
        with read_only(str(TRACKED_DB)) as con:
            cls.stored = {row[0]: row[1:] for row in con.execute(
                "SELECT a.id, a.url, a.title_original, a.text_original, "
                "a.title_english, a.text_english, a.summary_english, "
                "a.relevance_reasoning, a.significance_reasoning "
                "FROM articles a JOIN sources s ON s.id=a.source_id "
                "WHERE s.slug=?", (MINDEF_SOURCE_SLUG,))}

    def page(self, rec_id):
        return (self.out / "record" / ("%d.html" % rec_id)).read_text(
            encoding="utf-8")

    def test_all_stored_identities_are_kept_and_every_expression_is_null(self):
        self.assertTrue(self.stored)
        self.assertEqual({r["id"] for r in self.mindef}, set(self.stored))
        for rec_id, row in self.stored.items():
            self.assertEqual(row[1:], (None,) * 7, rec_id)

    def test_linkable_urls_are_exactly_the_safe_official_host_urls(self):
        # Independent of the gate: every stored identity is a plain official
        # www.mindef.gov.sg HTTPS path, so every one is linked.
        allowed = {r["id"] for r in self.mindef if r["mindef_link_allowed"]}
        self.assertTrue(allowed)
        for rec_id, row in self.stored.items():
            url = row[0]
            with self.subTest(record=rec_id):
                self.assertRegex(url, r"\Ahttps://www\.mindef\.gov\.sg/[A-Za-z0-9_./-]*\Z")
                self.assertNotIn("..", url)
                self.assertIn(rec_id, allowed)
        for granted in (
                "https://www.mindef.gov.sg/news-and-events/latest-releases/23oct26-nr2/",
                "https://www.mindef.gov.sg/news-and-events/latest-releases/31may25_nr3/"):
            self.assertTrue(source_link_approved(MINDEF_SOURCE_SLUG, granted), granted)
        for refused in ("https://mindef.gov.sg/news/", "https://www.mindef.gov.sg/news?x=1",
                        "https://www.mindef.gov.sg.evil.example/"):
            self.assertFalse(source_link_approved(MINDEF_SOURCE_SLUG, refused), refused)

    def test_pages_show_a_label_and_no_source_text(self):
        for rec in self.mindef:
            html = self.page(rec["id"])
            with self.subTest(record=rec["id"]):
                self.assertIn(gp.mindef_metadata_label(rec["id"]), html)
                self.assertIn('<h2 id="record-text">Source text</h2>', html)
                self.assertNotIn('class="original-text"', html)
                self.assertNotIn("Stored source text", html)
                self.assertNotIn("The English title and summary held for this record",
                                 html)

    def test_outbound_anchors_exist_only_for_the_approved_urls(self):
        approved = {row[0] for row in self.stored.values()
                    if source_link_approved(MINDEF_SOURCE_SLUG, row[0])}
        seen = set()
        for rec in self.mindef:
            html = self.page(rec["id"])
            url = self.stored[rec["id"]][0]
            anchors = set(re.findall(r'href="(https?://[^"]*mindef\.gov\.sg[^"]*)"',
                                     html))
            with self.subTest(record=rec["id"]):
                if url in approved:
                    self.assertEqual(anchors, {url})
                    seen.add(url)
                else:
                    self.assertEqual(anchors, set())
                    self.assertIn("link not permitted", html)
                    self.assertIn(url, html)  # recorded as provenance text
        # The host gate does not create records; every safe stored identity
        # is linked and every unsafe one stays provenance text.
        self.assertEqual(seen, {row[0] for row in self.stored.values()} & approved)

    def test_other_records_keep_their_ordinary_evidence_layout(self):
        # Unrelated-record integrity: the MINDEF boundary must not leak.
        with_text = [r for r in self.other if r["has_text"]
                     and r["source_slug"] != MINDEF_SOURCE_SLUG
                     and not r.get("korea_identity")
                     and not r.get("vietnam", {}).get("original_withheld")]
        self.assertTrue(with_text)
        for rec in with_text[:25]:
            html = self.page(rec["id"])
            self.assertNotIn("Source-use limits", html)
            self.assertNotIn("Source metadata — Singapore MINDEF", html)


class TestWeekShards(PreviewCase):
    """Every record reachable through ordinary links, JavaScript disabled."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.data = gp.load_corpus(TRACKED_DB)
        cls.weeks = cls.data["weeks"]
        cls.shards = sorted(cls.out.glob("week-*.html"))
        cls.shard_html = {p.name: p.read_text(encoding="utf-8")
                          for p in cls.shards}

    def test_every_record_appears_in_exactly_one_week(self):
        seen = [r["id"] for w in self.weeks for r in w["records"]]
        self.assertEqual(len(seen), len(set(seen)), "no id may be duplicated")
        self.assertEqual(sorted(seen),
                         sorted(r["id"] for r in self.data["corpus"]))

    def test_shard_counts_sum_to_the_snapshot(self):
        self.assertEqual(sum(w["count"] for w in self.weeks),
                         self.snapshot["expected_records"])

    def test_every_record_link_appears_across_the_shards(self):
        linked = set()
        for html in self.shard_html.values():
            linked.update(int(m) for m in
                          re.findall(r'href="record/(\d+)\.html"', html))
        self.assertEqual(linked, {r["id"] for r in self.data["corpus"]})

    def test_every_shard_link_resolves_to_a_generated_page(self):
        for name, html in self.shard_html.items():
            for rec_id in re.findall(r'href="record/(\d+)\.html"', html):
                target = self.out / "record" / ("%s.html" % rec_id)
                with self.subTest(shard=name, id=rec_id):
                    self.assertTrue(target.is_file())

    def test_every_record_is_reachable_without_javascript(self):
        """Index -> week shard -> record, all plain anchors."""
        index = self.page("corpus.html")
        shard_paths = set(re.findall(r'href="(week-[0-9-]+\.html)"', index))
        self.assertTrue(shard_paths)
        # Paginated continuations are reached from their own week's pages.
        reachable, frontier = set(shard_paths), list(shard_paths)
        while frontier:
            current = frontier.pop()
            html = self.shard_html[current]
            for nxt in re.findall(r'href="(week-[0-9-]+\.html)"', html):
                if nxt not in reachable:
                    reachable.add(nxt)
                    frontier.append(nxt)
        found = set()
        for name in reachable:
            found.update(int(m) for m in re.findall(
                r'href="record/(\d+)\.html"', self.shard_html[name]))
        self.assertEqual(found, {r["id"] for r in self.data["corpus"]})

    def test_no_javascript_is_required_by_the_shards(self):
        for name, html in self.shard_html.items():
            with self.subTest(shard=name):
                self.assertNotIn("<script", html)

    def test_no_facet_or_result_count_controls_yet(self):
        """Facets, live counts and the compact index are commit 5."""
        for name, html in self.shard_html.items():
            for token in ("<select", 'type="search"', "aria-live",
                          "facet", "corpus-index.json"):
                with self.subTest(shard=name, token=token):
                    self.assertNotIn(token, html)

    def test_no_inert_controls_are_rendered(self):
        index = self.page("corpus.html")
        for token in ("<button", "<select", "<input"):
            with self.subTest(token=token):
                self.assertNotIn(token, index)

    def test_weeks_are_newest_first_and_records_keep_corpus_order(self):
        # The table, not the week strip above it: the strip is a chart whose
        # axis runs oldest to newest, left to right (2026-09-27).
        index = self.page("corpus.html")
        table = index.split('<table class="corpus-weeks">', 1)[1]
        table = table.split("</table>", 1)[0]
        listed = re.findall(r'href="(week-\d{4}-\d{2}-\d{2}\.html)"', table)
        self.assertTrue(listed)
        self.assertEqual(listed, sorted(listed, reverse=True))
        for week in self.weeks:
            keys = [(r["published_date"], r["id"]) for r in week["records"]]
            with self.subTest(week=week["start"]):
                self.assertEqual(keys, sorted(keys, reverse=True))

    def test_each_shard_states_its_range_and_exact_count(self):
        for week in self.weeks:
            html = self.shard_html[week["path"]]
            with self.subTest(week=week["start"]):
                self.assertIn(week["start"], html)
                self.assertIn(week["end"], html)
                self.assertIn("{:,}".format(week["count"]), html)

    def test_entries_carry_source_language_and_processing_status(self):
        week = self.weeks[0]
        html = self.shard_html[week["path"]]
        sample = week["records"][0]
        assert_rendered(self, sample["source_name"], html)
        assert_rendered(self, sample["state_label"], html)
        self.assertIn(sample["language_tag"], html)
        assert_rendered(self, sample["institution"] or sample["source_name"], html)

    def test_date_boundaries_are_monday_to_sunday_and_correct(self):
        from datetime import date
        for week in self.weeks:
            y, m, d = (int(p) for p in week["start"].split("-"))
            with self.subTest(week=week["start"]):
                self.assertEqual(date(y, m, d).weekday(), 0)
                for rec in week["records"]:
                    self.assertGreaterEqual(rec["published_date"],
                                            week["start"])
                    self.assertLessEqual(rec["published_date"], week["end"])

    def test_only_governed_weeks_carry_an_annotation(self):
        """
        Exactly the governed weeks are annotated, and every other week is not.

        The expected set is derived by `governed_annotations()` from the
        corpus and the governed outage window — never copied back from the
        generator. The snapshot boundary is by definition the current first and
        last week, so it moves as the corpus grows; a frozen list of week
        starts here is a test that expires.
        """
        expected = governed_annotations(weeks_from_sql(TRACKED_DB))
        self.assertTrue(expected, "the policy annotates no week at all")

        annotated = {w["start"]: w["annotation"]
                     for w in self.weeks if w["annotation"]}
        self.assertEqual(annotated, expected)

        # The other half of "only": every week the policy does not name must
        # carry no annotation at all.
        for week in self.weeks:
            if week["start"] not in expected:
                with self.subTest(week=week["start"]):
                    self.assertIsNone(week["annotation"])
                    self.assertIsNone(week["annotation_note"])

    def test_the_annotation_reaches_the_rendered_shard(self):
        """The governed set is what a reader actually sees, not just what the
        loader computed."""
        expected = governed_annotations(weeks_from_sql(TRACKED_DB))
        for week in self.weeks:
            html = self.shard_html["week-%s.html" % week["start"]]
            with self.subTest(week=week["start"]):
                if week["start"] in expected:
                    self.assertIn(expected[week["start"]], html)
                else:
                    for label in ("Snapshot boundary",
                                  "Known collection interruption"):
                        self.assertNotIn(label, html)

    def test_the_governed_outage_window_has_not_drifted(self):
        """
        The expectation above hard-codes the outage window deliberately — it is
        governed data, not a moving fact. This is what keeps that copy honest:
        if the generator's window ever changes, the two disagree here rather
        than the expectation silently tracking whatever the code now says.
        """
        self.assertEqual(GOVERNED_OUTAGE_START, gp.OUTAGE_START)
        self.assertEqual(GOVERNED_OUTAGE_END, gp.OUTAGE_END)

    def test_outage_annotation_names_the_governed_dates(self):
        html = self.shard_html["week-2026-07-20.html"]
        self.assertIn("17–24 July 2026", html)
        self.assertIn("not evidence that nothing was published", html)

    def test_the_outage_note_states_what_the_window_holds(self):
        """
        Owner ruling 2026-09-27: the note reports the interruption and no
        longer calls every record from those dates absent. What the snapshot
        does hold from the window is derived here from the tracked database,
        desk by desk, and must appear on every page of every week carrying
        the note — the week of 20 July paginates, and its later page is the
        one that lists the records the sentence counts.
        """
        from scripts.reconcile_db import read_only
        with read_only(str(TRACKED_DB)) as con:
            rows = con.execute(
                "SELECT d.display_name, COUNT(*), MIN(a.published_date), "
                "       MAX(a.published_date), MIN(substr(a.scraped_at, 1, 10)) "
                "  FROM articles a JOIN sources s ON s.id = a.source_id "
                "  JOIN desks d ON d.desk_id = s.desk_id "
                " WHERE a.published_date BETWEEN ? AND ? "
                " GROUP BY d.display_name ORDER BY d.display_name",
                (GOVERNED_OUTAGE_START, GOVERNED_OUTAGE_END)).fetchall()
        expected = gp.outage_holdings_note(
            [{"desk": name, "count": n, "first": first, "last": last,
              "later": earliest > GOVERNED_OUTAGE_END}
             for name, n, first, last, earliest in rows])
        noted = [w for w in self.weeks
                 if w["annotation"] == "Known collection interruption"]
        self.assertTrue(noted)
        for week in noted:
            pages = [name for name in self.shard_html
                     if name == week["path"]
                     or name.startswith("week-%s-" % week["start"])]
            self.assertTrue(pages)
            for name in pages:
                with self.subTest(page=name):
                    flat = " ".join(self.shard_html[name].split())
                    self.assertIn("recorded collection interruption of "
                                  "17–24 July 2026", flat)
                    if expected:
                        self.assertIn(expected, flat)
                    else:
                        self.assertNotIn("Later collection added", flat)

    def test_no_week_calls_the_interruption_window_empty(self):
        for name, html in self.shard_html.items():
            with self.subTest(page=name):
                self.assertNotIn("Records for those dates are absent", html)

    def test_no_generic_partial_or_days_observed_language(self):
        pages = dict(self.shard_html)
        pages["corpus.html"] = self.page("corpus.html")
        banned = re.compile(r"\bpartial\b|days observed|/7 days|of 7 days",
                            re.I)
        for name, html in pages.items():
            with self.subTest(page=name):
                self.assertIsNone(banned.search(_authored_text(html, name)))

    def test_run_dates_are_never_presented_as_a_denominator(self):
        pages = dict(self.shard_html)
        pages["corpus.html"] = self.page("corpus.html")
        # "Page 2 of 7" is shard pagination, not a run-date ratio.
        ratio = re.compile(r"(?<!Page )(?<!\d)\d+\s*(?:/|of)\s*7\b")
        for name, html in pages.items():
            with self.subTest(page=name):
                self.assertIsNone(ratio.search(html),
                                  "run dates rendered as a ratio in %s" % name)
        # And each surface says what the figure is not.
        self.assertIn("not a coverage denominator", pages["corpus.html"])
        for name, html in self.shard_html.items():
            with self.subTest(shard=name):
                self.assertIn("not a measure of coverage", html)

    def test_no_permanence_language_about_missing_records(self):
        for name, html in self.shard_html.items():
            with self.subTest(shard=name):
                for word in ("permanently absent", "permanently lost",
                             "cannot be recovered", "irrecoverable"):
                    self.assertNotIn(word, html)

    def test_the_approved_caption_is_rendered_verbatim(self):
        index = re.sub(r"\s+", " ", self.page("corpus.html"))
        for fragment in (
                "Counts reflect stored records after de-duplication, not total "
                "institutional output, collection completeness, system uptime, "
                "or military activity.",
                "The accompanying run-day figure counts UTC calendar dates "
                "with at least one recorded pipeline run.",
                "it is operational context—not a coverage denominator."):
            with self.subTest(fragment=fragment[:40]):
                self.assertIn(fragment, index)

    def test_every_shard_is_within_the_page_budget(self):
        for name, html in self.shard_html.items():
            with self.subTest(shard=name):
                self.assertLessEqual(len(html.encode("utf-8")),
                                     gp.SHARD_BUDGET_BYTES)

    def test_an_over_budget_week_paginates_rather_than_truncating(self):
        paginated = [n for n in self.shard_html
                     if re.match(r"week-\d{4}-\d{2}-\d{2}-\d+\.html$", n)]
        self.assertTrue(paginated, "expected at least one week to paginate")
        for name in paginated:
            html = self.shard_html[name]
            with self.subTest(shard=name):
                self.assertIn("Page ", html)
                self.assertIn("Previous page", html)

    def test_css_is_external_and_never_inlined_into_a_shard(self):
        for name, html in self.shard_html.items():
            with self.subTest(shard=name):
                self.assertIn('<link rel="stylesheet"', html)
                self.assertNotIn("<style", html)

    def test_shards_have_one_h1_and_no_skipped_heading_levels(self):
        for name, html in self.shard_html.items():
            levels = [int(m) for m in re.findall(r"<h([1-6])[ >]", html)]
            with self.subTest(shard=name):
                self.assertEqual(html.count("<h1>"), 1)
                self.assertEqual(levels[0], 1)
                for previous, current in zip(levels, levels[1:]):
                    self.assertLessEqual(current - previous, 1)

    def test_the_existing_title_search_has_not_regressed(self):
        """The working archive stays primary until its replacement carries
        search too. Removing it here would be a silent regression."""
        html = self.page("archive.html")
        self.assertIn('id="f-q"', html)
        self.assertIn("Title or web address", html)
        # The replacement is complete, so the legacy duplicate detail
        # namespace is retired; `record/` is the single record surface.
        self.assertFalse((self.out / "article").exists())
        self.assertTrue((self.out / "record").is_dir())

    def test_the_new_corpus_path_is_exposed_for_review(self):
        self.assertIn('href="corpus.html"', self.page("archive.html"))


class TestDeskWeeks(unittest.TestCase):
    """
    A desk's week strip draws that desk's record, not the corpus's.

    Synthetic rows, so the case this guards against is present whatever the
    corpus holds: a desk that began collecting after the recorded outage and
    backfilled records dated inside it. The corpus annotates that week as a
    collection interruption. On the late desk's own strip the annotation would
    be false, because the desk was not collecting then, and its records for
    those dates exist.
    """

    def setUp(self):
        def rec(source, published, retrieved):
            return {"source_slug": source, "published_date": published,
                    "scraped_at": retrieved}
        self.corpus = [
            rec("early", "2026-05-05", "2026-05-06 01:00:00"),
            rec("early", "2026-07-14", "2026-07-15 01:00:00"),
            rec("early", "2026-07-26", "2026-07-26 01:00:00"),
            rec("late", "2026-07-21", "2026-08-19T23:01:44+00:00"),
            rec("late", "2026-07-23", "2026-08-19T23:01:44+00:00"),
            rec("late", "2026-08-12", "2026-08-19T23:01:44+00:00"),
        ]
        self.weeks = gp.corpus_weeks(self.corpus, [])
        self.desk_weeks = gp.desk_week_counts(
            self.corpus, self.weeks, {"early": "early-desk", "late": "late-desk"})

    def test_the_corpus_annotates_the_outage_week(self):
        annotated = {w["start"]: w["annotation"] for w in self.weeks}
        self.assertEqual(annotated["2026-07-20"], "Known collection interruption")

    def test_a_desk_collecting_before_the_outage_keeps_its_annotation(self):
        early = {w["start"]: w["annotation"] for w in self.desk_weeks["early-desk"]}
        self.assertEqual(early["2026-07-13"], "Known collection interruption")
        self.assertEqual(early["2026-07-20"], "Known collection interruption")

    def test_a_desk_that_began_later_is_not_marked_as_interrupted(self):
        late = self.desk_weeks["late-desk"]
        self.assertTrue(late)
        for w in late:
            with self.subTest(week=w["start"]):
                self.assertNotEqual(w["annotation"], "Known collection interruption")

    def test_a_desk_strip_begins_at_the_desks_first_record(self):
        late = self.desk_weeks["late-desk"]
        self.assertEqual(min(w["start"] for w in late), "2026-07-20")
        early = self.desk_weeks["early-desk"]
        self.assertEqual(min(w["start"] for w in early), "2026-05-04")

    def test_each_desks_bars_sum_to_that_desks_records(self):
        for desk, source in (("early-desk", "early"), ("late-desk", "late")):
            with self.subTest(desk=desk):
                self.assertEqual(
                    sum(w["count"] for w in self.desk_weeks[desk]),
                    sum(1 for r in self.corpus if r["source_slug"] == source))


class TestOutageHoldingsNote(unittest.TestCase):
    """
    The sentence a week page adds after the interruption note (owner ruling
    2026-09-27): what the snapshot holds from inside the window, by desk.
    Synthetic rows, so every branch is exercised whatever the corpus holds.
    """

    NAMES = {"a-desk": "A Desk", "b-desk": "B Desk"}
    DESK_OF = {"a1": "a-desk", "a2": "a-desk", "b1": "b-desk", "loose": None}

    @staticmethod
    def rec(source, published, retrieved="2026-08-19T23:01:44+00:00"):
        return {"source_slug": source, "published_date": published,
                "scraped_at": retrieved}

    def note(self, corpus):
        return gp.outage_holdings_note(
            gp.outage_holdings(corpus, self.DESK_OF, self.NAMES))

    def test_nothing_held_adds_nothing(self):
        self.assertIsNone(self.note([]))
        self.assertIsNone(self.note([self.rec("a1", "2026-07-16"),
                                     self.rec("a1", "2026-07-25")]))

    def test_one_record_is_singular(self):
        self.assertEqual(
            self.note([self.rec("a1", "2026-07-21")]),
            "Later collection added 1 A Desk record dated 21 July 2026 to "
            "this snapshot.")

    def test_two_desks_are_named_in_order_with_their_own_dates(self):
        self.assertEqual(
            self.note([self.rec("b1", "2026-07-18"),
                       self.rec("a2", "2026-07-23"),
                       self.rec("a1", "2026-07-21")]),
            "Later collection added 2 A Desk records dated 21–23 July 2026 "
            "and 1 B Desk record dated 18 July 2026 to this snapshot.")

    def test_later_is_said_only_when_every_record_came_after_the_window(self):
        note = self.note([self.rec("a1", "2026-07-21"),
                          self.rec("a1", "2026-07-22", "2026-07-22 14:00:00")])
        self.assertEqual(note, "This snapshot holds 2 A Desk records dated "
                               "21–22 July 2026.")
        self.assertIsNone(re.search(r"later", note, re.I))

    def test_a_record_with_no_declared_desk_is_never_attributed(self):
        self.assertIsNone(self.note([self.rec("loose", "2026-07-21")]))
        self.assertEqual(
            self.note([self.rec("loose", "2026-07-21"),
                       self.rec("b1", "2026-07-21")]),
            "Later collection added 1 B Desk record dated 21 July 2026 to "
            "this snapshot.")

    def test_the_interruption_note_no_longer_calls_the_window_empty(self):
        week = {"start": "2026-07-20", "end": "2026-07-26"}
        label, text = gp.week_annotation(week, "2026-05-04", "2026-09-21")
        self.assertEqual(label, "Known collection interruption")
        self.assertIn("17–24 July 2026", text)
        self.assertIn("not evidence that nothing was published", text)
        self.assertNotIn("absent from this snapshot", text)


# ── Tranche 2 remediation: record and archive semantics ──────────────────────

class TestRecordSemantics(PreviewCase):
    """Asserted across the WHOLE corpus, not the first record in each state."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.data = gp.load_corpus(TRACKED_DB)

    def record(self, rec_id: int) -> str:
        return (self.out / "record" / ("%d.html" % rec_id)).read_text(
            encoding="utf-8")

    def test_every_analyzed_record_matches_its_own_boolean(self):
        checked = 0
        for rec in self.data["corpus"]:
            if rec["state"] != "analyzed":
                continue
            html = self.record(rec["id"])
            checked += 1
            if rec["is_significant"]:
                self.assertIn("Model-flagged for closer review.", html,
                              "record %d" % rec["id"])
                self.assertNotIn("Not flagged for closer review.", html,
                                 "record %d" % rec["id"])
            else:
                self.assertIn("Not flagged for closer review.", html,
                              "record %d" % rec["id"])
                self.assertNotIn("Model-flagged", html,
                                 "record %d must not be labelled model-flagged"
                                 % rec["id"])
        self.assertEqual(checked, self.analyzed_count)

    def test_model_flagged_appears_only_when_the_flag_is_true(self):
        flagged = {r["id"] for r in self.data["corpus"] if r["is_significant"]}
        self.assertTrue(flagged)
        for rec in self.data["corpus"]:
            if "Model-flagged" in self.record(rec["id"]):
                self.assertIn(rec["id"], flagged, "record %d" % rec["id"])

    def test_no_machine_assessment_outside_the_analyzed_state(self):
        for rec in self.data["corpus"]:
            if rec["state"] == "analyzed":
                continue
            html = self.record(rec["id"])
            with self.subTest(id=rec["id"]):
                self.assertNotIn("Machine assessment", html)
                self.assertNotIn("Model-flagged", html)
                self.assertNotIn("flagged for closer review", html)

    def test_the_common_label_is_neutral_for_both_outcomes(self):
        for rec in self.data["corpus"][:400]:
            if rec["state"] != "analyzed":
                continue
            with self.subTest(id=rec["id"]):
                self.assertIn("Machine assessment", self.record(rec["id"]))

    def test_machine_assessment_stays_slate_blue_marked(self):
        rec = next(r for r in self.data["corpus"] if r["state"] == "analyzed")
        block = self.record(rec["id"]).split("Machine assessment", 1)[0]
        self.assertTrue(block.rstrip().endswith('evidence--model">'))

    def test_unscreened_and_unselected_records_carry_no_generated_analysis(self):
        """Title-only translations are permitted; unscreened records cannot have analysis."""
        offenders = [r["id"] for r in self.data["corpus"]
                     if r["state"] in ("not_selected", "awaiting_screening")
                     and r["summary_english"]]
        self.assertEqual(offenders, [],
                         "stored data contradicts the copy for %d record(s); "
                         "stop and report rather than forcing the wording"
                         % len(offenders))
        for rec in self.data["corpus"]:
            if rec["state"] not in ("not_selected", "awaiting_screening"):
                continue
            html = self.record(rec["id"])
            with self.subTest(id=rec["id"]):
                self.assertNotIn("Machine summary", html)
                # A title-only English translation is allowed even without
                # screening or analysis; it must be labeled as a title
                # translation, never confused with a generated summary.
                has_translated_title = (
                    bool(rec["title_english"] and rec["title_original"])
                    and (rec["desk_id"] != "china" or rec["language_tag"] != "en")
                )
                if has_translated_title:
                    self.assertIn("Machine translation", html)
                else:
                    self.assertNotIn("Machine translation", html)

    def test_the_four_state_definitions_use_american_english(self):
        british = re.compile(
            r"\b(analysed|labelled|summarised|judgement|behaviour|centre|"
            r"programme|defence)\b", re.I)
        for state in gp.PROCESSING_STATES:
            with self.subTest(state=state["code"]):
                self.assertIsNone(british.search(state["definition"]))
                self.assertIsNone(british.search(state["label"]))

    def test_the_corrected_state_definitions_are_in_force(self):
        by_code = {s["code"]: s["definition"] for s in gp.PROCESSING_STATES}
        self.assertEqual(
            by_code["awaiting_screening"],
            "Stored but not yet screened for machine relevance. No machine screening judgment "
            "has been made about this record.")
        self.assertEqual(
            by_code["analysis_incomplete"],
            "Passed relevance screening, but analysis did not complete. The "
            "original record remains stored; no completed analysis is "
            "claimed.")

    def test_re_queueable_never_reaches_a_reader(self):
        for path in sorted(self.out.rglob("*.html")):
            with self.subTest(page=str(path.relative_to(self.out))):
                self.assertNotIn("re-queueable",
                                 path.read_text(encoding="utf-8"))

    def test_stored_source_text_heading_is_qualified(self):
        for rec in self.data["corpus"]:
            html = self.record(rec["id"])
            with self.subTest(id=rec["id"]):
                if rec.get("korea_identity"):
                    self.assertIn('<h2 id="record-text">Korean original</h2>', html)
                    self.assertIn('href="../korea-originals/%s.html"' % rec["korea_news_id"], html)
                    self.assertIn("KOGL Type 1 text-use notice", html)
                elif rec["source_slug"] == MINDEF_SOURCE_SLUG:
                    # Intended rights boundary: no stored text is shown at all.
                    # The exhaustive MINDEF contract is TestMindefRecordPages.
                    self.assertIn('<h2 id="record-text">Source text</h2>', html)
                    self.assertNotIn("Stored source text", html)
                elif rec.get("vietnam", {}).get("original_withheld"):
                    self.assertIn('<h2 id="record-text">Source text</h2>', html)
                    self.assertIn("is not reproduced here", re.sub(r"\s+", " ", html))
                    self.assertNotIn('class="original-text"', html)
                    self.assertNotIn("Original text is unavailable", html)
                    self.assertIsNone(rec["text_original"])
                elif rec.get("china_text_withheld"):
                    # core.china_public_projection: a held body, not an
                    # empty capture. The contract is test_china_public_projection.
                    self.assertIn('<h2 id="record-text">Source text</h2>', html)
                    self.assertIn("data-china-text-withheld", html)
                    self.assertNotIn('class="original-text"', html)
                    self.assertNotIn("Original text is unavailable", html)
                    self.assertNotIn("Stored source text", html)
                    self.assertIsNone(rec["text_original"])
                else:
                    self.assertIn('<h2 id="record-text">Stored source text</h2>', html)
                self.assertNotIn("<h2>Original text</h2>", html)

    def captured_records(self):
        return [r for r in self.data["corpus"]
                if not r.get("korea_identity")
                and r["source_slug"] != MINDEF_SOURCE_SLUG
                and not r.get("vietnam", {}).get("original_withheld")
                and not r.get("china_text_withheld")]

    def test_the_extraction_caveat_renders_on_every_record(self):
        caveat = ("Text captured from the source page. Extraction may omit "
                  "material\nor include unrelated page elements; consult the "
                  "original URL when exact wording\nor completeness matters.")
        flat = re.sub(r"\s+", " ", caveat)
        for rec in self.captured_records():
            page = re.sub(r"\s+", " ", self.record(rec["id"]))
            with self.subTest(id=rec["id"]):
                self.assertIn(flat, page)

    def test_the_caveat_renders_for_empty_and_noisy_captures_alike(self):
        empty = next(r for r in self.captured_records() if not r["has_text"])
        html = self.record(empty["id"])
        self.assertIn("Extraction may omit material", re.sub(r"\s+", " ", html))
        self.assertIn("Original text is unavailable in this stored record.",
                      html)

    def test_no_capture_is_called_verbatim_complete_or_permanent(self):
        """The approved caveat itself says "completeness"; that is the
        opposite of a completeness claim, so it is removed before scanning,
        and the remaining check is whole-word."""
        caveat = re.compile(
            r'<p class="meta">Text captured from the source page.*?</p>', re.S)
        stored = re.compile(r'<div class="original-text".*?</div>', re.S)
        claim = re.compile(
            r"\b(verbatim|complete|completely|archival|corrected|permanent|"
            r"permanently)\b", re.I)
        for rec in self.captured_records():
            section = self.record(rec["id"]).split(
                '<h2 id="record-text">Stored source text</h2>', 1)[1].split("<h2", 1)[0]
            with self.subTest(id=rec["id"]):
                self.assertIsNotNone(caveat.search(section))
                # The stored capture has to be FOUND before it can be excluded.
                # A markup change that stopped this matching would not fail
                # here — it would quietly start reading the source article's
                # own words as the publication's claims about it, which is how
                # two records carrying a spokesperson saying "permanently
                # settle the vessel" once read as a permanence claim.
                if rec.get("has_text"):
                    self.assertIsNotNone(
                        stored.search(section),
                        "the stored capture is no longer identifiable by "
                        'class="original-text"; the evidence guard below is '
                        "scanning source text as though it were authored")
                # A source article that happens to use the word "complete" is
                # not the publication claiming the capture is complete.
                authored = stored.sub(" ", caveat.sub(" ", section))
                self.assertIsNone(claim.search(authored))

    def test_retained_stored_text_is_preserved_byte_for_byte(self):
        """Text fidelity stays mandatory even after noisy record 2579 retired.

        Select the longest multilined source held in the active corpus. Do not
        recreate the removed original merely to satisfy a former fixture.
        """
        self.assertNotIn(2579, {r["id"] for r in self.data["corpus"]})
        # After the source cull the surviving captures are single-line.
        # Requiring a multiline source would invent a non-existent specimen.
        # Exact text preservation is still tested on the LONGEST real body.
        candidates = [r for r in self.data["corpus"]
                      if r.get("text_original")]
        self.assertTrue(candidates, "retained source corpus has no source text")
        rec = max(candidates, key=lambda r: len(r["text_original"]))
        html = self.record(rec["id"])
        for para in [p.strip() for p in rec["text_original"].split("\n")
                     if p.strip()]:
            with self.subTest(para=para[:40]):
                self.assertIn(markupsafe.escape(para), markupsafe.Markup(html))

    def test_the_caveat_is_not_a_boxed_callout(self):
        rec = next(r for r in self.captured_records() if r["state"] == "analyzed")
        section = self.record(rec["id"]).split(
            '<h2 id="record-text">Stored source text</h2>', 1)[1].split("<h2", 1)[0]
        self.assertNotIn("callout", section)
        self.assertIn('<p class="meta">Text captured from the source page.',
                      section)


class TestTransitionalArchiveIsTruthful(PreviewCase):

    def test_the_archive_describes_the_whole_snapshot_truthfully(self):
        """The transitional 60-record sample is gone. The archive now covers
        the complete snapshot, so the completeness claim is true."""
        html = self.page("archive.html")
        lede = re.sub(r"\s+", " ", html.split('class="lede"', 1)[1]
                      .split("</p>", 1)[0])
        self.assertIn("records of official publications. Some include the source text; others only describe the publication.", lede)
        self.assertIn("{:,}".format(self.corpus_size), lede)
        self.assertNotIn("recent sample", html)
        self.assertNotIn("the list is complete", html)

    def test_the_archive_does_not_claim_completeness_anywhere(self):
        html = re.sub(r"\s+", " ", self.page("archive.html"))
        for claim in ("list is complete", "complete and readable",
                      "every record below", "all records"):
            with self.subTest(claim=claim):
                self.assertNotIn(claim, html)

    def test_completeness_is_backed_by_a_reachable_complete_path(self):
        html = re.sub(r"\s+", " ", self.page("archive.html"))
        self.assertIn("Every record ({:,})".format(self.corpus_size), html)
        self.assertIn("Search all {:,} records".format(self.corpus_size), html)
        self.assertIn("Every record is also reachable by publication week",
                      html)

    def test_the_working_title_search_is_still_present_and_not_inert(self):
        html = self.page("archive.html")
        self.assertIn('id="f-q"', html)
        self.assertIn("Title or web address", html)
        self.assertIn("<script", html)


# ── Tranche 2 remediation: shard limits and mobile corpus tables ─────────────

class TestShardRecordLimit(PreviewCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.data = gp.load_corpus(TRACKED_DB)
        cls.shards = {p.name: p.read_text(encoding="utf-8")
                      for p in sorted(cls.out.glob("week-*.html"))}

    def test_no_shard_page_exceeds_the_record_ceiling(self):
        self.assertEqual(gp.SHARD_MAX_RECORDS, 50)
        # `<li class="record-row">` since 2026-09-27 (the one row macro in
        # `_records.html`); counted as > 0 too, so a markup change cannot turn
        # this ceiling into a check that passes on nothing.
        for name, html in self.shards.items():
            with self.subTest(shard=name):
                rows = html.count('<li class="record-row">')
                self.assertGreater(rows, 0)
                self.assertLessEqual(rows, gp.SHARD_MAX_RECORDS)

    def test_no_shard_page_exceeds_the_byte_budget(self):
        for name, html in self.shards.items():
            with self.subTest(shard=name):
                self.assertLessEqual(len(html.encode("utf-8")),
                                     gp.SHARD_BUDGET_BYTES)

    def test_every_id_appears_exactly_once_across_the_paginated_set(self):
        seen = []
        for html in self.shards.values():
            seen += [int(m) for m in
                     re.findall(r'href="record/(\d+)\.html"', html)]
        self.assertEqual(len(seen), len(set(seen)), "no id may be duplicated")
        self.assertEqual(sorted(seen),
                         sorted(r["id"] for r in self.data["corpus"]))

    def test_page_one_keeps_the_plain_week_path(self):
        for week in self.data["weeks"]:
            with self.subTest(week=week["start"]):
                self.assertIn(week["path"], self.shards)
                self.assertIn(week["path"], self.page("corpus.html"))

    def test_later_pages_use_the_numbered_form(self):
        numbered = [n for n in self.shards
                    if re.match(r"week-\d{4}-\d{2}-\d{2}-\d+\.html$", n)]
        self.assertTrue(numbered)
        for name in numbered:
            self.assertRegex(name, r"week-\d{4}-\d{2}-\d{2}-[2-9]\d*\.html$")

    def test_pagers_appear_at_both_top_and_bottom(self):
        for name, html in self.shards.items():
            if "Page " not in html:
                continue
            with self.subTest(shard=name):
                self.assertEqual(html.count('aria-label="Pages within this '
                                            'week"'), 2)
                body = html.split("<h2>Records</h2>", 1)
                self.assertIn("Page ", body[0])
                self.assertIn("Page ", body[1])

    def test_every_pager_link_resolves(self):
        for name, html in self.shards.items():
            for href in re.findall(r'href="(week-[0-9a-z-]+\.html)"', html):
                with self.subTest(shard=name, href=href):
                    self.assertTrue((self.out / href).is_file())

    def test_page_x_of_n_is_stated(self):
        paginated = [h for h in self.shards.values() if "Page " in h]
        self.assertTrue(paginated)
        for html in paginated:
            self.assertRegex(html, r"Page \d+ of \d+")

    def test_run_date_context_is_stated_once_per_page_as_week_context(self):
        for name, html in self.shards.items():
            with self.subTest(shard=name):
                self.assertEqual(html.count("recorded run date"), 1)
                self.assertIn("overlap this week", html)
                self.assertIn("not a measure of coverage", html)

    def test_governed_annotations_may_repeat_across_a_weeks_pages(self):
        outage = [n for n in self.shards if n.startswith("week-2026-07-20")]
        self.assertTrue(outage)
        for name in outage:
            with self.subTest(shard=name):
                self.assertIn("Known collection interruption", self.shards[name])

    def test_every_record_remains_reachable_without_javascript(self):
        index = self.page("corpus.html")
        reachable = set(re.findall(r'href="(week-[0-9a-z-]+\.html)"', index))
        frontier = list(reachable)
        while frontier:
            html = self.shards[frontier.pop()]
            for nxt in re.findall(r'href="(week-[0-9a-z-]+\.html)"', html):
                if nxt not in reachable:
                    reachable.add(nxt)
                    frontier.append(nxt)
        found = set()
        for name in reachable:
            found.update(int(m) for m in
                         re.findall(r'href="record/(\d+)\.html"',
                                    self.shards[name]))
        self.assertEqual(found, {r["id"] for r in self.data["corpus"]})
        for html in self.shards.values():
            self.assertNotIn("<script", html)


class TestCorpusIndexMobileTables(PreviewCase):

    def test_only_the_two_corpus_tables_carry_the_new_classes(self):
        index = self.page("corpus.html")
        self.assertIn('<table class="corpus-states">', index)
        self.assertIn('<table class="corpus-weeks">', index)
        for other in ("record/1.html", "coverage.html", "sources.html"):
            path = self.out / other
            if path.exists():
                html = path.read_text(encoding="utf-8")
                with self.subTest(page=other):
                    self.assertNotIn("corpus-states", html)
                    self.assertNotIn("corpus-weeks", html)

    def test_table_semantics_and_scope_survive(self):
        index = self.page("corpus.html")
        for cls in ("corpus-states", "corpus-weeks"):
            table = index.split('class="%s"' % cls, 1)[1].split("</table>", 1)[0]
            with self.subTest(table=cls):
                self.assertIn("<caption>", table)
                self.assertIn('<th scope="col">', table)
                self.assertIn('<th scope="row">', table)

    def test_captions_are_not_collapsed_at_any_width(self):
        css = self.css_for()
        block = css.split("Corpus index tables at narrow widths", 1)[1]
        block = block.split("/* Volume by publication week", 1)[0]
        self.assertNotIn("caption", block,
                         "the corpus rules must not touch captions")

    def test_headers_stay_in_the_accessibility_tree(self):
        """Off-screen, not display:none — scope relationships must survive."""
        css = self.css_for()
        block = css.split("Corpus index tables at narrow widths", 1)[1]
        block = block.split("/* Volume by publication week", 1)[0]
        self.assertIn("position: absolute; left: -9999px", block)
        self.assertNotIn("thead { display: none", block)

    def test_no_pseudo_label_duplicates_the_column_header(self):
        css = self.css_for()
        block = css.split("Corpus index tables at narrow widths", 1)[1]
        block = block.split("/* Volume by publication week", 1)[0]
        # The block's own header comment discusses ::before, and the split
        # consumed its opening `/*`. Start after that comment closes, then
        # strip any remaining comments, so only declarations are scanned.
        block = block.split("*/", 1)[1]
        block = re.sub(r"/\*.*?\*/", " ", block, flags=re.S)
        self.assertNotIn("::before", block)
        self.assertNotIn("attr(data-label)", block)

    def test_unit_words_are_markup_hidden_on_wide_viewports(self):
        index = self.page("corpus.html")
        self.assertIn('<span class="c-unit"> records</span>', index)
        self.assertIn('<span class="c-unit"> recorded run dates (UTC)</span>',
                      index)
        css = self.css_for()
        self.assertIn(".c-unit { display: none; }", css)

    def test_week_ranges_never_break_mid_date(self):
        index = self.page("corpus.html")
        self.assertIn(".c-range", self.css_for())
        self.assertIn('<span class="c-range">', index)
        css = self.css_for()
        rule = css.split(".c-range {", 1)[1].split("}", 1)[0]
        self.assertIn("white-space: nowrap", rule)

    def test_no_raw_enum_reaches_the_corpus_index(self):
        index = self.page("corpus.html")
        raw = [s["code"] for s in gp.PROCESSING_STATES if "_" in s["code"]]
        self.assertTrue(raw)
        for code in raw:
            with self.subTest(code=code):
                self.assertNotIn(code, index)

    def test_tabular_figures_are_kept(self):
        css = self.css_for()
        block = css.split("Corpus index tables at narrow widths", 1)[1]
        block = block.split("/* Volume by publication week", 1)[0]
        self.assertIn("tabular-nums lining-nums", block)

    def test_desktop_layout_is_not_altered_by_the_new_rules(self):
        """Every new rule lives inside the ≤640px query, so 768px and up are
        untouched; only `.c-unit`/`.c-range` apply globally, and they hide
        text and prevent a date break respectively."""
        css = self.css_for()
        block = css.split("Corpus index tables at narrow widths", 1)[1]
        block = block.split("/* Volume by publication week", 1)[0]
        outside = block.split("@media (max-width: 640px) {", 1)
        before, after = outside[0], outside[1].rsplit("}", 1)[-1]
        self.assertNotIn("corpus-states", before + after)
        self.assertNotIn("corpus-weeks", before + after)


# ── STOP 3: compact query index and the global browser ───────────────────────

class TestCompactQueryIndex(PreviewCase):

    #: The three reader-facing pages that describe the corpus itself, and so
    #: the ones where a provenance value would most plausibly be printed.
    #: `corpus.html` and `about.html` already carry the snapshot label; the
    #: methodology page is where a reader is told how the corpus is bounded.
    PROVENANCE_PAGES = ("corpus.html", "about.html", "methodology.html")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.data = gp.load_corpus(TRACKED_DB)
        cls.raw = (cls.out / "corpus-index.json").read_bytes()
        cls.index = json.loads(cls.raw.decode("utf-8"))

    def _governed_digests(self):
        """
        The two digests a build can ever be handed, as (source, digest) pairs.

        `main` passes `DECLARED_SNAPSHOT` by default and `snapshot_from_corpus`
        under `--snapshot-from-corpus`. Checking only the one this build was
        given would leave the other free to leak.
        """
        return sorted({
            "build": self.snapshot["logical_sha256"],
            "declared": gp.DECLARED_SNAPSHOT["logical_sha256"],
        }.items())

    def test_the_index_is_external_and_never_inlined(self):
        for path in sorted(self.out.rglob("*.html")):
            html = path.read_text(encoding="utf-8")
            with self.subTest(page=str(path.relative_to(self.out))):
                self.assertNotIn('"records":[[', html)
                self.assertNotIn("corpus-index.json\"><", html)
        self.assertIn('src="browse.js"', self.page("archive.html"))

    def test_the_index_holds_all_and_only_the_stored_ids(self):
        ids = [row[0] for row in self.index["records"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(sorted(ids),
                         sorted(r["id"] for r in self.data["corpus"]))
        self.assertEqual(len(ids), self.snapshot["expected_records"])

    def test_historical_gaps_and_4400_retired_ids_remain_absent(self):
        ids = {row[0] for row in self.index["records"]}
        missing = set(range(1, max(ids) + 1)) - ids
        # Before the October 2026 China cutover there were six natural
        # missing identifiers. That cutover tombstoned precisely 4,400
        # former article IDs; none may be reused or rehosted. Newer
        # AUTOINCREMENT/failed-write gaps need not equal the historic six.
        from scripts.reconcile_db import read_only
        with read_only(TRACKED_DB) as con:
            retired = {
                row[0] for row in con.execute(
                    "SELECT original_article_id FROM retired_article_urls"
                )
            }
        self.assertEqual(len(retired), 4400)
        self.assertTrue(retired <= missing,
                        "a tombstoned ID is being advertised as an active record")
        historic_missing = {ident for ident in missing - retired
                            if ident <= max(retired)}
        self.assertEqual(len(historic_missing), 6,
                         "pre-cutover non-retirement gaps changed unexpectedly")
        self.assertFalse(ids & retired)
        for ident in retired:
            self.assertFalse((self.out / "record" / ("%d.html" % ident)).exists(),
                             "retired source HTML was regenerated")

    def test_snapshot_date_and_count_match_the_declaration(self):
        self.assertEqual(self.index["snapshot"]["date"],
                         self.snapshot["date"])
        self.assertEqual(self.index["snapshot"]["records"],
                         self.snapshot["expected_records"])

    def test_the_internal_fingerprint_is_never_exposed(self):
        blob = self.raw.decode("utf-8")
        self.assertNotIn(self.snapshot["logical_sha256"], blob)
        self.assertNotIn(gp.DECLARED_SNAPSHOT["logical_sha256"], blob)
        # Not a bare "logical" search: stored titles legitimately contain
        # words like "technological". The digest and its key are what must
        # never ship.
        self.assertNotIn("logical_sha256", blob)
        self.assertNotIn("fingerprint", blob)
        # Every generated artifact, against BOTH governed digests rather than
        # only the one this build was handed: `main` passes DECLARED_SNAPSHOT
        # by default and the corpus-derived snapshot under
        # `--snapshot-from-corpus`, so a build could carry either and a leak of
        # either would ship. The key name is checked too — naming the field is
        # enough to present it as an identifier, whatever value follows it.
        #
        # The word "fingerprint" is deliberately NOT checked here, only in the
        # index blob above: `record.html` labels the per-record `content_hash`
        # a "Content fingerprint", which is a different value and legitimately
        # public.
        for path in sorted(self.out.rglob("*")):
            if path.is_file() and path.suffix in (".html", ".js"):
                artifact = str(path.relative_to(self.out))
                text = path.read_text(encoding="utf-8")
                for source, digest in self._governed_digests():
                    with self.subTest(f=artifact, snapshot=source):
                        self.assertNotIn(digest, text)
                with self.subTest(f=artifact, key="logical_sha256"):
                    self.assertNotIn("logical_sha256", text)

    def test_the_fingerprint_is_not_presented_as_a_public_identifier(self):
        """
        The digest is release bookkeeping, not a citable corpus identifier.

        A reader cites the snapshot by date and record count — that is what
        `snapshot_label` prints. The logical digest exists so `assert_snapshot`
        can refuse a mislabelled release; printing it anywhere a reader looks
        would invite them to quote it as the corpus's name.

        Until 2026-09-04 this claim was tested against `REPO_ROOT / "preview"`,
        a gitignored local build. That directory is absent in CI and in every
        fresh clone, so the loop body never ran there — which hid the fact that
        it referenced `self.snapshot` on a plain `TestCase` that never defines
        it, and raised `AttributeError` on any checkout that had built one. It
        now reads the temporary build `PreviewCase` makes, so it runs wherever
        the suite runs, and asserts against a build whose snapshot is known.
        """
        for name in self.PROVENANCE_PAGES:
            html = self.page(name)
            for source, digest in self._governed_digests():
                with self.subTest(page=name, snapshot=source):
                    self.assertNotIn(digest, html)
            # Naming the field is enough to present it as an identifier.
            with self.subTest(page=name, key="logical_sha256"):
                self.assertNotIn("logical_sha256", html)

    def test_prohibited_fields_are_absent(self):
        blob = self.raw.decode("utf-8")
        for field in gp.INDEX_FORBIDDEN_FIELDS:
            with self.subTest(field=field):
                self.assertNotIn('"%s"' % field, blob)
        sample = next(r for r in self.data["corpus"]
                      if r["state"] == "analyzed" and r["has_text"])
        for value in (sample["summary_english"], sample["url"],
                      sample["content_hash"], sample["scraped_at"]):
            with self.subTest(value=str(value)[:30]):
                self.assertNotIn(value, blob)
        self.assertNotIn(sample["text_original"][:60], blob)

    def test_every_index_row_carries_exact_titles_and_six_fields(self):
        """Corpus-wide, not sampled: 3,250 rows, every one checked."""
        by_id = {r["id"]: r for r in self.data["corpus"]}
        self.assertEqual(len(self.index["records"]), self.corpus_size)
        for row in self.index["records"]:
            rec = by_id[row[0]]
            self.assertEqual(len(row), 6, "record %d" % row[0])
            self.assertEqual(row[4], rec["title_english"] or "",
                             "record %d" % row[0])
            self.assertEqual(row[5], rec["title_original"] or "",
                             "record %d" % row[0])

    def test_the_index_declares_the_expected_field_schema(self):
        self.assertEqual(self.index["fields"],
                         ["id", "date", "source", "state", "title_en",
                          "title_orig"])

    def test_institution_and_language_are_not_duplicated_per_record(self):
        """They are source attributes; a record stores one source index."""
        for source in self.index["sources"]:
            self.assertIn("institution", source)
            self.assertIn("language", source)
        for row in self.index["records"][:50]:
            self.assertIsInstance(row[2], int)

    def test_every_facet_option_has_backing_records_matching_sql(self):
        expected = {
            "sources": Counter(r["source_slug"] for r in self.data["corpus"]),
            "institutions": Counter(r["institution_id"]
                                    for r in self.data["corpus"]),
            "languages": Counter(r["language_tag"]
                                 for r in self.data["corpus"]),
            "states": Counter(r["state"] for r in self.data["corpus"]),
        }
        for key, counts in expected.items():
            offered = {e["code"]: e["count"] for e in self.index[key]}
            with self.subTest(facet=key):
                if key == "states":
                    # State indices are stable: even the currently empty
                    # analysis_incomplete state must occupy its real index.
                    # An empty state is accurately displayed as 0.
                    self.assertEqual(
                        offered, {code: counts.get(code, 0)
                                  for code in gp.STATE_ORDER})
                    for code, n in offered.items():
                        self.assertGreaterEqual(n, 0)
                else:
                    self.assertEqual(offered, dict(counts))
                    for code, n in offered.items():
                        self.assertGreater(n, 0)

    def test_only_sources_holding_records_reach_the_source_facet(self):
        """
        Was `test_xinhua_is_absent_from_the_source_facet`. Xinhua was the
        example of a configured-but-empty source until it started collecting
        on 2026-09-17; the property the test protects is the general one, and
        naming the example in the test name is what made a working collector
        look like a regression.
        """
        codes = {s["code"] for s in self.index["sources"]}
        with_records = {r["source_slug"] for r in self.data["corpus"]
                        if r.get("source_slug")}
        self.assertTrue(codes <= with_records,
                        "query index offers empty sources: %s"
                        % sorted(codes - with_records))

    def test_source_and_institution_overlap_is_represented(self):
        by_inst = defaultdict(set)
        for source in self.index["sources"]:
            by_inst[source["institution"]].add(source["code"])
        shared = [v for v in by_inst.values() if len(v) > 1]
        self.assertTrue(shared, "one institution must span two sources")
        inst = self.index["institutions"][0]
        member_total = sum(s["count"] for s in self.index["sources"]
                           if s["institution"] == 0)
        self.assertEqual(inst["count"], member_total)

    def test_language_is_resolved_through_the_source(self):
        for source in self.index["sources"]:
            lang = self.index["languages"][source["language"]]
            slug = source["code"]
            stored = {r["language_tag"] for r in self.data["corpus"]
                      if r["source_slug"] == slug}
            with self.subTest(source=slug):
                self.assertEqual(stored, {lang["code"]})

    def test_processing_states_stay_exhaustive_and_disjoint(self):
        codes = [s["code"] for s in self.index["states"]]
        self.assertEqual(set(codes), set(gp.STATE_ORDER))
        self.assertEqual(sum(s["count"] for s in self.index["states"]),
                         self.snapshot["expected_records"])
        for row in self.index["records"]:
            self.assertIsInstance(row[3], int)

    def test_no_raw_enum_or_model_flag_facet_reaches_the_page(self):
        # Scoped to the filter UI: record titles may legitimately contain
        # words such as "Routine"; the invariant is that raw enum/model-flag
        # values are not offered as filter controls.
        html = self.page("archive.html")
        match = re.search(r'<form id="controls".*?</form>', html, re.S)
        self.assertIsNotNone(match, "Records filter form not found")
        controls = match.group(0)
        for control in ("f-desk", "f-source", "f-status", "f-institution",
                        "f-language", "chips"):
            with self.subTest(control=control):
                self.assertIn(control, controls)
        for token in ("is_significant", "model-flag", "Model-flagged",
                      "Significant", "Routine", "model_flagged"):
            with self.subTest(token=token):
                self.assertNotIn(token, controls)
        blob = self.raw.decode("utf-8")
        self.assertNotIn("is_significant", blob)

    def test_the_index_is_byte_deterministic(self):
        tmp = Path(tempfile.mkdtemp(prefix="index-determinism-"))
        snap = snapshot_of(TRACKED_DB)
        try:
            gp.build(tmp / "a", "Test Title", TRACKED_DB, snapshot=snap)
            gp.build(tmp / "b", "Test Title", TRACKED_DB, snapshot=snap)
            self.assertEqual((tmp / "a" / "corpus-index.json").read_bytes(),
                             (tmp / "b" / "corpus-index.json").read_bytes())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_the_index_is_materially_smaller_than_production_inline(self):
        # Baseline (c0b57f38d4): production's inline archive was 1,766,953
        # bytes for 3,250 records. Both grow with the corpus, so hold the
        # index under half of that per record rather than under a fixed size.
        records = len(self.index["records"])
        self.assertGreater(records, 0)
        self.assertLess(len(self.raw), (1_766_953 // 2) * records // 3_250)

    def test_the_index_is_emitted_only_after_the_snapshot_assertions(self):
        source = (REPO_ROOT / "site" / "preview"
                  / "generate_preview.py").read_text(encoding="utf-8")
        body = source.split("def build(", 1)[1]
        self.assertLess(body.index("assert_snapshot("),
                        body.index("corpus_index("))


class TestCorpusBrowserMarkup(PreviewCase):

    def test_controls_are_inert_without_javascript(self):
        html = self.page("archive.html")
        browse = html.split('id="browse"', 1)[1].split(">", 1)[0]
        self.assertIn("hidden", browse)
        controls = html.split('id="controls"', 1)[1].split(">", 1)[0]
        self.assertIn("hidden", controls)

    def test_a_visible_no_javascript_path_reaches_the_corpus(self):
        html = self.page("archive.html")
        block = html.split('id="nojs-path"', 1)[1].split("</p>", 1)[0]
        self.assertNotIn("hidden", block.split(">", 1)[0])
        self.assertIn('href="corpus.html"', block)
        self.assertIn("No JavaScript required", block)

    def test_the_index_error_state_is_distinct_from_zero_results(self):
        html = self.page("archive.html")
        error = html.split('id="index-error"', 1)[1].split("</p>", 1)[0]
        self.assertIn("could not be loaded or did not match this snapshot",
                      error)
        self.assertIn("remain accessible through the week-by-week browse",
                      re.sub(r"\s+", " ", error))
        empty = html.split('id="no-results"', 1)[1].split("</p>", 1)[0]
        self.assertIn("No records match.", empty)
        self.assertNotIn("could not be loaded", empty)

    def test_language_codes_render_as_editorial_labels(self):
        expected = {"zh-Hans": "Simplified Chinese", "en": "English",
                    "ko": "Korean", "vi": "Vietnamese"}
        self.assertEqual(gp.LANGUAGE_LABELS, expected)
        index = json.loads((self.out / "corpus-index.json").read_text(
            encoding="utf-8"))
        offered = {e["code"]: e["label"] for e in index["languages"]}
        held = {r["language_tag"] for r in gp.load_corpus(TRACKED_DB)["corpus"]}
        self.assertEqual(offered, {tag: expected[tag] for tag in held})

    def test_every_stored_language_tag_is_mapped(self):
        corpus = gp.load_corpus(TRACKED_DB)["corpus"]
        for tag in {r["language_tag"] for r in corpus}:
            with self.subTest(tag=tag):
                self.assertIn(tag, gp.LANGUAGE_LABELS)
                self.assertNotEqual(gp.language_label(tag), tag)

    def test_an_unmapped_tag_falls_back_rather_than_guessing(self):
        self.assertEqual(gp.language_label("ru-RU"), "ru-RU")

    def test_result_cards_use_the_label_not_the_raw_tag(self):
        # The renderer now resolves reader labels once. Browser parity below
        # still checks the exact words, links, language attributes and classes.
        payload = json.loads((self.out / "archive-research-index.json").read_text())
        compact = json.loads((self.out / "corpus-index.json").read_text())
        for row in compact["records"]:
            source = compact["sources"][row[2]]
            lang = compact["languages"][source["language"]]
            display = payload["display"]["record:" + str(row[0])]
            self.assertIn(lang["label"], display["via"])
            self.assertEqual(display["lang"], lang["code"])
            self.assertNotIn(lang["code"], display["via"].split(" · "))

    def test_no_raw_language_or_state_code_in_archive_authored_ui(self):
        html = self.page("archive.html")
        # Filter links may carry state codes in URLs; the authored text must
        # still use reader-facing labels rather than exposing those codes.
        body = re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.S)
        body = re.sub(r"<[^>]+>", "", body)
        for code in ("zh-Hans", "en-US"):
            with self.subTest(code=code):
                self.assertNotIn(code, body)
        for state in gp.STATE_ORDER:
            if "_" in state:
                with self.subTest(state=state):
                    self.assertNotIn(state, body)

    def test_processing_chart_names_scope_and_reaches_underlying_records(self):
        html = self.page("archive.html")
        figure = html.split('<figure class="processing-plate"', 1)[1]
        figure = figure.split('</figure>', 1)[0]
        self.assertIn(self.snapshot["date"], figure)
        self.assertIn("stored, deduplicated records", figure)
        self.assertIn("not institutional output, complete coverage", figure)
        self.assertIn('href="corpus-guide.html#states"', figure)
        self.assertIn('href="corpus.html"', figure)
        for state in gp.load_corpus(TRACKED_DB)["state_counts"]:
            with self.subTest(state=state["code"]):
                self.assertIn(state["label"], figure)
                self.assertEqual(
                    f'archive.html?status={state["code"]}&amp;scope=all#results-heading' in figure,
                    state["count"] > 0)

    def test_the_language_control_names_its_provenance(self):
        html = re.sub(r"\s+", " ", self.page("archive.html"))
        self.assertIn("Original language (source attribute)", html)
        self.assertIn("Original language is an attribute of the source, not "
                      "something asserted independently for each record", html)

    def test_the_date_filters_name_the_stated_source_date(self):
        html = self.page("archive.html")
        self.assertIn("Publication date from", html)
        self.assertIn("Publication date through", html)

    def test_the_volume_section_is_reachable_from_the_top(self):
        html = self.page("archive.html")
        self.assertIn('<a href="#volume-heading">', html)
        self.assertIn("View records by publication week", html)
        self.assertIn('id="volume-heading"', html)

    def test_the_earlier_page_anchors_still_land_on_the_same_links(self):
        # Links into the page before the redesign may carry these fragments.
        html = self.page("archive.html")
        for anchor in ("guide-link", "volume-jump"):
            with self.subTest(anchor=anchor):
                self.assertEqual(html.count('id="%s"' % anchor), 1)
        guide = html.split('id="guide-link"', 1)[1].split("</p>", 1)[0]
        self.assertIn('href="corpus-guide.html"', guide)
        jump = html.split('id="volume-jump"', 1)[1].split("</span>", 1)[0]
        self.assertIn('href="#volume-heading"', jump)

    def test_the_volume_section_offers_a_route_back(self):
        html = self.page("archive.html")
        self.assertIn('<a href="#results-heading">', html)
        self.assertIn("Back to record search", html)
        self.assertIn('id="results-heading"', html)

    def test_both_fragment_targets_resolve(self):
        html = self.page("archive.html")
        for target in re.findall(r'href="#([a-z-]+)"', html):
            with self.subTest(target=target):
                self.assertIn('id="%s"' % target, html)

    def test_the_pla_watch_pages_land_on_methodology_anchors_that_exist(self):
        """The PLA Watch templates link to this site's Methodology by
        fragment ("How flagging works" is `#model-flagged`). A missing id
        still opens the page, so a file-level link check passes while the
        reader lands at the top instead of on the definition."""
        templates = sorted((REPO_ROOT / "site" / "templates").glob("pla-watch-*.html"))
        wanted = set()
        for path in templates:
            wanted |= set(re.findall(r'methodology\.html#([A-Za-z0-9_-]+)',
                                     path.read_text(encoding="utf-8")))
        self.assertIn("model-flagged", wanted)
        html = self.page("methodology.html")
        for fragment in sorted(wanted):
            with self.subTest(fragment=fragment):
                self.assertIn('id="%s"' % fragment, html)

    def test_browse_javascript_keeps_meaningful_headroom(self):
        size = (self.out / "browse.js").stat().st_size
        # The governing ceiling stays the real budget.
        self.assertLessEqual(size, 10_000)
        # And the working target keeps the ceiling from being decorative.
        self.assertLessEqual(size, 9_500,
                             "browse.js is %d bytes; trim before adding more"
                             % size)

    def test_the_hidden_attribute_beats_author_display_rules(self):
        """`.pager { display: flex }` overrode the UA `[hidden]` rule, so the
        pager stayed on screen for a zero-result query."""
        css = self.css_for()
        self.assertIn("[hidden] { display: none !important; }", css)

    def test_the_empty_state_is_stated_once(self):
        # The range line is emptied when nothing matches, so "No records
        # match" is said once, by #no-results (and once to a screen reader,
        # by the live region). Behaviourally:
        # TestBrowserRejectsMalformedIndex.test_an_empty_result_is_stated_once.
        js = (REPO_ROOT / "site/preview/browse.source.js").read_text(encoding="utf-8")
        body = js.split("function render(", 1)[1].split("function drawChips(", 1)[0]
        self.assertRegex(body, r'range\.textContent = total \?[^;]*: "";')
        self.assertIn("none.hidden = !!total", body)

    def test_the_live_region_is_polite(self):
        html = self.page("archive.html")
        live = html.split('id="result-live"', 1)[1].split(">", 1)[0]
        self.assertIn('aria-live="polite"', live)
        self.assertIn('role="status"', live)

    def test_the_overlap_explanation_is_present(self):
        html = re.sub(r"\s+", " ", self.page("archive.html"))
        self.assertIn("one institution can publish through more than one "
                      "source, so their counts are not mutually exclusive "
                      "categories", html)
        self.assertIn("Original language is an attribute of the source, not "
                      "something asserted independently for each record", html)

    def test_search_declares_titles_and_official_addresses_only(self):
        html = re.sub(r"\s+", " ", self.page("archive.html"))
        self.assertIn("Title or web address", html)
        self.assertIn("also matches the official web address.", html)
        self.assertIn("It does not search machine summaries or stored source "
                      "text.", html)

    def test_top_level_navigation_matches_the_regional_information_model(self):
        """
        Records · Briefs · Desks · Methodology · About.

        Re-ordered and relabelled 2026-09-27 (DECISION_LOG): the two layers a
        reader comes for first, then the collection that produces the record,
        then the method. "Records" was "Atlas" — the same destination at the
        same address, named for what it holds. "Corpus" remains methodological
        language rather than a top-level destination.
        """
        nav = self.page("archive.html").split('aria-label="Primary"', 1)[1]
        nav = nav.split("</nav>", 1)[0]
        labels = re.findall(r">([A-Za-z ]+)</a>", nav)
        # Simplified 2026-11-13 (reader-polish PR): five destinations;
        # Sources, Coverage and Team moved to the footer.
        self.assertEqual(labels, ["Records", "Briefs", "Desks", "Methodology",
                                  "About"])
        self.assertNotIn("Corpus", labels)
        self.assertNotIn("Archive", labels)

    def test_every_navigation_target_is_a_page_that_exists(self):
        nav = self.page("archive.html").split('aria-label="Primary"', 1)[1]
        nav = nav.split("</nav>", 1)[0]
        for href in re.findall(r'href="([^"]+)"', nav):
            with self.subTest(target=href):
                self.assertTrue((self.out / href).is_file())

    def test_corpus_values_are_never_written_through_inner_html(self):
        js = (REPO_ROOT / "site/preview/browse.source.js").read_text(encoding="utf-8")
        for hit in re.findall(r"\.innerHTML\s*=\s*([^\n;]+)", js):
            with self.subTest(assignment=hit):
                self.assertIn('""', hit)
        self.assertIn("textContent", js)
        self.assertNotIn("insertAdjacentHTML", js)
        self.assertNotIn("document.write", js)

    def test_browser_javascript_is_within_budget(self):
        size = (self.out / "browse.js").stat().st_size
        self.assertLessEqual(size, 10_000, "JS budget is 10 KB")

    def test_hostile_stored_titles_cannot_inject_markup(self):
        """Stored titles are source text and may contain anything.

        Server-side they must be escaped; client-side they are only ever
        written through textContent, which is asserted separately. Here the
        rendered record page and the index are checked against a hostile
        fixture, so a future template that drops `|safe` in is caught.
        """
        import sqlite3
        hostile = ('<img src=x onerror=alert(1)><script>window.x=1</script>'
                   '"><b>bold</b>')
        tmp = Path(tempfile.mkdtemp(prefix="hostile-"))
        try:
            db = tmp / "hostile.db"
            shutil.copy(TRACKED_DB, db)
            con = sqlite3.connect(db)
            rec_id = con.execute(
                "SELECT a.id FROM articles a JOIN sources s ON s.id=a.source_id "
                "WHERE s.desk_id='china' ORDER BY a.id DESC LIMIT 1"
            ).fetchone()[0]
            con.execute("UPDATE articles SET title_english=?, title_original=?"
                        " WHERE id=?", (hostile, hostile + "原文", rec_id))
            con.commit()
            con.close()
            snapshot = dict(gp.snapshot_from_corpus(db))
            snapshot["logical_sha256"] = None
            out = tmp / "build"
            gp.build(out, "Test Title", db, snapshot=snapshot)

            page = (out / "record" / ("%d.html" % rec_id)).read_text(
                encoding="utf-8")
            self.assertNotIn("<img src=x", page)
            self.assertNotIn("<script>window.x=1</script>", page)
            self.assertIn("&lt;img src=x", page)

            blob = (out / "corpus-index.json").read_text(encoding="utf-8")
            self.assertIn("window.x=1", blob, "the title is stored verbatim")
            for html_page in out.glob("*.html"):
                with self.subTest(page=html_page.name):
                    self.assertNotIn("<script>window.x=1</script>",
                                     html_page.read_text(encoding="utf-8"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_every_index_byte_is_bound_to_the_page_not_a_sample(self):
        html = self.page("archive.html")
        for asset, attribute in (("corpus-index.json", "archive"),
                                  ("archive-research-index.json", "research")):
            digest = hashlib.sha256((self.out / asset).read_bytes()).hexdigest()
            self.assertIn('data-%s-digest="%s"' % (attribute, digest), html)

    def test_unavailable_restores_the_safe_hidden_state(self):
        # Since 2026-09-27 the newest records are server-rendered, and a
        # refused index never draws a row, so the safe state withdraws the
        # finder and keeps those rows: it must NOT clear the results.
        js = (REPO_ROOT / "site/preview/browse.source.js").read_text(encoding="utf-8")
        block = js.split("function unavailable(", 1)[1].split("\n  }", 1)[0]
        self.assertRegex(block, r"root\.hidden = [^;]*= true;")
        self.assertIn("fail.hidden = false", block)
        self.assertNotIn("textContent", block)

    def test_the_page_declares_the_snapshot_the_index_must_match(self):
        html = self.page("archive.html")
        root = html.split('id="browse"', 1)[1].split(">", 1)[0]
        self.assertIn('data-snapshot-date="%s"' % self.snapshot["date"],
                      root)
        self.assertIn('data-snapshot-records="%d"'
                      % self.snapshot["expected_records"], root)
        self.assertNotIn(self.snapshot["logical_sha256"], html)

    def test_the_browser_validates_every_byte_before_parsing_or_rendering(self):
        js = (REPO_ROOT / "site/preview/browse.source.js").read_text()
        self.assertIn('crypto.subtle.digest("SHA-256"', js)
        self.assertLess(js.index('actual !== expected'), js.index('return JSON.parse(raw)'))
        self.assertIn('.catch(unavailable)', js)
        go = js.split('function go(', 1)[1]
        self.assertLess(go.index('load().then('), go.index('render()'))

    def test_the_cache_discriminator_uses_public_projection_digest_only(self):
        js = (REPO_ROOT / "site/preview/browse.source.js").read_text()
        self.assertIn('fetchJson("corpus-index.json", root.dataset.archiveDigest)', js)
        html = self.page("archive.html")
        digest = hashlib.sha256((self.out / "corpus-index.json").read_bytes()).hexdigest()
        self.assertIn('data-archive-digest="' + digest + '"', html)
        self.assertNotIn(self.snapshot['logical_sha256'], html)

    def test_the_failure_copy_is_the_approved_wording(self):
        html = re.sub(r"\s+", " ", self.page("archive.html"))
        self.assertIn(
            "The search index could not be loaded or did not match this "
            "snapshot, so search and filters are unavailable. The records held "
            "in this snapshot remain accessible through the "
            "week-by-week browse above.", html)
        self.assertNotIn("Nothing is missing from the corpus", html)

    def test_the_failure_message_is_announced_politely(self):
        block = self.page("archive.html").split('id="index-error"', 1)[1]
        block = block.split(">", 1)[0]
        self.assertIn('role="status"', block)
        self.assertIn('aria-live="polite"', block)

    def test_every_html_page_stays_within_the_page_budget(self):
        for path in sorted(self.out.rglob("*.html")):
            with self.subTest(page=str(path.relative_to(self.out))):
                self.assertLessEqual(path.stat().st_size, 120_000)


class TestCoverageTableSemantics(PreviewCase):
    """Every Coverage header is a column header and must say so."""

    def test_no_table_header_is_left_unscoped(self):
        html = self.page("coverage.html")
        self.assertEqual(len(re.findall(r"<th(?![^>]*scope)[ >]", html)), 0)

    def test_every_header_is_scoped_as_a_column(self):
        html = self.page("coverage.html")
        headers = re.findall(r"<th[ >]", html)
        self.assertEqual(len(headers), 14)
        self.assertEqual(len(re.findall(r'scope="col"', html)), 14)
        # None of these tables has a header cell as a row label, so a
        # scope="row" here would be a mechanical addition, not a true one.
        self.assertEqual(len(re.findall(r'scope="row"', html)), 0)

    def test_the_headers_are_the_expected_column_labels(self):
        html = self.page("coverage.html")
        labels = [re.sub(r"<[^>]+>", "", t).strip() for t in
                  re.findall(r"<th[^>]*>(.*?)</th>", html, re.S)]
        self.assertEqual(labels,
                         ["Source", "Desk", "Result", "Found", "Parsed",
                          "Text read", "Already held", "New", "Note",
                          "Result", "Meaning", "From", "To", "Days"])

    def test_every_scoped_header_sits_inside_a_thead(self):
        html = self.page("coverage.html")
        for head in re.findall(r"<thead>(.*?)</thead>", html, re.S):
            with self.subTest(head=head[:40]):
                self.assertIn('scope="col"', head)
        outside = re.sub(r"<thead>.*?</thead>", " ", html, flags=re.S)
        self.assertNotIn("<th", outside)

    def test_no_preview_page_has_an_unscoped_header(self):
        """The audit is finished: every table header in the whole preview is
        scoped, not just Coverage's."""
        for path in sorted(self.out.rglob("*.html")):
            html = path.read_text(encoding="utf-8")
            with self.subTest(page=str(path.relative_to(self.out))):
                self.assertEqual(
                    len(re.findall(r"<th(?![^>]*scope)[ >]", html)), 0)

    def test_the_remaining_desk_and_source_headers_are_column_headers(self):
        """
        Each sits in a `<thead>` row and labels a column, so none takes
        `scope="row"` and no `<td>` body cell was promoted. The source detail
        pages are the deliberate exception: their provenance table is a list of
        row-labelled facts, exactly like a record page's, so its headers are
        `scope="row"` and there is no `<thead>` at all.
        """
        # desks.html went 2 -> 8 on 2026-08-27: the status-meaning table it
        # already had (2) now sits below a six-column comparison of every desk,
        # added so the four can be read against each other rather than only as
        # separate cards. Both are `<thead>` column headers; neither is a
        # promoted body cell, which is what this guard is actually protecting.
        # 2026-12-19: each source table counts published links beside records.
        expected = {"china.html": 6, "japan.html": 9, "sources.html": 8,
                    "desks.html": 8}
        for name, count in expected.items():
            html = (self.out / name).read_text(encoding="utf-8")
            with self.subTest(page=name):
                self.assertEqual(len(re.findall(r'scope="col"', html)), count)
                self.assertEqual(len(re.findall(r'scope="row"', html)), 0)
                outside = re.sub(r"<thead>.*?</thead>", " ", html, flags=re.S)
                self.assertNotIn("<th", outside)
        self.assertEqual(sum(expected.values()), 31)

    def test_source_pages_label_rows_not_columns(self):
        for path in sorted(self.out.glob("source/*.html")):
            html = path.read_text(encoding="utf-8")
            with self.subTest(page=path.name):
                self.assertEqual(len(re.findall(r'scope="col"', html)), 0)
                self.assertGreater(len(re.findall(r'scope="row"', html)), 0)


class TestVolumeByWeek(PreviewCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.data = gp.load_corpus(TRACKED_DB)
        cls.html = cls.page_static(cls.out, "archive.html")
        cls.rows = re.findall(
            r'<span class="c-range">([\d-]+) to ([\d-]+)</span>.*?'
            r'<span class="v-figure">([\d,]+)</span>.*?'
            r'<td class="c-runs">(\d+)', cls.html, re.S)

    @staticmethod
    def page_static(out, name):
        return (out / name).read_text(encoding="utf-8")

    def test_every_publication_week_renders_with_counts_matching_sql(self):
        """
        Every publication week the corpus contains renders exactly once, with
        the right span, record count and run-date count.

        The expectation comes from `weeks_from_sql()` — a separate query
        against the same database — so this compares the rendered page to the
        corpus rather than to the generator's own idea of the corpus. It also
        carries no week total: the corpus grows a week roughly every seven
        days, and a number written here would be wrong again by the next one.
        """
        expected = weeks_from_sql(TRACKED_DB)
        self.assertTrue(expected, "the corpus has no publication weeks")

        # Set comparison first: it names a missing or duplicated week directly,
        # where a zip() mismatch would only report the first row that differs.
        rendered_starts = [start for start, _, _, _ in self.rows]
        self.assertEqual(len(rendered_starts), len(set(rendered_starts)),
                         "a publication week rendered more than once")
        self.assertEqual(set(rendered_starts),
                         {w["start"] for w in expected},
                         "rendered weeks do not match the corpus")
        self.assertEqual(len(self.rows), len(expected))
        self.assertEqual(rendered_starts, [w["start"] for w in expected],
                         "weeks are not in newest-first order")

        for (start, end, count, runs), week in zip(self.rows, expected):
            with self.subTest(week=start):
                self.assertEqual(start, week["start"])
                self.assertEqual(end, week["end"])
                self.assertEqual(count, "{:,}".format(week["count"]))
                self.assertEqual(int(runs), week["run_dates"])

    def test_the_weekly_counts_sum_to_the_snapshot(self):
        total = sum(int(c.replace(",", "")) for _, _, c, _ in self.rows)
        self.assertEqual(total, self.snapshot["expected_records"])

    def test_the_table_is_the_semantic_representation(self):
        block = self.html.split('class="volume"', 1)[1].split("</table>", 1)[0]
        self.assertIn("<caption>", block)
        self.assertIn('<th scope="col">', block)
        self.assertIn('<th scope="row">', block)

    def test_bars_are_decorative_and_hidden_from_assistive_tech(self):
        for bar in re.findall(r'<span class="v-bar"[^>]*>', self.html):
            with self.subTest(bar=bar):
                self.assertIn('aria-hidden="true"', bar)

    def test_bar_length_encodes_record_count_only(self):
        widths = [float(w) for w in
                  re.findall(r'class="v-fill" style="width: ([\d.]+)%"',
                             self.html)]
        counts = [w["count"] for w in self.data["weeks"]]
        top = max(counts)
        self.assertEqual(len(widths), len(counts))
        for width, count in zip(widths, counts):
            with self.subTest(count=count):
                self.assertAlmostEqual(width, round(count * 100 / top, 1),
                                       places=1)

    def test_bars_are_never_normalised_by_run_dates(self):
        """A records-per-run-date rate is not a supportable figure."""
        widths = [float(w) for w in
                  re.findall(r'class="v-fill" style="width: ([\d.]+)%"',
                             self.html)]
        rates = [w["count"] / max(1, w["run_dates"])
                 for w in self.data["weeks"]]
        top = max(rates)
        normalised = [round(r * 100 / top, 1) for r in rates]
        self.assertNotEqual([round(x, 1) for x in widths], normalised)

    def test_exact_figures_remain_textual(self):
        for week in self.data["weeks"]:
            with self.subTest(week=week["start"]):
                self.assertIn("{:,}".format(week["count"]), self.html)
                self.assertIn(">%d<span class=\"c-unit\"> recorded run dates"
                              % week["run_dates"], self.html)

    def test_annotations_are_visible_text_not_colour_only(self):
        self.assertIn("Snapshot boundary", self.html)
        self.assertIn("Known collection interruption", self.html)
        for annotated in [w for w in self.data["weeks"] if w["annotation"]]:
            with self.subTest(week=annotated["start"]):
                self.assertIn(annotated["annotation"], self.html)

    def test_the_volume_block_never_uses_slate_blue(self):
        css = self.css_for()
        block = css.split("Volume by publication week", 1)[1]
        block = block.split("@media (prefers-reduced-motion", 1)[0]
        self.assertNotIn("var(--machine-ink)", block)
        self.assertIn("var(--ocean)", block)

    def test_no_chart_library_canvas_or_svg_plate(self):
        volume = self.html.split('id="volume-heading"', 1)[1]
        for token in ("<canvas", "<svg", "chart.js", "d3."):
            with self.subTest(token=token):
                self.assertNotIn(token, volume)

    def test_the_approved_caption_is_rendered_verbatim(self):
        flat = re.sub(r"\s+", " ", self.html)
        for fragment in (
                "Records in this snapshot, grouped by the publication date "
                "stated by each source.",
                "Counts reflect stored records after de-duplication, not total "
                "institutional output, collection completeness, system uptime, "
                "or military activity.",
                "The accompanying run-day figure counts UTC calendar dates "
                "with at least one recorded pipeline run.",
                "it is operational context—not a coverage denominator."):
            with self.subTest(fragment=fragment[:42]):
                self.assertIn(fragment, flat)

    def test_no_unsupported_partial_or_zero_publication_language(self):
        banned = re.compile(
            r"\bpartial\b|days observed|zero[- ]publication|no publications",
            re.I)
        self.assertIsNone(banned.search(_authored_text(self.html,
                                                       "archive.html")))

    def test_tabular_figures_are_used(self):
        css = self.css_for()
        block = css.split("Volume by publication week", 1)[1]
        self.assertIn("tabular-nums lining-nums", block)

    def test_the_volume_needs_no_javascript(self):
        """It is server-rendered inside the page, not built by the browser."""
        self.assertIn('id="volume-heading"', self.html)
        self.assertIn('<table class="volume">', self.html)
        js = (REPO_ROOT / "site/preview/browse.source.js").read_text(encoding="utf-8")
        # The script must never select, create or mutate volume markup. A
        # comment that merely mentions the word is not a violation.
        code = re.sub(r"/\*.*?\*/", " ", js, flags=re.S)
        for token in ("volume", "v-bar", "v-fill", "v-figure"):
            with self.subTest(token=token):
                self.assertNotIn(token, code)


class TestBrowserRejectsMalformedIndex(PreviewCase):
    """Behavioural proof that a malformed row is rejected BEFORE reveal.

    Source-level assertions can show the check exists; only running it shows
    that a short row is refused by validation rather than by an incidental
    exception thrown later inside card().

    Offline: a loopback HTTP server on an ephemeral port. No network.
    """

    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:                                   # pragma: no cover
            raise unittest.SkipTest("playwright not installed")
        super().setUpClass()
        import functools
        import http.server
        import socketserver
        import threading
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a):        # keep suite output readable
                pass
        handler = functools.partial(Quiet, directory=str(cls.out))
        socketserver.TCPServer.allow_reuse_address = True
        cls.httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever,
                                      daemon=True)
        cls.thread.start()
        # The package can be installed while the browser binary is not:
        # `pip install playwright` does not fetch chromium, and the pull-request
        # workflow deliberately installs no browser. Skip cleanly there rather
        # than erroring — the daily workflow runs `playwright install chromium`
        # before this suite, so these assertions are still enforced before any
        # production render.
        cls._pw = sync_playwright().start()
        try:
            cls.browser = cls._pw.chromium.launch()
        except Exception as exc:                              # pragma: no cover
            cls._pw.stop()
            raise unittest.SkipTest(
                "chromium not available (%s); run `playwright install chromium`"
                % type(exc).__name__)
        cls.good = json.loads(
            (cls.out / "corpus-index.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "browser"):
            cls.browser.close()
            cls._pw.stop()
            cls.httpd.shutdown()
            cls.httpd.server_close()
        super().tearDownClass()

    def state(self, mutate=None, abort=False):
        """Load the archive with an optionally mutated index; report state."""
        body = None
        if mutate is not None:
            payload = json.loads(json.dumps(self.good))
            mutate(payload)
            body = json.dumps(payload)
        page = self.browser.new_page(viewport={"width": 1280, "height": 900})
        try:
            if abort:
                page.route("**/corpus-index.json*", lambda r, q=None: r.abort())
            elif body is not None:
                page.route("**/corpus-index.json*",
                           lambda r, q=None, b=body: r.fulfill(
                               status=200, content_type="application/json",
                               body=b))
            requested = []
            page.on("request", lambda r: requested.append(r.url)
                    if "corpus-index.json" in r.url else None)
            page.goto("http://127.0.0.1:%d/archive.html" % self.port,
                      wait_until="load")
            page.wait_for_timeout(300)
            on_arrival = len(requested)
            # The index loads on a reader's first request (DECISION_LOG
            # 2026-09-27): here, submitting the finder as it stands.
            page.focus("#f-q")
            page.keyboard.press("Enter")
            page.wait_for_timeout(800)
            return {
                "error": page.is_visible("#index-error"),
                "controls": page.is_visible("#controls"),
                "root": page.is_visible("#browse"),
                "cards": page.eval_on_selector_all(
                    "#results [data-from-index] .record-row", "e => e.length"),
                "server_rows": page.eval_on_selector_all(
                    "#results .records-days:not([data-from-index]) .record-row",
                    "e => e.length"),
                "fetched_on_arrival": on_arrival,
                "week_path": page.is_visible("#nojs-path"),
                "volume": page.is_visible("#volume-heading"),
            }
        finally:
            page.close()

    def assert_rejected(self, state):
        self.assertTrue(state["error"], "unavailable message must be shown")
        self.assertFalse(state["controls"], "controls must be withdrawn")
        self.assertFalse(state["root"], "browser root must be withdrawn")
        self.assertEqual(state["cards"], 0, "no row may be drawn from it")
        self.assertEqual(state["server_rows"], 50,
                         "the server-rendered records must remain")
        self.assertTrue(state["week_path"], "the no-JS path must remain")
        self.assertTrue(state["volume"], "the volume table must remain")

    def test_a_valid_index_renders_normally(self):
        state = self.state()
        self.assertEqual(state["fetched_on_arrival"], 0,
                         "the index loads on request, never on arrival")
        self.assertFalse(state["error"])
        self.assertTrue(state["controls"])
        self.assertTrue(state["root"])
        self.assertEqual(state["cards"], 50)
        self.assertEqual(state["server_rows"], 0,
                         "index rows replace the server's rows, not join them")

    def test_an_empty_result_is_stated_once(self):
        page = self.browser.new_page(viewport={"width": 1280, "height": 900})
        try:
            page.goto("http://127.0.0.1:%d/archive.html?q=%s"
                      % (self.port, "zzqxjvk-no-such-title"), wait_until="load")
            page.wait_for_timeout(900)
            self.assertTrue(page.is_visible("#no-results"))
            self.assertEqual(page.inner_text("#result-range").strip(), "")
            self.assertEqual(page.text_content("#result-live"),
                             "No records match.")
            self.assertFalse(page.is_visible("#page-next"))
        finally:
            page.close()

    def test_the_client_row_matches_the_server_row(self):
        """browse.js `card()` draws the row `_records.html` renders: the same
        words, links and language attributes, for the same record."""
        page = self.browser.new_page(viewport={"width": 1280, "height": 900})
        grab = """el => { el.querySelectorAll('.archive-actions,.archive-hold').forEach(e => e.remove()); el.querySelectorAll('[data-text]').forEach(e => e.removeAttribute('data-text')); return ({
            text: el.innerText.replace(/\\s+/g, ' ').trim(),
            links: [...el.querySelectorAll('a')].map(a => a.getAttribute('href')),
            langs: [...el.querySelectorAll('[lang]')].map(e => e.getAttribute('lang')),
            classes: [...el.querySelectorAll('[class]')].map(e => e.className)}) }"""
        try:
            page.goto("http://127.0.0.1:%d/archive.html" % self.port,
                      wait_until="load")
            page.wait_for_timeout(300)
            server = page.eval_on_selector_all(
                "#results .record-row", "els => els.slice(0, 12).map(%s)" % grab)
            page.focus("#f-q")
            page.keyboard.press("Enter")
            page.wait_for_timeout(900)
            client = page.eval_on_selector_all(
                "#results [data-from-index] .record-row",
                "els => els.slice(0, 12).map(%s)" % grab)
            self.assertEqual(len(server), 12)
            self.assertEqual(client, server)
        finally:
            page.close()

    def test_the_client_day_heading_matches_the_server_heading(self):
        """browse.js `day()` draws the day heading `record_days` renders: the
        same date attribute and the same words, down to an unpadded day
        numeral ("7 September", never "07"). The newest days may all be two
        digits, so each renderer is also read on days 1-9: the server on the
        week of 31 August, the client with the finder ending on 9 September."""
        page = self.browser.new_page(viewport={"width": 1280, "height": 900})
        grab = """el => ({
            datetime: el.querySelector('time').getAttribute('datetime'),
            num: el.querySelector('.day-num').textContent,
            text: el.innerText.replace(/\\s+/g, ' ').trim()})"""
        base = "http://127.0.0.1:%d/" % self.port
        try:
            page.goto(base + "archive.html", wait_until="load")
            page.wait_for_timeout(300)
            server = page.eval_on_selector_all(
                "#results .day-date", "els => els.slice(0, 4).map(%s)" % grab)
            page.focus("#f-q")
            page.keyboard.press("Enter")
            page.wait_for_timeout(900)
            client = page.eval_on_selector_all(
                "#results [data-from-index] .day-date",
                "els => els.slice(0, 4).map(%s)" % grab)
            self.assertTrue(server)
            self.assertEqual(client, server)

            page.goto(base + "week-2026-08-31.html", wait_until="load")
            server_early = page.eval_on_selector_all(
                ".day-date", "els => els.map(%s)" % grab)
            page.goto(base + "archive.html?to=2026-09-09", wait_until="load")
            page.wait_for_timeout(900)
            client_early = page.eval_on_selector_all(
                "#results [data-from-index] .day-date", "els => els.map(%s)" % grab)
            for drawn, name in ((server_early, "server"), (client_early, "client")):
                self.assertTrue(any(h["datetime"][8] == "0" for h in drawn),
                                "%s drew no day 1-9; the check would be vacuous" % name)
            for heading in server_early + client_early:
                with self.subTest(date=heading["datetime"]):
                    self.assertEqual(heading["num"],
                                     str(int(heading["datetime"][8:10])))
        finally:
            page.close()

    def test_a_page_turn_keeps_focus_and_the_address_names_the_page(self):
        """Pressing Next onto the last page disables Next, and a disabled
        button drops focus to the body. Focus goes to the range line
        instead. And an address past the last page is rewritten to the page
        actually shown."""
        page = self.browser.new_page(viewport={"width": 1280, "height": 900})
        base = "http://127.0.0.1:%d/archive.html" % self.port
        try:
            page.goto(base + "?page=999", wait_until="load")
            page.wait_for_timeout(900)
            last = int(re.search(r"[?&]page=(\d+)", page.url).group(1))
            self.assertLess(last, 999)
            self.assertIn("page %d of %d" % (last, last),
                          page.inner_text("#result-range"))
            page.goto(base + "?page=%d" % (last - 1), wait_until="load")
            page.wait_for_timeout(900)
            page.focus("#page-next")
            page.keyboard.press("Enter")
            page.wait_for_timeout(600)
            self.assertTrue(page.is_disabled("#page-next"))
            self.assertEqual(page.evaluate("document.activeElement.id"),
                             "result-range")
            self.assertIn("page=%d" % last, page.url)
        finally:
            page.close()

    def test_an_unknown_filter_value_shows_the_default(self):
        """A select set to a value no option carries shows a blank control;
        the finder shows the default option instead, and filters nothing."""
        page = self.browser.new_page(viewport={"width": 1280, "height": 900})
        try:
            page.goto("http://127.0.0.1:%d/archive.html?desk=nope&sort=nope"
                      % self.port, wait_until="load")
            page.wait_for_timeout(300)
            for select in ("#f-desk", "#f-sort"):
                with self.subTest(select=select):
                    self.assertEqual(
                        page.eval_on_selector(select, "e => e.selectedIndex"), 0)
            self.assertEqual(
                page.eval_on_selector_all("#results .record-row", "e => e.length"),
                50)
        finally:
            page.close()

    def test_a_row_missing_only_the_original_title_is_rejected(self):
        """Truncated after title_en, so source and state indices stay valid.

        Nothing downstream would throw on this row — card() would render it
        with an undefined original title — so acceptance here would prove the
        row check absent, and rejection proves it present.
        """
        def mutate(d):
            d["records"][0] = d["records"][0][:5]
        self.assert_rejected(self.state(mutate))

    def test_a_row_with_a_seventh_value_is_rejected(self):
        def mutate(d):
            d["records"][0] = d["records"][0] + ["extra"]
        self.assert_rejected(self.state(mutate))

    def test_a_non_array_row_is_rejected(self):
        def mutate(d):
            d["records"][0] = {"id": 1}
        self.assert_rejected(self.state(mutate))

    def test_a_malformed_row_deep_in_the_corpus_is_rejected(self):
        """Validation covers every row, not the first few."""
        def mutate(d):
            d["records"][-1] = d["records"][-1][:4]
        self.assert_rejected(self.state(mutate))

    def test_a_failed_fetch_is_rejected_the_same_way(self):
        self.assert_rejected(self.state(abort=True))


class TestRecordBuildIsDeterministic(unittest.TestCase):
    """3,250 pages must be byte-identical across two builds."""

    def test_two_full_corpus_builds_are_identical(self):
        if not TRACKED_DB.exists():
            self.skipTest("production database not present")
        tmp = Path(tempfile.mkdtemp(prefix="preview-determinism-"))
        snap = snapshot_of(TRACKED_DB)
        try:
            a, b = tmp / "a", tmp / "b"
            gp.build(a, "Test Title", TRACKED_DB, snapshot=snap)
            gp.build(b, "Test Title", TRACKED_DB, snapshot=snap)
            self.assertEqual(_tree_digest(a), _tree_digest(b))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ── House-style guard scope: what the exclusion may and may not remove ───────

class TestAuthoredProseStaysGuarded(PreviewCase):
    """Authored prose must survive `_authored_text` in every location.

    Each case below was a real blind spot when the exclusion removed whole
    containers: the authored text shared an element with a stored value, so
    removing the element removed the prose too. Surviving the filter is what
    makes a string reachable by the house-style and vocabulary guards.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.corpus = gp.load_corpus(TRACKED_DB)
        cls.analyzed = next(r for r in cls.corpus["corpus"]
                            if r["state"] == "analyzed"
                            and r["language_tag"] == "zh-Hans"
                            and r["title_english"])

    def authored(self, rel: str) -> str:
        return _authored_text((self.out / rel).read_text(encoding="utf-8"), rel)

    def test_authored_corpus_index_h1_stays_guarded(self):
        self.assertIn('<h1 class="page-name">Records by week</h1>',
                      self.authored("corpus.html"))

    def test_authored_non_record_titles_stay_guarded(self):
        for rel, fragment in (("corpus.html", "Records by week"),
                              ("archive.html", "The record"),
                              ("methodology.html", "Methodology"),
                              ("about.html", "About")):
            with self.subTest(page=rel):
                head = self.authored(rel).split("</title>", 1)[0]
                self.assertIn(fragment, head)

    def test_authored_suffix_of_a_record_title_stays_guarded(self):
        """The stored title goes; the authored ' — <publication>' remains."""
        rel = "record/%d.html" % self.analyzed["id"]
        head = self.authored(rel).split("</title>", 1)[0]
        self.assertIn("— Test Title", head)
        self.assertNotIn(self.analyzed["title_english"], head)

    def test_machine_summary_label_stays_guarded(self):
        self.assertIn("Machine summary",
                      self.authored("record/%d.html" % self.analyzed["id"]))

    def test_machine_summary_caveat_stays_guarded(self):
        text = re.sub(
            r"\s+", " ",
            self.authored("record/%d.html" % self.analyzed["id"]))
        self.assertIn("Machine-generated from the original text, and distinct "
                      "from the machine translation of the title.", text)
        self.assertIn("Not reviewed by a human.", text)
        self.assertIn("It is a reading of what was published, not a "
                      "verification of it.", text)

    def test_machine_translation_label_and_caveat_stay_guarded(self):
        text = re.sub(
            r"\s+", " ",
            self.authored("record/%d.html" % self.analyzed["id"]))
        self.assertIn("Machine translation", text)
        self.assertIn("The English heading is a machine translation of the "
                      "title as published. Human review is not recorded.", text)

    def test_source_record_label_stays_guarded(self):
        self.assertIn("Source record",
                      self.authored("record/%d.html" % self.analyzed["id"]))

    def test_shard_entry_processing_state_label_stays_guarded(self):
        week = next(w for w in self.corpus["weeks"] if w["count"])
        authored = self.authored(week["path"])
        # Page 1 carries only the first SHARD_MAX_RECORDS entries.
        on_page_one = week["records"][:gp.SHARD_MAX_RECORDS]
        for label in {r["state_label"] for r in on_page_one}:
            with self.subTest(label=label):
                self.assertIn(label, authored)

    def test_labels_from_controlled_python_mappings_stay_guarded(self):
        """Reader-facing labels the generator supplies are authored copy."""
        sources = self.authored("sources.html")
        for label in gp.SOURCE_TYPE_LABELS.values():
            with self.subTest(label=label):
                self.assertIn(label, sources)
        coverage = self.authored("coverage.html")
        present = [lbl for lbl, _ in gp.STATUS_PROSE.values()
                   if lbl in (self.out / "coverage.html").read_text(
                       encoding="utf-8")]
        self.assertTrue(present)
        for label in present:
            with self.subTest(label=label):
                self.assertIn(label, coverage)
        corpus = self.authored("corpus.html")
        listed = {s["code"] for s in self.corpus["state_counts"]}
        # Only the four general states are listed while empty.
        self.assertEqual(set(gp.STATE_ORDER[:4]) - listed, set())
        self.assertEqual({r["state"] for r in self.corpus["corpus"]} - listed, set())
        for state in gp.PROCESSING_STATES:
            if state["code"] not in listed:
                continue
            with self.subTest(state=state["label"]):
                self.assertIn(state["label"], corpus)
                self.assertIn(state["definition"].replace("'", "&#39;"), corpus)

    def test_provenance_row_labels_and_caveats_stay_guarded(self):
        authored = self.authored("record/%d.html" % self.analyzed["id"])
        for label in ("Publishing institution", "Source outlet",
                      "Source language", "Source-stated publication date",
                      "Original URL", "Collected at", "Content fingerprint",
                      "Collection run", "Analysis model", "Prompt version",
                      "an attribute of the source, not of this record",
                      "collection metadata, not a publication time",
                      "taken when the record was captured"):
            with self.subTest(label=label):
                self.assertIn(label, authored)

    def test_empty_text_disclosure_and_route_language_stay_guarded(self):
        empty = next(r for r in self.corpus["corpus"] if not r["has_text"]
                     and r["source_slug"] != MINDEF_SOURCE_SLUG
                     and not r.get("korea_identity")
                     and not r.get("vietnam", {}).get("original_withheld")
                     and not r.get("china_text_withheld"))
        authored = self.authored("record/%d.html" % empty["id"])
        self.assertIn("Original text is unavailable in this stored record.",
                      authored)
        # The two adjacent locator caveats were consolidated into one sentence
        # carrying both distinctions. Matched on normalized whitespace so a
        # line wrap inside the paragraph cannot break the guard.
        flat = re.sub(r"\s+", " ", authored)
        self.assertIn("The record number and this record path are locators "
                      "inside IPR's records archive, not a DOI, accession "
                      "number, permanent identifier, public permalink, or "
                      "published route.", flat.replace("&#39;", "'"))

    def test_shard_and_index_headings_and_captions_stay_guarded(self):
        week = self.corpus["weeks"][0]
        shard = self.authored(week["path"])
        self.assertIn("Publication week", shard)
        self.assertIn("Records", shard)
        index = self.authored("corpus.html")
        self.assertIn("Publication weeks", index)
        self.assertIn("not a coverage denominator", index)

    def test_chrome_stays_guarded(self):
        """
        Footer fragments updated 2026-08-27: the chrome no longer says
        "Release candidate." or "Selective coverage." because the first became
        false at launch and the second was reworded with it. What is guarded is
        that the chrome still carries authored prose at all — the failure this
        catches is chrome silently emptying out, not a particular sentence.
        """
        authored = self.authored("record/%d.html" % self.analyzed["id"])
        # "collectors executed" left this list on 2026-08-27 with the rest of
        # the operational strip; it is on Coverage now, and
        # TestTrancheOneIdentityAndStructure checks it there. What is guarded
        # here is that chrome still carries authored prose at all.
        for fragment in ("Skip to content", "Methodology", "Coverage",
                         "independent research project", "Benjamin Yang",
                         "Independent publication", "Coverage is selective."):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, authored)


class TestStoredContentIsExcluded(PreviewCase):
    """Stored source text and stored model output are removed, verbatim."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.corpus = gp.load_corpus(TRACKED_DB)
        analyzed = [r for r in cls.corpus["corpus"]
                    if r["state"] == "analyzed" and r["has_text"]]
        cls.analyzed = next((r for r in analyzed if r.get("title_english")),
                            analyzed[0])

    def authored(self, rel: str) -> str:
        return _authored_text((self.out / rel).read_text(encoding="utf-8"), rel)

    def test_machine_translated_title_is_excluded(self):
        if not self.analyzed["title_english"]:
            self.skipTest("analyzed live rows have no machine title to exclude")
        rel = "record/%d.html" % self.analyzed["id"]
        self.assertNotIn(self.analyzed["title_english"], self.authored(rel))

    def test_original_source_title_is_excluded(self):
        rel = "record/%d.html" % self.analyzed["id"]
        self.assertNotIn(self.analyzed["title_original"], self.authored(rel))

    def test_machine_generated_summary_is_excluded(self):
        rel = "record/%d.html" % self.analyzed["id"]
        self.assertNotIn(self.analyzed["summary_english"], self.authored(rel))

    def test_original_source_body_is_excluded(self):
        rel = "record/%d.html" % self.analyzed["id"]
        authored = self.authored(rel)
        paragraphs = [p.strip() for p
                      in self.analyzed["text_original"].split("\n") if p.strip()]
        for para in paragraphs[:5]:
            with self.subTest(para=para[:30]):
                self.assertNotIn(para, authored)

    def test_source_outlet_and_institution_names_are_excluded(self):
        rel = "record/%d.html" % self.analyzed["id"]
        authored = self.authored(rel)
        self.assertNotIn(self.analyzed["source_name"], authored)
        self.assertNotIn(self.analyzed["institution"], authored)

    def test_original_url_is_excluded(self):
        rel = "record/%d.html" % self.analyzed["id"]
        self.assertNotIn(self.analyzed["url"], self.authored(rel))

    def test_shard_entry_titles_are_excluded(self):
        week = next(w for w in self.corpus["weeks"] if w["count"])
        authored = self.authored(week["path"])
        for rec in week["records"][:20]:
            with self.subTest(id=rec["id"]):
                if rec["title_english"]:
                    self.assertNotIn(rec["title_english"], authored)
                self.assertNotIn(rec["title_original"], authored)

    def test_short_controlled_tokens_stay_guarded_by_design(self):
        """`en`, `v1` and the like are closed vocabularies, not prose.

        Removing a two-character value from a whole page would gut authored
        text, so these remain inside the guarded surface. They cannot carry a
        style or vocabulary violation.
        """
        rel = "record/%d.html" % self.analyzed["id"]
        authored = self.authored(rel)
        self.assertIn(self.analyzed["language_tag"], authored)
        if self.analyzed["model_id"]:
            self.assertIn(self.analyzed["model_id"], authored)


class TestReleasedMachineProseExclusion(unittest.TestCase):
    def setUp(self):
        self.path = "record/source-" + "a" * 24 + ".html"
        self.summary = 'Stored machine output: "organised" & "defence".'
        index = {"by_id": {}, "names": [], "machine_by_path": {
            self.path: {"summary": self.summary}}}
        patcher = mock.patch(__name__ + "._corpus_index", return_value=index)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_exact_released_summary_is_excluded_on_record_and_linked_desk(self):
        html = ('<p>Machine explanation</p><p>%s</p>'
                '<p>Not reviewed by a human. Authored defence copy.</p>' %
                markupsafe.escape(self.summary))
        for path, page in ((self.path, html),
                           ("indonesia.html", '<a href="%s">Record</a>%s' %
                            (self.path, html))):
            with self.subTest(path=path):
                own = _authored_text(page, path)
                self.assertNotIn("organised", own)
                self.assertIn("Machine explanation", own)
                self.assertIn("Not reviewed by a human.", own)
                self.assertIn("Authored defence copy.", own)

    def test_metadata_identifier_exemption_preserves_adjacent_and_unrelated_copy(self):
        identity = "kemhan:/2026/12/08/foreign-defence.html"
        index = {"by_id": {}, "names": [], "machine_by_path": {
            self.path: {"metadata_only": True, "source_identity": identity}}}
        markup = "Source metadata for " + identity + ". Authored defence copy."
        with mock.patch(__name__ + "._corpus_index", return_value=index):
            self.assertEqual(_authored_text(markup, self.path),
                             "Source metadata for  . Authored defence copy.")
            self.assertEqual(_authored_text(markup, "about.html"), markup)

    def test_unrelated_page_receives_no_summary_exemption(self):
        self.assertIn(self.summary, _authored_text(self.summary, "about.html"))

    def test_unregistered_summary_stays_guarded_even_on_registered_route(self):
        self.assertIn("Unregistered organised output",
                      _authored_text("Unregistered organised output", self.path))


class TestExclusionContract(unittest.TestCase):
    """The contract itself, independent of what the live corpus contains."""

    def test_exact_translation_lines_excluded_only_on_their_record_page(self):
        lines = ['Synthetic stored "defence" & translation.',
                 'Another stored programme paragraph.']
        record = {"id": 1, "text_english": "\n\n".join(lines)}
        index = {"names": [], "by_id": {1: record}, "machine_by_path": {}}
        html = ('<h2>Machine translation</h2>' +
                ''.join('<p>%s</p>' % markupsafe.escape(line) for line in lines) +
                '<p>Not reviewed by a human. Authored defence copy.</p>')
        with mock.patch(__name__ + "._corpus_index", return_value=index):
            own = _authored_text(html, "record/1.html")
            for line in lines:
                self.assertNotIn(str(markupsafe.escape(line)), own)
            self.assertIn("Machine translation", own)
            self.assertIn("Not reviewed by a human. Authored defence copy.", own)
            linked = _authored_text('<a href="record/1.html">Record</a>' + html,
                                    "corpus.html")
            for line in lines:
                self.assertIn(str(markupsafe.escape(line)), linked)

    def test_unregistered_translation_text_remains_guarded(self):
        index = {"names": [], "by_id": {1: {
            "text_english": "Synthetic accepted translation."}}, "machine_by_path": {}}
        with mock.patch(__name__ + "._corpus_index", return_value=index):
            self.assertIn("Unregistered defence translation.", _authored_text(
                '<p>Unregistered defence translation.</p>', "record/1.html"))

    def test_released_machine_summary_exclusion_keeps_authored_copy_guarded(self):
        from unittest.mock import patch
        path = "record/source-" + "a" * 24 + ".html"
        stored = "A synthetic centre exercise was organised."
        index = {"names": [], "by_id": {},
                 "machine_by_path": {path: {"summary": stored}}}
        html = '<p>%s</p><p>Machine explanation labelled by the editor.</p>' % stored
        with patch(__name__ + "._corpus_index", return_value=index):
            for page, markup in ((path, html),
                                 ("indonesia.html", '<a href="%s">Record</a>%s' % (path, html))):
                with self.subTest(page=page):
                    own = _authored_text(markup, page)
                    self.assertNotIn(stored, own)
                    self.assertIn("labelled by the editor", own)
            self.assertIn(stored, _authored_text(html, "unrelated.html"))
            draft = stored + " Unreleased programme."
            self.assertIn("Unreleased programme", _authored_text(
                "<p>%s</p>" % draft, path))

    def test_a_british_source_name_survives_without_exempting_its_label(self):
        """The case the whole design exists for.

        "Ministry of National Defence" is how the institution writes its own
        name and must be preserved verbatim, while the authored label sitting
        beside it in the same table row stays fully guarded.
        """
        html = ('<tr><th scope="row">Publishing institution</th>'
                '<td class="prov-value">Ministry of National Defence</td></tr>'
                '<p>This record is labelled by the editor.</p>')
        authored = _authored_text(
            html, "record/1.html",
            literals=["Ministry of National Defence"])
        self.assertNotIn("Ministry of National Defence", authored)
        self.assertIn("Publishing institution", authored)
        self.assertIn("labelled by the editor", authored)

    def test_banned_vocabulary_inside_a_stored_value_is_excluded(self):
        stored = "Order of battle briefing at the defence centre"
        html = "<h1>%s</h1><p>Machine summary</p>" % stored
        authored = _authored_text(html, "record/1.html", literals=[stored])
        self.assertNotIn("order of battle", authored.lower())
        self.assertIn("Machine summary", authored)

    def test_banned_vocabulary_in_authored_prose_is_never_excluded(self):
        html = ('<h1>Corpus by programme</h1>'
                '<p>An order of battle summary, labelled by hand.</p>')
        authored = _authored_text(html, "corpus.html", literals=[])
        self.assertIn("programme", authored)
        self.assertIn("order of battle", authored)
        self.assertIn("labelled", authored)

    def test_containers_are_never_removed_wholesale(self):
        """A stored value inside an element must not take the element with it.

        The literal passed must be the one actually present, or the test would
        pass without ever exercising removal.
        """
        html = ('<div class="interpretation"><p>Machine summary</p>'
                '<p>STORED</p><p>Not reviewed by a human.</p></div>')
        authored = _authored_text(html, "record/1.html", literals=["STORED"])
        self.assertNotIn("STORED", authored)
        self.assertIn("Machine summary", authored)
        self.assertIn("Not reviewed by a human.", authored)

    def test_escaped_values_are_matched_as_rendered(self):
        stored = 'He said "defence" & moved on'
        html = "<h1>%s</h1><p>authored defence copy</p>" % markupsafe.escape(
            stored)
        authored = _authored_text(html, "record/1.html", literals=[stored])
        self.assertNotIn("&#34;defence&#34;", authored)
        self.assertIn("authored defence copy", authored)


class TestReleasedMachineProseExclusion(unittest.TestCase):
    def setUp(self):
        self.path = "record/source-" + "a" * 24 + ".html"
        self.summary = 'Stored machine output: "organised" & "defence".'
        index = {"by_id": {}, "names": [], "machine_by_path": {
            self.path: {"summary": self.summary}}}
        patcher = mock.patch(__name__ + "._corpus_index", return_value=index)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_exact_released_summary_is_excluded_on_record_and_linked_desk(self):
        html = ('<p>Machine explanation</p><p>%s</p>'
                '<p>Not reviewed by a human. Authored defence copy.</p>' %
                markupsafe.escape(self.summary))
        for path, page in ((self.path, html),
                           ("indonesia.html", '<a href="%s">Record</a>%s' %
                            (self.path, html))):
            with self.subTest(path=path):
                own = _authored_text(page, path)
                self.assertNotIn("organised", own)
                self.assertIn("Machine explanation", own)
                self.assertIn("Not reviewed by a human.", own)
                self.assertIn("Authored defence copy.", own)

    def test_unrelated_page_receives_no_summary_exemption(self):
        self.assertIn(self.summary, _authored_text(self.summary, "about.html"))

    def test_unregistered_summary_stays_guarded_even_on_registered_route(self):
        self.assertIn("Unregistered organised output",
                      _authored_text("Unregistered organised output", self.path))


def _fake_record(**overrides):
    """A minimal record carrying every logical field."""
    base = {f: None for f in gp.LOGICAL_FIELDS}
    base.update(id=1, url="http://example.invalid/a", title_original="标题",
                title_english="Title", published_date="2026-01-01",
                summary_english=None, analyzed_at=None, model_id=None,
                prompt_version=None, is_significant=0,
                content_hash="abc", scraped_at="2026-01-01 00:00:00",
                scrape_run_id=1, text_original="正文", passed_relevance=None,
                source_slug="s", source_name="Source", language_tag="zh-Hans",
                institution_id="i", institution="Institution")
    base.update(overrides)
    return base


class TestDeclaredSnapshot(unittest.TestCase):
    """The snapshot is declared editorial metadata, not an inferred value."""

    def test_the_declared_snapshot_is_the_approved_one(self):
        """Accepted 2026-08-27 at the Indo-Pacific Record launch. Previously
        2026-08-19 / 3,388, the last candidate-era snapshot."""
        self.assertEqual(gp.DECLARED_SNAPSHOT["date"], "2026-08-26")
        self.assertEqual(gp.DECLARED_SNAPSHOT["expected_records"], 3574)

    def test_the_declared_fingerprint_is_a_literal_digest(self):
        """The real default can never silently opt out of the content check."""
        declared = gp.DECLARED_SNAPSHOT["logical_sha256"]
        self.assertRegex(declared, r"^[0-9a-f]{64}$")

    def test_a_matching_corpus_passes(self):
        corpus = [_fake_record()]
        gp.assert_snapshot(corpus, {"date": "d", "expected_records": 1,
                                    "logical_sha256":
                                        gp.corpus_fingerprint(corpus)})

    def test_a_differing_count_fails_loudly(self):
        with self.assertRaises(gp.SnapshotMismatch) as caught:
            gp.assert_snapshot([_fake_record(), _fake_record(id=2)],
                               gp.DECLARED_SNAPSHOT)
        message = str(caught.exception)
        self.assertIn(str(gp.DECLARED_SNAPSHOT["expected_records"]), message)
        self.assertIn(gp.DECLARED_SNAPSHOT["date"], message)

    def test_a_fixture_may_declare_its_own_snapshot(self):
        """Fixtures declare their own values without weakening the default."""
        corpus = [_fake_record(id=n) for n in range(7)]
        fixture = {"date": "2020-01-01", "expected_records": 7,
                   "logical_sha256": gp.corpus_fingerprint(corpus)}
        gp.assert_snapshot(corpus, fixture)
        with self.assertRaises(gp.SnapshotMismatch):
            gp.assert_snapshot(corpus + [_fake_record(id=99)], fixture)
        self.assertGreater(gp.DECLARED_SNAPSHOT["expected_records"], 7)
        self.assertRegex(gp.DECLARED_SNAPSHOT["logical_sha256"],
                         r"^[0-9a-f]{64}$")

    def test_a_fixture_may_opt_out_of_the_fingerprint_explicitly(self):
        corpus = [_fake_record()]
        gp.assert_snapshot(corpus, {"date": "d", "expected_records": 1,
                                    "logical_sha256": None})

    def test_omitting_the_fingerprint_key_fails_loudly(self):
        """An absent key is a malformed declaration, never an opt-out."""
        corpus = [_fake_record()]
        with self.assertRaises(gp.SnapshotMismatch) as caught:
            gp.assert_snapshot(corpus, {"date": "d", "expected_records": 1})
        message = str(caught.exception)
        self.assertIn("omits 'logical_sha256'", message)
        self.assertIn("not an opt-out", message)

    def test_the_real_default_cannot_opt_out(self):
        self.assertIn("logical_sha256", gp.DECLARED_SNAPSHOT)
        self.assertIsNotNone(gp.DECLARED_SNAPSHOT["logical_sha256"])
        self.assertRegex(gp.DECLARED_SNAPSHOT["logical_sha256"],
                         r"^[0-9a-f]{64}$")

    def test_a_count_mismatch_names_all_three_governed_values(self):
        with self.assertRaises(gp.SnapshotMismatch) as caught:
            gp.assert_snapshot([_fake_record()], gp.DECLARED_SNAPSHOT)
        message = str(caught.exception)
        self.assertIn("date, record count AND logical fingerprint", message)

    def test_a_same_count_content_mismatch_still_fails(self):
        corpus = [_fake_record(id=n) for n in range(1, 6)]
        snapshot = {"date": "d", "expected_records": 5,
                    "logical_sha256": gp.corpus_fingerprint(corpus)}
        gp.assert_snapshot(corpus, snapshot)
        altered = corpus[:-1] + [_fake_record(id=5, title_english="Changed")]
        self.assertEqual(len(altered), len(corpus))
        with self.assertRaises(gp.SnapshotMismatch) as caught:
            gp.assert_snapshot(altered, snapshot)
        self.assertIn("content changed underneath a stable count",
                      str(caught.exception))

    def test_snapshot_identity_is_not_derived_from_max_published_date(self):
        source = (REPO_ROOT / "site" / "preview"
                  / "generate_preview.py").read_text(encoding="utf-8")
        build_body = source.split("def build(", 1)[1]
        self.assertNotIn('snapshot_date = data["totals"]["last_date"]',
                         build_body)


class TestLogicalFingerprint(unittest.TestCase):
    """The fingerprint binds the snapshot to corpus CONTENT, not just size."""

    def test_the_accepted_database_matches_the_declared_fingerprint(self):
        """
        Release-readiness, not correctness.

        `DECLARED_SNAPSHOT` names one frozen corpus. Production collects daily,
        so the tracked database moves past it within a day of every release —
        that drift is expected and is not a defect. Before 2026-08-23 this was
        an assertion, and because the whole suite runs in the daily workflow
        *before* collection, the first advance blocked the very pipeline that
        would have refreshed the snapshot.

        So drift is reported as a skip that names it. Nothing here can stop a
        daily run, and preparing a release still surfaces the exact values to
        advance to.
        """
        current = gp.snapshot_from_corpus(TRACKED_DB)
        declared = gp.DECLARED_SNAPSHOT
        if current["logical_sha256"] != declared["logical_sha256"]:
            raise unittest.SkipTest(
                "declared snapshot is stale relative to the tracked corpus — "
                "advance it before preparing a release: declared %s/%d/%s, "
                "corpus %s/%d/%s" % (
                    declared["date"], declared["expected_records"],
                    declared["logical_sha256"][:12],
                    current["date"], current["expected_records"],
                    current["logical_sha256"][:12]))
        self.assertEqual(current["date"], declared["date"])
        self.assertEqual(current["expected_records"],
                         declared["expected_records"])

    def test_input_order_does_not_change_the_fingerprint(self):
        corpus = [_fake_record(id=n, title_english="T%d" % n)
                  for n in range(1, 25)]
        forward = gp.corpus_fingerprint(corpus)
        self.assertEqual(gp.corpus_fingerprint(list(reversed(corpus))), forward)
        shuffled = corpus[7:] + corpus[:7]
        self.assertEqual(gp.corpus_fingerprint(shuffled), forward)

    def test_changing_any_included_field_changes_the_fingerprint(self):
        baseline = gp.corpus_fingerprint([_fake_record()])
        samples = {
            "id": 2, "url": "http://example.invalid/b",
            "title_original": "别的标题", "title_english": "Other",
            "published_date": "2026-01-02", "summary_english": "S",
            "analyzed_at": "2026-01-03 00:00:00", "model_id": "m",
            "prompt_version": "v2", "is_significant": 1,
            "content_hash": "def", "scraped_at": "2026-01-04 00:00:00",
            "scrape_run_id": 2, "text_original": "别的正文",
            "passed_relevance": 1, "source_slug": "t", "source_name": "Other",
            "language_tag": "en", "institution_id": "j",
            "institution": "Other Institution",
            "title_translation_source_sha256": "a" * 64,
            "title_translation_value_sha256": "b" * 64,
            "title_translation_model": "title-model",
            "title_translation_prompt": "china-title-v1",
            "title_translated_at": "2026-10-17T00:00:00+00:00",
        }
        self.assertEqual(set(samples), set(gp.LOGICAL_FIELDS),
                         "every logical field must be exercised")
        for field, value in samples.items():
            with self.subTest(field=field):
                self.assertNotEqual(
                    gp.corpus_fingerprint([_fake_record(**{field: value})]),
                    baseline)

    def test_a_stale_content_hash_cannot_hide_a_corrected_body(self):
        """The stored hash is never recomputed, so text is hashed too."""
        original = _fake_record(text_original="original body")
        corrected = _fake_record(text_original="corrected body")
        self.assertEqual(original["content_hash"], corrected["content_hash"])
        self.assertNotEqual(gp.corpus_fingerprint([original]),
                            gp.corpus_fingerprint([corrected]))

    def test_replacing_a_record_at_a_constant_count_fails_the_assertion(self):
        corpus = [_fake_record(id=n) for n in range(1, 11)]
        snapshot = {"date": "d", "expected_records": 10,
                    "logical_sha256": gp.corpus_fingerprint(corpus)}
        gp.assert_snapshot(corpus, snapshot)
        swapped = corpus[:-1] + [_fake_record(id=11)]
        self.assertEqual(len(swapped), len(corpus))
        with self.assertRaises(gp.SnapshotMismatch) as caught:
            gp.assert_snapshot(swapped, snapshot)
        self.assertIn("content changed underneath a stable count",
                      str(caught.exception))

    def test_null_and_non_ascii_values_serialize_deterministically(self):
        record = _fake_record(title_original="国防部——“演习”",
                              summary_english=None, model_id=None,
                              prompt_version=None)
        first = gp.corpus_fingerprint([record])
        self.assertEqual(gp.corpus_fingerprint([dict(record)]), first)
        # None is distinct from the empty string, not conflated with it.
        self.assertNotEqual(
            gp.corpus_fingerprint([_fake_record(summary_english=None)]),
            gp.corpus_fingerprint([_fake_record(summary_english="")]))

    def test_derived_display_values_are_not_hashed(self):
        """A presentation change must not read as a corpus change."""
        plain = _fake_record()
        decorated = _fake_record()
        decorated.update(state="analyzed", state_label="Analyzed",
                         model_flagged=False, has_text=True,
                         record_path="record/1.html")
        self.assertEqual(gp.corpus_fingerprint([plain]),
                         gp.corpus_fingerprint([decorated]))

    def test_snapshot_identity_is_not_derived_from_max_published_date(self):
        source = (REPO_ROOT / "site" / "preview"
                  / "generate_preview.py").read_text(encoding="utf-8")
        build_body = source.split("def build(", 1)[1]
        self.assertNotIn('snapshot_date = data["totals"]["last_date"]',
                         build_body)


# ── STOP 4: the reader-facing Corpus Guide ───────────────────────────────────

class TestCorpusGuide(PreviewCase):
    """One reader-facing surface: guide, dictionary and changelog.

    The properties that matter are not that the page renders — it is that every
    number on it is a query result rather than a typed literal, that the
    methodological warnings the rulings require are actually present, and that
    consolidating this material did not buy a new navigation item or a third
    boxed callout.
    """

    GUIDE = "corpus-guide.html"

    #: Stable anchors. A reader linking to a section, and the record pages
    #: linking to the dictionary, both depend on these not moving.
    SECTIONS = ("holds", "scope", "dates", "states", "machine", "dictionary",
                "citation", "changelog")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.html = cls.page(cls, cls.GUIDE)
        cls.corpus = gp.load_corpus(TRACKED_DB)
        cls.stats = gp.corpus_guide_stats(
            cls.corpus["corpus"], cls.corpus["run_days"],
            cls.corpus["removals"], cls.corpus["source_results"])
        cls.text = re.sub(r"<[^>]+>", " ", cls.html)

    def _all_html(self):
        return {str(p.relative_to(self.out)): p.read_text(encoding="utf-8")
                for p in sorted(self.out.rglob("*.html"))}

    # ── Route, placement and links ──────────────────────────────────────

    def test_the_guide_is_one_page_with_every_governed_section(self):
        for anchor in self.SECTIONS:
            with self.subTest(anchor=anchor):
                self.assertIn('id="%s"' % anchor, self.html)

    def test_the_guide_adds_no_primary_navigation_item(self):
        """It is reachable contextually. The nav is unchanged."""
        for name, html in self._all_html().items():
            from bs4 import BeautifulSoup
            header = BeautifulSoup(html, "html.parser").select_one(".masthead")
            self.assertIsNotNone(header)
            nav = str(header)
            with self.subTest(page=name):
                self.assertNotIn("corpus-guide.html", nav)
                self.assertNotIn("Corpus Guide", nav)

    def test_the_guide_is_linked_from_archive_about_and_record_pages(self):
        self.assertIn('href="corpus-guide.html"', self.page("archive.html"))
        self.assertIn('href="corpus-guide.html"', self.page("about.html"))
        rec = sorted((self.out / "record").glob("*.html"))[0]
        self.assertIn('href="../corpus-guide.html#dictionary"',
                      rec.read_text(encoding="utf-8"))

    def test_the_guide_adds_no_boxed_callout(self):
        for token in ('class="notice"', 'class="citation"', 'class="callout'):
            with self.subTest(token=token):
                self.assertNotIn(token, self.html)

    def test_slate_blue_never_reaches_the_guide(self):
        """Slate-blue means a model produced this. Nothing on the guide is model
        output, so no marker may appear on it."""
        self.assertNotIn("evidence--model", self.html)
        self.assertNotIn("interpretation", self.html)

    def test_the_masthead_footprint_is_unchanged(self):
        """The guide uses the shared masthead and adds nothing to it.

        Compared element-for-element against another page's masthead: the 320px
        footprint accepted in Tranche 1 is a property of this markup, so
        identical markup is identical footprint.
        """
        def masthead(html):
            return html.split('<header class="masthead masthead--dark">', 1)[1].split(
                "</header>", 1)[0]
        # corpus.html, not archive.html: the compared page must also be absent
        # from the nav, or its `aria-current` marker is the only difference.
        self.assertEqual(masthead(self.html), masthead(self.page("corpus.html")))

    # ── Data dictionary ─────────────────────────────────────────────────

    def test_every_dictionary_field_names_a_real_stored_column(self):
        record = self.corpus["corpus"][0]
        for field in gp.DICTIONARY_FIELDS:
            if not field["check"]:
                continue
            with self.subTest(field=field["label"]):
                self.assertIn(field["check"], record,
                              "%s claims a column the corpus does not carry"
                              % field["label"])

    def test_the_dictionary_covers_every_field_a_reader_encounters(self):
        labels = [f["label"] for f in gp.DICTIONARY_FIELDS]
        for required in (
                "Record ID", "Source-stated publication date", "Source outlet",
                "Publishing institution", "Original language", "Original title",
                "Stored source text", "Machine-translated English title",
                "Machine summary", "Processing state", "Machine assessment",
                "Analysis model", "Prompt version", "Capture fingerprint",
                "Collection run", "Collection timestamp", "Original URL"):
            with self.subTest(field=required):
                self.assertIn(required, labels)
                self.assertIn(required, self.html)

    def test_every_field_states_origin_meaning_absence_and_limitation(self):
        for row in gp.dictionary_rows(self.stats):
            with self.subTest(field=row["label"]):
                self.assertIn(row["origin"], ("Stored", "Derived"))
                for part in ("meaning", "absent", "limitation"):
                    self.assertTrue(row[part].strip(),
                                    "%s has no %s" % (row["label"], part))

    def test_a_field_claiming_it_is_never_absent_really_is_never_absent(self):
        """The strongest guard here: prose that says 'never absent' is checked
        against the corpus, so the claim cannot rot as data changes."""
        rows = {r["label"]: r for r in gp.dictionary_rows(self.stats)}
        for field in gp.DICTIONARY_FIELDS:
            if not field["check"] or "Never absent" not in field["absent"]:
                continue
            missing = sum(1 for r in self.corpus["corpus"]
                          if gp._blank(r.get(field["check"])))
            with self.subTest(field=field["label"]):
                self.assertEqual(missing, 0,
                                 "%s says 'never absent' but %d records lack it"
                                 % (field["label"], missing))
                self.assertIn("Never absent", rows[field["label"]]["absent"])

    def test_promoted_singapore_records_are_described_without_fabricated_run_provenance(self):
        """
        The 57 Singapore records promoted through
        scripts/promote_shadow_records.py carry no scrape_run_id — they were
        never scraped by a pipeline run, and nothing here invents one. Singapore
        records the scheduled daily pipeline has collected since do carry one
        and are not part of that closed batch, so the desk total is not pinned.
        What must be true is that the dictionary explains the absence
        accurately: it names a real, governed cause (promotion, not loss), and
        the count it quotes is measured from the corpus, not typed in.
        """
        sg = [r for r in self.corpus["corpus"]
              if r["source_slug"] == "sg_mindef_releases"]
        promoted = [r for r in sg if r["scrape_run_id"] is None]
        self.assertEqual(len(promoted), 57)
        no_run = [r for r in self.corpus["corpus"] if r["scrape_run_id"] is None]
        private = [r for r in no_run if r.get("vietnam")]
        self.assertEqual(len(no_run), len(promoted) + len(private))
        self.assertEqual(self.stats["promoted_without_run"], len(promoted))
        self.assertEqual(self.stats["private_handoff_without_run"], len(private))
        self.assertEqual(self.stats["other_without_run"], 0)
        self.assertEqual(self.stats["without_run"], len(no_run))

        row = {r["label"]: r for r in gp.dictionary_rows(self.stats)}["Collection run"]
        self.assertNotIn("Never absent", row["absent"])
        self.assertIn("{:,}".format(len(no_run)), row["absent"])
        self.assertIn("governed shadow promotion", row["absent"])
        self.assertIn("%s Singapore records" % format(len(promoted), ","), row["absent"])
        self.assertIn("%s Vietnam records" % format(len(private), ","), row["absent"])
        self.assertIn("authenticated private handoff", row["absent"])
        self.assertIn("promotion ledger", row["limitation"])

    def test_original_title_absence_is_measured_and_disclosed(self):
        blank = [r for r in self.corpus["corpus"] if not r.get("title_original")]
        self.assertTrue(blank)
        for rec in blank:
            self.assertIn(rec["source_slug"], ("vn_mps_foreign_affairs_vi", "vn_vpcp_official_documents_vi"))
            self.assertEqual(rec["vietnam"]["source_family"], rec["source_slug"])
            self.assertEqual(rec["vietnam"]["canonical_official_url"], rec["url"])
            self.assertTrue(rec["vietnam"]["source_identity"])
            self.assertRegex(rec["vietnam"]["rights_decision_sha256"], r"^[0-9a-f]{64}$")
            self.assertIs(rec["vietnam"]["permissions"]["public_title_display"], False)
        # A MINDEF row carries IPR's neutral label, not the publisher's title.
        withheld = blank + [r for r in self.corpus["corpus"]
                            if r["source_slug"] == "sg_mindef_releases"]
        self.assertEqual(self.stats["withheld_original_titles"], len(withheld))
        row = {r["label"]: r for r in gp.dictionary_rows(self.stats)}["Original title"]
        self.assertIn("Withheld for %s records" % format(len(withheld), ","), row["absent"])
        self.assertIn("source-use decisions", row["absent"])

    def test_the_machine_assessment_row_never_prints_the_stored_column_name(self):
        """`is_significant` carries the one word the public label may never
        use. The row exists; the raw name does not."""
        row = [f for f in gp.DICTIONARY_FIELDS
               if f["label"] == "Machine assessment"][0]
        self.assertIsNone(row["stored"])
        for name, html in self._all_html().items():
            with self.subTest(page=name):
                self.assertNotIn("is_significant", html)

    def test_field_names_render_as_metadata_not_prose(self):
        css = self.css_for()
        self.assertIn(".fieldname", css)
        self.assertRegex(css, r"\.fieldname\s*\{[^{}]*var\(--mono\)")
        # Inside a row header, never in a heading or a paragraph.
        for match in re.findall(r'<code class="fieldname">', self.html):
            self.assertTrue(match)
        self.assertNotRegex(self.html, r"<h[123][^>]*>[^<]*<code")

    # ── Required methodological warnings ────────────────────────────────

    def test_every_required_warning_is_present(self):
        flat = re.sub(r"\s+", " ", self.text)
        for label, fragment in (
            ("date is source-stated", "Source-stated and collection-bounded"),
            ("collection-bounded", "it can only fall inside the window"),
            ("missing runs are not quiet days",
             "A gap in the run record is a gap in observation"),
            # Both were false from 14 August 2026, when a run began to keep a
            # result for each source. The limit is now stated with its date.
            ("per-source history has a first day",
             gp.source_history_text(self.stats)),
            ("run history is thin before it",
             "For earlier runs this corpus cannot show which sources were reached"),
            ("language is a source attribute",
             "It is an attribute of the source, inherited by every record"),
            ("english is unreviewed",
             "No human has checked either against the original"),
            ("several states not two", "Processing has several states, not two"),
            ("assessment only when analyzed",
             "meaningful only within the analyzed set"),
            ("false flag implies nothing",
             "must never be read as evidence that an unscreened record was "
             "assessed"),
            ("edition label is human",
             "label a PLA Watch edition"),
            ("hash is capture-time",
             "not a continuing integrity guarantee"),
            ("prompt version missing",
             "of the {:,} analyzed records".format(self.analyzed_count)),
            ("source attribution is based on stored records",
             "records assigned to that source in this corpus"),
            ("source counts are not volume",
             "not publication-volume counts"),
            ("institution concentration", "The corpus is concentrated in one "
                                          "institution"),
            ("empty captures", "records hold an empty body capture"),
            ("scrape time is not access time",
             "not a reader access date and not a publication time"),
        ):
            with self.subTest(warning=label):
                self.assertIn(fragment, flat, "missing warning: %s" % label)
        self.assertNotIn("first-writer-wins", flat)

    def test_no_raw_processing_enum_reaches_reader_facing_copy(self):
        """Codes are internal. Labels are the only strings a reader sees."""
        enums = ("not_selected", "awaiting_screening", "analysis_incomplete")
        for name, html in self._all_html().items():
            visible = re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.S)
            visible = re.sub(r"<[^>]+>", "", visible)
            for enum in enums:
                with self.subTest(page=name, enum=enum):
                    self.assertNotIn(enum, visible)

    # ── Counts equal direct queries ─────────────────────────────────────

    def test_every_displayed_count_equals_a_direct_query(self):
        corpus = self.corpus["corpus"]
        expected = {
            "total": len(corpus),
            # A body withheld from the public site is held, not an empty capture.
            "empty_text": sum(1 for r in corpus
                              if not (r.get("text_original") or "").strip()
                              and not r.get("china_text_withheld")
                              and r["source_slug"] != "sg_mindef_releases"
                              and not (r.get("vietnam") or {}).get("original_withheld")),
            "no_english": sum(1 for r in corpus
                              if not (r.get("title_english") or "").strip()),
            "analyzed": sum(1 for r in corpus if r["state"] == "analyzed"),
            "awaiting_screening": sum(1 for r in corpus
                                      if r["state"] == "awaiting_screening"),
            "analysis_incomplete": sum(1 for r in corpus
                                       if r["state"] == "analysis_incomplete"),
            "not_selected": sum(1 for r in corpus
                                if r["state"] == "not_selected"),
            "no_text": sum(1 for r in corpus if r["state"] == "no_text"),
            "stopped": sum(1 for r in corpus if r["state"] == "stopped"),
            "english_unfinished": sum(1 for r in corpus if r.get("korea_english_state")),
            "max_id": max(r["id"] for r in corpus),
            "outlets": len({r["source_name"] for r in corpus}),
        }
        for key, value in expected.items():
            with self.subTest(stat=key):
                self.assertEqual(self.stats[key], value)
        self.assertEqual(self.stats["backlog"],
                         expected["awaiting_screening"]
                         + expected["analysis_incomplete"]
                         + expected["no_text"] + expected["stopped"]
                         + expected["english_unfinished"])
        self.assertEqual(
            self.stats["prompt_version_missing"],
            sum(1 for r in corpus if r["state"] == "analyzed"
                and not (r.get("prompt_version") or "").strip()))
        # The states still sum to the declared snapshot.
        self.assertEqual(
            expected["analyzed"] + expected["not_selected"]
            + expected["awaiting_screening"] + expected["analysis_incomplete"]
            + expected["no_text"] + expected["stopped"]
            + expected["english_unfinished"],
            self.snapshot["expected_records"])

    def test_institution_concentration_is_computed_not_asserted(self):
        counts = Counter(r["institution"] for r in self.corpus["corpus"]
                         if r.get("institution"))
        name, n = counts.most_common(1)[0]
        self.assertEqual(self.stats["top_institution"], name)
        self.assertEqual(self.stats["top_institution_count"], n)
        self.assertEqual(self.stats["top_institution_pct"],
                         round(100.0 * n / len(self.corpus["corpus"]), 1))
        self.assertIn("%s%%" % self.stats["top_institution_pct"], self.html)

    def test_displayed_figures_appear_on_the_page_with_separators(self):
        flat = re.sub(r"\s+", " ", self.text)
        for key in ("total", "no_english", "empty_text", "analyzed",
                    "awaiting_screening", "backlog"):
            with self.subTest(stat=key):
                self.assertIn("{:,}".format(self.stats[key]), flat)

    def test_identifiers_never_carry_thousands_separators(self):
        """`max_id` is an identifier, not a count. The house rule is that the
        separator filter never touches ids."""
        self.assertIn(str(self.stats["max_id"]), self.html)
        self.assertNotIn("{:,}".format(self.stats["max_id"]), self.html)

    # ── Changelog ───────────────────────────────────────────────────────

    def test_the_changelog_leads_with_limitations_not_growth(self):
        headings = [h for h, _ in gp.snapshot_limits(self.stats)]
        self.assertEqual(headings[0], "A recorded collection interruption")
        self.assertEqual(headings[-1], "Snapshot and size")
        body = self.html.split('id="changelog"', 1)[1]
        self.assertLess(body.index("A recorded collection interruption"),
                        body.index("Snapshot and size"))

    def test_the_changelog_names_the_governed_interruption_from_run_data(self):
        gaps = gp.collection_gaps(self.corpus["run_days"])
        self.assertTrue(gaps, "the governed interruption is no longer derivable")
        self.assertEqual((gaps[0]["from"], gaps[0]["to"]),
                         ("2026-07-17", "2026-07-24"))
        flat = re.sub(r"\s+", " ", self.text)
        self.assertIn("No China Desk pipeline run is recorded on the UTC "
                      "dates 2026-07-17 through 2026-07-24", flat)

    def test_the_changelog_refuses_to_quantify_what_was_missed(self):
        flat = re.sub(r"\s+", " ", self.text)
        self.assertIn("neither reconstructed nor estimated", flat)
        self.assertIn("its absence is not evidence that nothing was published",
                      flat)

    def test_the_changelog_is_editorial_not_generated_history(self):
        """It is hand-maintained, and it is not the collection-health log."""
        flat = re.sub(r"\s+", " ", self.text)
        self.assertIn("hand-written record", flat)
        self.assertIn("not generated from repository history", flat)
        self.assertIn("not a collection-health log", flat)
        self.assertIn('href="coverage.html"', self.html)
        # No commit shas, no per-source reliability history.
        self.assertNotRegex(self.html, r"\b[0-9a-f]{7,40}\b")
        for invented in ("uptime", "reliability of", "% of runs succeeded"):
            with self.subTest(phrase=invented):
                self.assertNotIn(invented, flat)

    def test_the_changelog_counts_are_the_stats_counts(self):
        flat = re.sub(r"\s+", " ", self.text)
        changelog = flat.split("Corpus changelog", 1)[1]
        for key in ("backlog", "awaiting_screening", "no_english",
                    "empty_text", "total"):
            with self.subTest(stat=key):
                self.assertIn("{:,}".format(self.stats[key]), changelog)

    # ── Table semantics ─────────────────────────────────────────────────

    def test_new_tables_carry_captions_and_scoped_headers(self):
        """`<th([^>]*)>` also matches `<thead>` and captures "ead" — the same
        trap that produced a wrong header count at STOP 3. The lookahead keeps
        this counting real header cells."""
        for table in re.findall(r"<table[^>]*>.*?</table>", self.html, re.S):
            with self.subTest(table=table[:60]):
                self.assertIn("<caption>", table)
                cells = re.findall(r"<th(?![a-z])([^>]*)>", table)
                self.assertTrue(cells)
                for th in cells:
                    self.assertRegex(th, r'scope="(col|row)"')

    def test_the_dictionary_table_stacks_without_pseudo_labels(self):
        css = self.css_for()
        block = css.split("Corpus Guide", 1)[1]
        # `thead` moves off-screen, never out of the accessibility tree.
        self.assertIn(".dictionary thead { position: absolute; left: -9999px; }",
                      block)
        self.assertNotIn(".dictionary td::before", block)
        # Visible stacked labels are real markup, hidden above the breakpoint.
        self.assertIn(".d-key { display: none; }", block)
        self.assertIn('<span class="d-key">', self.html)

    def test_wide_tables_scroll_inside_their_own_container(self):
        for match in re.finditer(r"<table", self.html):
            before = self.html[:match.start()]
            self.assertGreater(before.rfind('<div class="table-scroll">'),
                               before.rfind("</div>"))


# ── STOP 4: snapshot-scoped citations ────────────────────────────────────────

#: Things a citation on this prototype may never contain. Each is a specific
#: fabrication someone would otherwise be tempted to add for completeness: an
#: identifier range over non-contiguous ids, a version for a corpus with no
#: release discipline, a resolver that does not exist, a place of publication
#: nobody recorded, an affiliation nobody claimed, an access date the pipeline
#: never captured, and the private preview route.
FORBIDDEN_IN_CITATIONS = (
    (r"[Rr]ecords\s+\d[\d,]*\s*[–-]\s*\d", "an identifier range"),
    (r"\bv0\.\d+\b", "a semantic version"),
    (r"\bdoi\b", "a DOI"),
    (r"\bdoi\.org\b", "a DOI resolver"),
    (r"\baccession\b", "an accession number"),
    (r"\baccessed\b", "a reader access date"),
    (r"\bretrieved\b", "a retrieval date"),
    (r"\bWashington\b|\bBeijing, ", "a place of publication"),
    (r"\bGeorge Washington University\b", "an affiliation"),
    (r"\bElliott School\b", "an affiliation"),
    (r"127\.0\.0\.1|localhost|/preview/", "the private preview route"),
    (r"\bPrincipal Analyst\b", "a superseded role title"),
)


class TestSnapshotScopedCitations(PreviewCase):
    """Three citation surfaces, all scoped to the declared snapshot.

    A citation is the one string that leaves this prototype and enters someone
    else's footnotes. Everything here is about what it may not silently
    substitute or invent.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.corpus = gp.load_corpus(TRACKED_DB)["corpus"]
        cls.by_id = {r["id"]: r for r in cls.corpus}
        cls.editions = gp.load_editions(REPO_ROOT)
        cls.guide = cls.page(cls, "corpus-guide.html")
        cls.weekly = cls.page(cls, "pla-watch.html")

    def record(self, rec_id):
        return (self.out / "record" / ("%d.html" % rec_id)).read_text(
            encoding="utf-8")

    def state_has_records_or_exact_zero(self, state):
        # Agree with first_in_state. On 19 Dec 2026 a Daily screened the whole
        # backlog, the one record left awaiting screening was a MINDEF page, and
        # these tests failed on main. Daily does not collect while they fail, so
        # no new record could have made them pass again.
        return (super().state_has_records_or_exact_zero(state)
                and any(r["state"] == state and r["source_slug"] != MINDEF_SOURCE_SLUG
                        for r in self.corpus))

    def first_in_state(self, state):
        # MINDEF pages are metadata-only and are asserted separately below.
        for rec in self.corpus:
            if (rec["state"] == state and rec["source_slug"] != MINDEF_SOURCE_SLUG):
                return rec["id"]
        raise AssertionError("no record in state %s" % state)

    def _all_html(self):
        return {str(p.relative_to(self.out)): p.read_text(encoding="utf-8")
                for p in sorted(self.out.rglob("*.html"))}

    # ── A. Corpus snapshot ──────────────────────────────────────────────

    def test_the_corpus_citation_is_exact(self):
        self.assertEqual(
            gp.corpus_citation("Test Title", gp.DECLARED_SNAPSHOT),
            "Test Title. Records archive, snapshot of "
            "%s. %s records. Benjamin Yang, Founder & Executive Director."
            % (gp.DECLARED_SNAPSHOT["date"],
               "{:,}".format(gp.DECLARED_SNAPSHOT["expected_records"])))

    def test_the_corpus_citation_is_rendered_and_copyable(self):
        expected = gp.corpus_citation("Test Title", self.snapshot)
        self.assertIn(
            '<p class="cite-text" id="cite-corpus">%s</p>'
            % markupsafe.escape(expected), self.guide)
        self.assertIn('data-copy="cite-corpus"', self.guide)

    def test_the_corpus_citation_derives_both_values_from_the_snapshot(self):
        """Not a second source of truth: change the declared object and the
        citation must follow it."""
        other = {"date": "2027-01-02", "expected_records": 4096}
        text = gp.corpus_citation("Work", other)
        self.assertIn("snapshot of 2027-01-02", text)
        self.assertIn("4,096 records", text)
        source = (REPO_ROOT / "site" / "preview"
                  / "generate_preview.py").read_text(encoding="utf-8")
        build_body = source.split("def build(", 1)[1]
        self.assertNotIn('data["totals"]["articles"]', build_body.split(
            "citation = ", 1)[1][:200])

    # ── B. Individual record ────────────────────────────────────────────

    def test_every_record_citation_uses_its_own_stored_values(self):
        """Not a sample: every stored record, every required field."""
        wrong = []
        for rec in self.corpus:
            cite = gp.record_citation(rec, "Test Title")
            for value in (rec["institution"], rec["source_name"],
                          rec["published_date"], rec["url"]):
                if str(value) not in cite["source_text"]:
                    wrong.append((rec["id"], value))
            if rec["source_slug"] == MINDEF_SOURCE_SLUG:
                # IPR's label is not a publisher title and is never quoted as one.
                if (rec["title_original"] in cite["source_text"]
                        or "Original title withheld under the source-use decision."
                        not in cite["source_text"]):
                    wrong.append((rec["id"], "mindef withheld title"))
            elif rec["title_original"]:
                if rec["title_original"] not in cite["source_text"]:
                    wrong.append((rec["id"], "original title"))
            elif "Original title withheld under the source-use decision." not in cite["source_text"]:
                wrong.append((rec["id"], "withheld title disclosure"))
            if "Record %d," % rec["id"] not in cite["as_held"]:
                wrong.append((rec["id"], "id"))
        self.assertEqual(wrong[:10], [])

    def test_no_record_citation_substitutes_the_english_title(self):
        """The substitution this whole surface exists to prevent.

        Every record is checked positively: the source-text block must quote
        the ORIGINAL title. The negative check — that the machine title is
        absent — is only meaningful where the two strings are genuinely
        different. For an English-language source the machine title is close to
        or contained in the original (Global Times record 2265 differs only by
        a leading quote mark), so absence there would be untestable rather than
        untrue.
        """
        compared = 0
        for rec in self.corpus:
            original = rec["title_original"]
            english = (rec.get("title_english") or "").strip()
            cite = gp.record_citation(rec, "Test Title")
            with self.subTest(record=rec["id"]):
                if rec["source_slug"] == MINDEF_SOURCE_SLUG:
                    self.assertIn("Original title withheld under the source-use decision.",
                                  cite["source_text"])
                    self.assertNotIn(original, cite["source_text"])
                    if english:
                        self.assertNotIn(english, cite["source_text"])
                    continue
                if not original:
                    self.assertIn(rec["source_slug"], ("vn_mps_foreign_affairs_vi", "vn_vpcp_official_documents_vi"))
                    self.assertEqual(rec["vietnam"]["source_family"], rec["source_slug"])
                    self.assertEqual(rec["vietnam"]["canonical_official_url"], rec["url"])
                    self.assertTrue(rec["vietnam"]["source_identity"])
                    self.assertRegex(rec["vietnam"]["rights_decision_sha256"], r"^[0-9a-f]{64}$")
                    self.assertIs(rec["vietnam"]["permissions"]["public_title_display"], False)
                    if rec["source_slug"] == "vn_vpcp_official_documents_vi":
                        proof = rec["vietnam"]["qa"]
                        self.assertIs(proof["second_pass"]["ok"], True)
                        number = proof["details"]["VPCP_DOCUMENT"]["bibliographic"]["document_number"]
                        self.assertIn("Official document " + number, cite["source_text"])
                    self.assertIn("Original title withheld under the source-use decision.",
                                  cite["source_text"])
                    self.assertNotIn(english, cite["source_text"])
                    continue
                self.assertIn('"%s."' % original, cite["source_text"])
                if english and english not in original:
                    compared += 1
                    self.assertNotIn(english, cite["source_text"])
        # The negative check must cover the bulk of the analyzed set, not a
        # handful of records that happened to qualify.
        # Once 4,400 retired sources were removed, a fixed 1,000-example
        # threshold exceeded the entire active 873-record corpus. Require
        # coverage of a MAJORITY of reviewed (analyzed) source titles.
        analyzed_count = sum(r["state"] == "analyzed"
                             and r["source_slug"] != MINDEF_SOURCE_SLUG
                             for r in self.corpus)
        self.assertGreater(compared, analyzed_count // 2)

    def test_the_rendered_source_text_block_quotes_the_original_title(self):
        for state in gp.STATE_ORDER:
            if not self.state_has_records_or_exact_zero(state):
                continue
            rec_id = self.first_in_state(state)
            rec = self.by_id[rec_id]
            html = self.record(rec_id)
            with self.subTest(state=state):
                if not rec["title_original"]:
                    self.assertIn("Original title withheld under the source-use decision.", html)
                else:
                    self.assertIn(str(markupsafe.escape(
                        '"%s."' % rec["title_original"])), html)

    def test_mindef_citations_disclose_the_withheld_title_and_state_history_only(self):
        mindef = [r for r in self.corpus if r["source_slug"] == MINDEF_SOURCE_SLUG]
        self.assertTrue(mindef)
        for rec in mindef:
            html = self.record(rec["id"])
            with self.subTest(record=rec["id"]):
                self.assertIn("Original title withheld under the source-use decision.", html)
                self.assertNotIn(str(markupsafe.escape('"%s."' % rec["title_original"])), html)
                self.assertIn("Historical processing status only.", html)
                self.assertNotIn("machine-generated and have not been reviewed", html)

    def test_all_record_pages_cite_their_own_dates_and_no_sitewide_figure(self):
        """A sitewide date or count would rewrite every Record in every Daily
        (DECISION_LOG 2026-12-23)."""
        sitewide = ("{:,} records".format(self.snapshot["expected_records"]),
                    "publication-freshness", "archive snapshot of")
        wrong = []
        for page in sorted((self.out / "record").glob("*.html")):
            if not page.stem.isdigit():
                continue
            html = page.read_text(encoding="utf-8")
            rec = self.by_id[int(page.stem)]
            held = "As held. Test Title, Record %d, collected %s" % (
                rec["id"], rec["scraped_at"][:10])
            if rec["state"] == "analyzed":
                held += ", analyzed %s" % rec["analyzed_at"][:10]
            if held + "." not in html or any(s in html for s in sitewide):
                wrong.append(page.name)
        self.assertEqual(wrong[:10], [])
        self.assertEqual(len([p for p in (self.out / "record").glob("*.html")
                              if p.stem.isdigit()]), self.corpus_size)

    def test_each_processing_state_receives_its_own_note(self):
        notes = gp.CITATION_PROCESSING_NOTES
        self.assertEqual(set(notes), set(gp.STATE_ORDER))
        self.assertEqual(len(set(notes.values())), len(notes),
                         "a blanket note is applied to more than one state")
        for state, expected in (
            ("analyzed", "machine-generated and have not been reviewed by a "
                         "human"),
            ("not_selected", "screened and not selected for analysis"),
            ("awaiting_screening", "has not been machine-screened"),
            ("analysis_incomplete", "No completed analysis is claimed"),
        ):
            with self.subTest(state=state):
                self.assertIn(expected, notes[state])
                if not self.state_has_records_or_exact_zero(state):
                    continue
                first = self.first_in_state(state)
                html = self.record(first)
                # An article published in English carries its own wording.
                rec = next(r for r in self.corpus if r["id"] == first)
                self.assertIn(markupsafe.escape(gp.processing_note(rec, notes)), html)
                if state != "analyzed":
                    self.assertIn(markupsafe.escape(notes[state]), html)
                # and no other state's note
                for other, text in notes.items():
                    if other != state:
                        self.assertNotIn(markupsafe.escape(text), html)

    def test_an_unscreened_record_is_never_told_it_was_analyzed(self):
        for state in ("not_selected", "awaiting_screening",
                      "analysis_incomplete"):
            if not self.state_has_records_or_exact_zero(state):
                continue
            html = self.record(self.first_in_state(state))
            with self.subTest(state=state):
                self.assertNotIn("machine-generated and have not been reviewed",
                                 html)

    def test_the_record_id_is_never_called_permanent(self):
        html = self.record(self.first_in_state("analyzed"))
        # Normalized: the denials sit in one wrapped paragraph, so a literal
        # match would depend on where the source line happens to break.
        block = re.sub(r"\s+", " ", html.split("Cite this record", 1)[1])
        for claim in ("permanent identifier", "DOI", "accession number",
                      "public permalink", "published route"):
            with self.subTest(claim=claim):
                self.assertIn(claim, block)   # each is explicitly denied
        self.assertNotRegex(block, r"permanently (?:available|resolvable)")
        self.assertNotIn('rel="canonical"', html)

    def test_no_prototype_route_or_canonical_link_is_published(self):
        for name, html in self._all_html().items():
            with self.subTest(page=name):
                self.assertNotIn('rel="canonical"', html)
        self.assertFalse((self.out / "sitemap.xml").exists())

    # ── C. Editions ─────────────────────────────────────────────────────

    def test_every_edition_citation_preserves_its_sidecar_values(self):
        """
        Was `test_all_thirteen_...`, which pinned a count that stopped being
        true when a fourteenth edition was added. The set is derived from the
        canonical sidecars instead.
        """
        canonical = gp.load_editions(REPO_ROOT)
        self.assertEqual(len(self.editions), len(canonical))
        self.assertGreaterEqual(len(self.editions), 13)
        for edition in self.editions:
            text = gp.edition_citation(edition)
            with self.subTest(edition=edition["slug"]):
                self.assertIn('"%s."' % edition["title"], text)
                self.assertIn("No. %s," % edition["issue"], text)
                self.assertIn("week ending %s." % gp.reader_date(
                    edition["date"]), text)
                self.assertTrue(text.endswith("%s." % edition["url"]))
                self.assertIn(markupsafe.escape(text), self.weekly)

    def test_no_edition_citation_carries_a_role_title(self):
        for edition in self.editions:
            text = gp.edition_citation(edition)
            with self.subTest(edition=edition["slug"]):
                self.assertTrue(text.startswith("Benjamin Yang. "))
                for role in ("Creator and Editor", "Principal Analyst",
                             "Editor,", "Analyst,"):
                    self.assertNotIn(role, text)

    def test_the_reader_date_follows_the_day_month_year_convention(self):
        """`DECISION_LOG.md` 2026-07-09: reader-facing week-ending labels read
        "4 July 2026". ISO stays in tabular and metadata contexts."""
        self.assertEqual(gp.reader_date("2026-08-08"), "8 August 2026")
        self.assertEqual(gp.reader_date("2026-05-09"), "9 May 2026")
        self.assertEqual(gp.reader_date("2026-01-31"), "31 January 2026")
        self.assertEqual(gp.reader_date("2026-07-04"), "4 July 2026")
        # No month-first form survives anywhere.
        for edition in self.editions:
            with self.subTest(edition=edition["slug"]):
                self.assertNotRegex(gp.edition_citation(edition),
                                    r"week ending [A-Z][a-z]+ \d{1,2}, \d{4}")

    def test_the_thirteenth_edition_citation_is_exact(self):
        top = [e for e in self.editions if e["issue"] == 13][0]
        self.assertEqual(
            gp.edition_citation(top),
            'Benjamin Yang. "The PLA Watch: Scarborough Shoal, Platform '
            'Disclosures, and the Limits of Anniversary Week." The PLA Watch, '
            'No. 13, week ending 8 August 2026. '
            '%s/the-pla-watch/posts/2026-08-08.html.' % gp.LIVE_BASE)

    def test_edition_issue_numbers_and_urls_are_unchanged(self):
        """The citation may not renumber or relocate a published edition."""
        for edition in self.editions:
            text = gp.edition_citation(edition)
            with self.subTest(edition=edition["slug"]):
                self.assertIn(gp.LIVE_BASE, text)
                self.assertIn("/the-pla-watch/posts/%s.html" % edition["slug"],
                              text)

    # ── Fabrication guards ──────────────────────────────────────────────

    def test_no_citation_contains_a_forbidden_element(self):
        texts = [gp.corpus_citation("Test Title",
                                    gp.DECLARED_SNAPSHOT)]
        texts += [gp.edition_citation(e) for e in self.editions]
        for state in gp.STATE_ORDER:
            # Empty active states still require safe synthetic citation
            # rendering; do not manufacture public article pages for them.
            rec = (self.by_id[self.first_in_state(state)]
                   if self.state_has_records_or_exact_zero(state)
                   else _fake_record(state=state))
            cite = gp.record_citation(rec, "Test Title")
            texts += [cite["source_text"], cite["as_held"], cite["note"]]
        for text in texts:
            for pattern, what in FORBIDDEN_IN_CITATIONS:
                with self.subTest(what=what, text=text[:48]):
                    self.assertIsNone(re.search(pattern, text, re.I),
                                      "citation contains %s" % what)

    def test_the_logical_fingerprint_never_becomes_reader_facing(self):
        digest = gp.DECLARED_SNAPSHOT["logical_sha256"]
        for name, html in self._all_html().items():
            with self.subTest(page=name):
                self.assertNotIn(digest, html)
        for asset in ("corpus-index.json", "citation.js", "browse.js"):
            with self.subTest(asset=asset):
                self.assertNotIn(
                    digest, (self.out / asset).read_text(encoding="utf-8"))

    def test_a_missing_citation_value_fails_the_build(self):
        for field, label in (("institution", "publishing institution"),
                             ("title_original", "original title"),
                             ("source_name", "source outlet"),
                             ("published_date", "source-stated publication"),
                             ("url", "original URL")):
            record = _fake_record(state="analyzed", **{field: None})
            with self.subTest(field=field):
                with self.assertRaises(gp.CitationDataMissing) as caught:
                    gp.record_citation(record, "Work")
                self.assertIn(label, str(caught.exception))

    def test_a_missing_edition_value_fails_the_build(self):
        good = dict(self.editions[0])
        for field in ("title", "issue", "date", "url"):
            broken = dict(good, **{field: None})
            with self.subTest(field=field):
                with self.assertRaises(gp.CitationDataMissing):
                    gp.edition_citation(broken)

    # ── Controls, budgets and script placement ──────────────────────────

    def test_citation_text_is_visible_without_javascript(self):
        """The text is ordinary markup. Only the buttons are enhancement."""
        for page, anchor in (("corpus-guide.html", "cite-corpus"),
                             ("pla-watch.html", "cite-edition-2026-08-08")):
            html = self.page(page)
            with self.subTest(page=page):
                self.assertRegex(
                    html, r'<p class="cite-text" id="%s">[^<]+</p>' % anchor)

    def test_copy_controls_ship_hidden_everywhere(self):
        for name, html in self._all_html().items():
            for button in re.findall(r"<button[^>]*data-copy[^>]*>", html):
                with self.subTest(page=name, button=button[:50]):
                    self.assertIn("hidden", button)

    def test_every_copy_button_targets_a_real_element_on_its_page(self):
        for name, html in self._all_html().items():
            ids = set(re.findall(r'\bid="([^"]+)"', html))
            for target in re.findall(r'data-copy="([^"]+)"', html):
                with self.subTest(page=name, target=target):
                    self.assertIn(target, ids)
            if re.search(r"data-copy=", html):
                self.assertIn('class="cite-status"', html)
                self.assertIn('aria-live="polite"', html)

    def test_no_page_loads_both_browse_js_and_citation_js(self):
        for name, html in self._all_html().items():
            with self.subTest(page=name):
                self.assertFalse("browse.js" in html and "citation.js" in html,
                                 "%s loads both page scripts" % name)

    def test_citation_js_loads_only_where_it_is_governed(self):
        loading = sorted(name for name, html in self._all_html().items()
                         if "citation.js" in html)
        self.assertIn("corpus-guide.html", loading)
        self.assertIn("pla-watch.html", loading)
        self.assertNotIn("archive.html", loading)
        records = [n for n in loading if n.startswith("record/")
                   and n.endswith(".html") and n[7:-5].isdigit()]
        self.assertEqual(len(records), self.corpus_size)

    def test_page_scripts_stay_within_budget(self):
        for asset in ("browse.js", "citation.js"):
            size = len((self.out / asset).read_bytes())
            with self.subTest(asset=asset):
                self.assertLessEqual(size, 10_000)

    def test_citation_js_never_writes_corpus_data_through_innerhtml(self):
        js = (self.out / "citation.js").read_text(encoding="utf-8")
        code = re.sub(r"/\*.*?\*/", " ", js, flags=re.S)
        for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML",
                       "document.write", "eval("):
            with self.subTest(banned=banned):
                self.assertNotIn(banned, code)
        self.assertIn("textContent", code)

    def test_citation_js_reads_the_rendered_element_not_a_duplicate(self):
        js = (self.out / "citation.js").read_text(encoding="utf-8")
        code = re.sub(r"/\*.*?\*/", " ", js, flags=re.S)
        self.assertIn("source.textContent", code)
        # No second copy of the citation to drift from what is displayed.
        self.assertNotIn("data-citation", code)
        self.assertNotIn("data-text", code)
        for name, html in self._all_html().items():
            with self.subTest(page=name):
                self.assertNotIn("data-citation", html)

    def test_citations_render_borderless(self):
        css = self.css_for()
        for selector in (r"\.cite-block", r"\.cite-text", r"\.cite-line"):
            block = re.search(selector + r"\s*\{([^{}]*)\}", css)
            with self.subTest(selector=selector):
                self.assertIsNotNone(block)
                self.assertNotIn("border", block.group(1))
                self.assertNotIn("background", block.group(1))
        for name, html in self._all_html().items():
            with self.subTest(page=name):
                self.assertNotIn('class="citation"', html)

    def test_slate_blue_never_marks_a_citation(self):
        """Slate-blue means a model produced this. A citation is authored."""
        css = self.css_for()
        users = re.findall(r'([^{}]+)\{[^{}]*var\(--machine-ink\)[^{}]*\}', css)
        for selector in " ".join(users).split(","):
            with self.subTest(selector=selector.strip()[:40]):
                self.assertNotIn("cite", selector)


class TestEditionCitationsAreIntegrated(PreviewCase):
    """One citation per existing edition, in one collapsed block.

    Since 2026-09-30 the compatibility page lists no issues: the catalog on
    Analysis does. Each citation keeps the anchor it has always had, inside a
    single native disclosure, with no title list or table beside it.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.html = cls.page(cls, "pla-watch.html")
        cls.editions = gp.load_editions(REPO_ROOT)
        cls.block = cls.html.split('<details class="ed-cite cite-all">', 1)[1]\
            .split("</details>", 1)[0]

    def test_every_edition_owns_exactly_one_citation(self):
        items = re.findall(r"<li>.*?</li>", self.block, re.S)
        self.assertEqual(len(items), len(self.editions))
        for item, edition in zip(items, self.editions):
            with self.subTest(edition=edition["slug"]):
                self.assertEqual(item.count('class="cite-text"'), 1)
                self.assertEqual(item.count("data-copy="), 1)
                self.assertIn(markupsafe.escape(gp.edition_citation(edition)),
                              item)
                self.assertIn('id="cite-edition-%s"' % edition["slug"], item)

    def test_no_citation_renders_outside_the_block(self):
        outside = self.html.replace(self.block, "")
        self.assertNotIn('class="cite-text"', outside)
        self.assertNotIn("data-copy=", outside)
        self.assertNotIn("cite-block", self.html)

    def test_the_page_lists_no_edition_titles_of_its_own(self):
        """A title appears once, inside its own citation, and nowhere else."""
        for edition in self.editions:
            escaped = str(markupsafe.escape(edition["title"]))
            with self.subTest(edition=edition["slug"]):
                self.assertEqual(self.html.count(escaped), 1)
        self.assertNotIn('id="edition-citations"', self.html)

    def test_the_page_keeps_one_h1_and_its_heading_order(self):
        self.assertEqual(len(re.findall(r"<h1[\s>]", self.html)), 1)
        levels = [int(m) for m in re.findall(r"<h([1-6])[\s>]", self.html)]
        for a, b in zip(levels, levels[1:]):
            self.assertLessEqual(b, a + 1)

    def test_citations_follow_the_collection_order(self):
        issues = [int(n) for n in re.findall(
            r"The PLA Watch, No\. (\d+),", self.block)]
        self.assertEqual(issues, [e["issue"] for e in self.editions])

    def test_the_disclosure_is_native_and_unscripted(self):
        js = (self.out / "citation.js").read_text(encoding="utf-8")
        code = re.sub(r"/\*.*?\*/", " ", js, flags=re.S)
        for token in ("details", "summary", "open"):
            with self.subTest(token=token):
                self.assertNotIn(token, code)
        self.assertIn("<summary>Citation text for the", self.html)

    def test_the_disclosure_carries_no_box_and_no_slate_blue(self):
        css = self.css_for()
        block = re.search(r"\.ed-cite\s*\{([^{}]*)\}", css)
        self.assertIsNotNone(block)
        self.assertNotIn("border", block.group(1))
        self.assertNotIn("background", block.group(1))
        summary = re.search(r"\.ed-cite > summary\s*\{([^{}]*)\}", css)
        self.assertNotIn("--machine-ink", summary.group(1))
        self.assertIn("min-height: 44px", summary.group(1))
        users = re.findall(r'([^{}]+)\{[^{}]*var\(--machine-ink\)[^{}]*\}', css)
        self.assertNotIn("ed-cite", " ".join(users))


class TestEnglishOutputIsMeasuredPerField(PreviewCase):
    """Three machine-output fields, each measured on its own.

    A single `no_english` figure was doing duty for the English title, the
    machine summary and the analysis model. Three fields can each be empty on
    2,140 records while disagreeing about WHICH 2,140, and one count would hide
    that. The combined sentence is earned by set equivalence, not by three
    totals that happen to match.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.corpus = gp.load_corpus(TRACKED_DB)["corpus"]
        cls.visible_ids = {r["id"] for r in cls.corpus}
        cls.sets = gp.english_output_sets(cls.corpus)
        cls.html = cls.page(cls, "corpus-guide.html")
        cls.flat = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", cls.html))

    def _sql(self, where):
        from scripts.reconcile_db import _read_only
        with _read_only(str(TRACKED_DB)) as con:
            # QA-held Korea source rows remain in the tracked database but
            # are deliberately absent from the public corpus. Compare only
            # the published population, while deriving the field predicate
            # independently from SQL.
            return ({r[0] for r in con.execute(
                "SELECT id FROM articles WHERE " + where).fetchall()}
                & self.visible_ids)

    def test_each_field_is_derived_from_its_own_column(self):
        for key, where in (
            ("empty_summary",
             "summary_english IS NULL OR TRIM(summary_english) = ''"),
            ("empty_model", "model_id IS NULL OR TRIM(model_id) = ''"),
            ("non_analyzed",
             "NOT (passed_relevance = 1 AND analyzed_at IS NOT NULL)"),
        ):
            with self.subTest(field=key):
                self.assertEqual(self.sets[key], self._sql(where),
                                 "%s disagrees with a direct query" % key)
        # A nonblank value may be invalid or bound to an old original. Use the
        # shared validity/version policy on raw SQL rows, rather than counting
        # a stale translation as a usable English title.
        from core.title_translation import english_title, receipts
        from scripts.reconcile_db import read_only
        import sqlite3
        with read_only(str(TRACKED_DB)) as con:
            con.row_factory = sqlite3.Row
            meta = receipts(con, metadata=True)
            rows = con.execute('SELECT a.id,a.title_original,a.title_english, '
                's.desk_id,s.language_tag FROM articles a JOIN sources s ON s.id=a.source_id')
            empty = set()
            for row in rows:
                raw = dict(row); raw.update(meta.get(row['id'], {}))
                if not (english_title(raw) or '').strip():
                    empty.add(row['id'])
        self.assertEqual(self.sets['empty_title'], empty & self.visible_ids)

    def test_set_equivalence_is_asserted_by_identity_not_by_count(self):
        """The permanent assertion the combined sentence depends on."""
        title = self.sets["empty_title"]
        identical = all(title == self.sets[other] for other in
                        ("empty_summary", "empty_model", "non_analyzed"))
        self.assertIs(self.sets["identical"], identical)

    def test_equal_totals_with_different_ids_never_earn_the_combined_claim(self):
        records = [_fake_record(id=1, title_english=None, summary_english='Synthetic summary',
                               model_id='synthetic-model', state='analyzed'),
                   _fake_record(id=2, title_english='Synthetic title only', state='not_selected')]
        sets = gp.english_output_sets(records)
        self.assertEqual(len(sets['empty_title']), len(sets['empty_summary']))
        self.assertNotEqual(sets['empty_title'], sets['empty_summary'])
        self.assertFalse(sets['identical'])

    def test_the_stats_expose_all_three_counts_separately(self):
        stats = gp.corpus_guide_stats(self.corpus,
                                      gp.load_corpus(TRACKED_DB)["run_days"])
        self.assertEqual(stats["no_english"], len(self.sets["empty_title"]))
        self.assertEqual(stats["no_summary"], len(self.sets["empty_summary"]))
        self.assertEqual(stats["no_model"], len(self.sets["empty_model"]))
        self.assertEqual(stats["non_analyzed"], len(self.sets["non_analyzed"]))
        self.assertIs(stats["english_sets_identical"], self.sets["identical"])

    def test_each_dictionary_row_cites_its_own_field_count(self):
        rows = {r["label"]: r for r in gp.dictionary_rows(
            gp.corpus_guide_stats(self.corpus,
                                  gp.load_corpus(TRACKED_DB)["run_days"]))}
        for label, key in (
                ("Machine-translated English title", "empty_title"),
                ("Machine summary", "empty_summary"),
                ("Analysis model", "empty_model")):
            with self.subTest(field=label):
                self.assertIn("{:,}".format(len(self.sets[key])),
                              rows[label]["absent"])
        # No row leans on another field's number.
        self.assertNotIn("the same", rows["Machine summary"]["absent"])

    def test_the_combined_sentence_is_rendered_only_when_sets_agree(self):
        if self.sets['identical']:
            self.assertIn("the same identifiers, not merely the same total", self.flat)
            self.assertIn("they are exactly the records outside the Analyzed state", self.flat)
        else:
            self.assertIn("These are not the same records", self.flat)
            self.assertNotIn("the same identifiers, not merely the same total", self.flat)

    def test_the_guide_renders_separate_counts_when_sets_disagree(self):
        """The false branch must be real, not decorative."""
        corpus = [dict(r) for r in self.corpus]
        before = gp.english_output_sets(corpus)
        # One analyzed record loses only its summary: the sets now differ by
        # one id while every total stays plausible.
        for rec in corpus:
            if (rec["state"] == "analyzed"
                    and rec["id"] not in before["empty_summary"]
                    and rec["id"] not in before["empty_title"]):
                rec["summary_english"] = ""
                break
        else:
            # The active corpus can contain only untranslated analyzed
            # records; a separate synthetic case still exercises this
            # invariant without asserting nonexistent live machine output.
            self.skipTest("no live analyzed record with both summary and English title")
        sets = gp.english_output_sets(corpus)
        self.assertFalse(sets["identical"])
        old_difference = before['empty_summary'] - before['empty_title']
        new_difference = sets['empty_summary'] - sets['empty_title']
        self.assertEqual(len(new_difference - old_difference), 1)
        self.assertTrue(old_difference <= new_difference)
        stats = gp.corpus_guide_stats(corpus,
                                      gp.load_corpus(TRACKED_DB)["run_days"])
        english = dict(gp.snapshot_limits(stats))["Most records carry no English "
                                                  "rendering"]
        self.assertIn("These are not the same records", english)
        self.assertNotIn("the same identifiers", english)


class TestInterruptionClaimIsMeasured(PreviewCase):
    """The changelog says material from the outage window is absent. That is a
    claim about stored data, so it is measured before it is printed."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.corpus = gp.load_corpus(TRACKED_DB)
        cls.stats = gp.corpus_guide_stats(
            cls.corpus["corpus"], cls.corpus["run_days"],
            cls.corpus["removals"], cls.corpus["source_results"])
        cls.flat = re.sub(r"\s+", " ", re.sub(
            r"<[^>]+>", " ", cls.page(cls, "corpus-guide.html")))

    def test_zero_records_carry_a_publication_date_in_the_window(self):
        """
        Scoped to China: the outage is a fact about China Desk's own
        pipeline. China Desk has zero source-stated publication dates in the
        window — that is the claim the rendered sentence makes and stands on.
        """
        from scripts.reconcile_db import _read_only
        with _read_only(str(TRACKED_DB)) as con:
            n = con.execute(
                "SELECT COUNT(*) FROM articles a "
                "  JOIN sources s ON s.id = a.source_id "
                " WHERE s.desk_id = 'china' "
                "   AND a.published_date >= ? AND a.published_date <= ?",
                (gp.OUTAGE_START, gp.OUTAGE_END)).fetchone()[0]
        self.assertEqual(n, 0)
        self.assertEqual(self.stats["outage_records_china"], n)

    def test_singapores_coincidental_dates_do_not_invalidate_the_china_claim(self):
        """
        Singapore holds records dated inside China's outage window — pure
        calendar coincidence, unrelated to China's pipeline history. The
        China-specific claim must hold regardless.
        """
        from scripts.reconcile_db import _read_only
        with _read_only(str(TRACKED_DB)) as con:
            sg_in_window = con.execute(
                "SELECT COUNT(*) FROM articles a "
                "  JOIN sources s ON s.id = a.source_id "
                " WHERE s.desk_id = 'singapore' "
                "   AND a.published_date >= ? AND a.published_date <= ?",
                (gp.OUTAGE_START, gp.OUTAGE_END)).fetchone()[0]
        self.assertGreater(sg_in_window, 0,
                           "fixture no longer exercises the coincidence "
                           "this test guards against")
        self.assertEqual(self.stats["outage_records_china"], 0)
        self.assertIn("No China Desk pipeline run is recorded", self.flat)

    def test_the_rendered_sentence_matches_the_measurement(self):
        self.assertIn("No China Desk pipeline run is recorded on the UTC "
                      "dates 2026-07-17 through 2026-07-24, and no China "
                      "Desk record in this snapshot carries a source-stated "
                      "publication date inside that window.", self.flat)
        # The claim is China Desk's, not the corpus's: the old, unscoped
        # wording must not appear anywhere on the page.
        self.assertNotIn("and no record in this snapshot carries a "
                         "source-stated publication date", self.flat)

    def test_a_window_holding_records_changes_the_sentence(self):
        """If the window ever holds China Desk records, claiming absence
        would be false."""
        stats = dict(self.stats, outage_records_china=5)
        text = dict(gp.snapshot_limits(stats))["A recorded collection interruption"]
        self.assertIn("nonetheless holds 5 China Desk records", text)
        self.assertNotIn("and no China Desk record in this snapshot "
                         "carries", text)


class TestHostileTitlesStayInertInCitations(unittest.TestCase):
    """A stored title is source data and may contain anything at all."""

    def test_a_hostile_title_is_escaped_inside_its_citation(self):
        import sqlite3
        hostile = ('<img src=x onerror=alert(1)><script>window.x=1</script>'
                   '"><b>bold</b>')
        tmp = Path(tempfile.mkdtemp(prefix="hostile-cite-"))
        try:
            db = tmp / "hostile.db"
            shutil.copy(TRACKED_DB, db)
            con = sqlite3.connect(db)
            rec_id = con.execute(
                "SELECT a.id FROM articles a JOIN sources s ON s.id=a.source_id "
                "WHERE s.desk_id='china' ORDER BY a.id DESC LIMIT 1"
            ).fetchone()[0]
            con.execute("UPDATE articles SET title_original=? WHERE id=?",
                        (hostile, rec_id))
            con.commit()
            con.close()
            snapshot = dict(gp.snapshot_from_corpus(db), logical_sha256=None)
            out = tmp / "build"
            gp.build(out, "Test Title", db, snapshot=snapshot)

            page = (out / "record" / ("%d.html" % rec_id)).read_text(
                encoding="utf-8")
            block = page.split("Cite this record", 1)[1]
            # Present verbatim as data, inert as markup.
            self.assertIn("&lt;img src=x", block)
            self.assertNotIn("<img src=x", block)
            self.assertNotIn("<script>window.x=1</script>", block)
            self.assertNotIn("<b>bold</b>", block)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestCitationCopyBehaviour(PreviewCase):
    """Behavioural proof, in a real browser, of the three states that matter.

    Source-level assertions can show a failure branch exists. Only running it
    shows that a rejected clipboard write produces an honest message rather
    than a silent no-op that looks like success.

    Offline: a loopback HTTP server on an ephemeral port. No network.
    """

    #: Rejects every write, the way a browser does when the clipboard
    #: permission is denied or the page is not a secure context.
    DENY_CLIPBOARD = """
        Object.defineProperty(navigator, 'clipboard', {
          configurable: true,
          value: { writeText: function () {
            return Promise.reject(new Error('denied'));
          } }
        });
    """

    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:                                   # pragma: no cover
            raise unittest.SkipTest("playwright not installed")
        super().setUpClass()
        import functools
        import http.server
        import socketserver
        import threading

        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a):
                pass

        handler = functools.partial(Quiet, directory=str(cls.out))
        socketserver.TCPServer.allow_reuse_address = True
        cls.httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        # The package can be installed while the browser binary is not:
        # `pip install playwright` does not fetch chromium, and the pull-request
        # workflow deliberately installs no browser. Skip cleanly there rather
        # than erroring — the daily workflow runs `playwright install chromium`
        # before this suite, so these assertions are still enforced before any
        # production render.
        cls._pw = sync_playwright().start()
        try:
            cls.browser = cls._pw.chromium.launch()
        except Exception as exc:                              # pragma: no cover
            cls._pw.stop()
            raise unittest.SkipTest(
                "chromium not available (%s); run `playwright install chromium`"
                % type(exc).__name__)
        cls.expected = gp.corpus_citation("Test Title", cls.snapshot)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "browser"):
            cls.browser.close()
            cls._pw.stop()
            cls.httpd.shutdown()
            cls.httpd.server_close()
        super().tearDownClass()

    def url(self, path):
        return "http://127.0.0.1:%d/%s" % (self.port, path)

    def test_a_successful_copy_puts_the_exact_citation_on_the_clipboard(self):
        context = self.browser.new_context(
            permissions=["clipboard-read", "clipboard-write"])
        try:
            page = context.new_page()
            page.goto(self.url("corpus-guide.html"), wait_until="load")
            page.wait_for_timeout(300)
            button = page.query_selector('button[data-copy="cite-corpus"]')
            self.assertFalse(button.is_hidden(),
                             "the control was never revealed")
            button.click()
            page.wait_for_timeout(400)
            self.assertEqual(
                page.evaluate("() => navigator.clipboard.readText()"),
                self.expected)
            self.assertEqual(
                page.eval_on_selector(".cite-status", "el => el.textContent"),
                "Citation copied to the clipboard.")
            self.assertEqual(button.inner_text().strip(), "Copied")
        finally:
            context.close()

    def test_a_failed_copy_says_so_and_points_at_the_visible_text(self):
        context = self.browser.new_context()
        try:
            context.add_init_script(self.DENY_CLIPBOARD)
            page = context.new_page()
            page.goto(self.url("corpus-guide.html"), wait_until="load")
            page.wait_for_timeout(300)
            button = page.query_selector('button[data-copy="cite-corpus"]')
            button.click()
            page.wait_for_timeout(400)
            message = page.eval_on_selector(".cite-status",
                                            "el => el.textContent")
            # Honest: names the failure and points at the still-selectable text.
            self.assertIn("Copy failed", message)
            self.assertIn("selectable", message)
            self.assertNotIn("copied to the clipboard", message)
            self.assertEqual(button.inner_text().strip(), "Copy failed")
            # The citation itself is untouched and still readable.
            self.assertEqual(
                page.eval_on_selector("#cite-corpus", "el => el.textContent"),
                self.expected)
        finally:
            context.close()

    def test_the_failure_remedy_is_visible_not_screen_reader_only(self):
        """The message says "select it and copy it manually". That instruction
        is useless to a sighted reader if only a screen reader receives it, so
        the status line is rendered rather than visually hidden."""
        context = self.browser.new_context()
        try:
            context.add_init_script(self.DENY_CLIPBOARD)
            page = context.new_page()
            page.goto(self.url("corpus-guide.html"), wait_until="load")
            page.wait_for_timeout(300)
            page.click('button[data-copy="cite-corpus"]')
            page.wait_for_timeout(400)
            self.assertTrue(page.is_visible(".cite-status"))
            box = page.eval_on_selector(
                ".cite-status",
                "el => { const r = el.getBoundingClientRect();"
                " return {w: r.width, h: r.height}; }")
            self.assertGreater(box["w"], 100)
            self.assertGreater(box["h"], 10)
        finally:
            context.close()

    def test_each_block_carries_its_own_status_line(self):
        """A page-level region would announce a result far from the control
        that produced it. Analysis carries one control per edition, so the
        expected count is derived from the canonical sidecars."""
        _editions = len(gp.load_editions(REPO_ROOT))
        for page_name, expected in (("corpus-guide.html", 1),
                                    ("pla-watch.html", _editions)):
            html = self.page(page_name)
            with self.subTest(page=page_name):
                self.assertEqual(html.count('class="cite-status"'), expected)
                self.assertEqual(html.count("data-copy="), expected)
                self.assertNotIn('class="visually-hidden" id="cite-status"',
                                 html)

    def test_both_outcomes_are_announced_in_a_polite_live_region(self):
        context = self.browser.new_context()
        try:
            page = context.new_page()
            page.goto(self.url("corpus-guide.html"), wait_until="load")
            region = page.query_selector(".cite-status")
            self.assertEqual(region.get_attribute("aria-live"), "polite")
            self.assertEqual(region.get_attribute("role"), "status")
            # Empty until something happens: no announcement on load.
            self.assertEqual(region.inner_text().strip(), "")
        finally:
            context.close()

    def test_the_copy_button_is_reachable_and_operable_by_keyboard(self):
        context = self.browser.new_context(
            permissions=["clipboard-read", "clipboard-write"])
        try:
            page = context.new_page()
            page.goto(self.url("corpus-guide.html"), wait_until="load")
            page.wait_for_timeout(300)
            page.focus('button[data-copy="cite-corpus"]')
            self.assertEqual(
                page.evaluate(
                    "() => document.activeElement.getAttribute('data-copy')"),
                "cite-corpus")
            page.keyboard.press("Enter")
            page.wait_for_timeout(400)
            self.assertEqual(
                page.evaluate("() => navigator.clipboard.readText()"),
                self.expected)
        finally:
            context.close()

    def test_without_javascript_the_text_shows_and_no_control_appears(self):
        context = self.browser.new_context(java_script_enabled=False)
        try:
            page = context.new_page()
            page.goto(self.url("corpus-guide.html"), wait_until="load")
            self.assertTrue(page.is_visible("#cite-corpus"))
            self.assertTrue(page.eval_on_selector(
                "#cite-corpus", "el => el.textContent.length > 40"))
            visible = page.eval_on_selector_all(
                "button[data-copy]",
                "els => els.filter(e => e.offsetParent !== null).length")
            self.assertEqual(visible, 0, "a copy control rendered without JS")
        finally:
            context.close()

    def test_edition_disclosures_open_and_expose_citations_without_js(self):
        """`<details>` is the whole mechanism. With scripting off the summary
        still opens the disclosure and the citation becomes readable text."""
        context = self.browser.new_context(java_script_enabled=False)
        try:
            page = context.new_page()
            page.goto(self.url("pla-watch.html"), wait_until="load")
            # Web fonts can settle after load and move a disclosure while
            # Playwright scrolls to click it, especially on the Linux runner.
            page.evaluate("() => document.fonts.ready")
            # The first row is whatever edition leads, not a pinned date.
            _lead_slug = gp.load_editions(REPO_ROOT)[0]["slug"]
            anchor = "#cite-edition-%s" % _lead_slug
            # Closed to begin with, and its text is not on screen.
            self.assertFalse(page.is_visible(anchor))
            _editions = len(gp.load_editions(REPO_ROOT))
            summaries = page.query_selector_all("details.ed-cite > summary")
            # One collapsed block holds every citation (the page is a bridge).
            self.assertEqual(len(summaries), 1)
            page.locator("details.ed-cite > summary").first.click()
            self.assertTrue(page.is_visible(anchor))
            self.assertEqual(
                page.eval_on_selector(anchor, "el => el.textContent"),
                gp.edition_citation(gp.load_editions(REPO_ROOT)[0]))
            # Still no operative control anywhere on the page.
            self.assertEqual(page.eval_on_selector_all(
                "button[data-copy]",
                "els => els.filter(e => e.offsetParent !== null).length"), 0)
            # Every one of them opens on its own.
            page.eval_on_selector_all(
                "details.ed-cite", "els => els.forEach(e => e.open = true)")
            self.assertEqual(page.eval_on_selector_all(
                "details.ed-cite .cite-text",
                "els => els.filter(e => e.offsetParent !== null).length"),
                _editions)
        finally:
            context.close()

    def test_the_edition_disclosure_is_keyboard_operable_without_js(self):
        """No custom key handling: a native summary is focusable and toggles on
        Enter, which is exactly why it was used instead of a scripted widget."""
        context = self.browser.new_context(java_script_enabled=False)
        try:
            page = context.new_page()
            page.goto(self.url("pla-watch.html"), wait_until="load")
            # The first row is whatever edition leads, not a pinned date.
            _lead_slug = gp.load_editions(REPO_ROOT)[0]["slug"]
            anchor = "#cite-edition-%s" % _lead_slug
            page.focus("details.ed-cite:first-of-type > summary")
            self.assertEqual(
                page.evaluate("() => document.activeElement.tagName"),
                "SUMMARY")
            page.keyboard.press("Enter")
            self.assertTrue(page.is_visible(anchor))
            page.keyboard.press("Enter")
            self.assertFalse(page.is_visible(anchor))
        finally:
            context.close()

    def test_the_copy_button_inside_a_disclosure_works_by_keyboard(self):
        context = self.browser.new_context(
            permissions=["clipboard-read", "clipboard-write"])
        try:
            page = context.new_page()
            page.goto(self.url("pla-watch.html"), wait_until="load")
            # The first row is whatever edition leads, not a pinned date.
            _lead_slug = gp.load_editions(REPO_ROOT)[0]["slug"]
            page.wait_for_timeout(300)
            page.click("details.ed-cite:first-of-type > summary")
            button = page.query_selector(
                'button[data-copy="cite-edition-%s"]' % _lead_slug)
            self.assertFalse(button.is_hidden(),
                             "the control was never revealed")
            page.focus('button[data-copy="cite-edition-%s"]' % _lead_slug)
            page.keyboard.press("Enter")
            page.wait_for_timeout(400)
            self.assertEqual(
                page.evaluate("() => navigator.clipboard.readText()"),
                gp.edition_citation(gp.load_editions(REPO_ROOT)[0]))
            self.assertIn("copied", page.eval_on_selector(
                ".cite-status", "el => el.textContent").lower())
        finally:
            context.close()

    def test_a_record_page_reveals_both_blocks_independently(self):
        context = self.browser.new_context(
            permissions=["clipboard-read", "clipboard-write"])
        try:
            corpus = gp.load_corpus(TRACKED_DB)["corpus"]
            rec = next(r for r in corpus if r["state"] == "analyzed"
                       and r["source_slug"] != MINDEF_SOURCE_SLUG)
            page = context.new_page()
            page.goto(self.url("record/%d.html" % rec["id"]),
                      wait_until="load")
            page.wait_for_timeout(300)
            page.click('button[data-copy="cite-as-held"]')
            page.wait_for_timeout(400)
            copied = page.evaluate("() => navigator.clipboard.readText()")
            self.assertIn("Record %d," % rec["id"], copied)
            self.assertNotIn("Source text.", copied)
            page.click('button[data-copy="cite-source-text"]')
            page.wait_for_timeout(400)
            copied = page.evaluate("() => navigator.clipboard.readText()")
            self.assertIn(rec["title_original"], copied)
            self.assertNotIn("As held.", copied)
        finally:
            context.close()


class TestShardLedeGrammar(PreviewCase):
    """The shard lede must read as English on every generated page.

    `trim_blocks` removes the newline that follows a block tag, so a line break
    placed immediately after `{% if paginated %}` glued "records" to "on this
    page" — "50 recordson this page" — on all 74 shards, from STOP 2 until it
    was caught by visual inspection at STOP 5. Byte budgets, link checks and
    house-style guards all passed straight over it, because none of them reads
    the sentence.

    These tests read AUTHORED copy only. Stored source text is excluded: real
    captures contain their own run-together artifacts ("demonstratingshared" in
    record 1853), which are source data preserved verbatim and are not this
    template's business.
    """

    #: The exact authored sentence, with counts as placeholders.
    UNPAGINATED = "{n} record{s}, by the publication date each source stated."
    PAGINATED = ("{n} record{s} on this page, of {total} in the week, "
                 "by the publication date each source stated.")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.data = gp.load_corpus(TRACKED_DB)
        cls.weeks = {w["start"]: w for w in cls.data["weeks"]}
        cls.shards = sorted(cls.out.glob("week-*.html"))

    def lede(self, path: Path) -> str:
        """The authored lede, whitespace-normalized, tags and entities gone."""
        html = path.read_text(encoding="utf-8")
        block = re.search(r'<p class="lede">(.*?)</p>', html, re.S)
        self.assertIsNotNone(block, "%s has no lede" % path.name)
        text = re.sub(r"<[^>]+>", "", block.group(1))
        return re.sub(r"\s+", " ", markupsafe.Markup(text).unescape()).strip()

    def _week_for(self, path: Path):
        start = re.match(r"week-(\d{4}-\d{2}-\d{2})", path.stem).group(1)
        return self.weeks[start]

    def _page_count(self, path: Path) -> int:
        html = path.read_text(encoding="utf-8")
        return len(re.findall(r'<li class="record-row[" ]', html))

    def test_every_shard_lede_is_exactly_the_authored_sentence(self):
        """Every shard, reconstructed from its own real page count."""
        self.assertEqual(len(self.shards), self.shard_count)
        for path in self.shards:
            week = self._week_for(path)
            n = self._page_count(path)
            paginated = "Page 1 of" in path.read_text(encoding="utf-8") or \
                        re.search(r"Page \d+ of \d+",
                                  path.read_text(encoding="utf-8"))
            tmpl = self.PAGINATED if paginated else self.UNPAGINATED
            expected = tmpl.format(n="{:,}".format(n),
                                   s="" if n == 1 else "s",
                                   total="{:,}".format(week["count"]))
            with self.subTest(shard=path.name):
                self.assertEqual(self.lede(path), expected)

    def test_no_shard_lede_runs_two_words_together(self):
        for path in self.shards:
            with self.subTest(shard=path.name):
                lede = self.lede(path)
                self.assertNotIn("recordson", lede)
                self.assertNotIn("records on this page, of  ", lede)
                # No collapsed word boundary anywhere in the sentence.
                self.assertIsNone(
                    re.search(r"[a-z](?:on this page|in the week)", lede),
                    lede)
                self.assertNotIn("  ", lede)

    def test_the_run_together_form_is_absent_from_authored_shard_copy(self):
        """Scoped to authored text: stored captures are not touched."""
        for path in self.shards:
            authored = _authored_text(path.read_text(encoding="utf-8"),
                                      path.name)
            with self.subTest(shard=path.name):
                self.assertNotIn("recordson", authored)

    def test_stored_extraction_artifacts_are_left_alone(self):
        """The guard above must not be a licence to edit source text.

        Record 1853's stored body contains "demonstratingshared" — an
        extraction artifact in captured source data. It stays exactly as
        stored, and is excluded from authored copy rather than corrected.
        """
        page = self.out / "record" / "1853.html"
        if not page.exists():
            self.skipTest("record 1853 not in this corpus")
        html = page.read_text(encoding="utf-8")
        self.assertIn("demonstratingshared", html)
        self.assertNotIn("demonstratingshared", _authored_text(html,
                                                               "record/1853.html"))

    def test_all_four_grammar_branches_render_correctly(self):
        """Paginated/unpaginated x singular/plural.

        The live corpus paginates every week, so the unpaginated and singular
        branches exist only here. Rendering the template directly covers them
        without inventing corpus data.
        """
        from jinja2 import Environment, FileSystemLoader
        env = Environment(loader=FileSystemLoader(str(gp.TEMPLATES)),
                          autoescape=True, trim_blocks=True,
                          lstrip_blocks=True)
        env.filters["count"] = (
            lambda n: "{:,}".format(n) if isinstance(n, int) else n)
        for name in ("status_label", "status_prose", "source_type_label"):
            env.filters[name] = lambda v: v
        env.filters["reader_date"] = gp.reader_date
        tmpl = env.get_template("corpus_week.html")

        def render(page_count, paginated, total):
            week = {"start": "2026-06-01", "end": "2026-06-07",
                    "count": total, "run_dates": 2, "annotation": None,
                    "annotation_note": None, "path": "week-2026-06-01.html"}
            html = tmpl.render(
                page="corpus.html", week=week, records=[],
                page_count=page_count, paginated=paginated, page_no=1,
                page_total=2 if paginated else 1, prev_path=None,
                next_path=None, title="T", tagline="x", corpus_eyebrow="x",
                maintainer=gp.MAINTAINER, snapshot=gp.DECLARED_SNAPSHOT,
                run_status=None, snapshot_label="s", citation="c")
            block = re.search(r'<p class="lede">(.*?)</p>', html, re.S)
            text = re.sub(r"<[^>]+>", "", block.group(1))
            return re.sub(r"\s+", " ",
                          markupsafe.Markup(text).unescape()).strip()

        cases = [
            (266, False, 266,
             "266 records, by the publication date each source stated."),
            (1, False, 1,
             "1 record, by the publication date each source stated."),
            (50, True, 61,
             "50 records on this page, of 61 in the week, by the publication "
             "date each source stated."),
            (1, True, 61,
             "1 record on this page, of 61 in the week, by the publication "
             "date each source stated."),
        ]
        for page_count, paginated, total, expected in cases:
            with self.subTest(page_count=page_count, paginated=paginated):
                self.assertEqual(render(page_count, paginated, total),
                                 expected)

    def test_the_literal_space_is_in_the_template_not_a_post_fix(self):
        """The boundary space must be authored, not patched in afterwards."""
        src = (REPO_ROOT / "site" / "preview" / "templates"
               / "corpus_week.html").read_text(encoding="utf-8")
        self.assertIn("{% if paginated %} on this page,", src)
        for cheat in ("|safe", "&nbsp;", " ", ".replace("):
            with self.subTest(cheat=cheat):
                self.assertNotIn(cheat, src)
        generator = (REPO_ROOT / "site" / "preview"
                     / "generate_preview.py").read_text(encoding="utf-8")
        self.assertNotIn("recordson", generator)
        # No CSS-generated content supplies the words. Comments are stripped
        # first — the stylesheet's own prose says "appears nowhere on this
        # page", which is documentation, not a `content:` declaration.
        css = re.sub(r"/\*.*?\*/", " ",
                     self.css_for(),
                     flags=re.S)
        for value in re.findall(r"content:\s*([^;}]+)", css):
            with self.subTest(content=value.strip()):
                self.assertNotRegex(value, r"page|record|week")

    def test_the_shard_set_is_structurally_unchanged(self):
        """The repair touched copy only: routes, pagination and reachability
        must be exactly what they were."""
        self.assertEqual(len(self.shards), self.shard_count)
        linked = set()
        for path in self.shards:
            html = path.read_text(encoding="utf-8")
            linked.update(int(m) for m in
                          re.findall(r'href="record/(\d+)\.html"', html))
        corpus_ids = {r["id"] for r in self.data["corpus"]}
        self.assertEqual(linked, corpus_ids)
        self.assertEqual(len(linked), self.corpus_size)

    def test_every_record_appears_exactly_once_across_the_shard_set(self):
        seen = []
        for path in self.shards:
            html = path.read_text(encoding="utf-8")
            seen += [int(m) for m in
                     re.findall(r'href="record/(\d+)\.html"', html)]
        self.assertEqual(len(seen), self.corpus_size,
                         "a record is duplicated or missing")
        self.assertEqual(len(set(seen)), self.corpus_size)

    def test_pagination_links_still_resolve(self):
        for path in self.shards:
            html = path.read_text(encoding="utf-8")
            for href in re.findall(r'href="(week-[^"#]+\.html)"', html):
                with self.subTest(shard=path.name, href=href):
                    self.assertTrue((self.out / href).exists())

    def test_every_shard_is_reachable_from_the_index_without_javascript(self):
        index = (self.out / "corpus.html").read_text(encoding="utf-8")
        first_pages = set(re.findall(r'href="(week-[^"#]+\.html)"', index))
        reached, frontier = set(), set(first_pages)
        while frontier:
            name = frontier.pop()
            if name in reached:
                continue
            reached.add(name)
            html = (self.out / name).read_text(encoding="utf-8")
            frontier |= {h for h in
                         re.findall(r'href="(week-[^"#]+\.html)"', html)
                         if h not in reached}
        self.assertEqual(reached, {p.name for p in self.shards})


class TestStop4RoutesAreIntact(PreviewCase):
    """STOP 4 added one page and one script. Nothing else moved.

    The Corpus Guide and the citation controls touch templates that every
    record and every shard render through, so the cheapest way for this work to
    have gone wrong is a route quietly disappearing. These numbers are the
    accepted STOP 3 tree plus exactly the two files STOP 4 is authorized to
    add.
    """

    #: Derived from the corpus under test rather than pinned. These were
    #: literals until 2026-08-23, when a corpus advance turned every one of them
    #: into a production outage: the daily workflow runs this suite before
    #: collecting, so a stale literal blocked the pipeline that would have
    #: refreshed it. What they actually assert — every record has a route, every
    #: week has a shard — is true of any corpus.
    @property
    def RECORD_PAGES(self):
        return self.corpus_size

    @property
    def WEEK_SHARDS(self):
        return self.shard_count

    def test_every_record_route_still_exists(self):
        pages = sorted(p for p in (self.out / "record").glob("*.html")
                       if p.stem.isdigit())
        self.assertEqual(len(pages), self.RECORD_PAGES)
        corpus = gp.load_corpus(TRACKED_DB)["corpus"]
        stored = {r["id"] for r in corpus}
        rendered = {int(p.stem) for p in pages}
        self.assertEqual(rendered, stored,
                         "the record routes no longer match the stored ids")

    def test_every_week_shard_route_still_exists(self):
        shards = sorted(self.out.glob("week-*.html"))
        self.assertEqual(len(shards), self.WEEK_SHARDS)

    def test_the_only_new_routes_are_the_guide_and_its_script(self):
        top = {p.name for p in self.out.iterdir() if p.is_file()}
        self.assertIn("corpus-guide.html", top)
        self.assertIn("citation.js", top)
        # Nothing was renamed away underneath the new page.
        for kept in ("index.html", "archive.html", "corpus.html",
                     "coverage.html", "sources.html", "pla-watch.html",
                     "methodology.html", "about.html", "desks.html",
                     "china.html", "japan.html", "browse.js", "styles.css",
                     "corpus-index.json"):
            with self.subTest(route=kept):
                self.assertIn(kept, top)

    def test_the_generated_file_count_is_the_snapshot_tree_plus_one_page(self):
        """
        The tree is one file per record, one per week shard, and a fixed set of
        top-level pages. Asserted as that relationship rather than as a total,
        because the total moves with the corpus and the relationship does not.
        """
        files = [p for p in self.out.rglob("*") if p.is_file()]
        top = [q for q in self.out.iterdir() if q.is_file()]
        sources = [q for q in (self.out / "source").iterdir() if q.is_file()]
        # `cover/` joined the tree on 2026-08-27: one PNG per published
        # edition, copied in so a build is self-contained rather than pointing
        # across at the carried-forward series. Its manifest, covers.json, is a
        # top-level file and is already inside `top`.
        covers = [q for q in (self.out / "cover").iterdir() if q.is_file()] \
            if (self.out / "cover").is_dir() else []
        # `atmosphere/` joined the tree on 2026-08-30: the single duotone veil
        # image the home page paints behind its hero. Its manifest,
        # atmosphere.json, is a top-level file and is already inside `top`.
        atmosphere = [q for q in (self.out / "atmosphere").iterdir() if q.is_file()] \
            if (self.out / "atmosphere").is_dir() else []
        # Week shards are top-level files, so they are already inside `top`.
        # Individually owner-released Korean original pages (and reviewed
        # English pages, if any) are additional nested public routes, not
        # unexpected output files. Their counts are source-registry governed.
        from core.korea_published_originals import read_release_index
        from core.korea_english_publication import public_registry
        registered_korean_originals = len(read_release_index())
        reviewed_english_pages = 2 * len(public_registry())
        # D3: released explanations plus metadata-only official-link parents.
        from core.daily_machine_records import load_all as load_machine_records
        machine_paths = {r["record_path"] for r in load_machine_records(TRACKED_DB)}
        self.assertEqual(
            {"record/" + p.name for p in (self.out / "record").glob("source-*.html")},
            machine_paths,
            "machine-explanation routes must match released source records")
        from core.staff_directory import load_staff
        staff = load_staff(REPO_ROOT / "site/preview/staff.json")
        self.assertEqual(sorted(q.name for q in (self.out / "authors").glob("*.html")),
                         sorted(p["slug"] + ".html" for p in staff))
        # Official-link month pages (2026-11-21) are nested routes under
        # `<desk>-official-links/`; their hubs are top-level and already in
        # `top`. Derived from the readbacks' own DB queries, never a literal.
        from core import official_link_index as link_index
        from scripts.verify_korea_official_link_index import korea_index_rows
        from scripts.verify_regional_source_index_readback import (
            load_admitted_links as regional_admitted)
        from scripts.verify_us_official_link_index import merged_rows, us_group_rows
        from core.daily_machine_records import load_all
        index_months = set()
        index_rows = (("indonesia", regional_admitted(TRACKED_DB, "indonesia")),
                      ("korea", korea_index_rows(TRACKED_DB)),
                      ("philippines", regional_admitted(TRACKED_DB, "philippines")),
                      ("us-indopacific", merged_rows(us_group_rows(TRACKED_DB))),
                      ("japan", regional_admitted(TRACKED_DB, "japan")),
                      ("vietnam", regional_admitted(TRACKED_DB, "vietnam")),
                      ("singapore", [r for r in load_all(TRACKED_DB)
                                     if r["desk_id"] == "singapore"]))
        # Every desk the renderer indexes is counted here, so a desk that
        # gains month pages cannot pass as unexplained output files.
        self.assertEqual(sorted(d for d, _ in index_rows),
                         sorted(link_index.INDEX_DESKS))
        for desk, rows in index_rows:
            expected = {r for r in link_index.index_routes(desk, rows) if "/" in r}
            folder = self.out / link_index.month_dir(desk)
            built = ({link_index.month_dir(desk) + "/" + q.name
                      for q in folder.iterdir() if q.is_file()}
                     if folder.is_dir() else set())
            self.assertEqual(built, expected,
                             "official-link month routes must match admitted rows")
            index_months |= expected
        self.assertEqual(len(files),
                         self.corpus_size + len(top) + len(sources) + len(staff)
                         + len(covers) + len(atmosphere)
                         + registered_korean_originals + reviewed_english_pages
                         + len(machine_paths) + len(index_months)
                         + len([q for q in (self.out / "assets").rglob("*") if q.is_file()]))
        # One declared file since 2026-11-16: the withdrawn J-20 derivative,
        # which stays published with its licence record because "do not render
        # it" is not "delete it". The Ocean Signal Veil's two encodings left the
        # build with the home veil (parallel-text redesign; source assets and
        # manifest entry kept). Names are checked, not just the count — an
        # extra image here would be an undeclared addition to the page.
        self.assertEqual(
            sorted(q.name for q in atmosphere),
            ["chengdu-j20-duo-paper.jpg"],
            "an undeclared image joined atmosphere/")
        self.assertLessEqual(len(atmosphere), 1,
                             "nothing paints an atmosphere image; a second "
                             "file here would be an undeclared addition")
        self.assertEqual(len(covers), len(gp.load_editions(REPO_ROOT)))
        self.assertEqual(len(sources), self.source_count)
        self.assertEqual(
            len([q for q in top if q.name.startswith("week-")]),
            self.shard_count)



class TestWeekInvariantsGrowWithTheCorpus(unittest.TestCase):
    """
    Adding a publication week must not require editing a test.

    This is the regression for the defect the two tests above carried. Both
    froze a corpus shape — "sixteen weeks", and a literal list of annotated
    week starts — into an assertion. Collection added a seventeenth week on
    2026-08-24 and both failed, on `main`, with no code change and nothing
    actually wrong with the page. Because `Run offline test suite` in
    `daily_update.yml` has no `continue-on-error` and precedes the pipeline,
    that would have stopped collection outright.

    So: build from a corpus that has one more week than the tracked one, run
    the *same* invariant helpers with no new constants, and require them to
    accept it.

    Nothing here touches the tracked database or `output/`. The corpus is a
    copy in a temporary directory and the build goes to a temporary directory.
    """

    NEW_WEEK_START = None   # derived in setUpClass; never written down

    @classmethod
    def setUpClass(cls):
        if not TRACKED_DB.exists():
            raise unittest.SkipTest("production database not present")
        from datetime import date, timedelta

        cls.tmp = Path(tempfile.mkdtemp(prefix="preview-growth-"))
        # Registered at once so the directory is removed even if setUpClass fails later.
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.db = cls.tmp / "grown.db"
        shutil.copy(TRACKED_DB, cls.db)

        cls.before = weeks_from_sql(TRACKED_DB)
        latest = max(w["start"] for w in cls.before)
        y, m, d = (int(part) for part in latest.split("-"))
        # The Monday after the current last week, and a date inside it.
        cls.NEW_WEEK_START = (date(y, m, d) + timedelta(days=7)).isoformat()
        published = (date(y, m, d) + timedelta(days=9)).isoformat()

        con = sqlite3.connect(str(cls.db))
        try:
            source_id = con.execute(
                "SELECT id FROM sources ORDER BY id LIMIT 1").fetchone()[0]
            con.execute(
                "INSERT INTO articles (url, content_hash, source_id, "
                "                      title_original, text_original, "
                "                      published_date, passed_relevance) "
                "VALUES (?, ?, ?, ?, ?, ?, 1)",
                ("https://example.invalid/growth-fixture-%s" % published,
                 "growthfixture" + "0" * 51, source_id,
                 "成長テスト記事", "本文" * 60, published))
            con.commit()
        finally:
            con.close()

        cls.after = weeks_from_sql(cls.db)
        cls.out = cls.tmp / "build"
        gp.build(cls.out, "Growth Test", cls.db, snapshot=snapshot_of(cls.db))
        cls.html = (cls.out / "archive.html").read_text(encoding="utf-8")
        cls.rows = re.findall(
            r'<span class="c-range">([\d-]+) to ([\d-]+)</span>.*?'
            r'<span class="v-figure">([\d,]+)</span>.*?'
            r'<td class="c-runs">(\d+)', cls.html, re.S)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_the_fixture_added_exactly_one_later_week(self):
        self.assertEqual(len(self.after), len(self.before) + 1)
        self.assertEqual(max(w["start"] for w in self.after),
                         self.NEW_WEEK_START)
        self.assertNotIn(self.NEW_WEEK_START,
                         {w["start"] for w in self.before})

    def test_the_volume_invariant_accepts_the_new_week_unedited(self):
        """The assertion body from the repaired test, verbatim and unchanged —
        no constant, no total, no week start written down."""
        rendered_starts = [start for start, _, _, _ in self.rows]
        self.assertEqual(len(rendered_starts), len(set(rendered_starts)))
        self.assertEqual(set(rendered_starts),
                         {w["start"] for w in self.after})
        self.assertEqual(len(self.rows), len(self.after))
        self.assertEqual(rendered_starts, [w["start"] for w in self.after])
        for (start, end, count, runs), week in zip(self.rows, self.after):
            with self.subTest(week=start):
                self.assertEqual(start, week["start"])
                self.assertEqual(end, week["end"])
                self.assertEqual(count, "{:,}".format(week["count"]))
                self.assertEqual(int(runs), week["run_dates"])

    def test_the_new_week_renders_its_own_shard_and_count(self):
        shard = self.out / ("week-%s.html" % self.NEW_WEEK_START)
        self.assertTrue(shard.is_file(), "the new week rendered no shard")
        row = [r for r in self.rows if r[0] == self.NEW_WEEK_START]
        self.assertEqual(len(row), 1)
        self.assertEqual(row[0][2], "1", "the added record was not counted")

    def test_the_snapshot_boundary_moves_to_the_new_week(self):
        """
        The boundary is a property of the corpus, so it must follow it. The
        week that was last is no longer a boundary — unless it overlaps the
        governed outage, which outranks the boundary rule.
        """
        expected = governed_annotations(self.after)
        self.assertEqual(expected.get(self.NEW_WEEK_START),
                         "Snapshot boundary")

        previous_last = max(w["start"] for w in self.before)
        previous = [w for w in self.after if w["start"] == previous_last][0]
        overlaps_outage = (previous["start"] <= GOVERNED_OUTAGE_END
                           and previous["end"] >= GOVERNED_OUTAGE_START)
        if overlaps_outage:
            self.assertEqual(expected[previous_last],
                             "Known collection interruption")
        else:
            self.assertNotIn(previous_last, expected)

        # And the generator agrees with the derived policy on the new corpus.
        actual = {w["start"]: w["annotation"]
                  for w in gp.load_corpus(self.db)["weeks"] if w["annotation"]}
        self.assertEqual(actual, expected)

    def test_the_tracked_database_and_output_were_not_touched(self):
        self.assertNotEqual(self.db.resolve(), TRACKED_DB.resolve())
        self.assertFalse(str(self.out).startswith(str(PRODUCTION_OUT)))
        for residue in ("pla_watch.db-wal", "pla_watch.db-shm"):
            self.assertFalse((REPO_ROOT / residue).exists(),
                             "%s appeared beside the tracked database" % residue)


if __name__ == "__main__":
    unittest.main(verbosity=2)


# ── preview edition identity ─────────────────────────────────────────────────

class TestPreviewEditionIdentity(unittest.TestCase):
    """
    The preview's lead-edition feature states which publication an edition was
    published under. Before this coverage `load_editions()` discarded the
    sidecar's identity entirely and both lead templates asserted, without a
    condition, that the series is "a legacy China Desk series, published under
    the predecessor masthead China Mil Watch". That is false the moment a
    current-masthead edition leads, which No. 14 does.

    Identity is decided by `core.edition_identity`, never by an issue-number
    comparison written into the preview.
    """

    HISTORICAL = "China Mil Watch"
    CURRENT = "Indo-Pacific Record"

    @classmethod
    def setUpClass(cls):
        from core.edition_identity import RETROSPECTIVE_LABEL, SERIES_NAME
        cls.RETRO_LABEL = RETROSPECTIVE_LABEL
        cls.SERIES = SERIES_NAME
        cls.editions = gp.load_editions(REPO_ROOT)
        cls.by_issue = {e.get("issue"): e for e in cls.editions}

    def test_load_editions_resolves_through_the_identity_contract(self):
        """Every view model carries the resolved fields, not a subset."""
        required = ("publication", "publication_home_label", "series_name",
                    "era", "publication_timing", "is_retrospective",
                    "retrospective_label")
        for e in self.editions:
            with self.subTest(issue=e.get("issue")):
                for field in required:
                    self.assertIn(field, e)

    def test_edition_13_resolves_historical(self):
        e = self.by_issue[13]
        self.assertEqual(e["era"], "historical")
        self.assertEqual(e["publication"], self.HISTORICAL)
        self.assertFalse(e["is_retrospective"])

    def test_edition_14_resolves_current_and_retrospective(self):
        e = self.by_issue[14]
        self.assertEqual(e["era"], "current")
        self.assertEqual(e["publication"], self.CURRENT)
        self.assertEqual(e["publication_timing"], "retrospective")
        self.assertTrue(e["is_retrospective"])
        self.assertEqual(e["retrospective_label"], self.RETRO_LABEL)

    def test_the_series_name_is_not_era_dependent(self):
        for e in self.editions:
            with self.subTest(issue=e.get("issue")):
                self.assertEqual(e["series_name"], self.SERIES)

    def test_the_preview_does_not_infer_identity_from_the_issue_number(self):
        src = (REPO_ROOT / "site" / "preview"
               / "generate_preview.py").read_text(encoding="utf-8")
        self.assertIn("resolve_identity", src)
        for banned in ("issue_number > 13", "issue > 13", "issue_number <= 13",
                       "issue <= 13"):
            with self.subTest(pattern=banned):
                self.assertNotIn(banned, src)

    def test_the_preview_declares_no_publication_names_of_its_own(self):
        """Names live in the contract; the preview may not restate them."""
        src = (REPO_ROOT / "site" / "preview"
               / "generate_preview.py").read_text(encoding="utf-8")
        body = src.split("def load_editions", 1)[1].split("\ndef ", 1)[0]
        self.assertNotIn('"%s"' % self.CURRENT, body)
        self.assertNotIn('"%s"' % self.HISTORICAL, body)

    # ── the two lead templates, through the real build ──
    #
    # Rendered by `gp.build()` into a temp directory rather than by a
    # hand-assembled context: the lead feature depends on the full page
    # context, and a partial one proves nothing about the page readers get.

    @classmethod
    def _build_with_lead(cls, issue):
        """Build the preview with `issue` forced to lead, in a temp tree."""
        import shutil as _shutil
        import tempfile as _tempfile
        tmp = Path(_tempfile.mkdtemp(prefix="preview-lead-"))
        real = gp.load_editions
        ordered = [e for e in cls.editions if e.get("issue") == issue]
        ordered += [e for e in cls.editions if e.get("issue") != issue]
        gp.load_editions = lambda *a, **k: ordered
        try:
            briefs = tmp / "briefs"
            briefs.mkdir()
            gp.build(tmp / "out", "Test Title", TRACKED_DB,
                     snapshot=gp.snapshot_from_corpus(TRACKED_DB),
                     briefs_dir=briefs, dossiers_dir=tmp / "no-dossiers")
        finally:
            gp.load_editions = real
        pages = {name: (tmp / "out" / name).read_text(encoding="utf-8")
                 for name in ("index.html", "analysis.html")}
        _shutil.rmtree(tmp, ignore_errors=True)
        return pages

    @classmethod
    def setUpClass_pages(cls):
        pass

    def leads(self, issue):
        if not hasattr(self.__class__, "_lead_cache"):
            self.__class__._lead_cache = {}
        if issue not in self.__class__._lead_cache:
            self.__class__._lead_cache[issue] = self._build_with_lead(issue)
        return self.__class__._lead_cache[issue]

    def test_a_current_lead_never_gets_the_predecessor_legacy_note(self):
        for page, html in self.leads(14).items():
            with self.subTest(page=page):
                self.assertNotIn("legacy China Desk series", html)
                self.assertNotIn(
                    "predecessor masthead %s and preserved with its" % self.HISTORICAL,
                    html)

    # Since 2026-09-30 the newest item of one unified collection leads.
    # The current reader-facing pages use neutral edition labels; canonical
    # original-publication identity remains in the sidecar and citation record.

    def _provenance(self):
        from core import brief_collection as bc
        c = bc.load_collection(self.editions, {})
        return {r["entry"].get("issue"): r["provenance"]
                for r in c.rows if r["kind"] == "issue"}

    def test_the_lead_issue_uses_neutral_labels_on_both_pages(self):
        pages = self.leads(14)
        for page, html in pages.items():
            with self.subTest(page=page):
                self.assertIn("Earlier Brief", html)
                self.assertNotIn("From the former series", html)
                self.assertNotIn("legacy China Desk series", html)

    def test_a_current_retrospective_lead_shows_the_canonical_label(self):
        for page, html in self.leads(14).items():
            with self.subTest(page=page):
                self.assertIn(self.RETRO_LABEL, html)

    def test_a_historical_issue_shows_no_retrospective_label(self):
        prov = self._provenance()
        self.assertNotIn(self.RETRO_LABEL, prov[13])
        self.assertIn(self.RETRO_LABEL, prov[14])

    def test_provenance_names_each_issues_own_masthead(self):
        """The collection spans two mastheads; neither is flattened."""
        prov = self._provenance()
        self.assertIn(self.HISTORICAL, prov[13])
        self.assertIn(self.CURRENT, prov[14])
        self.assertNotIn(self.HISTORICAL, prov[14])

    def test_invalid_identity_metadata_fails_the_build_naming_the_sidecar(self):
        import json as _json
        import shutil as _shutil
        import tempfile as _tempfile
        from core.edition_identity import IdentityError

        tmp = Path(_tempfile.mkdtemp(prefix="preview-identity-"))
        self.addCleanup(_shutil.rmtree, tmp, True)
        posts = tmp / "output" / "the-pla-watch" / "posts"
        posts.mkdir(parents=True)
        good = _json.loads(
            (REPO_ROOT / "output" / "the-pla-watch" / "posts"
             / "2026-08-08.json").read_text(encoding="utf-8"))
        (posts / "2026-08-08.json").write_text(_json.dumps(good), encoding="utf-8")
        bad = dict(good, date="2026-08-15", issue_number=14,
                   publication="Some Other Outlet")
        (posts / "2026-08-15.json").write_text(_json.dumps(bad), encoding="utf-8")

        with self.assertRaises(IdentityError) as caught:
            gp.load_editions(tmp)
        self.assertIn("2026-08-15", str(caught.exception))


class TestPlaWatchPageSpansTheRename(unittest.TestCase):
    """
    The series page describes the whole series, which now spans a publication
    rename. Before this coverage it said, of every issue, that the series "was
    published from 2026 under the predecessor masthead China Mil Watch", that
    it "is a legacy series", and that "those issues were published by China Mil
    Watch" with "nothing here rewritten to look as though it appeared under
    Indo-Pacific Record, because it did not". All four became false when No. 14
    was published under the current masthead.

    Counts come from the edition view models; the template infers no boundary
    and names no publication of its own.
    """

    HISTORICAL = "China Mil Watch"
    CURRENT = "Indo-Pacific Record"

    @classmethod
    def setUpClass(cls):
        from core.edition_identity import RETROSPECTIVE_LABEL
        cls.RETRO = RETROSPECTIVE_LABEL
        cls.editions = gp.load_editions(REPO_ROOT)
        cls.hist = [e for e in cls.editions if e["era"] == "historical"]
        cls.cur = [e for e in cls.editions if e["era"] == "current"]
        cls.html = cls._render(cls.editions)

    @classmethod
    def _render(cls, editions):
        """Build the real preview with a chosen edition set, in a temp tree."""
        import shutil as _shutil
        import tempfile as _tempfile
        tmp = Path(_tempfile.mkdtemp(prefix="preview-plawatch-"))
        real = gp.load_editions
        gp.load_editions = lambda *a, **k: editions
        try:
            gp.build(tmp / "out", "Indo-Pacific Record", TRACKED_DB,
                     snapshot=gp.snapshot_from_corpus(TRACKED_DB))
            html = (tmp / "out" / "pla-watch.html").read_text(encoding="utf-8")
        finally:
            gp.load_editions = real
            _shutil.rmtree(tmp, ignore_errors=True)
        return html

    def test_the_page_does_not_call_the_whole_series_legacy(self):
        self.assertNotIn("It is a legacy series", self.html)
        self.assertNotIn("published from 2026 under the\npredecessor masthead",
                         self.html)

    def test_the_page_is_a_quiet_compatibility_bridge_with_original_citations(self):
        text = re.sub(r"\s+", " ", self.html)
        intro = text.split('Citation text for the ')[0]
        self.assertIn("Earlier Briefs", intro)
        self.assertIn("Original editions and citations", intro)
        self.assertIn("Indo-Pacific Record Briefs", intro)
        self.assertNotIn("spanned the project's publication rename", intro)
        self.assertNotIn(self.HISTORICAL, intro)
        self.assertIn("The PLA Watch, No.", text)
        self.assertIn("the-pla-watch/archive.html", text)

    def test_the_citation_count_is_derived_not_hard_coded(self):
        text = re.sub(r"\s+", " ", self.html)
        self.assertIn("Citation text for the %d earlier Briefs" % len(self.editions), text)
        src = (REPO_ROOT / "site" / "preview" / "templates"
               / "pla_watch.html").read_text(encoding="utf-8")
        self.assertIn("edition_citations | length", src)
        for literal in ("13 editions", "13 issues", "the same 13 titles"):
            with self.subTest(literal=literal):
                self.assertNotIn(literal, src)

    def test_historical_editions_retain_original_citation_anchors(self):
        for edition in self.hist:
            with self.subTest(edition=edition["slug"]):
                self.assertIn('id="cite-edition-%s"' % edition["slug"], self.html)
        intro = self.html.split('<details class="ed-cite')[0]
        self.assertNotIn(self.HISTORICAL, intro)

    def test_current_editions_also_retain_their_original_citation_anchors(self):
        for edition in self.cur:
            with self.subTest(edition=edition["slug"]):
                self.assertIn('id="cite-edition-%s"' % edition["slug"], self.html)
        self.assertIn(self.CURRENT, self.html)

    def test_each_issue_keeps_its_original_publication_credit(self):
        text = re.sub(r"\s+", " ", self.html)
        self.assertIn("original title, byline, date, publication credit and address", text)
        self.assertNotIn("because it did not", text)

    def test_the_compatibility_page_links_to_existing_edition_archive(self):
        text = re.sub(r"\s+", " ", self.html)
        self.assertIn("the-pla-watch/archive.html", text)
        self.assertNotIn("redirects to the", text)
        self.assertNotIn("Those issues were published by", text)

    def test_the_citation_block_covers_every_issue_and_adds_no_label(self):
        for e in self.editions:
            with self.subTest(slug=e["slug"]):
                self.assertIn('id="cite-edition-%s"' % e["slug"], self.html)
        # Timing is provenance on the catalog, not restated on the bridge.
        self.assertNotIn(self.RETRO, self.html)

    def test_an_all_historical_fixture_preserves_citations_without_rebrand_prose(self):
        html = self._render(self.hist)
        text = re.sub(r"\s+", " ", html)
        self.assertIn("Citation text for the %d earlier Briefs" % len(self.hist), text)
        self.assertIn("The PLA Watch, No.", text)
        self.assertNotIn(self.HISTORICAL, text.split('<details class="ed-cite')[0])
        self.assertNotIn(self.RETRO, text)

    def test_the_template_infers_no_boundary_and_names_no_publication(self):
        src = (REPO_ROOT / "site" / "preview" / "templates"
               / "pla_watch.html").read_text(encoding="utf-8")
        for banned in ("issue > 13", "issue >= 14", "issue_number > 13",
                       '"China Mil Watch"', '"Indo-Pacific Record"'):
            with self.subTest(pattern=banned):
                self.assertNotIn(banned, src)
        # Era comes from the contract-resolved field.
        self.assertIn("era", src)
