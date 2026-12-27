"""Finite-feed continuity and preserved snapshots; only measured source fixtures."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from core.collection.vietnam_rss_frontier import stitch
from scraper.sources.vn_shadow_http import Raw
from scripts import vietnam_mps_rss_history as history
from tests.test_vn_ministry_adapters import FIX, adapter, MPS


class RSSFrontier(unittest.TestCase):
    def setUp(self):
        self.a = adapter(MPS)
        payload = (FIX / 'mps-rss-34.bin').read_bytes()
        self.items, _ = self.a._rss(Raw(self.a.profile.listing, 200,
            {'content-type': 'application/xml'}, payload, False, '2026-10-06T00:00:00+00:00'))

    def snap(self, items, day):
        return {'items': copy.deepcopy(items), 'sha256': str(day),
                'retrieved_at': '2026-10-%02dT00:00:00+00:00' % day}

    def test_overlapping_feed_recovers_late_item_and_keeps_older_window(self):
        # An actual Oct 5 item appears behind another Oct 5 item on the next
        # simulated observation. No fabricated publisher identity/text/date.
        old = [self.items[0]] + self.items[2:]
        newer = self.items[:3]
        selected, chain = stitch([self.snap(old, 6), self.snap(newer, 7)],
                                 '2026-09-30', '2026-10-05')
        self.assertEqual({i['url'] for i in selected}, {i['url'] for i in self.items[:5]})
        self.assertEqual(chain, ['6', '7'])

    def test_complete_turnover_cannot_be_called_a_quiet_day(self):
        with self.assertRaisesRegex(ValueError, 'no surviving identity'):
            stitch([self.snap(self.items[4:], 6), self.snap(self.items[:3], 7)],
                   '2026-09-30', '2026-10-05')

    def test_unknown_window_boundary_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'no proven window boundary'):
            stitch([self.snap(self.items[:3], 6)], '2026-09-30', '2026-10-05')

    def test_disappearance_above_new_tail_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'disappeared'):
            stitch([self.snap(self.items, 6), self.snap([self.items[0], self.items[2]], 7)],
                   '2026-09-30', '2026-10-05')

    def test_date_drift_order_drift_and_budget_are_refused(self):
        changed = copy.deepcopy(self.items[:3])
        changed[0]['rss_instant_utc'] = self.items[1]['rss_instant_utc']
        with self.assertRaisesRegex(ValueError, 'timestamp changed'):
            stitch([self.snap(self.items, 6), self.snap(changed, 7)],
                   '2026-09-30', '2026-10-05')
        with self.assertRaisesRegex(ValueError, 'newest-first'):
            stitch([self.snap(list(reversed(self.items)), 6)], '2026-10-06', '2026-10-06')
        with self.assertRaises(ValueError):
            stitch([self.snap(self.items, 6)] * 65, '2026-10-01', '2026-10-05')

    def test_replaying_unchanged_snapshots_is_idempotent(self):
        a, _ = stitch([self.snap(self.items, 6)], '2026-10-01', '2026-10-05')
        b, _ = stitch([self.snap(self.items, 6), self.snap(self.items, 7)],
                       '2026-10-01', '2026-10-05')
        self.assertEqual(a, b)

    def test_preserved_recovery_snapshots_still_continue_the_feed(self):
        # State written by the October 2026 recovery holds its snapshots under
        # their own capture role; every later run must still read them.
        payload = (FIX / 'mps-rss-34.bin').read_bytes()
        sha = hashlib.sha256(payload).hexdigest()
        cap = {'role': 'recovery_listing', 'url': self.a.profile.listing, 'http_status': 200,
               'payload_bytes': len(payload), 'payload_sha256': sha,
               'content_type': 'application/xml', 'retrieved_at': '2026-10-06T00:00:00+00:00'}
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            (state / 'ledger').mkdir()
            (state / 'captures').mkdir()
            (state / 'captures' / (sha + '.bin')).write_bytes(payload)
            (state / 'ledger' / 'a.json').write_text(
                json.dumps({'source_slug': MPS, 'captures': [cap]}))
            self.assertEqual([s['sha256'] for s in history.stored(self.a, state)], [sha])
            (state / 'captures' / (sha + '.bin')).write_bytes(payload + b'tamper')
            with self.assertRaisesRegex(ValueError, 'hash or scope'):
                history.stored(self.a, state)
