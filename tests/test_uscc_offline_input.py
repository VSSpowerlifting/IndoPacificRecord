"""USCC standing-family qualifier tests.

SYNTHETIC: every HTML fixture here is invented expression, not a USCC release.
Synthetic success shows the code path works; it is not evidence that any real
release qualifies. Authentic evidence is the optional private replay at the end
(skipped unless IPR_USCC_PRIVATE_EVIDENCE names the private custody directory),
which prints and asserts hashes and dispositions only.
"""
import hashlib
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from core import uscc_offline_input as Q
from core.uscc_offline_input import USCCInputHold, qualify

SLUG = 'press-release-synthetic-example'
URL = 'https://www.uscc.gov/press-releases/' + SLUG
ID = 'uscc-press:' + SLUG
DAY = '2026-07-18'
NARRATIVE = 'Invented delegation visit facts.'
QUOTE = '“Invented quotation sentence.”'
BOILER = 'Invented institutional boilerplate sentence.'
SOCIAL = ('<p><a href="https://x.com/i">X</a><br><a href="https://www.linkedin.com/i">'
          'LinkedIn</a></p>')
ROBOTS = b'User-agent: *\nAllow: /\n'
AGENT = 'IndoPacificRecordResearchBot/1.0 (+https://indopacificrecord.org/about.html)'
COMMIT = 'a' * 40


def page(body=None, title='Invented example', head='', footer='', date='07/18/2026'):
    body = body if body is not None else (
        f'<p><em>Invented</em> subtitle.</p><p>{NARRATIVE}</p><p>{QUOTE}</p><p>{BOILER}</p>{SOCIAL}')
    return (f'<html><head><link rel="canonical" href="{URL}">{head}</head><body>'
            f'<article class="press-release full" about="/press-releases/{SLUG}">'
            f'<div class="field--name-field-date"><time datetime="{DAY}T12:00:00Z">{date}</time></div>'
            f'<div class="field--name-body"><h2>{title}</h2>{body}</div></article>'
            f'{footer}</body></html>').encode()


RAW = page()


def access(raw=RAW, robots=ROBOTS, **change):
    a = {'capture_sha256': hashlib.sha256(raw).hexdigest(), 'payload_bytes': len(raw),
         'requested_url': URL, 'final_url': URL, 'http_status': 200,
         'content_type': 'text/html; charset=utf-8', 'retrieved_utc': '2026-11-03T00:00:00Z',
         'user_agent': AGENT, 'robots_sha256': hashlib.sha256(robots).hexdigest()}
    a.update(change)
    return a


def run(raw=RAW, ident=ID, acc=None, robots=ROBOTS, day=DAY):
    return qualify(raw, source_identity=ident, canonical_url=URL, publication_date=day,
                   access=access(raw, robots) if acc is None else acc, robots_txt=robots)


class SyntheticEligibilityTests(unittest.TestCase):
    """SYNTHETIC positive path and complete paragraph accounting."""

    def test_synthetic_release_passes_all_six_checks(self):
        out = run()
        self.assertEqual(out, run())  # deterministic
        m = out['manifest']
        self.assertEqual(m['checks_passed'], list(Q.CHECKS))
        self.assertEqual([p['index'] for p in m['included_paragraphs']], [0, 1])
        self.assertEqual({p['index']: p['reason'] for p in m['excluded_paragraphs']},
                         {2: 'quotation', 3: 'institutional_boilerplate_and_social_labels',
                          4: 'institutional_boilerplate_and_social_labels'})
        self.assertEqual(out['potential_input']['narrative'],
                         'Invented subtitle.\n\n' + NARRATIVE)
        for flag in ('model_transmission_authorized', 'publication_authorized',
                     'complete_original_input'):
            self.assertIs(m[flag], False)
        # 90 words is an output size limit on a later note, never an authorization.
        self.assertEqual(m['potential_note_max_words'], 90)
        self.assertEqual(m['public_scope'], 'official_link_only')

    def test_excluded_content_never_reaches_input_or_manifest(self):
        out = run()
        text = out['potential_input']['narrative']
        for excluded in (QUOTE, BOILER, 'LinkedIn', 'x.com'):
            self.assertNotIn(excluded, text)
        blob = json.dumps(out['manifest'], ensure_ascii=False)
        for prose in (NARRATIVE, QUOTE, BOILER, 'Invented example', 'subtitle'):
            self.assertNotIn(prose, blob)


class IndividualHoldTests(unittest.TestCase):
    """SYNTHETIC negative cases: each failure holds the whole release with a fixed code."""

    def hold(self, code, **kw):
        with self.assertRaises(USCCInputHold) as cm:
            run(**kw)
        self.assertEqual(str(cm.exception), code)
        self.assertNotIn('Invented', str(cm.exception))

    def test_identity_and_source_specific_holds(self):
        self.hold('publication_identity_mismatch', ident=ID + '-other')
        june = 'uscc-press:press-release-plain-english-guide-ai-tech-stack'
        self.hold('source_specific_hold', ident=june)

    def test_changed_and_truncated_captures(self):
        a = access()
        self.hold('access_receipt_mismatch', raw=RAW + b' ', acc=a)
        self.hold('access_receipt_mismatch', raw=RAW[:-7], acc=a)
        cut = RAW[:-7]
        self.hold('incomplete_html', raw=cut, acc=access(cut))

    def test_access_conditions(self):
        self.hold('access_receipt_missing', acc={})
        self.hold('access_receipt_missing', acc={**access(), 'extra': 1})
        self.hold('access_redirect_or_url_mismatch', acc=access(final_url=URL + '?x'))
        self.hold('access_not_public_html', acc=access(http_status=403))
        self.hold('access_not_public_html', acc=access(content_type='application/pdf'))
        self.hold('robots_receipt_mismatch', acc=access(robots_sha256='0' * 64))
        blocked = b'User-agent: *\nDisallow: /press-releases/\n'
        self.hold('robots_restricted', robots=blocked, acc=access(robots=blocked))
        gated = page(footer='<form><input type="password"></form>')
        self.hold('access_gate_present', raw=gated, acc=access(gated))
        notice = page(footer='<footer>Copyright 2026 Example. All rights reserved.</footer>')
        self.hold('source_notice_present', raw=notice, acc=access(notice))

    def test_structure_and_date(self):
        for raw, code in [
            (page(date='07/19/2026'), 'source_date_mismatch'),
            (page(date='not a date'), 'invalid_visible_date'),
            (page(body=f'<p>{NARRATIVE}</p><img src="x"><p>{BOILER}</p>{SOCIAL}'),
             'unsupported_body_content'),
            (page(body=f'<p>{NARRATIVE}</p><div>x</div><p>{BOILER}</p>{SOCIAL}'),
             'unrecognized_release_structure'),
            (page(head='<link rel="canonical" href="https://example.test/">'),
             'ambiguous_identity'),
            (page(body=f'<p>{NARRATIVE} <time datetime="{DAY}">07/18/2026</time></p>'
                       f'<p>{BOILER}</p>{SOCIAL}'), 'ambiguous_body_or_date'),
            (page(title='Invented example</h2><h2>Second invented title'), 'ambiguous_title'),
        ]:
            with self.subTest(code=code):
                self.hold(code, raw=raw, acc=access(raw))
        self.hold('source_date_mismatch', day='2026-07-25')

    def test_contractor_or_third_party_authorship_holds(self):
        for raw in (page(body=f'<p>Prepared by Example Contractor LLC.</p><p>{BOILER}</p>{SOCIAL}'),
                    page(body=f'<p>{NARRATIVE}</p><p>Source: Example Institute</p><p>{BOILER}</p>{SOCIAL}'),
                    page(body=f'<p>{NARRATIVE} Commissioned from Example Group.</p><p>{BOILER}</p>{SOCIAL}'),
                    page(head='<meta name="author" content="Example Person">'),
                    page(footer='<span rel="author">Example</span>')):
            with self.subTest(raw=len(raw)):
                self.hold('authorship_indicator_present', raw=raw, acc=access(raw))

    def test_linked_works_attachments_and_media_hold(self):
        for raw in (page(body=f'<p>{NARRATIVE} <a href="https://www.uscc.gov/x.pdf">report</a></p>'
                              f'<p>{BOILER}</p>{SOCIAL}'),
                    page(body=f'<p>{NARRATIVE}</p><p><a href="https://example.test">x</a></p>'
                              f'<p>{BOILER}</p>{SOCIAL}')):
            with self.subTest(raw=len(raw)):
                self.hold('linked_work_present', raw=raw, acc=access(raw))
        video = page(body=f'<p>{NARRATIVE}</p><video></video><p>{BOILER}</p>{SOCIAL}')
        self.hold('unsupported_body_content', raw=video, acc=access(video))

    def test_ambiguous_or_non_narrative_releases_hold(self):
        for raw, code in [
            # narrative resumes after a quotation: selection is ambiguous
            (page(body=f'<p>{NARRATIVE}</p><p>{QUOTE}</p><p>More facts.</p><p>{BOILER}</p>{SOCIAL}'),
             'unrecognized_release_structure'),
            # a last paragraph whose link is not a social label (R2 keeps this hold)
            (page(body=f'<p>{NARRATIVE}</p><p>{QUOTE}</p><p>{BOILER}</p>'
                       '<p><a href="https://example.test/i">Example</a></p>'),
             'unrecognized_release_structure'),
            # quotations only
            (page(body=f'<p>{QUOTE}</p><p>{BOILER}</p>{SOCIAL}'), 'no_official_narrative'),
            (page(title='Opening statement of a Commissioner'), 'speech_or_testimony'),
            (page(body=f'<p>Commissioner testimony before Congress.</p><p>{BOILER}</p>{SOCIAL}'),
             'speech_or_testimony'),
            (page(body=f'<p><table><tr><td>x</td></tr></table></p><p>{BOILER}</p>{SOCIAL}'),
             'unsupported_body_content'),
        ]:
            with self.subTest(code=code):
                self.hold(code, raw=raw, acc=access(raw))


def manifest_sha(manifest):
    return hashlib.sha256(Q._canon_json(manifest)).hexdigest()


def hold_code(raw):
    try:
        run(raw=raw, acc=access(raw))
    except USCCInputHold as exc:
        return str(exc)
    return None


# SYNTHETIC pages in the shapes of the two July releases: a span/em subtitle,
# unquoted narrative, two whole-paragraph quotations, one boilerplate paragraph
# and a social-labels paragraph with em, br and four social hosts. The July 25
# shape also ends its social paragraph with '###' inside it, as the authentic
# capture does. Pinned values were computed with the qualifier at e1177896cd,
# before the 2026-12-05 rulings; they must never move.
SOCIAL_FULL = ('<p><em>Follow the invented commission on </em><a href="https://www.linkedin.com/company/i/">'
               'LinkedIn</a><br><a href="https://x.com/I">X</a><br><a href="https://www.instagram.com/I">'
               'Instagram</a><br><a href="https://www.youtube.com/@I">YouTube</a></p>')
DEPARTS_SHAPE = ('<p><span class="text-big"><em>Invented delegation subtitle.</em></span></p>'
                 '<p>Invented narrative one.</p><p>Invented narrative two.</p><p>Invented narrative three.</p>'
                 f'<p>{QUOTE}</p><p>“Second invented quotation.”</p><p>{BOILER}</p>' + SOCIAL_FULL)
RETURNS_SHAPE = ('<p>Invented return narrative one.</p><p>Invented return narrative two.</p>'
                 f'<p>{QUOTE}</p><p>“Second invented quotation.”</p><p>{BOILER}</p>' + SOCIAL_FULL)
RETURNS_MARKED = RETURNS_SHAPE.replace('YouTube</a></p>', 'YouTube</a><br>###</p>')
PINNED = {  # shape: (potential_input_sha256, manifest sha256, included) at e1177896cd
    'departs': (DEPARTS_SHAPE, 'd3335a7c2344add845e0845174f6a56db72dd70ed6d03316cc3e185e7a0a190e',
                '04339d4d7dec7a7b41c22ebe88f04608b776ca5b54c1b6feafdbf797e5986ed6', [0, 1, 2, 3]),
    'returns': (RETURNS_SHAPE, '57bdac3a4b155fd59fe1be4af810b6dbd83f0df59f4d38b89194f73adf02608c',
                'd72263054d72d481192a687555c490454497614af7ff8ce6eb4a9e334e6f2971', [0, 1]),
    'returns_social_marker': (RETURNS_MARKED,
                              '57bdac3a4b155fd59fe1be4af810b6dbd83f0df59f4d38b89194f73adf02608c',
                              '6a971ee24c59551363548112ebaa61ea5073ddf6975556bff18939699b250350', [0, 1]),
}


class PinnedJulyShapeRegressionTests(unittest.TestCase):
    """SYNTHETIC regression: the 5 December rulings leave the July shapes byte-identical."""

    def test_input_and_manifest_hashes_are_unchanged(self):
        for name, (body, input_sha, manifest_hash, included) in PINNED.items():
            with self.subTest(shape=name):
                m = run(raw=page(body=body), acc=access(page(body=body)))['manifest']
                self.assertEqual(m['potential_input_sha256'], input_sha)
                self.assertEqual(manifest_sha(m), manifest_hash)
                self.assertEqual([p['index'] for p in m['included_paragraphs']], included)
                self.assertNotIn('structure_rulings', m)
                self.assertNotIn('linked_works_excluded', m)
                self.assertEqual(m['policy'], 'uscc-standing-family/1')
                self.assertEqual(m['schema'], 'ipr-uscc-family-potential-input/3')


class TrailingMarkerAndSocialLabelRulingTests(unittest.TestCase):
    """SYNTHETIC: 2026-12-05 ruling R2 (check 3 template recognition)."""

    def test_exact_trailing_marker_is_excluded_institutional_boilerplate(self):
        for marker in ('<p>###</p>', '<p class="text-align-center"><em>###</em></p>'):
            with self.subTest(marker=marker):
                body = f'<p>{NARRATIVE}</p><p>{QUOTE}</p><p>{BOILER}</p>{SOCIAL}{marker}'
                out = run(raw=page(body=body), acc=access(page(body=body)))
                m = out['manifest']
                self.assertEqual([p['index'] for p in m['included_paragraphs']], [0])
                self.assertEqual({p['index']: p['reason'] for p in m['excluded_paragraphs']},
                                 {1: 'quotation',
                                  2: 'institutional_boilerplate_and_social_labels',
                                  3: 'institutional_boilerplate_and_social_labels',
                                  4: 'institutional_boilerplate_and_social_labels'})
                self.assertEqual(m['structure_rulings'],
                                 {'decision_reference': Q.RULINGS,
                                  'applied': ['trailing_end_marker_excluded']})
                self.assertEqual(out['potential_input']['narrative'], NARRATIVE)
                self.assertNotIn('###', out['potential_input']['narrative'])

    def test_release_without_social_labels_is_recognised(self):
        for tail, applied in (('', ['social_labels_absent']),
                              ('<p>###</p>', ['trailing_end_marker_excluded', 'social_labels_absent'])):
            with self.subTest(applied=applied):
                body = f'<p>{NARRATIVE}</p><p>{QUOTE}</p><p>{BOILER}</p>{tail}'
                out = run(raw=page(body=body), acc=access(page(body=body)))
                m = out['manifest']
                self.assertEqual(out['potential_input']['narrative'], NARRATIVE)
                self.assertEqual(m['structure_rulings']['applied'], applied)
                reasons = {p['index']: p['reason'] for p in m['excluded_paragraphs']}
                self.assertEqual(reasons[1], 'quotation')
                self.assertEqual(reasons[2], 'institutional_boilerplate_and_social_labels')
                self.assertNotIn(BOILER, out['potential_input']['narrative'])

    def test_near_misses_still_hold(self):
        for body in (
                # a marker that is not the last paragraph
                f'<p>{NARRATIVE}</p><p>###</p><p>{BOILER}</p>{SOCIAL}',
                # a marker before the social labels rather than after them
                f'<p>{NARRATIVE}</p><p>{BOILER}</p><p>###</p>{SOCIAL}',
                # not exactly the marker
                f'<p>{NARRATIVE}</p><p>{BOILER}</p>{SOCIAL}<p>###.</p>',
                f'<p>{NARRATIVE}</p><p>{BOILER}</p><p>### End</p>',
                # boilerplate position quoted or linked, with or without social labels
                f'<p>{NARRATIVE}</p><p>{QUOTE}</p>',
                f'<p>{NARRATIVE}</p><p>{QUOTE}</p><p>###</p>',
                # nothing before the boilerplate
                f'<p>{BOILER}</p>{SOCIAL}<p>###</p>',
                f'<p>{BOILER}</p>'):
            with self.subTest(body=body):
                self.assertEqual(hold_code(page(body=body)), 'unrecognized_release_structure')

    def test_marker_does_not_reopen_other_holds(self):
        quotes_only = f'<p>{QUOTE}</p><p>{BOILER}</p><p>###</p>'
        self.assertEqual(hold_code(page(body=quotes_only)), 'no_official_narrative')
        external = (f'<p>{NARRATIVE} <a href="https://example.test/r">x</a></p>'
                    f'<p>{BOILER}</p><p>###</p>')
        self.assertEqual(hold_code(page(body=external)), 'linked_work_present')


REPORT = 'https://www.uscc.gov/research/invented-report'
LINKED = f'<p>See the <a href="{REPORT}">invented report</a>, published today.</p>'


class ReportAnchorRulingTests(unittest.TestCase):
    """SYNTHETIC: 2026-12-05 ruling R3 (component projection of narrative links)."""

    def test_anchor_is_removed_and_visible_text_kept(self):
        body = f'<p>{NARRATIVE}</p>{LINKED}<p>{QUOTE}</p><p>{BOILER}</p>{SOCIAL}'
        out = run(raw=page(body=body), acc=access(page(body=body)))
        text, m = out['potential_input']['narrative'], out['manifest']
        self.assertEqual(text, NARRATIVE + '\n\nSee the invented report, published today.')
        for leaked in (REPORT, 'href', 'uscc.gov', '<a'):
            self.assertNotIn(leaked, text)
        self.assertEqual(m['linked_works_excluded'],
                         [{'paragraph_index': 1,
                           'href_sha256': hashlib.sha256(REPORT.encode()).hexdigest(),
                           'reason': 'linked_work_not_fetched'}])
        self.assertEqual(m['structure_rulings']['applied'], ['report_anchors_removed'])
        self.assertEqual([p['index'] for p in m['included_paragraphs']], [0, 1])
        self.assertEqual(m['paragraph_text_sha256'][1],
                         hashlib.sha256(b'See the invented report, published today.').hexdigest())
        # Hash-only: the URL itself never appears in the manifest.
        self.assertNotIn(REPORT, json.dumps(m))
        self.assertNotIn('invented report', json.dumps(m))

    def test_annual_report_page_is_a_report_anchor(self):
        url = 'https://uscc.gov/annual-report/invented-annual-report'
        body = f'<p>{NARRATIVE} See the <a href="{url}">annual report</a>.</p><p>{BOILER}</p>{SOCIAL}'
        m = run(raw=page(body=body), acc=access(page(body=body)))['manifest']
        self.assertEqual(m['linked_works_excluded'][0]['href_sha256'],
                         hashlib.sha256(url.encode()).hexdigest())

    def test_no_report_or_other_url_is_fetched(self):
        import socket
        import urllib.request
        body = f'<p>{NARRATIVE}</p>{LINKED}<p>{BOILER}</p>{SOCIAL}'
        raw = page(body=body)

        def refuse(*args, **kwargs):
            raise AssertionError('qualification attempted network access')
        with patch.object(socket.socket, 'connect', refuse), \
                patch.object(socket, 'create_connection', refuse), \
                patch.object(socket, 'getaddrinfo', refuse), \
                patch.object(urllib.request, 'urlopen', refuse):
            out = run(raw=raw, acc=access(raw))
        self.assertIn('linked_works_excluded', out['manifest'])

    def test_every_other_link_still_holds_as_a_linked_work(self):
        for href in ('https://example.test/research/invented',     # another host
                     'http://www.uscc.gov/research/invented',      # not https
                     '/research/invented',                         # relative
                     'https://www.uscc.gov/research/invented.pdf',  # attachment
                     'https://www.uscc.gov/sites/default/files/2026-01/Invented.pdf',
                     'https://www.uscc.gov/hearings/invented',     # not a report page
                     'https://www.uscc.gov/research/invented?download=1'):
            with self.subTest(href=href):
                body = f'<p>{NARRATIVE} <a href="{href}">x</a></p><p>{BOILER}</p>{SOCIAL}'
                self.assertEqual(hold_code(page(body=body)), 'linked_work_present')

    def test_report_links_outside_narrative_paragraphs_still_hold(self):
        quoted = f'<p>“Invented quotation citing the <a href="{REPORT}">report</a>.”</p>'
        self.assertEqual(hold_code(page(body=f'<p>{NARRATIVE}</p>{quoted}<p>{BOILER}</p>{SOCIAL}')),
                         'linked_work_present')
        boiler = f'<p>The report is <a href="{REPORT}">available here</a>.</p>'
        self.assertEqual(hold_code(page(body=f'<p>{NARRATIVE}</p>{boiler}{SOCIAL}<p>###</p>')),
                         'unrecognized_release_structure')


class ReleaseTextTests(unittest.TestCase):
    """SYNTHETIC: the stored title/body rule custody rows must reproduce."""

    def test_release_text_is_the_single_article_title_and_body_strings(self):
        title, body = Q.release_text(page())
        self.assertEqual(title, 'Invented example')
        self.assertIn(NARRATIVE, body)
        self.assertTrue(body.endswith('\n'))
        m = run()['manifest']
        self.assertEqual(m['title_sha256'], hashlib.sha256(title.encode()).hexdigest())
        self.assertEqual(m['content_sha256'], hashlib.sha256(body.encode()).hexdigest())

    def test_release_text_refuses_ambiguous_structure(self):
        self.assertIsNone(Q.release_text(b'<html><body><p>No article.</p></body></html>'))

    def test_retired_receipt_lane_is_gone(self):
        # The shared Daily lifecycle (core.uscc_press_links + m0024) replaced
        # the earlier receipts table; no second USCC version store remains.
        for name in ('qualify_admitted', 'derive_input', 'create_receipt_schema'):
            self.assertFalse(hasattr(Q, name), name)


FIXTURE = json.loads((Path(__file__).resolve().parent / 'fixtures'
                      / 'uscc_accepted_regression_versions.json').read_text())
D2 = json.loads((Path(__file__).resolve().parent / 'fixtures'
                 / 'uscc_d2_regression_hashes.json').read_text())
EVIDENCE = os.environ.get('IPR_USCC_PRIVATE_EVIDENCE')
CUSTODY = os.environ.get('IPR_USCC_PRIVATE_CUSTODY')


class AcceptedRegressionFixtureTests(unittest.TestCase):
    """The two 11-03 accepted versions are regression cases, not an allow-list."""

    def test_fixture_is_exactly_the_two_accepted_versions(self):
        self.assertEqual(len(FIXTURE), 2)
        for key, s in FIXTURE.items():
            inc, exc = s['included'], {int(i): r for i, r in s['excluded'].items()}
            self.assertEqual(set(inc) | set(exc), set(range(len(s['paragraph_text_sha256']))))
            self.assertRegex(s['potential_input_sha256'], r'^[0-9a-f]{64}$')

    def test_runtime_has_no_exact_version_allow_list(self):
        src = Path(Q.__file__).read_text()
        self.assertNotIn('uscc_offline_accepted_versions', src)
        self.assertNotIn('uscc_accepted_regression_versions', src)


def load_ledger(root):
    """The private qualification ledger: a staged ledger.json or the archive's ledger/*.json."""
    staged = root / 'ledger.json'
    if staged.is_file():
        return json.loads(staged.read_text())
    found = sorted((root / 'ledger').glob('uscc-qualification-*.json'))
    if len(found) != 1:
        raise unittest.SkipTest('private evidence needs exactly one qualification ledger')
    return json.loads(found[0].read_text())


@unittest.skipUnless(EVIDENCE, 'AUTHENTIC replay needs IPR_USCC_PRIVATE_EVIDENCE (private custody)')
class AuthenticPrivateReplayTests(unittest.TestCase):
    """AUTHENTIC: preserved private captures; asserts hashes and dispositions only."""

    def test_accepted_versions_reproduce_and_june_25_holds(self):
        root = Path(EVIDENCE)
        ledger = load_ledger(root)
        robots = (root / 'captures' / (ledger['robots_sha256'] + '.bin')).read_bytes()
        seen = {}
        for r in ledger['releases']:
            raw = (root / 'captures' / (r['capture_sha256'] + '.bin')).read_bytes()
            acc = {'capture_sha256': r['capture_sha256'], 'payload_bytes': r['payload_bytes'],
                   'requested_url': r['requested_url'], 'final_url': r['final_url'],
                   'http_status': r['http_status'], 'content_type': r['headers']['content-type'],
                   'retrieved_utc': r['retrieved_utc'], 'user_agent': ledger['agent'],
                   'robots_sha256': ledger['robots_sha256']}
            try:
                m = qualify(raw, source_identity=r['source_identity'],
                            canonical_url=r['requested_url'], publication_date=r['listing_date'],
                            access=acc, robots_txt=robots)['manifest']
                seen[r['source_identity']] = m
            except USCCInputHold as exc:
                seen[r['source_identity']] = str(exc)
        for key, s in FIXTURE.items():
            m = seen[key]
            self.assertEqual(m['potential_input_sha256'], s['potential_input_sha256'])
            self.assertEqual(m['capture_sha256'], s['capture_sha256'])
            self.assertEqual(m['content_sha256'], s['content_sha256'])
            self.assertEqual(m['paragraph_text_sha256'], s['paragraph_text_sha256'])
            self.assertEqual([p['index'] for p in m['included_paragraphs']], s['included'])
            self.assertEqual({str(p['index']): p['reason'] for p in m['excluded_paragraphs']},
                             s['excluded'])
            # 2026-12-05 rulings R2/R3: the whole manifest is byte-identical too.
            self.assertEqual(manifest_sha(m), D2['evidence_1103'][key]['manifest_sha256'])
            self.assertEqual(m['potential_input_sha256'],
                             D2['evidence_1103'][key]['potential_input_sha256'])
        self.assertEqual(seen['uscc-press:press-release-plain-english-guide-ai-tech-stack'],
                         'source_specific_hold')


@unittest.skipUnless(CUSTODY, 'AUTHENTIC custody replay needs IPR_USCC_PRIVATE_CUSTODY '
                              '(a private archive/uscc-press checkout)')
class AuthenticCustodyReplayTests(unittest.TestCase):
    """AUTHENTIC: the July 18 and 25 versions keep their input, manifest and queue
    version under the 2026-12-05 rulings, so their queue entries (and any R1
    attempt grant bound to those versions) still apply. Hashes only."""

    def test_queued_versions_and_holds_are_unchanged(self):
        import sqlite3
        import subprocess
        from core.uscc_press_links import qualify_row
        from processing import daily_intake
        root = Path(CUSTODY)
        state = root / 'state'
        conn = sqlite3.connect(state / 'shadow.db')
        conn.row_factory = sqlite3.Row
        seen = {}
        for row in map(dict, conn.execute('SELECT * FROM shadow_records')):
            raw = (state / 'captures' / (row['capture_sha256'] + '.bin')).read_bytes()
            acc = json.loads(row['metadata_json'])['access']
            robots = (state / 'captures' / (acc['robots_sha256'] + '.bin')).read_bytes()
            hold, pot = qualify_row(row, raw, robots)
            if hold:
                seen[row['source_identity']] = hold
                continue
            m = qualify(raw, source_identity=row['source_identity'], canonical_url=row['url'],
                        publication_date=row['published_date'], access=acc,
                        robots_txt=robots)['manifest']
            seen[row['source_identity']] = {
                'capture_sha256': row['capture_sha256'],
                'potential_input_sha256': pot['potential_input_sha256'],
                'manifest_sha256': manifest_sha(m)}
        conn.close()
        head = subprocess.run(['git', '-C', str(root), 'rev-parse', 'HEAD'], check=True,
                              capture_output=True, text=True).stdout.strip()
        for r in daily_intake.verified_source(root, head, 'us_uscc_press_en'):
            if isinstance(seen.get(r['source_identity']), dict):
                seen[r['source_identity']].update(
                    metadata_version_sha256=r['metadata_version_sha256'],
                    queue_version=daily_intake.digest({k: r[k] for k in (
                        'metadata_version_sha256', 'content_sha256', 'capture_sha256')}))
        for key, expected in D2['custody'].items():
            self.assertEqual(seen[key], expected, key)
        for key, code in D2['custody_holds'].items():
            self.assertEqual(seen[key], code, key)


if __name__ == '__main__':
    unittest.main()
