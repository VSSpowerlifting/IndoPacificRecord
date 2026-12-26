"""A withdrawn Record is not offered to drafting, with or without the publisher flag.

Every case plants a scratch withdrawals list. No model, mail or tracked write.
"""
import contextlib
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from config import DB_PATH
from core import daily_machine_records as dmr
from core import record_corrections as rc
from core.brief_editorial_evidence import load_editorial_evidence
from scripts import author_brief, draft_korea_english_analysis as korea_draft
from scripts import send_korea_english_owner_drafts as korea_send
from scripts import sunday_briefs_auto_writer as sunday
from scripts import weekly_briefs_auto_writer as friday

SAT, FRI = "2026-10-10", "2026-10-09"


@contextlib.contextmanager
def configured(withdrawals, flag=None):
    """A scratch list; ``flag`` is IPR_APPLY_WITHDRAWALS (None leaves it unset)."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "record_corrections.json"
        data = json.loads(rc.PATH.read_text(encoding="utf-8"))
        path.write_text(json.dumps(dict(data, withdrawals=withdrawals)), encoding="utf-8")
        with mock.patch.object(rc, "PATH", path), mock.patch.dict(os.environ):
            os.environ.pop(rc.PUBLISHING, None)
            if flag is not None:
                os.environ[rc.PUBLISHING] = flag
            yield


def planted(*urls):
    return [{"source_url": url, "withdrawn_on": "2099-01-02",
             "decision": "DECISION_LOG.md: 2099-01-01 — Test only",
             "notice": "IPR took this record off the site."} for url in urls]


MALFORMED = [{"source_url": "https://example.com/1"}]


def row(ident, desk):
    return {"id": ident, "desk_id": desk, "url": "https://example.com/%d" % ident,
            "published_date": "2026-10-08", "source_slug": "example",
            "source_name": "Agency", "source_language_tag": "en",
            "title_original": "Title", "title_english": "Title",
            "text_english": None, "text_original": "B" * 600,
            "analyzed_at": None, "is_significant": 0, "passed_relevance": None}


ROWS = [row(1, "china"), row(2, "singapore"), row(3, "singapore")]
LINK = "https://example.com/link"


def sidecar():
    return {"week_start": "2026-10-04", "week_ending": SAT,
            "desks": ["china", "singapore"],
            "source_trail": [sunday.trail_entry(r) for r in ROWS]}


@contextlib.contextmanager
def stored(module):
    """Three stored rows and one official link, in place of the corpus."""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE regional_official_source_links (source_identity, desk, "
                 "publisher_posted_date, canonical_official_url)")
    conn.execute("INSERT INTO regional_official_source_links VALUES (?,?,?,?)",
                 ("link-1", "philippines", "2026-10-08", LINK))
    with contextlib.closing(conn), \
            mock.patch.object(module, "get_articles_for_desks", return_value=ROWS), \
            mock.patch.object(module, "read_only",
                              lambda _path: contextlib.nullcontext(conn)), \
            mock.patch("core.brief_story_discovery.eligibility", return_value=None):
        yield


class SundayEvidence(unittest.TestCase):
    def choose(self, **kwargs):
        with stored(sunday):
            chosen = sunday.choose_evidence(sidecar(), as_of=SAT, **kwargs)
        return sorted(r["id"] for r, _ in chosen)

    def test_withdrawn_record_is_not_offered_whatever_the_publisher_flag(self):
        for flag in (None, "0", "1"):
            with self.subTest(flag=flag), configured(planted(ROWS[1]["url"]), flag):
                self.assertEqual(self.choose(), [1, 3])

    def test_unlisted_records_are_still_offered(self):
        with configured(planted("https://example.com/other")):
            self.assertEqual(self.choose(), [1, 2, 3])

    def test_discovery_inventory_records_the_reason(self):
        found = []
        with configured(planted(ROWS[1]["url"], LINK)):
            self.assertEqual(self.choose(discovery_inventory=found), [1, 3])
        reasons = {item["id"]: item["reason"] for item in found}
        self.assertEqual(reasons, {"link-1": "withdrawn", 1: "eligible",
                                   2: "withdrawn", 3: "eligible"})

    def test_malformed_list_stops_selection(self):
        with configured(MALFORMED), self.assertRaisesRegex(ValueError, "withdrawal 1"):
            self.choose()

    def test_withdrawn_address_does_not_return_as_research(self):
        """With the stored row left out, the duplicate-URL refusal no longer sees it."""
        note = {"id": "JP-W41-01", "desk": "japan", "source_url": ROWS[1]["url"],
                "status": "unapproved-source-linked-editorial-candidate",
                "copy_scope": "private-model-drafting-only-no-source-body"}
        kept = dict(note, id="JP-W41-02", source_url="https://example.com/research")

        class Offered(Exception):
            pass

        def capture(items):
            raise Offered([e["id"] for e in items])

        with configured(planted(ROWS[1]["url"])), stored(sunday), \
                mock.patch.object(dmr, "editorial_candidates", return_value=[]), \
                mock.patch.object(sunday, "research_prompt", capture), \
                self.assertRaises(Offered) as offered:
            sunday.compose(sidecar(), SAT, supplemental=[note, kept], client=object())
        self.assertEqual(offered.exception.args[0], ["JP-W41-02"])


class FridayWriter(unittest.TestCase):
    def side(self):
        return dict(sidecar(), week_ending=SAT)

    def choose(self):
        with stored(friday):
            return sorted(r["id"] for r, _ in friday.choose_evidence(self.side(), as_of=FRI))

    def test_withdrawn_record_is_not_offered_and_others_are(self):
        with configured(planted(ROWS[1]["url"])):
            self.assertEqual(self.choose(), [1, 3])
        with configured([]):
            self.assertEqual(self.choose(), [1, 2, 3])

    def test_withdrawn_research_source_is_not_offered(self):
        class Offered(Exception):
            pass

        def schema(_ids, *, supplemental_ids):
            raise Offered(supplemental_ids)

        sources = [{"id": "A-1", "url": "https://example.com/a"},
                   {"id": "B-1", "url": "https://example.com/b"}]
        with configured(planted("https://example.com/a")), stored(friday), \
                mock.patch.object(friday, "writing_schema", schema), \
                self.assertRaises(Offered) as offered:
            friday.compose(self.side(), FRI, supplemental=sources, client=object())
        self.assertEqual(offered.exception.args[0], ["B-1"])

    def test_malformed_list_stops_selection(self):
        with configured(MALFORMED), self.assertRaisesRegex(ValueError, "withdrawal 1"):
            self.choose()


class Scaffold(unittest.TestCase):
    def build(self):
        draft = author_brief.build_draft(ROWS, desks=["china", "singapore"],
                                         week_start="2026-10-04", week_ending=SAT)
        return [e["record_id"] for e in draft["source_trail"]], draft["coverage_by_desk"]

    def test_withdrawn_record_leaves_the_trail_but_not_the_stored_count(self):
        with configured([]):
            ids, coverage = self.build()
        self.assertEqual(ids, [1, 2, 3])
        with configured(planted(ROWS[1]["url"])):
            self.assertEqual(self.build(), ([1, 3], coverage))

    def test_malformed_list_stops_the_scaffold(self):
        with configured(MALFORMED), self.assertRaisesRegex(ValueError, "withdrawal 1"):
            self.build()


class DailyCandidates(unittest.TestCase):
    def offered(self):
        return [r["source_url"] for r in
                dmr.editorial_candidates(DB_PATH, "2026-01-01", "2026-12-31")]

    def test_withdrawn_record_gives_its_place_to_the_next(self):
        with configured([]):
            before = self.offered()
        self.assertEqual(len(before), 2)
        with configured(planted(before[0])):
            after = self.offered()
        self.assertEqual(len(after), 2)
        self.assertNotIn(before[0], after)
        self.assertEqual(after[0], before[1])

    def test_malformed_list_stops_candidates(self):
        with configured(MALFORMED), self.assertRaisesRegex(ValueError, "withdrawal 1"):
            self.offered()


class TypedResearch(unittest.TestCase):
    def test_withdrawn_source_is_dropped_and_others_kept(self):
        with configured([]):
            before = load_editorial_evidence(SAT, SAT)
        with configured(planted(before[0]["source_url"])):
            self.assertEqual(load_editorial_evidence(SAT, SAT), before[1:])

    def test_malformed_list_stops_the_packet(self):
        with configured(MALFORMED), self.assertRaisesRegex(ValueError, "withdrawal 1"):
            load_editorial_evidence(SAT, SAT)


class KoreaOwnerDrafts(unittest.TestCase):
    ROWS = [{"source_identity": "mnd:%d" % n, "official_url": "https://example.com/%d" % n,
             "original_text_sha256": str(n) * 64, "publisher_posted_date": "2026-10-08"}
            for n in (1, 2)]

    def plan(self):
        with mock.patch.object(korea_send, "read_release_index", return_value=self.ROWS), \
                mock.patch.object(korea_send, "public_registry", return_value=[]), \
                mock.patch.object(korea_send, "is_pdf_derived", return_value=False), \
                mock.patch.object(korea_send, "source_paragraphs"), \
                mock.patch.object(korea_send, "translation_call_count", return_value=1), \
                mock.patch.object(korea_send, "read_receipts", return_value=({}, set())):
            return [r["source_identity"] for r in korea_send.plan_run()[0]]

    def test_withdrawn_original_is_not_planned_and_others_are(self):
        with configured([]):
            self.assertEqual(self.plan(), ["mnd:1", "mnd:2"])
        with configured(planted("https://example.com/1")):
            self.assertEqual(self.plan(), ["mnd:2"])

    def test_withdrawn_original_never_reaches_the_model(self):
        client = mock.Mock()
        with configured(planted("https://example.com/1")), \
                mock.patch.object(korea_draft, "is_pdf_derived", return_value=False), \
                self.assertRaisesRegex(Exception, "korea_withdrawn_original"):
            korea_draft.draft(self.ROWS[0], client=client)
        self.assertEqual(client.mock_calls, [])

    def test_malformed_list_stops_planning(self):
        with configured(MALFORMED), self.assertRaisesRegex(ValueError, "withdrawal 1"):
            self.plan()


if __name__ == "__main__":
    unittest.main()
