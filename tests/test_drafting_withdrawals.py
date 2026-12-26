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
from core import brief_story_discovery as discovery
from core import daily_machine_records as dmr
from core import record_corrections as rc
from core import regional_weekly_inventory as regional_inventory
from core import vietnam_briefs_handoff as vietnam_links
from core.brief_editorial_evidence import load_editorial_evidence
from scripts import author_brief, draft_korea_english_analysis as korea_draft
from scripts import build_vietnam_sunday_packet as vn_builder
from scripts import indonesia_weekly_writer_sources as indonesia_loader
from scripts import japan_weekly_writer_sources as japan_loader
from scripts import prepare_vietnam_briefs_evidence as vn_feeder
from scripts import sunday_korea_quarantine_gate as korea_gate
from scripts import sunday_research_editor_delivery_gate as delivery_gate
from scripts import send_korea_english_owner_drafts as korea_send
from scripts import sunday_briefs_auto_writer as sunday
from scripts import sunday_corpus_readiness as readiness
from scripts import weekly_briefs_auto_writer as friday
from scripts import weekly_editorial_handoff as friday_email
from tests import test_regional_weekly_inventory as inventory_case
from tests import test_vietnam_briefs_evidence_feeder as feeder_case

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


def vn_feeder_pack_dir():
    return Path(__file__).resolve().parents[1] / "research" / "briefs_editorial_evidence"


def vietnam_feeder_fixtures():
    return feeder_case.queue(), feeder_case.NOTES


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


class RefreshedPacket(unittest.TestCase):
    """The workflow's order: gate the committed packet, rebuild it, gate again."""

    WEEK = "2026-10-10"

    def refresh(self, tmp, sources):
        """The builder's merge of a committed packet, with no new Vietnam rows."""
        queue = {"schema": "vietnam-mps-pilot-review-queue/1"}
        with mock.patch.object(vn_feeder, "verified_queue", return_value=[]):
            packet = vn_feeder.make_packet(
                queue, {"schema": "vietnam-editorial-notes/1", "entries": []},
                self.WEEK, previous=sources)
        path = Path(tmp) / (self.WEEK + ".json")
        path.write_text(vn_feeder.canonical_json(packet), encoding="utf-8")
        return path, packet

    def committed(self):
        return json.loads((vn_feeder_pack_dir() / (self.WEEK + ".json"))
                          .read_text(encoding="utf-8"))

    def first_gate(self, tmp, packet):
        path = Path(tmp) / (self.WEEK + ".json")
        path.write_text(json.dumps(packet, ensure_ascii=False), encoding="utf-8")
        return korea_gate.inspect(packet=path, week_ending=self.WEEK,
                                  as_of=self.WEEK, permit_missing=True)

    def test_first_gate_passes_a_committed_packet_listing_a_withdrawn_source(self):
        raw = self.committed()
        with tempfile.TemporaryDirectory() as tmp:
            for flag in (None, "1"):
                with self.subTest(flag=flag), configured(
                        planted(raw["items"][0]["source_url"]), flag):
                    self.assertEqual(
                        self.first_gate(tmp, raw)["other_desk_source_count"],
                        len(raw["items"]) - 1)

    def test_first_gate_still_refuses_a_withdrawn_korea_row(self):
        raw = self.committed()
        url = raw["items"][0]["source_url"]
        raw["items"][0] = dict(raw["items"][0], desk="korea")
        with configured(planted(url)), tempfile.TemporaryDirectory() as tmp, \
                self.assertRaisesRegex(korea_gate.KoreaSundayHold,
                                       "korea_not_admitted_to_sunday"):
            self.first_gate(tmp, raw)

    def test_withdrawn_source_is_dropped_and_the_gates_still_pass(self):
        raw = self.committed()
        japan = [x for x in raw["items"] if x["desk"] == "japan"]
        with configured(planted(japan[0]["source_url"])), \
                tempfile.TemporaryDirectory() as tmp:
            path, packet = self.refresh(tmp, dict(raw, items=japan))
            self.assertEqual(packet["items"], japan[1:])
            gate = korea_gate.inspect(packet=path, week_ending=self.WEEK,
                                      as_of=self.WEEK)
            self.assertEqual(gate["other_desk_source_count"], len(japan) - 1)

    def test_withholding_gate_counts_the_same_roster(self):
        raw = self.committed()
        japan = [x for x in raw["items"] if x["desk"] == "japan"]
        vietnam = [x for x in raw["items"] if x["desk"] == "vietnam"]
        with configured(planted(japan[0]["source_url"])), \
                tempfile.TemporaryDirectory() as tmp:
            _, packet = self.refresh(tmp, dict(raw, items=japan))
            # Vietnam rows as the builder would have selected them.
            path = Path(tmp) / (self.WEEK + ".json")
            path.write_text(json.dumps(dict(packet, items=packet["items"] + vietnam),
                                       ensure_ascii=False), encoding="utf-8")
            safe = Path(tmp) / "safe"
            safe.mkdir()
            receipt = delivery_gate.check(
                week_ending=self.WEEK, as_of=self.WEEK, packet=path,
                send_email=True, safe_out=safe / path.name)
            self.assertEqual(receipt["editor_packet_source_count"], len(japan) - 1)

    def test_withdrawn_vietnam_candidate_takes_no_slot(self):
        queue, notes = vietnam_feeder_fixtures()
        with configured([]):
            before = vn_feeder.make_packet(queue, notes, self.WEEK)["items"]
        with configured(planted(before[0]["source_url"])):
            self.assertEqual(
                vn_feeder.make_packet(queue, notes, self.WEEK)["items"], before[1:])

    def test_withdrawn_vietnam_source_is_not_counted_as_eligible(self):
        queue, notes = vietnam_feeder_fixtures()

        def prepared(_repo, _commit, queue_dir):
            queue_dir.mkdir()
            (queue_dir / "review_queue.json").write_text(
                vn_feeder.canonical_json(queue), encoding="utf-8")

        with configured(planted(queue["records"][0]["canonical_url"])), \
                tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(vn_builder.queue_builder, "prepare", prepared):
            path = Path(tmp) / "notes.json"
            path.write_text(vn_feeder.canonical_json(notes), encoding="utf-8")
            result = vn_builder.build(
                state_repo=tmp, state_commit="a" * 40, week_ending=self.WEEK,
                notes=path, output=Path(tmp) / (self.WEEK + ".json"))
        self.assertEqual((result["vietnam_sources"],
                          result["in_window_machine_eligible"]), (1, 1))

    def test_malformed_list_stops_the_packet_build(self):
        queue, notes = vietnam_feeder_fixtures()
        with configured(MALFORMED), self.assertRaisesRegex(ValueError, "withdrawal 1"):
            vn_feeder.make_packet(queue, notes, self.WEEK)


class SundayReadiness(unittest.TestCase):
    def inspect(self):
        rows = [row(1, "china"), row(2, "singapore")]
        with mock.patch.object(readiness, "get_articles_for_desks", return_value=rows):
            return readiness.inspect(week_ending=SAT, as_of=SAT, review_day="2026-10-11",
                                     marker_path=Path("no-such-marker"))

    def test_a_wholly_withdrawn_second_desk_does_not_count(self):
        gate = "fewer_than_two_desks_with_usable_source_text"
        with configured([]):
            before = self.inspect()
        self.assertEqual(before["desks_with_usable_text"], ["china", "singapore"])
        self.assertNotIn(gate, before["unmet_gates"])
        with configured(planted("https://example.com/2")):
            after = self.inspect()
        self.assertEqual(after["desks_with_usable_text"], ["china"])
        self.assertIn(gate, after["unmet_gates"])

    def test_malformed_list_stops_the_check(self):
        with configured(MALFORMED), self.assertRaises(ValueError):
            self.inspect()


class DiscoveryPrompt(unittest.TestCase):
    SLUG = "2026/10/08/headline-spelled-out-in-the-address"

    def test_writer_is_told_nothing_about_a_withdrawn_entry(self):
        kept = {"id": "kept-1", "desk": "indonesia", "date": "2026-10-08",
                "reason": "official_link_lane_not_full_text_evidence"}
        gone = dict(kept, id=self.SLUG, reason="withdrawn")
        packet = discovery.discovery_packet([], [], inventory=[kept, gone])
        self.assertEqual(packet["inventory"], [kept, gone])  # private receipt
        prompt = json.dumps(discovery.prompt_packet(packet))
        self.assertIn("kept-1", prompt)
        self.assertNotIn(self.SLUG, prompt)


class FridayEmail(unittest.TestCase):
    ROWS = [{"id": "JP-%d" % n, "url": "https://example.com/%d" % n} for n in (1, 2)]

    class Rendered(Exception):
        pass

    def offered(self):
        """What main() hands to the writer and to the emailed appendix."""
        seen = {}

        def compose(_side, _as_of, *, supplemental=()):
            seen["model"] = [r["id"] for r in supplemental]

        def render(_side, *, japan_sources, indonesia_sources, **_):
            seen["email"] = [r["id"] for r in japan_sources + indonesia_sources]
            raise self.Rendered

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(japan_loader, "load_japan_writer_sources",
                                  return_value=self.ROWS), \
                mock.patch.object(indonesia_loader, "load_indonesia_writer_sources",
                                  return_value=[]), \
                mock.patch.object(friday, "compose", compose), \
                mock.patch.object(friday_email, "render_packet", render), \
                mock.patch.object(vietnam_links, "load_candidates", return_value=[]), \
                self.assertRaises(self.Rendered):
            side = Path(tmp) / "side.json"
            side.write_text(json.dumps({"week_ending": SAT}), encoding="utf-8")
            friday_email.main([
                "--sidecar", str(side), "--out", str(Path(tmp) / "out.txt"),
                "--write-automatic", "--as-of", FRI,
                "--use-japan-research", "--use-indonesia-research"])
        return seen

    def test_withdrawn_source_reaches_neither_writer_nor_email(self):
        with configured(planted(self.ROWS[0]["url"])):
            self.assertEqual(self.offered(), {"model": ["JP-2"], "email": ["JP-2"]})
        with configured([]):
            self.assertEqual(self.offered()["email"], ["JP-1", "JP-2"])

    def test_malformed_list_stops_the_handoff(self):
        with configured(MALFORMED), self.assertRaisesRegex(ValueError, "withdrawal 1"):
            self.offered()


class VietnamLinkPointers(unittest.TestCase):
    def pointers(self):
        return [r["canonical_url"] for r in vietnam_links.load_candidates(SAT, FRI)]

    def test_withdrawn_link_is_left_out_of_the_email(self):
        with configured([]):
            before = self.pointers()
        self.assertTrue(before)
        with configured(planted(before[0])):
            self.assertEqual(self.pointers(), before[1:])

    def test_malformed_list_stops_the_pointers(self):
        with configured(MALFORMED), self.assertRaisesRegex(ValueError, "withdrawal 1"):
            self.pointers()


class WeeklyInventory(unittest.TestCase):
    def held(self):
        report = regional_inventory.build_inventory(
            registry=inventory_case.registry(),
            rows=[inventory_case.row(1, "china"), inventory_case.row(2, "singapore")],
            week_ending=SAT, as_of=SAT, review_day="2026-10-11")
        return report["held_production_records"], report["production_evidence"]

    def test_withdrawn_record_is_held_as_withdrawn(self):
        url = inventory_case.row(1, "china")["url"]
        with configured(planted(url)):
            held, evidence = self.held()
        self.assertEqual(held, [{"record_id": 1, "desk": "china", "reason": "withdrawn"}])
        self.assertEqual([e["id"] for e in evidence], [2])
        with configured([]):
            self.assertEqual(self.held()[0], [])

    def test_withdrawn_record_does_not_count_toward_the_two_desks(self):
        def preflight():
            report = regional_inventory.build_inventory(
                registry=inventory_case.registry(),
                rows=[inventory_case.row(1, "china"), inventory_case.row(2, "singapore")],
                week_ending=SAT, as_of=SAT, review_day="2026-10-11")
            return report["unmet_production_gates"]

        gate = "fewer_than_two_desks_with_usable_source_text"
        with configured([]):
            self.assertNotIn(gate, preflight())
        with configured(planted(inventory_case.row(2, "singapore")["url"])):
            self.assertIn(gate, preflight())

    def test_malformed_list_stops_the_inventory(self):
        with configured(MALFORMED), self.assertRaisesRegex(ValueError, "withdrawal 1"):
            self.held()


if __name__ == "__main__":
    unittest.main()
