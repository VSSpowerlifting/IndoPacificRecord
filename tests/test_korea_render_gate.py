"""Korea records reach the reader only through the publication gate.

Two layers:

  * the gate itself (core.korea_corpus_bridge.publication_gate) on a migrated
    scratch database: admitted and finished rows publish; an admitted
    unfinished row publishes only around its released, hash-matching original
    (English withheld); every other Korea row is hidden, a row that bypassed
    the bridge is hidden;
  * the production renderer (site/preview/generate_preview.build) on a
    disposable copy of pla_watch.db with the STAGED activation manifest synced
    in and the four public KOGL releases bridged: one reader record per
    finished release, labeled machine translation, cross-linked to its
    licensed original exhibit; held and pending releases get a Record around
    their released original with no English; China and Singapore output
    unchanged; half-applied activation refused.

The English lines below are synthetic fixtures, never claims about the
releases. Nothing touches pla_watch.db, which is only read through a backup.
"""
import dataclasses
import difflib
import hashlib
import json
import re
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import korea_corpus_bridge as bridge
from core.korea_published_originals import INDEX, ORIGINAL_DIR
from core.manifests import load_manifest
from core.registry import sync_desk_config
from migrations.runner import apply_all, connect
from tests.test_korea_corpus_bridge import (
    LIVE, BridgeCase, activate, admit_metadata, released,
)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "site" / "preview"))
import generate_preview as gp  # noqa: E402

NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+|\d+")
# The production manifest: staged until the owner activation moves it.
STAGED_MANIFEST = next(p for p in (ROOT / "config" / "korea_daily_activation" / "manifest.json",
                                   ROOT / "desks" / "korea" / "manifest.json")
                       if p.is_file())


# The stored-English recheck (bridge.english_recheck_failures, D4) would hold
# every synthetic fixture line below, which is a test input, not a
# translation. The contracts in this module are about the gate's other rules,
# so the recheck is neutralised here and exercised on real reviewed English in
# TestStoredEnglishRecheck.
REAL_RECHECK = bridge.english_recheck_failures
_RECHECK_PATCH = mock.patch.object(bridge, "english_recheck_failures",
                                   lambda rows, article_ids: set())


def setUpModule():
    _RECHECK_PATCH.start()


def tearDownModule():
    _RECHECK_PATCH.stop()


def synthetic_english(text_original):
    """Line-aligned synthetic English: blank where the original is blank."""
    return "\n".join("Synthetic machine translation line %d." % n if line.strip() else ""
                     for n, line in enumerate(text_original.split("\n"), 1))


def finish(conn, identity, state, *, english=True, machine=None):
    """Put a bridged row into a processing state as the lane would.

    ``machine`` writes the synthetic machine fields even for an unfinished
    ledger state (an English draft the lane produced but QA held)."""
    aid, text = conn.execute(
        "SELECT a.id, a.text_original FROM korea_corpus_admissions k "
        "JOIN articles a ON a.id = k.article_id WHERE k.source_identity = ?",
        (identity,)).fetchone()
    if machine if machine is not None else state == "processed":
        conn.execute(
            "UPDATE articles SET passed_relevance = 1, relevance_score = 0.9, "
            "title_english = ?, text_english = ?, summary_english = ?, "
            "is_significant = 0, analyzed_at = '2026-10-01T00:00:00Z', "
            "model_id = 'fixture-model', prompt_version = 'korea-v2-fixture' "
            "WHERE id = ?",
            ("Synthetic English title %d" % aid,
             synthetic_english(text) if english else None,
             "Synthetic summary %d." % aid, aid))
    conn.execute("UPDATE korea_corpus_admissions SET processing_state = ? "
                 "WHERE source_identity = ?", (state, identity))
    conn.commit()
    return aid


class TestPublicationGate(BridgeCase):
    def setUp(self):
        super().setUp()
        activate(self.conn)
        for rec in self.records:
            admit_metadata(self.conn, rec)
        self.run_bridge()
        self.ids = dict(self.conn.execute(
            "SELECT source_identity, article_id FROM korea_corpus_admissions"))

    def test_admitted_but_unprocessed_rows_are_hidden(self):          # scenario 1
        # Without a released original, an unfinished row stays hidden.
        publishable, hidden = bridge.publication_gate(self.conn, released={})
        self.assertEqual(publishable, {})
        self.assertEqual(hidden, set(self.ids.values()))

    def released_digests(self):
        return {r["source_identity"]: r["original_text_sha256"] for r in self.records}

    def test_unfinished_row_with_released_original_gets_a_record(self):
        a, b, c, d = sorted(self.ids)
        for ident, state in ((a, "qa_held"), (b, "retryable"), (c, "paused")):
            self.conn.execute("UPDATE korea_corpus_admissions SET processing_state=? "
                              "WHERE source_identity=?", (state, ident))
        publishable, hidden, held = bridge.publication_gate_detail(
            self.conn, released=self.released_digests(), excluded={})
        self.assertEqual(publishable, {v: k for k, v in self.ids.items()})
        self.assertEqual(hidden, set())
        self.assertEqual(held, {self.ids[a]: "qa_held", self.ids[b]: "retryable",
                                self.ids[c]: "paused", self.ids[d]: "pending"})
        self.assertEqual({bridge.ENGLISH_STATUS_LABELS[v] for v in held.values()},
                         {"English held for QA", "English retrying",
                          "English paused", "English pending"})

    def test_default_registry_is_the_released_index(self):
        publishable, _, held = bridge.publication_gate_detail(self.conn, excluded={})
        self.assertEqual(set(publishable), set(self.ids.values()))
        self.assertEqual(set(held), set(self.ids.values()))

    def test_released_original_must_match_identity_and_digest(self):
        a, b = sorted(self.ids)[:2]
        digests = self.released_digests()
        digests[a] = "0" * 64              # same identity, different text
        del digests[b]                      # no released original at all
        publishable, hidden, held = bridge.publication_gate_detail(
            self.conn, released=digests, excluded={})
        self.assertEqual(hidden, {self.ids[a], self.ids[b]})
        self.assertNotIn(self.ids[a], held)

    def test_excluded_unfinished_identity_stays_hidden(self):
        a = sorted(self.ids)[0]
        publishable, hidden, _ = bridge.publication_gate_detail(
            self.conn, released=self.released_digests(),
            excluded={a: "excluded_frozen_baseline"})
        self.assertEqual(hidden, {self.ids[a]})
        # A FINISHED excluded row is still returned, so the renderer refuses.
        self.conn.execute("UPDATE korea_corpus_admissions SET processing_state='processed' "
                          "WHERE source_identity=?", (a,))
        publishable, hidden, _ = bridge.publication_gate_detail(
            self.conn, released=self.released_digests(),
            excluded={a: "excluded_frozen_baseline"})
        self.assertIn(self.ids[a], publishable)

    def test_only_processed_and_not_relevant_publish(self):           # scenario 3, 4
        a, b, c, d = sorted(self.ids)
        self.conn.execute("UPDATE korea_corpus_admissions SET processing_state='processed' WHERE source_identity=?", (a,))
        self.conn.execute("UPDATE korea_corpus_admissions SET processing_state='not_relevant' WHERE source_identity=?", (b,))
        self.conn.execute("UPDATE korea_corpus_admissions SET processing_state='qa_held' WHERE source_identity=?", (c,))
        self.conn.execute("UPDATE korea_corpus_admissions SET processing_state='retryable' WHERE source_identity=?", (d,))
        publishable, hidden = bridge.publication_gate(self.conn, released={})
        self.assertEqual(publishable, {self.ids[a]: a, self.ids[b]: b})
        self.assertEqual(hidden, {self.ids[c], self.ids[d]})

    def test_withdrawn_or_held_ledger_row_is_hidden_even_if_processed(self):  # scenario 5
        a, b = sorted(self.ids)[:2]
        self.conn.execute("UPDATE korea_corpus_admissions SET processing_state='processed'")
        self.conn.execute("UPDATE korea_corpus_admissions SET state='withdrawn' WHERE source_identity=?", (a,))
        self.conn.execute("UPDATE korea_corpus_admissions SET state='held', "
                          "hold_reason='pin_text_mismatch' WHERE source_identity=?", (b,))
        publishable, hidden = bridge.publication_gate(self.conn)
        self.assertNotIn(self.ids[a], publishable)
        self.assertNotIn(self.ids[b], publishable)
        self.assertEqual(hidden, {self.ids[a], self.ids[b]})

    def test_a_korea_row_that_bypassed_the_bridge_is_hidden(self):    # scenario 13
        self.conn.execute("UPDATE korea_corpus_admissions SET processing_state='processed'")
        src = bridge.source_row(self.conn)[0]
        cur = self.conn.execute(
            "INSERT INTO articles (source_id, url, title_original, text_original, "
            "content_hash, published_date) VALUES (?, 'https://www.korea.kr/x', "
            "'t', 'b', 'h', '2026-10-20')", (src,))
        publishable, hidden = bridge.publication_gate(self.conn)
        self.assertEqual(hidden, {cur.lastrowid})
        self.assertEqual(set(publishable), set(self.ids.values()))

    def test_gate_reads_through_a_dict_row_factory(self):
        self.conn.execute("UPDATE korea_corpus_admissions SET processing_state='processed'")
        self.conn.row_factory = lambda cur, row: {
            d[0]: v for d, v in zip(cur.description, row)}
        publishable, hidden = bridge.publication_gate(self.conn)
        self.assertEqual(set(publishable), set(self.ids.values()))
        self.assertEqual(hidden, set())

    def test_predicate_is_constant_without_hidden_rows(self):         # scenario 11
        self.assertEqual(bridge.hidden_predicate(set()), "1=1")
        self.assertEqual(bridge.hidden_predicate({3, 1}, "x"), "x.id NOT IN (1,3)")


def live_registry(manifest=gp.KOREA_MANIFEST, status="live", records=True):
    real = gp.load_registry()
    sources = load_manifest(STAGED_MANIFEST).sources if manifest else []
    korea = dataclasses.replace(real.get("korea"), status=status,
                                manifest_path=manifest,
                                has_production_records=records,
                                sources=list(sources))
    return dataclasses.replace(real, entries=[
        korea if e.slug == "korea" else e for e in real.entries])


class TestRenderedKoreaRecords(unittest.TestCase):
    """One full build before and one after activation on disposable copies."""

    @classmethod
    def setUpClass(cls):
        from scripts.reconcile_db import read_only
        cls.tmp = tempfile.TemporaryDirectory(prefix="ipr-korea-render-")
        root = Path(cls.tmp.name)
        cls.pristine, cls.activated = root / "pristine.db", root / "activated.db"
        for path in (cls.pristine, cls.activated):
            with read_only(str(ROOT / "pla_watch.db")) as source:
                dest = sqlite3.connect(str(path))
                source.backup(dest)
                # This test models *initial* activation. Existing Korea rows
                # from the real first Daily attempt are not part of its four-
                # release scenario; remove them from the disposable copies.
                dest.execute("DELETE FROM korea_corpus_admissions")
                dest.execute(
                    "DELETE FROM articles WHERE source_id IN "
                    "(SELECT id FROM sources WHERE desk_id='korea')")
                dest.commit()
                dest.close()

        # Owner activation, rehearsed on the copy: migrate, sync the staged
        # manifest beside the real ones, bridge the released KOGL texts.
        desks = root / "desks"
        for desk in ("china", "singapore"):
            shutil.copytree(ROOT / "desks" / desk, desks / desk)
        (desks / "korea").mkdir()
        shutil.copyfile(STAGED_MANIFEST, desks / "korea" / "manifest.json")
        conn = connect(cls.activated)
        apply_all(conn)
        sync_desk_config(conn, desks)
        conn.isolation_level = None
        # Keep the four-scenario render contract stable as the real public
        # Korean release index receives new, independently eligible records.
        fixed_index = root / "korea-release-four-fixture.json"
        fixed_index.write_text(json.dumps({
            "schema": "ipr-korea-public-original-text-index/1",
            "records": released(),
        }), encoding="utf-8")
        receipt = bridge.apply(conn, index=fixed_index, original_dir=ORIGINAL_DIR,
                               excluded={}, registry=LIVE)
        assert len(receipt["admitted"]) == 4, receipt
        idents = sorted(i for i, in conn.execute(
            "SELECT source_identity FROM korea_corpus_admissions"))
        cls.processed, cls.no_english, cls.held, cls.pending = idents
        # The QA-held row carries a synthetic machine draft in the DB: the
        # Record must withhold every English field of it.
        cls.ids = {i: finish(conn, i, s, english=(i != cls.no_english),
                             machine=(s != "pending"))
                   for i, s in ((cls.processed, "processed"),
                                (cls.no_english, "processed"),
                                (cls.held, "qa_held"))}
        cls.ids[cls.pending] = conn.execute(
            "SELECT article_id FROM korea_corpus_admissions WHERE source_identity=?",
            (cls.pending,)).fetchone()[0]
        # A real admission moves the site-wide "records last collected" date;
        # pin it before the corpus's newest record so the comparison below
        # isolates everything except the record totals.
        conn.execute("UPDATE articles SET scraped_at = '2026-10-01 00:00:00' "
                     "WHERE id IN (%s)" % ",".join(map(str, cls.ids.values())))
        conn.close()

        cls.before = root / "before"
        gp.build(cls.before, gp.PUBLIC_TITLE, cls.pristine,
                 snapshot=gp.snapshot_from_corpus(cls.pristine), legacy_routes=True)
        cls.after = root / "after"
        with mock.patch.object(gp, "load_registry", return_value=live_registry()), \
                mock.patch("core.korea_corpus_bridge.excluded_identities", return_value={}):
            gp.build(cls.after, gp.PUBLIC_TITLE, cls.activated,
                     snapshot=gp.snapshot_from_corpus(cls.activated), legacy_routes=True)
        # The same activated corpus with no released originals: only the two
        # finished releases publish. Their output must not depend on whether
        # the held/pending releases are shown.
        cls.unreleased = root / "unreleased"
        with mock.patch.object(gp, "load_registry", return_value=live_registry()), \
                mock.patch("core.korea_corpus_bridge.excluded_identities", return_value={}), \
                mock.patch("core.korea_corpus_bridge.released_original_digests", return_value={}):
            gp.build(cls.unreleased, gp.PUBLIC_TITLE, cls.activated,
                     snapshot=gp.snapshot_from_corpus(cls.activated), legacy_routes=True)

        # D3: the processed release's summary failed or was held; its
        # QA-passed translation publishes alone.
        cls.translation_only_db = root / "translation-only.db"
        shutil.copyfile(cls.activated, cls.translation_only_db)
        conn = sqlite3.connect(str(cls.translation_only_db))
        conn.execute("UPDATE articles SET summary_english = NULL, analyzed_at = NULL "
                     "WHERE id = ?", (cls.ids[cls.processed],))
        conn.execute("UPDATE korea_corpus_admissions SET summary_state = 'qa_held', "
                     "summary_reason = 'qa_summary_unattributed', "
                     "translation_original_sha256 = original_text_sha256 "
                     "WHERE source_identity = ?", (cls.processed,))
        conn.commit()
        conn.close()
        cls.translation_only = root / "translation-only"
        with mock.patch.object(gp, "load_registry", return_value=live_registry()), \
                mock.patch("core.korea_corpus_bridge.excluded_identities", return_value={}):
            gp.build(cls.translation_only, gp.PUBLIC_TITLE, cls.translation_only_db,
                     snapshot=gp.snapshot_from_corpus(cls.translation_only_db),
                     legacy_routes=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_translation_without_summary_publishes_alone(self):
        html = self.page(self.translation_only,
                         "record/%d.html" % self.ids[self.processed])
        flat = re.sub(r"\s+", " ", html)
        self.assertIn("data-korea-translation-only", html)
        self.assertIn("No machine summary is published for this release.", flat)
        self.assertNotIn('id="record-summary"', html)
        self.assertNotIn("Synthetic summary", html)
        self.assertNotIn("Machine summary", html)
        # Machine label, change notice, KOGL attribution. No source-version
        # line: like a full processed record, the gate does not re-prove the
        # ledger pin against the released original for this state.
        self.assertIn("Full text in English", html)
        self.assertIn("Synthetic machine translation line", html)
        self.assertIn("data-korea-change-notice", html)
        self.assertIn("This machine English may contain errors", flat)
        self.assertIn("https://www.korea.kr/guide/copyRight.do", html)
        self.assertNotIn("Source version SHA-256", html)
        self.assertNotIn("record-english-status", html)

    def test_korea_summary_note_names_the_translation_source(self):
        flat = re.sub(r"\s+", " ", self.page(
            self.after, "record/%d.html" % self.ids[self.processed]))
        self.assertIn("Machine-generated from IPR's machine translation of "
                      "the Korean original", flat)
        self.assertNotIn("Machine-generated from the original text", flat)
        self.assertIn("This machine English may contain errors; where wording "
                      "matters or the two differ, the", flat)
        self.assertNotIn("data-korea-translation-only", flat)

    def page(self, out, rel):
        return (out / rel).read_text(encoding="utf-8")

    #: Four more visible records (two analyzed) legitimately raise site-wide
    #: totals (masthead, citation snapshot, desk ledger).
    DELTAS = (0, 2, 4)

    def assertOnlyTotalsMoved(self, rel, before_dir=None, after_dir=None, deltas=None):
        """Only site-wide totals may differ between the builds; anything else
        differing is a regression."""
        deltas = deltas or self.DELTAS
        before = self.page(before_dir or self.before, rel).split("\n")
        after = self.page(after_dir or self.after, rel).split("\n")
        if len(before) != len(after):
            self.fail("%s: lines added or removed\n%s" % (rel, "\n".join(
                difflib.unified_diff(before, after, lineterm="", n=1))))
        for old, new in zip(before, after):
            if old == new:
                continue
            self.assertEqual(NUMBER.sub("N", old), NUMBER.sub("N", new), rel)
            for a, b in zip(NUMBER.findall(old), NUMBER.findall(new)):
                self.assertIn(int(b.replace(",", "")) - int(a.replace(",", "")),
                              deltas, "%s: %s" % (rel, new.strip()))

    def news_id(self, identity):
        return identity.split(":", 1)[1]

    def test_every_released_original_gets_a_record(self):            # scenario 1, 4
        for ident in (self.processed, self.no_english, self.held, self.pending):
            self.assertTrue((self.after / "record" / ("%d.html" % self.ids[ident])).is_file())
        ids = {row[0] for row in json.loads(self.page(self.after, "corpus-index.json"))["records"]}
        self.assertLessEqual(set(self.ids.values()), ids)
        # Without a released original the unfinished rows stay hidden.
        for ident in (self.held, self.pending):
            self.assertFalse((self.unreleased / "record" / ("%d.html" % self.ids[ident])).exists())
        ids = {row[0] for row in json.loads(self.page(self.unreleased, "corpus-index.json"))["records"]}
        self.assertFalse({self.ids[self.held], self.ids[self.pending]} & ids)

    def released_row(self, ident):
        return next(r for r in json.loads(INDEX.read_text(encoding="utf-8"))["records"]
                    if r["source_identity"] == ident)

    def test_held_record_carries_exact_original_hash_and_no_english(self):
        html = self.page(self.after, "record/%d.html" % self.ids[self.held])
        news = self.news_id(self.held)
        raw = (ORIGINAL_DIR / (news + ".txt")).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        self.assertEqual(digest, self.released_row(self.held)["original_text_sha256"])
        self.assertIn("Source version SHA-256: <code>%s</code>" % digest, html)
        self.assertIn('data-korea-english-status="English held for QA"', html)
        # The Record's own status lines state the honest English status, not
        # the generic stored-state label.
        self.assertIn('<p class="record-state">English held for QA</p>', html)
        self.assertIn("<b>Machine reading</b>English held for QA</li>", html)
        self.assertNotIn("Awaiting screening", html)
        self.assertIn("../korea-originals/%s.html" % news, html)
        for leaked in ("Synthetic machine translation line", "Synthetic English title",
                       "Synthetic summary", "fixture-model", "korea-v2-fixture",
                       "record-translation-section", "Machine translation"):
            self.assertNotIn(leaked, html)
        # The Korean body is still shown once, on its exhibit page only.
        longest = max(raw.decode("utf-8").split("\n"), key=len).strip()
        self.assertNotIn(longest, html)
        # Nowhere else in the build does the held English surface.
        for rel in ("korea.html", "corpus-index.json", "archive-research-index.json",
                    "index.html"):
            self.assertNotIn("Synthetic English title %d" % self.ids[self.held],
                             self.page(self.after, rel), rel)

    def test_unfinished_records_make_no_screening_claim(self):
        """The ledger says nothing about whether the model ever saw the
        release, so the Record and its citation claim neither way."""
        from core.korea_corpus_bridge import ENGLISH_STATUS_DEFINITIONS
        import html as html_lib
        for ident, state, label in ((self.held, "qa_held", "English held for QA"),
                                    (self.pending, "pending", "English pending")):
            page = html_lib.unescape(
                self.page(self.after, "record/%d.html" % self.ids[ident]))
            for claim in ("not yet screened", "has not been machine-screened",
                          "No machine screening judgment has been made",
                          "Machine-screened as relevant"):
                self.assertNotIn(claim, page, (state, claim))
            self.assertIn(ENGLISH_STATUS_DEFINITIONS[state], page, state)
            self.assertIn(label + ". The official Korean release is preserved;", page, state)

    def test_pending_record_is_labelled_pending(self):
        html = self.page(self.after, "record/%d.html" % self.ids[self.pending])
        self.assertIn('data-korea-english-status="English pending"', html)
        self.assertIn("Source version SHA-256: <code>%s</code>"
                      % self.released_row(self.pending)["original_text_sha256"], html)

    def test_processed_records_unchanged_by_original_only_records(self):
        """A finished release's Record is the same page whether or not the
        held/pending releases are shown, except for the site-wide record
        total (two more records)."""
        for ident in (self.processed, self.no_english):
            rel = "record/%d.html" % self.ids[ident]
            self.assertNotIn("data-korea-english-status", self.page(self.after, rel))
            self.assertOnlyTotalsMoved(rel, self.unreleased, self.after, deltas=(0, 2))

    def test_archive_has_one_record_entry_per_release(self):
        records = {r["id"]: r for r in json.loads(
            self.page(self.after, "archive-research-index.json"))["records"]}
        for ident in (self.processed, self.no_english, self.held, self.pending):
            self.assertIn("record:%d" % self.ids[ident], records)
            self.assertNotIn("original:" + ident, records)
            self.assertNotIn("official:" + ident, records)
        held = records["record:%d" % self.ids[self.held]]
        self.assertTrue(held["processing"].startswith("English held for QA"))
        self.assertIsNone(held["text"])
        self.assertNotIn("Synthetic", json.dumps(held))
        # An exhibit without a Record keeps its own archive entry.
        unrouted = {r["source_identity"] for r in json.loads(INDEX.read_text(
            encoding="utf-8"))["records"]} - set(self.ids)
        self.assertTrue(unrouted)
        for ident in unrouted:
            self.assertIn("original:" + ident, records)

    def test_record_labels_machine_translation_and_links_the_original(self):  # scenario 3, 16
        html = self.page(self.after, "record/%d.html" % self.ids[self.processed])
        self.assertIn("Full text in English", html)
        self.assertIn("Machine translation", html)
        self.assertIn("Not reviewed by a human", html)
        self.assertIn("official claims", html)
        self.assertIn("../korea-originals/%s.html" % self.news_id(self.processed), html)
        self.assertIn("https://www.korea.kr/guide/copyRight.do", html)
        self.assertIn("Synthetic machine translation line", html)
        self.assertNotIn("human-reviewed translation", html.lower())
        # The Korean body lives on the licensed exhibit page only.
        original = (ORIGINAL_DIR / (self.news_id(self.processed) + ".txt")).read_text(encoding="utf-8")
        longest = max(original.split("\n"), key=len).strip()
        self.assertGreater(len(longest), 20)
        self.assertNotIn(longest, html)

    def test_record_without_english_has_no_translation_section(self):
        html = self.page(self.after, "record/%d.html" % self.ids[self.no_english])
        self.assertNotIn("record-translation-section", html)
        self.assertIn("../korea-originals/%s.html" % self.news_id(self.no_english), html)

    def test_desk_links_records_and_keeps_every_released_original(self):  # scenario 12
        desk = self.page(self.after, "korea.html")
        # Older originals take one short line, so read the routes themselves.
        originals = desk[desk.index('class="korea-published-originals"'):]
        originals = originals[:originals.index("</section>")]
        entries = re.findall(r'<li data-korea-original-text="([^"]+)">(.*?)</li>',
                             originals, re.S)
        links = {ident: re.findall(r'href="(record/[^"]+)"', entry)
                 for ident, entry in entries if 'href="record/' in entry}
        self.assertEqual(links, {ident: ["record/%d.html" % self.ids[ident]] for ident in (
            self.processed, self.no_english, self.held, self.pending)})
        for ident in (self.processed, self.held, self.pending, self.no_english):
            self.assertIn("korea-originals/%s.html" % self.news_id(ident), desk)

    def test_released_original_exhibits_gain_only_a_record_backlink(self):  # scenario 8, 12
        from core.korea_published_originals import read_release_index, render_original_page
        rows = {r["source_identity"]: r for r in read_release_index()}
        for ident in (self.processed, self.held, self.pending, self.no_english):
            rel = "korea-originals/%s.html" % self.news_id(ident)
            route = "record/%d.html" % self.ids[ident]
            line = ('  <p lang="en"><a class="korea-record-backlink" href="../%s">'
                    'Indo-Pacific Record entry for this release</a></p>\n' % route)
            after = self.page(self.after, rel)
            self.assertEqual(after.count(line), 1, rel)
            self.assertEqual(after.replace(line, ""), self.page(self.before, rel), rel)
            self.assertEqual(after, render_original_page(
                rows[ident], site_origin=None, record_route=route), rel)
        # An exhibit with no Record is byte-identical to before.
        other = sorted(set(rows) - set(self.ids))[0]
        rel = "korea-originals/%s.html" % self.news_id(other)
        self.assertEqual((self.before / rel).read_bytes(), (self.after / rel).read_bytes())
        self.assertNotIn("korea-record-backlink", self.page(self.after, rel))

    def test_excluded_identity_in_a_record_refuses_the_build(self):  # scenario 6
        with mock.patch.object(gp, "load_registry", return_value=live_registry()), \
                mock.patch("core.korea_corpus_bridge.excluded_identities",
                           return_value={self.processed: "excluded_frozen_baseline"}), \
                self.assertRaisesRegex(ValueError, "excluded Korean identity"):
            gp.build(Path(self.tmp.name) / "refused", gp.PUBLIC_TITLE, self.activated,
                     snapshot=gp.snapshot_from_corpus(self.activated), legacy_routes=True)

    def test_other_desks_record_pages_unchanged(self):               # scenario 11
        korea = {"%d.html" % i for i in self.ids.values()}
        before = {p.name for p in (self.before / "record").glob("*.html")}
        self.assertTrue(before)
        self.assertFalse(before & korea)
        for name in sorted(before):
            self.assertOnlyTotalsMoved("record/" + name)

    def test_other_desks_pages_unchanged(self):                      # scenario 11
        for rel in ("china.html", "singapore.html"):
            if (self.before / rel).exists():
                self.assertOnlyTotalsMoved(rel)


class TestFormattedCountComparison(unittest.TestCase):
    """Corpus growth across 1,000 cannot relax the unchanged-page contract."""

    def compare(self, before, after):
        case = TestRenderedKoreaRecords("test_other_desks_pages_unchanged")
        case.before, case.after = "before", "after"
        with mock.patch.object(case, "page", side_effect=lambda out, rel:
                               before if out == "before" else after):
            case.assertOnlyTotalsMoved("synthetic.html")

    def test_complete_formatted_numerals_normalize_equally(self):
        self.assertEqual(NUMBER.sub("N", "999"), NUMBER.sub("N", "1,003"))
        for before, after in (("998", "1,000"), ("999", "1,001"),
                              ("1,000", "1,002"), ("1,000", "1,000")):
            with self.subTest(before=before, after=after):
                self.compare("<dd>%s</dd>" % before, "<dd>%s</dd>" % after)

    def test_wrong_delta_text_extra_quantity_and_malformed_groups_still_fail(self):
        for before, after in (("<dd>999</dd>", "<dd>1,005</dd>"),
                              ("Records: 999", "Documents: 1,001"),
                              ("Records: 999", "Records: 1,001 plus 2"),
                              ("<dd>999</dd>", "<dd>1,01</dd>")):
            with self.subTest(before=before, after=after), self.assertRaises(AssertionError):
                self.compare(before, after)


class TestBuildRefusals(unittest.TestCase):
    """Half-applied activation and excluded identities fail closed."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="ipr-korea-refuse-")
        cls.out = Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def refuse(self, registry, name):
        with mock.patch.object(gp, "load_registry", return_value=registry):
            with self.assertRaisesRegex(ValueError, "Korea production admission remains prohibited"):
                gp.build(self.out / name, gp.PUBLIC_TITLE, ROOT / "pla_watch.db")

    def test_live_without_manifest_is_refused(self):
        self.refuse(live_registry(manifest="desks/korea/other.json"), "a")

    def test_live_without_production_records_is_refused(self):
        self.refuse(live_registry(records=False), "b")

    def test_shadow_with_manifest_is_refused(self):
        self.refuse(live_registry(status="shadow", records=False), "c")


class TestExcludedIdentityRefusal(BridgeCase):
    """The frozen baseline / reviewed English / hold never become a record."""

    def test_excluded_identity_reaching_the_gate_refuses_the_build(self):  # scenario 6, 8
        activate(self.conn)
        for rec in self.records:
            admit_metadata(self.conn, rec)
        self.run_bridge()
        self.conn.execute("UPDATE korea_corpus_admissions SET processing_state='processed'")
        publishable, _ = bridge.publication_gate(self.conn)
        self.assertEqual(len(publishable), 4)
        released = sorted(set(publishable.values()))
        # Synthetic exclusions, not the live registries: an editor's reviewed
        # English release must never turn this contract red.
        with tempfile.TemporaryDirectory() as tmp:
            english = Path(tmp) / "english.json"
            english.write_text(json.dumps({"releases": [
                {"source_identity": released[1]}]}), encoding="utf-8")
            excluded = bridge.excluded_identities(english_index=english,
                                                  frozen=[released[0], released[2]])
        self.assertEqual(set(released) - set(excluded), {released[3]})
        self.assertEqual(excluded[released[0]], "excluded_frozen_baseline")
        self.assertEqual(excluded[released[1]], "excluded_reviewed_english")


class TestStoredEnglishRecheck(BridgeCase):
    """A processed row publishes only while its stored English passes QA."""

    def setUp(self):
        super().setUp()
        activate(self.conn)
        for rec in self.records:
            admit_metadata(self.conn, rec)
        self.run_bridge()
        self.ids = dict(self.conn.execute(
            "SELECT source_identity, article_id FROM korea_corpus_admissions"))
        self.digests = {r["source_identity"]: r["original_text_sha256"]
                        for r in self.records}

    def store(self, identity, english):
        self.conn.execute(
            "UPDATE articles SET text_english = ? WHERE id = ?",
            (english, self.ids[identity]))
        self.conn.execute(
            "UPDATE korea_corpus_admissions SET processing_state='processed' "
            "WHERE source_identity = ?", (identity,))
        self.conn.commit()

    def reviewed(self, news_id):
        data = json.loads((ROOT / "research/korea_english_reviewed"
                           / (news_id + ".json")).read_text(encoding="utf-8"))
        return "\n".join(t["text_en"] for t in data["translations"])

    def gate(self):
        with mock.patch.object(bridge, "english_recheck_failures", REAL_RECHECK):
            return bridge.publication_gate_detail(
                self.conn, released=self.digests, excluded={})

    def test_passing_stored_english_publishes(self):
        ident = "korea-policy:156784297"
        self.store(ident, self.reviewed("156784297"))
        publishable, _, held = self.gate()
        self.assertEqual(publishable[self.ids[ident]], ident)
        self.assertNotIn(self.ids[ident], held)

    def test_altered_stored_english_is_held(self):
        ident = "korea-policy:156784297"
        english = self.reviewed("156784297")
        self.store(ident, english)
        self.assertNotIn(self.ids[ident], self.gate()[2])
        # The real risk: a stored line loses a number the source has.
        lines = english.split("\n")
        changed = next(i for i, line in enumerate(lines)
                       if NUMBER.search(line))
        lines[changed] = NUMBER.sub("", lines[changed])
        self.store(ident, "\n".join(lines))
        publishable, hidden, held = self.gate()
        # Released original: the Record stays, English is withheld.
        self.assertEqual(held[self.ids[ident]], "qa_held")
        self.assertIn(self.ids[ident], publishable)

    def test_translation_bound_to_another_digest_is_held(self):
        ident = "korea-policy:156784297"
        self.store(ident, self.reviewed("156784297"))
        pin = self.digests[ident]
        for bound, held_expected in ((pin, False), ("0" * 64, True)):
            self.conn.execute(
                "UPDATE korea_corpus_admissions SET translation_original_sha256 = ? "
                "WHERE source_identity = ?", (bound, ident))
            self.conn.commit()
            publishable, _, held = self.gate()
            self.assertIn(self.ids[ident], publishable)
            self.assertEqual(self.ids[ident] in held, held_expected)
            if held_expected:
                self.assertEqual(held[self.ids[ident]], "qa_held")

    def test_processed_row_without_english_fails_closed(self):
        ident = "korea-policy:156785691"
        self.store(ident, None)
        publishable, hidden, held = self.gate()
        self.assertEqual(held[self.ids[ident]], "qa_held")
        digests = dict(self.digests)
        del digests[ident]
        with mock.patch.object(bridge, "english_recheck_failures", REAL_RECHECK):
            publishable, hidden, _ = bridge.publication_gate_detail(
                self.conn, released=digests, excluded={})
        # No released original to stand on: the row is hidden entirely.
        self.assertIn(self.ids[ident], hidden)


class TestStagedManifest(unittest.TestCase):
    def test_staged_manifest_is_valid_manual_and_mnd_only(self):
        cfg = load_manifest(STAGED_MANIFEST)
        self.assertEqual(cfg.desk.desk_id, "korea")
        self.assertEqual([(s.slug, s.access_method, s.adapter) for s in cfg.sources],
                         [(bridge.SOURCE_SLUG, "manual", None)])
        self.assertEqual({i.institution_id for i in cfg.institutions},
                         {"kr_policy_briefing", "kr_mnd"})

    def test_manifest_is_discoverable_only_once_activated(self):
        from core.manifests import load_all_desks
        activated = (ROOT / gp.KOREA_MANIFEST).exists()
        self.assertEqual("korea" in load_all_desks(), activated)
        self.assertNotEqual(
            (ROOT / "config" / "korea_daily_activation" / "manifest.json").exists(),
            activated)


if __name__ == "__main__":
    unittest.main()
