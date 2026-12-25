"""Publication commands and private review, using disposable sources only."""
import copy
import contextlib
import importlib.util
import io
import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from core import brief_contract as contract
from core import brief_collection as collection
from core.brief_source_linked import PREDATES
from storage.db import get_articles_for_desks
from core.desk_registry import load_registry
from scripts import author_brief
from scripts.parallel_unittest import select_modules
from scripts.pr_ci_scope import EDITORIAL_TEST_PATTERNS, Entry, classify_entries
from scripts import validate_output

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / 'briefs/maritime-cooperation-2026.json'


class PublicationChecks(unittest.TestCase):
    def setUp(self):
        # The fixture is derived from a canonical Brief that cites Singapore
        # MINDEF records, which the production boundary withholds whole. These
        # workflow tests exercise approval/numbering/publication mechanics on a
        # disposable copy, so they run under an explicit *synthetic* rights
        # authority. The real works stay held: see MindefHoldAgainstRealWorks.
        rights = mock.patch('core.mindef_public_boundary.editorial_hold', return_value=False)
        rights.start()
        self.addCleanup(rights.stop)
        self.pending = json.loads(SOURCE.read_text())
        self.pending['editorial_status'] = 'draft'
        self.pending['issue_number'] = None
        self.pending.pop('approval', None)
        self.pending['title'] = 'Approval command fixture; never published'
        self.pending['author_name'] = 'Owner (test fixture)'
        # Tests use an isolated historical source fixture; retired public
        # records are never reintroduced to the production database.
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.briefs = self.root / 'briefs'
        self.briefs.mkdir()
        self.posts = self.root / 'posts'
        self.posts.mkdir()
        (self.posts / 'historical.json').write_text(json.dumps({'issue_number': 14}))
        self.path = self.briefs / 'fixture.json'
        self.write(self.path, self.pending)
        self.registry = load_registry()
        self.db = self.root / 'fixture_sources.db'
        self.make_source_db()
        self.write(self.path, self.pending)

    def make_source_db(self):
        # Historic sources remain cited in the approved brief but many were
        # retired from public storage. Test numbering and readiness against
        # disposable authentic sidecar-derived records, never production rows.
        entries = self.pending['source_trail']
        with sqlite3.connect(str(self.db)) as conn:
            conn.executescript("""
                CREATE TABLE sources(
                    id INTEGER PRIMARY KEY, slug TEXT, display_name TEXT,
                    desk_id TEXT, language TEXT, language_tag TEXT);
                CREATE TABLE articles(
                    id INTEGER PRIMARY KEY, source_id INTEGER, url TEXT,
                    published_date TEXT, title_original TEXT,
                    title_english TEXT, passed_relevance INTEGER,
                    analyzed_at TEXT, is_significant INTEGER);
            """)
            sources = {}
            for entry in entries:
                slug = entry['source_id']
                if slug not in sources:
                    sources[slug] = len(sources) + 1
                    conn.execute(
                        'INSERT INTO sources VALUES (?, ?, ?, ?, ?, ?)',
                        (sources[slug], slug, entry['source'],
                         entry['desk'], entry['lang'].split('-')[0],
                         entry['lang']))
                state = entry['screening']
                passed = (None if state == 'awaiting_screening'
                          else 0 if state == 'not_selected' else 1)
                analyzed = ('2026-09-19' if state == 'analyzed' else None)
                conn.execute(
                    'INSERT INTO articles VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                    (entry['record_id'], sources[slug], entry['url'],
                     entry['date'], entry['title_original'], entry['title'],
                     passed, analyzed,
                     int(bool(entry['is_significant']))))
            records = get_articles_for_desks(
                self.pending['week_start'], self.pending['week_ending'],
                self.pending['desks'], conn=conn)
            self.pending['coverage_by_desk'] = contract.coverage_by_desk(
                records, self.pending['desks'])

    def write(self, path, value):
        path.write_text(json.dumps(value), encoding='utf-8')

    def run_command(self, *args):
        # The disposable directory has no remote; the comparison with other
        # checkouts has its own tests in NumbersAcrossCheckouts.
        with mock.patch.object(author_brief, 'number_conflicts', return_value=[]), \
             mock.patch.object(author_brief, 'BRIEFS_DIR', self.briefs), \
             mock.patch.object(author_brief, 'POSTS_DIR', self.posts), \
             contextlib.redirect_stdout(io.StringIO()), \
             contextlib.redirect_stderr(io.StringIO()):
            argv = list(args)
            if argv and argv[0] in ('approve', 'check', 'ready', 'scaffold'):
                argv.extend(['--db', str(self.db)])
            return author_brief.main(argv)

    def said(self, *args, conflicts=()):
        """(exit code, everything printed) for one command."""
        out = io.StringIO()
        with mock.patch.object(author_brief, 'number_conflicts', return_value=list(conflicts)), \
             mock.patch.object(author_brief, 'BRIEFS_DIR', self.briefs), \
             mock.patch.object(author_brief, 'POSTS_DIR', self.posts), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return author_brief.main(list(args) + ['--db', str(self.db)]), out.getvalue()

    def approve(self, path=None, reference='human approval (simulated test)'):
        return self.run_command('approve', str(path or self.path), '--approved-by', 'Fixture owner',
                                '--approved-on', '2026-10-04', '--approval-reference', reference)

    def test_research_contributor_card_is_optional_and_source_validated(self):
        self.assertNotIn('research_contributor', self.pending)
        self.assertEqual(contract.validate_brief(self.pending, self.registry), [])
        credit = {
            'name': 'Dylan Tanzi',
            'title': 'Lead Research Analyst',
            'bio': 'International Politics student at Georgetown University.',
            'linkedin': 'https://www.linkedin.com/in/dylan-tanzi/',
        }
        self.pending['research_contributor'] = credit
        self.assertEqual(contract.validate_brief(self.pending, self.registry), [])
        view = collection.brief_view(
            'fixture', self.pending, desk_names={}, state_labels={},
            state_order=[], language_label=lambda lang: lang)
        self.assertEqual(view['research_contributor'], credit)
        self.assertEqual(view['author_name'], 'Owner (test fixture)')
        template = (ROOT / 'site/preview/templates/brief.html').read_text()
        self.assertIn('{% if brief.research_contributor %}', template)
        self.assertIn('aria-label="Research contributor"', template)

        self.pending['research_contributor']['linkedin'] = 'javascript:alert(1)'
        self.assertIn('LinkedIn HTTPS profile', ' '.join(
            contract.validate_brief(self.pending, self.registry)))
        self.pending['research_contributor'] = {'name': 'Dylan Tanzi'}
        self.assertIn('needs name, title, bio and linkedin', ' '.join(
            contract.validate_brief(self.pending, self.registry)))

    def test_empty_schema_valid_draft_is_not_release_ready(self):
        self.pending['opening_note'] = ''
        self.assertEqual(contract.validate_brief(self.pending, self.registry), [])
        self.assertIn('opening_note is empty', ' '.join(
            contract.validate_readiness(self.pending, self.registry)))

    def test_missing_prose_citation_and_conflicting_source_state_are_refused(self):
        self.pending['opening_note'] += ' [Records 999999]'
        self.pending['source_trail'][0]['screening'] = 'awaiting_screening'
        issues = [{'issue_number': 14}]
        errors = author_brief.readiness_problems(self.pending, issues, self.db)
        self.assertIn('absent from the trail', ' '.join(errors))
        self.assertIn('conflicts with stored source state', ' '.join(errors))
        self.write(self.path, self.pending)
        before = self.path.read_bytes()
        self.assertEqual(self.approve(), 1)
        self.assertEqual(self.path.read_bytes(), before)

    def test_approval_uses_the_whole_collection_and_repeat_is_unchanged(self):
        self.assertEqual(self.approve(), 0)
        first = self.path.read_bytes()
        self.assertEqual(json.loads(first)['issue_number'], 15)
        self.assertEqual(self.approve(), 0)
        self.assertEqual(self.path.read_bytes(), first)
        self.assertEqual(self.approve(reference='different evidence'), 2)
        self.assertEqual(self.path.read_bytes(), first)
        second = self.briefs / 'second-fixture.json'
        another = dict(self.pending, title='A second work; never published',
                       opening_note=self.pending['opening_note'] + ' A second work.')
        self.write(second, another)
        self.assertEqual(self.approve(second), 0)
        self.assertEqual(json.loads(second.read_text())['issue_number'], 16)
        self.assertEqual(json.loads(self.path.read_text())['issue_number'], 15)
        conflicting = copy.deepcopy(json.loads(second.read_text()))
        conflicting['issue_number'] = 15
        self.write(second, conflicting)
        self.assertEqual(self.run_command('check', str(second)), 2)

    def test_a_text_change_after_approval_needs_a_new_reply(self):
        self.assertEqual(self.approve(), 0)
        approved = json.loads(self.path.read_text())
        self.assertEqual(approved['approval']['fingerprint'], contract.approval_fingerprint(approved))
        self.assertEqual(len(collection.load_briefs(self.briefs, self.registry)[0]), 1)

        revised = dict(approved, opening_note=approved['opening_note'] + ' Unapproved sentence.')
        self.write(self.path, revised)
        before = self.path.read_bytes()
        with self.assertRaisesRegex(collection.CollectionError, 'changed after it was approved'):
            collection.load_briefs(self.briefs, self.registry)
        self.assertEqual(self.approve(), 2)  # the old reply no longer covers the text
        self.assertEqual(self.run_command('approve', str(self.path), '--approved-by', 'Fixture owner',
                                          '--approved-on', '2026-10-05', '--approval-reference',
                                          'human approval (simulated test)'), 2)
        # Nor may a new reply be dated before the recorded one.
        self.assertEqual(self.run_command('approve', str(self.path), '--approved-by', 'Fixture owner',
                                          '--approved-on', '2026-10-03', '--approval-reference',
                                          'earlier reply (simulated test)'), 2)
        self.assertEqual(self.path.read_bytes(), before)

        self.assertEqual(self.approve(reference='second reply (simulated test)'), 0)
        again = json.loads(self.path.read_text())
        self.assertEqual(again['issue_number'], approved['issue_number'])
        self.assertEqual(again['approval']['fingerprint'], contract.approval_fingerprint(again))
        self.assertEqual(again['approval']['replaces'], approved['approval'])
        self.assertEqual(len(collection.load_briefs(self.briefs, self.registry)[0]), 1)
        # An unchanged text cannot take another approval.
        self.assertEqual(self.approve(reference='third reply (simulated test)'), 2)

    def refused_by_loader(self, sidecar):
        self.write(self.path, sidecar)
        with self.assertRaises(collection.CollectionError) as caught:
            collection.load_briefs(self.briefs, self.registry)
        return str(caught.exception)

    def test_a_changed_brief_is_checked_only_privately_and_says_it_is_not_approved(self):
        self.assertEqual(self.approve(), 0)
        approved = json.loads(self.path.read_text())
        self.write(self.path, dict(approved, opening_note=approved['opening_note'] + ' Corrected.'))
        before = self.path.read_bytes()
        for command in ('check', 'ready'):
            with self.subTest(command=command):
                code, said = self.said(command, str(self.path))
                self.assertEqual(code, 0, said)
                self.assertIn('not the approved text of No. %d' % approved['issue_number'], said)
        self.assertEqual(self.path.read_bytes(), before)
        with self.assertRaisesRegex(collection.CollectionError, 'changed after it was approved'):
            collection.load_briefs(self.briefs, self.registry)
        # Only the named Brief is let through, and never another changed one.
        second = self.briefs / 'second-fixture.json'
        self.write(second, dict(self.pending, title='A second work; never published'))
        self.assertEqual(self.run_command('check', str(second)), 2)

    def test_an_unchanged_brief_is_never_treated_as_a_draft(self):
        self.assertEqual(self.approve(), 0)
        approved = json.loads(self.path.read_text())
        self.assertIsNone(contract.unapproved_correction(approved))
        self.assertIsNone(contract.unapproved_correction(self.pending))

    def test_check_gives_every_refusal_approve_would_give_before_the_reply(self):
        self.assertEqual(self.approve(), 0)
        approved = json.loads(self.path.read_text())
        revised = dict(approved, opening_note=approved['opening_note'] + ' Corrected.')

        def same_refusal(expected, **kwargs):
            before = self.path.read_bytes()
            asked = self.said('approve', str(self.path), '--approved-by', 'Fixture owner',
                              '--approved-on', '2026-10-05', '--approval-reference',
                              'correction reply (simulated test)', **kwargs)
            self.assertNotEqual(asked[0], 0, asked[1])
            self.assertIn(expected, asked[1])
            for command in ('check', 'ready'):
                code, said = self.said(command, str(self.path), **kwargs)
                self.assertEqual(code, asked[0], said)
                self.assertIn(asked[1], said)     # the same words
            self.assertEqual(self.path.read_bytes(), before)

        # A record changed since approval, after a text change.
        with sqlite3.connect(str(self.db)) as conn:
            conn.execute("UPDATE articles SET title_english = title_english || ' (revised)'")
        self.write(self.path, revised)
        same_refusal('conflicts with stored source state')
        # The same records, after a cover change alone.
        manifest = self.root / 'site/assets/editorial/manifest.json'
        manifest.parent.mkdir(parents=True)
        self.write(manifest, [{'match': {'briefs': [self.path.stem]}, 'sha256': '1', 'credit': 'd'}])
        self.write(self.path, approved)
        same_refusal('conflicts with stored source state')
        # A number that another branch holds.
        with sqlite3.connect(str(self.db)) as conn:
            conn.execute("UPDATE articles SET title_english = "
                         "substr(title_english, 1, length(title_english) - 10)")
        self.write(self.path, revised)
        same_refusal('No. 15 is already taken', conflicts=['No. 15 is already taken by another'])
        self.assertEqual(self.said('check', str(self.path))[0], 0)

    def test_an_earlier_record_backed_approval_is_never_sent_for_a_new_reply(self):
        sidecar = json.loads(SOURCE.read_text(encoding='utf-8'))    # No. 15 as committed
        self.write(self.path, sidecar)
        code, said = self.said('check', str(self.path))
        self.assertEqual(code, 0, said)
        self.assertIn(PREDATES, said)
        revised = dict(sidecar, opening_note=sidecar['opening_note'] + ' Corrected.')
        messages = [self.refused_by_loader(revised)]
        before = self.path.read_bytes()
        for command in (['check'], ['ready'],
                        ['approve', '--approved-by', 'Fixture owner', '--approved-on', '2026-10-05',
                         '--approval-reference', 'correction reply (simulated test)']):
            code, said = self.said(command[0], str(self.path), *command[1:])
            self.assertNotEqual(code, 0, said)
            messages.append(said)
        for said in messages:
            self.assertIn(PREDATES, said)
            self.assertNotIn('new reply', said)
            self.assertNotIn('new preview', said)
        self.assertEqual(self.path.read_bytes(), before)

    def test_the_approval_binds_the_text_the_number_and_the_approval_details(self):
        self.assertEqual(self.approve(), 0)
        approved = json.loads(self.path.read_text())
        approval = approved['approval']
        deleted = {k: v for k, v in approval.items() if k != 'fingerprint'}
        edited = approved['opening_note'] + ' Unapproved sentence.'
        self.assertIn('changed after it was approved', self.refused_by_loader(
            dict(approved, approval=deleted, opening_note=edited)))  # No. 15 is pinned
        self.assertIn('stores approval.fingerprint', self.refused_by_loader(
            dict(approved, approval=deleted, opening_note=edited, issue_number=40)))
        for changed in (dict(approved, issue_number=approved['issue_number'] + 1),
                        dict(approved, approval=dict(approval, approved_by='Someone else')),
                        dict(approved, approval=dict(approval, approved_on='2026-10-06')),
                        dict(approved, approval=dict(approval, reference='another reply'))):
            self.assertIn('changed after it was approved', self.refused_by_loader(changed))

    def test_the_three_earlier_approvals_are_exempt_only_as_recorded(self):
        for slug, number in (('maritime-cooperation-2026', 15),
                             ('xiangshan-security-frames-defense-ties', 16),
                             ('trident-resolve-regional-scale-specific-chinese-tasks', 17)):
            with self.subTest(number=number):
                sidecar = json.loads((ROOT / 'briefs' / (slug + '.json')).read_text(encoding='utf-8'))
                self.assertNotIn('fingerprint', sidecar['approval'])
                self.assertEqual(contract.approval_binding_problems(sidecar), [])
                for changed in (dict(sidecar, opening_note='Other text.'),
                                dict(sidecar, issue_number=99),
                                dict(sidecar, approval=dict(sidecar['approval'], approved_on='2026-10-08'))):
                    self.assertTrue(contract.approval_binding_problems(changed))

    def test_the_same_work_is_not_approved_under_a_second_file_name(self):
        self.assertEqual(self.approve(), 0)
        first = json.loads(self.path.read_text())
        second = self.briefs / 'second-name.json'
        copy = json.loads(json.dumps(self.pending))
        copy['title'] = 'A different title'
        copy['dek'] = 'A different dek.'
        copy['opening_note'] = copy['opening_note'].replace(' ', '  \n', 3)
        self.write(second, copy)
        before = second.read_bytes()
        with mock.patch.object(author_brief, '_refuse', return_value=2) as refused:
            self.assertEqual(self.run_command(
                'approve', str(second), '--approved-by', 'Fixture owner', '--approved-on', '2026-10-05',
                '--approval-reference', 'another reply (simulated test)'), 2)
        self.assertIn('briefs/%s is already approved with the same body text' % self.path.name,
                      refused.call_args.args[0])
        self.assertEqual(second.read_bytes(), before)
        for key, value in (('title', first['title'].upper() + ' '), ('manuscript_sha256', 'a' * 64)):
            other = dict(first, manuscript_sha256='a' * 64)
            mine = {'editorial_status': 'draft', 'week_ending': first['week_ending'], key: value}
            with self.subTest(same=key):
                self.assertEqual(len(contract.repeated_work(mine, {'x': other})), 1)

    def test_a_correction_cannot_turn_a_brief_into_another_approved_work(self):
        self.assertEqual(self.approve(), 0)
        second = self.briefs / 'second-fixture.json'
        self.write(second, dict(self.pending, title='A second work; never published',
                                opening_note=self.pending['opening_note'] + ' A second work.'))
        self.assertEqual(self.approve(second), 0)
        first = json.loads(self.path.read_text())
        changed = dict(json.loads(second.read_text()), title=first['title'])
        self.write(second, changed)
        before = second.read_bytes()
        self.assertEqual(self.approve(second, reference='correction reply (simulated test)'), 1)
        self.assertEqual(second.read_bytes(), before)

    def test_two_changed_briefs_are_corrected_one_at_a_time(self):
        self.assertEqual(self.approve(), 0)
        second = self.briefs / 'second-fixture.json'
        self.write(second, dict(self.pending, title='A second work; never published',
                                opening_note=self.pending['opening_note'] + ' A second work.'))
        self.assertEqual(self.approve(second), 0)
        approved = second.read_bytes()
        for path in (self.path, second):
            changed = json.loads(path.read_text())
            self.write(path, dict(changed, opening_note=changed['opening_note'] + ' Corrected.'))
        for path, other in ((self.path, second), (second, self.path)):
            for command in (('check',), ('approve', '--approved-by', 'Fixture owner', '--approved-on',
                                         '2026-10-05', '--approval-reference', 'reply (simulated test)')):
                with self.subTest(path=path.name, command=command[0]):
                    before = path.read_bytes()
                    code, said = self.said(command[0], str(path), *command[1:])
                    self.assertEqual(code, 2, said)
                    self.assertIn(other.name, said)
                    self.assertIn('correct one approved Brief at a time', said)
                    self.assertEqual(path.read_bytes(), before)
        # The way out that the message gives.
        second.write_bytes(approved)
        self.assertEqual(self.said('check', str(self.path))[0], 0)
        self.assertEqual(self.approve(reference='first correction (simulated test)'), 0)

    def test_a_broken_file_is_not_called_a_second_correction(self):
        """Its remedy is its own: restoring it from main could discard a draft."""
        self.assertEqual(self.approve(), 0)
        approved = json.loads(self.path.read_text())
        self.write(self.path, dict(approved, opening_note=approved['opening_note'] + ' Corrected.'))
        other = self.briefs / 'half-written.json'
        for name, body in (('unreadable', '{"title": '),
                           ('bad status', json.dumps(dict(self.pending, editorial_status='Draft')))):
            with self.subTest(name):
                other.write_text(body, encoding='utf-8')
                code, said = self.said('check', str(self.path))
                self.assertEqual(code, 2, said)
                self.assertIn('another Brief stops this one: half-written.json', said)
                self.assertNotIn('one approved Brief at a time', said)
        # Nor is a Brief approved before fingerprints, which is work for an engineer.
        self.assertNotIn(contract.CHANGED_AFTER_APPROVAL, contract.CHANGED_PREDATES)

    def test_no_work_is_approved_twice_in_this_repository(self):
        real = {p.stem: json.loads(p.read_text(encoding='utf-8'))
                for p in (ROOT / 'briefs').glob('*.json')}
        for slug, sidecar in real.items():
            if sidecar.get('editorial_status') == 'approved':
                others = {k: v for k, v in real.items() if k != slug}
                self.assertEqual(contract.repeated_work(sidecar, others), [], slug)

    def test_no_approved_brief_here_has_a_draft_presentation(self):
        """The build renders such a Brief without its reading layout and says nothing."""
        for path in sorted((ROOT / 'briefs/presentation').glob('*.json')):
            brief = json.loads((ROOT / 'briefs' / path.name).read_text(encoding='utf-8'))
            if brief.get('editorial_status') == 'approved':
                self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['status'],
                                 'approved', path.name)

    def test_a_used_reference_is_refused_with_other_surrounding_spaces(self):
        self.assertEqual(self.approve(), 0)
        approved = json.loads(self.path.read_text())
        self.write(self.path, dict(approved, opening_note=approved['opening_note'] + ' More.'))
        self.assertEqual(self.approve(reference='  human approval (simulated test)\n'), 2)

    def test_the_cover_is_recorded_and_a_later_cover_needs_a_new_reply(self):
        entry = {'match': {'briefs': [self.path.stem]}, 'sha256': '1', 'alt': 'a', 'caption': 'c',
                 'credit': 'd', 'license': 'Public domain', 'source_page': 'https://x.invalid/1'}
        manifest = self.root / 'site/assets/editorial/manifest.json'
        manifest.parent.mkdir(parents=True)
        self.write(manifest, [entry])
        self.assertEqual(self.approve(), 0)
        self.assertEqual(json.loads(self.path.read_text())['approval']['cover'][0]['credit'], 'd')
        # The other order: approved before any cover was attached.
        self.write(manifest, [])
        self.write(self.path, self.pending)
        self.assertEqual(self.approve(), 0)
        self.assertIsNone(json.loads(self.path.read_text())['approval']['cover'])
        self.write(manifest, [entry])
        self.assertEqual(self.approve(reference='cover reply (simulated test)'), 0)
        again = json.loads(self.path.read_text())['approval']
        self.assertEqual(again['cover'][0]['credit'], 'd')
        self.assertIsNone(again['replaces']['cover'])
        self.write(manifest, [dict(entry, credit='other')])
        self.assertEqual(self.approve(reference='second cover reply (simulated test)'), 0)

    def test_a_brief_only_pull_request_runs_the_loader_and_these_tests(self):
        """The loader runs in the render step of both lanes below."""
        for path in ('briefs/x.json', 'site/assets/editorial/manifest.json',
                     'site/assets/editorial/derivatives/x-1600.jpg', 'site/assets/editorial/x.jpg'):
            with self.subTest(path=path):
                scope = classify_entries([Entry('100644', '100644', 'M', path)])
                self.assertEqual(scope.mode, 'editorial')
        kept, unmatched = select_modules(
            {'tests.test_brief_cover': [1], 'tests.test_brief_publication': [1]},
            EDITORIAL_TEST_PATTERNS)
        self.assertEqual(sorted(kept), ['tests.test_brief_cover', 'tests.test_brief_publication'])
        workflow = (ROOT / '.github/workflows/pr_offline_checks.yml').read_text(encoding='utf-8')
        render = workflow[workflow.index('- name: Render isolated output'):]
        self.assertIn("mode == 'editorial'", render[:render.index('run:')])

    def test_development_and_comparison_prose_citations_cannot_make_dead_links(self):
        self.pending['development']['summary'] += ' [Record 999999]'
        self.pending['cross_desk_claims'][0]['claim'] += ' [Records 999998]'
        errors = contract.validate_readiness(self.pending, self.registry)
        self.assertIn('development.summary cites a record absent', ' '.join(errors))
        self.assertIn('cross_desk_claims[0] cites a record absent', ' '.join(errors))

    def test_approval_never_writes_outside_canonical_sources(self):
        elsewhere = self.root / 'elsewhere.json'
        self.write(elsewhere, self.pending)
        before = elsewhere.read_bytes()
        self.assertEqual(self.approve(elsewhere), 2)
        self.assertEqual(elsewhere.read_bytes(), before)

    def test_feed_uses_coverage_chronology_even_after_retrospective_approval(self):
        entries = [dict(slug='older', date='2026-08-15', issue=16, approved_on='2026-10-04',
                        url='briefs/older.html', title='Older fixture', author_name='Fixture', dek=''),
                   dict(slug='newer', date='2026-09-19', issue=15, approved_on='2026-10-03',
                        url='briefs/newer.html', title='Newer fixture', author_name='Fixture', dek='')]
        feed = collection.build_briefs_feed(entries, origin='https://fixture.test')
        self.assertLess(feed.index('<title>Newer fixture'), feed.index('<title>Older fixture'))
        self.assertIn('<updated>2026-10-04T00:00:00Z</updated>', feed)

    def test_citation_markup_escapes_prose_and_exposes_only_numeric_links(self):
        prose = collection.linked_prose('<script>x</script> [Records 4164, 4466]')
        self.assertNotIn('<script>', prose)
        self.assertIn('&lt;script&gt;', prose)
        self.assertIn('href="#r-4164"', prose)
        self.assertIn('href="#r-4466"', prose)

    def test_deploy_gate_refuses_draft_routes_and_feed(self):
        out = self.root / 'output'
        (out / 'briefs').mkdir(parents=True)
        (out / 'briefs/fixture.html').write_text('Unapproved draft')
        (out / 'briefs/feed.xml').write_text('Unapproved feed')
        errors = []
        with mock.patch.object(validate_output, 'REPO_ROOT', self.root):
            validate_output._validate_briefs(out, errors)
        self.assertIn('no approved source', ' '.join(errors))
        self.assertIn('without approved Briefs', ' '.join(errors))

    def test_private_review_cannot_target_production_or_use_legacy(self):
        spec = importlib.util.spec_from_file_location('review_renderer', ROOT / 'site/render.py')
        renderer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(renderer)
        for mode in ('legacy', 'indo-pacific-record'):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                renderer.render_site(mode, renderer.OUTPUT_DIR, review_brief=SOURCE)

    def test_deploy_gate_requires_approved_page_home_catalog_feed_and_sitemap(self):
        self.assertEqual(self.approve(), 0)
        sc = json.loads(self.path.read_text())
        out = self.root / 'output'
        (out / 'briefs').mkdir(parents=True)
        (out / 'the-pla-watch/posts').mkdir(parents=True)
        self.write(out / 'the-pla-watch/posts/2026-08-15.json', {'issue_number': 14})
        route = 'briefs/fixture.html'
        url = 'https://fixture.test/' + route
        (out / route).write_text('<link rel="canonical" href="%s"><h1>%s</h1>No. 15' % (url, sc['title']))
        for page in ('index.html', 'analysis.html'):
            (out / page).write_text('<a href="%s">Brief</a>' % route)
        (out / 'sitemap.xml').write_text('<urlset><url><loc>%s</loc></url></urlset>' % url)
        entry = collection.brief_entry('fixture', sc)
        (out / 'briefs/feed.xml').write_text(collection.build_briefs_feed([entry], origin='https://fixture.test'))
        with mock.patch.object(validate_output, 'REPO_ROOT', self.root):
            errors = []
            validate_output._validate_briefs(out, errors)
            self.assertEqual(errors, [])
            (out / 'index.html').write_text('Missing the newest Brief')
            (out / route).write_text('<meta name="robots" content="noindex">Wrong title/number')
            (out / 'briefs/feed.xml').unlink()
            errors = []
            validate_output._validate_briefs(out, errors)
        for message in ('homepage', 'title/number', 'indexable', 'feed.xml'):
            self.assertIn(message, ' '.join(errors))

    def test_private_builder_has_no_public_artifacts_or_invented_approval(self):
        import sys
        sys.path.insert(0, str(ROOT / 'site/preview'))
        import generate_preview as gp
        out = self.root / 'private-review'
        before = self.path.read_bytes()
        gp.build(out, gp.PUBLIC_TITLE, ROOT / 'pla_watch.db',
                 snapshot=gp.snapshot_from_corpus(ROOT / 'pla_watch.db'),
                 briefs_dir=self.briefs, dossiers_dir=self.root / 'no-dossiers',
                 review_brief=self.path)
        article = (out / 'briefs/fixture.html').read_text()
        self.assertIn('unapproved, unnumbered and unpublished', article)
        self.assertIn('noindex', article)
        self.assertNotIn('rel="canonical"', article)
        self.assertNotIn('Approved ', article)
        self.assertIn(sc_title := self.pending['title'], (out / 'analysis.html').read_text())
        self.assertIn(sc_title, (out / 'index.html').read_text())
        self.assertFalse((out / 'sitemap.xml').exists())
        self.assertFalse((out / 'briefs/feed.xml').exists())
        self.assertEqual(self.path.read_bytes(), before)

    def test_ordinary_public_build_preserves_approved_source_and_all_surfaces(self):
        import sys
        sys.path.insert(0, str(ROOT / 'site/preview'))
        import generate_preview as gp
        self.assertEqual(self.approve(), 0)
        before = self.path.read_bytes()
        routes = ('briefs/fixture.html', 'analysis.html', 'index.html',
                  'briefs/feed.xml', 'sitemap.xml')
        outputs = [self.root / name for name in ('first-public', 'ordinary-repeat')]
        for out in outputs:
            gp.build(out, gp.PUBLIC_TITLE, ROOT / 'pla_watch.db',
                     snapshot=gp.snapshot_from_corpus(ROOT / 'pla_watch.db'),
                     briefs_dir=self.briefs, dossiers_dir=self.root / 'no-dossiers',
                     site_origin='https://fixture.test',
                     allow_test_origin=True)
            article = (out / routes[0]).read_text()
            self.assertIn(self.pending['title'], article)
            self.assertIn('No. 15', article)
            self.assertIn('rel="canonical"', article)
            self.assertNotIn('content="noindex', article)
            for route in routes[1:]:
                self.assertIn('briefs/fixture.html', (out / route).read_text())
        for route in routes:
            self.assertEqual((outputs[0] / route).read_bytes(),
                             (outputs[1] / route).read_bytes())
        self.assertEqual(self.path.read_bytes(), before)

    def test_native_photo_gate_checks_approved_citation_and_pinned_bytes(self):
        self.assertEqual(self.approve(), 0)
        media = self.briefs / 'media'
        media.mkdir()
        source, derivative = b'fixture original', b'fixture duotone'
        (media / 'fixture-source-image.jpg').write_bytes(source)
        (media / 'fixture-veil.jpg').write_bytes(derivative)
        meta = dict(article_url=self.pending['source_trail'][0]['url'],
                    note='Fixture credit', alt='Fixture image',
                    source_sha256=hashlib.sha256(source).hexdigest(),
                    derivative={'sha256': hashlib.sha256(derivative).hexdigest()})
        self.write(media / 'fixture-source-image.json', meta)
        out = self.root / 'output'
        (out / 'briefs/media').mkdir(parents=True)
        published = out / 'briefs/media/fixture-veil.jpg'
        published.write_bytes(derivative)
        with mock.patch.object(validate_output, 'REPO_ROOT', self.root):
            errors = []
            self.assertIsNotNone(validate_output._brief_veil_entry('brief-fixture', out, errors, 'fixture.html'))
            self.assertEqual(errors, [])
            published.write_bytes(b'tampered')
            self.assertIsNone(validate_output._brief_veil_entry('brief-fixture', out, errors, 'fixture.html'))
            self.assertIn('digest mismatch', ' '.join(errors))
            published.write_bytes(derivative)
            meta['article_url'] = 'https://fixture.test/uncited'
            self.write(media / 'fixture-source-image.json', meta)
            errors = []
            self.assertIsNone(validate_output._brief_veil_entry('brief-fixture', out, errors, 'fixture.html'))
            self.assertIn('absent from the cited source trail', ' '.join(errors))


# The real approve command in its own process, with only the content rules stubbed.
SECOND_APPROVAL = '''
import json, sys
from pathlib import Path
from unittest import mock
sys.path.insert(0, sys.argv[1])
from scripts import author_brief
briefs, slug = Path(sys.argv[2]), sys.argv[3]

def approved(sidecar, *, collection, **_):
    return {'editorial_status': 'approved', 'issue_number': 41, 'approval': {}}

with mock.patch.object(author_brief, 'BRIEFS_DIR', briefs), \\
        mock.patch.object(author_brief, 'existing_issues', return_value=[]), \\
        mock.patch.object(author_brief, 'readiness_problems', return_value=[]), \\
        mock.patch.object(author_brief, 'presentation_problems', return_value=[]), \\
        mock.patch.object(author_brief, 'approve', approved):
    print('ready', flush=True)
    sys.exit(author_brief.main(['approve', str(briefs / (slug + '.json')), '--approved-by',
                                'Fixture owner', '--approved-on', '2026-12-24',
                                '--approval-reference', 'test']))
'''


class NumbersAcrossCheckouts(unittest.TestCase):
    """Two checkouts of one remote cannot take the same number unnoticed."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.remote = self.root / 'remote.git'
        self.git(self.root, 'init', '-q', '--bare', '-b', 'main', str(self.remote))
        self.first = self.clone('first')
        self.save(self.first, 'issued', 40)
        self.commit(self.first)
        self.second = self.clone('second')
        for checkout, name in ((self.first, 'alpha'), (self.second, 'beta')):
            self.git(checkout, 'checkout', '-q', '-b', 'brief/' + name)
            self.save(checkout, name, None)

    def git(self, where, *args):
        return subprocess.run(['git', '-C', str(where), *args], check=True,
                              capture_output=True, text=True).stdout

    def clone(self, name):
        path = self.root / name
        self.git(self.root, 'clone', '-q', str(self.remote), str(path))
        self.git(path, 'config', 'user.name', 'test')
        self.git(path, 'config', 'user.email', 'test@example.invalid')
        self.git(path, 'checkout', '-q', '-B', 'main')
        return path

    def save(self, checkout, slug, number):
        path = checkout / 'briefs' / (slug + '.json')
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({'editorial_status': 'approved' if number else 'draft',
                                    'issue_number': number}))
        return path

    def commit(self, checkout, push=True, branch='HEAD'):
        self.git(checkout, 'add', '-A')
        self.git(checkout, 'commit', '-qm', 'fixture')
        if push:
            self.git(checkout, 'push', '-q', 'origin', branch)

    def approve(self, checkout, slug):
        """Run the real command; only the Brief's own content rules are stubbed."""
        path = checkout / 'briefs' / (slug + '.json')

        def approved(sidecar, *, collection, **_):
            number = max(s['issue_number'] for s in collection) + 1
            return {'editorial_status': 'approved', 'issue_number': number, 'approval': {}}

        def existing(exclude=None):
            return [value for value in (json.loads(p.read_text()) for p in path.parent.glob('*.json'))
                    if value['issue_number']]
        err = io.StringIO()
        with mock.patch.object(author_brief, 'BRIEFS_DIR', path.parent), \
                mock.patch.object(author_brief, 'existing_issues', existing), \
                mock.patch.object(author_brief, 'readiness_problems', return_value=[]), \
                mock.patch.object(author_brief, 'presentation_problems', return_value=[]), \
                mock.patch.object(author_brief, 'approve', approved), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = author_brief.main(['approve', str(path), '--approved-by', 'Fixture owner',
                                      '--approved-on', '2026-12-24', '--approval-reference', 'test'])
        return code, json.loads(path.read_text())['issue_number'], err.getvalue()

    def conflicts(self, checkout, slug, number):
        with mock.patch.object(author_brief, 'BRIEFS_DIR', checkout / 'briefs'):
            return author_brief.number_conflicts(slug, number)

    def test_a_number_pushed_on_an_open_branch_cannot_be_taken_again(self):
        self.assertEqual(self.approve(self.first, 'alpha')[:2], (0, 41))
        self.commit(self.first)
        code, number, message = self.approve(self.second, 'beta')
        self.assertEqual((code, number), (2, None))
        self.assertIn('No. 41 is already taken by alpha (branch brief/alpha on the remote)', message)

    def test_a_checkout_behind_main_is_told_to_update_and_then_gets_the_next_number(self):
        self.approve(self.first, 'alpha')
        self.commit(self.first, branch='HEAD:main')
        code, number, message = self.approve(self.second, 'beta')
        self.assertEqual((code, number), (2, None))
        self.assertIn('main already has alpha as No. 41', message)
        self.commit(self.second, push=False)
        self.git(self.second, 'pull', '-q', '--no-rebase', '--no-edit', 'origin', 'main')
        self.assertEqual(self.approve(self.second, 'beta')[:2], (0, 42))
        # What main has issued stays settled, whatever another branch says.
        self.assertEqual(self.conflicts(self.second, 'alpha', 41), [])

    def test_a_saved_but_uncommitted_number_in_a_neighbouring_checkout_is_seen(self):
        other = self.root / 'neighbour'
        self.git(self.first, 'worktree', 'add', '-q', '-b', 'brief/gamma', str(other), 'main')
        self.save(other, 'gamma', 41)
        code, number, message = self.approve(self.first, 'alpha')
        self.assertEqual((code, number), (2, None))
        self.assertIn('already taken by gamma (the checkout at', message)

    def test_two_unpushed_clones_are_caught_once_one_is_pushed(self):
        self.assertEqual(self.approve(self.first, 'alpha')[:2], (0, 41))
        self.assertEqual(self.approve(self.second, 'beta')[:2], (0, 41))
        self.commit(self.first)
        self.assertIn('already taken by alpha', self.conflicts(self.second, 'beta', 41)[0])

    def test_the_same_brief_on_its_own_branch_is_not_a_conflict(self):
        self.approve(self.first, 'alpha')
        self.commit(self.first)
        self.assertEqual(self.conflicts(self.first, 'alpha', 41), [])

    def test_two_worktrees_of_one_clone_cannot_approve_the_same_number(self):
        other = self.root / 'neighbour'
        self.git(self.first, 'worktree', 'add', '-q', '-b', 'brief/gamma', str(other), 'main')
        self.save(other, 'gamma', None)
        compare, started = author_brief.number_conflicts, []

        def compare_then_race(slug, number):
            found = compare(slug, number)
            # The first approval has compared and not yet written: start the second.
            child = subprocess.Popen(
                [sys.executable, '-c', SECOND_APPROVAL, str(ROOT), str(other / 'briefs'), 'gamma'],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.addCleanup(child.kill)
            self.assertEqual(child.stdout.readline(), 'ready\n')
            with self.assertRaises(subprocess.TimeoutExpired, msg='the second did not wait'):
                child.wait(timeout=4)
            started.append(child)
            return found
        with mock.patch.object(author_brief, 'number_conflicts', compare_then_race):
            self.assertEqual(self.approve(self.first, 'alpha')[:2], (0, 41))
        _, message = started[0].communicate(timeout=60)
        self.assertEqual(started[0].returncode, 2, message)
        self.assertIn('No. 41 is already taken by alpha (the checkout at', message)
        self.assertIsNone(json.loads((other / 'briefs/gamma.json').read_text())['issue_number'])

    def test_an_unreadable_sidecar_on_another_branch_refuses_approval(self):
        self.git(self.second, 'checkout', '-q', 'brief/beta')
        (self.second / 'briefs' / 'broken.json').write_text('{"issue_number": 41,')
        self.commit(self.second)
        code, number, message = self.approve(self.first, 'alpha')
        self.assertEqual((code, number), (2, None))
        self.assertIn('briefs/broken.json on branch brief/beta on the remote cannot be read', message)
        self.assertIn('Nothing was changed', message)
        self.assertIn('ask the engineer to delete it; otherwise repair the named file', message)
        # Saved in another text encoding: the same plain refusal, not a codec error.
        (self.second / 'briefs' / 'broken.json').write_text('{"issue_number": 41}', encoding='utf-16')
        self.commit(self.second)
        code, number, message = self.approve(self.first, 'alpha')
        self.assertEqual((code, number), (2, None))
        self.assertIn('briefs/broken.json on branch brief/beta on the remote cannot be read', message)

    def test_an_unreadable_copy_of_the_same_brief_elsewhere_claims_nothing(self):
        self.git(self.second, 'checkout', '-q', 'brief/beta')
        (self.second / 'briefs' / 'alpha.json').write_text('[]')
        self.commit(self.second)
        self.assertEqual(self.approve(self.first, 'alpha')[:2], (0, 41))

    def test_a_broken_copy_of_a_brief_main_has_numbered_blocks_nothing(self):
        self.git(self.second, 'checkout', '-q', 'brief/beta')
        (self.second / 'briefs' / 'issued.json').write_text('<<<<<<< HEAD')
        self.commit(self.second)
        self.assertEqual(self.approve(self.first, 'alpha')[:2], (0, 41))

    def test_each_unreadable_file_is_named_once_with_all_its_places(self):
        self.git(self.second, 'checkout', '-q', 'brief/beta')
        (self.second / 'briefs' / 'broken.json').write_text('{')
        self.commit(self.second)
        self.git(self.second, 'push', '-q', 'origin', 'HEAD:brief/copy')
        code, number, message = self.approve(self.first, 'alpha')
        self.assertEqual((code, number), (2, None))
        self.assertEqual(message.count('briefs/broken.json'), 1, message)
        self.assertIn('branch brief/beta on the remote, branch brief/copy on the remote', message)

    def test_a_stale_draft_of_a_brief_main_has_issued_cannot_be_approved_again(self):
        stale = self.clone('stale')
        self.save(stale, 'gamma', None)
        for slug, number in (('gamma', 41), ('delta', 42)):
            self.save(self.first, slug, number)
        self.commit(self.first, branch='HEAD:main')
        code, number, message = self.approve(stale, 'gamma')
        self.assertEqual((code, number), (2, None))
        self.assertIn('main already has gamma as No. 41', message)
        self.assertNotEqual(self.conflicts(stale, 'gamma', 41), [])
        # The checkout that holds the issued number is left alone.
        self.assertEqual(self.conflicts(self.first, 'gamma', 41), [])

    def test_a_branch_that_moves_while_being_read_refuses_approval(self):
        self.save(self.second, 'beta', 41)
        self.commit(self.second)
        real = author_brief._git

        def moving(*args, **kwargs):
            listed = real(*args, **kwargs)
            if args[0] == 'ls-remote':
                self.git(self.second, 'commit', '-q', '--amend', '-m', 'rewritten')
                self.git(self.second, 'push', '-q', '--force', 'origin', 'HEAD')
            return listed
        with mock.patch.object(author_brief, '_git', moving):
            code, number, message = self.approve(self.first, 'alpha')
        self.assertEqual((code, number), (2, None))
        self.assertIn('changed while it was being read', message)
        self.assertIn('run approve again', message)

    def test_an_unreachable_remote_refuses_approval_and_changes_nothing(self):
        self.remote.rename(self.root / 'gone.git')
        code, number, message = self.approve(self.first, 'alpha')
        self.assertEqual((code, number), (2, None))
        self.assertIn('could not be compared with the current main', message)


class MindefHoldAgainstRealWorks(unittest.TestCase):
    """No synthetic authority here: the real canonical works are withheld."""

    HELD = {
        'maritime-cooperation-2026': 15,
        'xiangshan-security-frames-defense-ties': 16,
        'trident-resolve-regional-scale-specific-chinese-tasks': 17,
    }

    def test_the_three_approved_briefs_are_held_whole_and_unmodified(self):
        for slug, number in self.HELD.items():
            with self.subTest(slug=slug):
                sidecar = json.loads((ROOT / 'briefs' / (slug + '.json')).read_text())
                self.assertEqual(sidecar['editorial_status'], 'approved')
                self.assertEqual(sidecar['issue_number'], number)
                self.assertIn('approval', sidecar)
                from core.mindef_public_boundary import editorial_hold
                self.assertTrue(editorial_hold(sidecar))

    def test_the_real_collection_publishes_none_of_them_and_keeps_other_briefs(self):
        sys.path.insert(0, str(ROOT / 'site/preview'))
        import generate_preview as gp
        coll = collection.load_collection(
            gp.load_editions(ROOT), load_registry(), briefs_dir=ROOT / 'briefs')
        slugs = {b['slug'] for b in coll.briefs}
        self.assertTrue(slugs.isdisjoint(self.HELD))
        # Every approved, unheld sidecar is published, read from the raw
        # sidecars rather than from the collection; Nos. 18-26 never vanish.
        from core.mindef_public_boundary import editorial_hold
        sidecars = [json.loads(p.read_text()) for p in (ROOT / 'briefs').glob('*.json')]
        expected = {s['issue_number'] for s in sidecars
                    if s.get('editorial_status') == 'approved' and not editorial_hold(s)}
        issues = {b['issue'] for b in coll.briefs}
        self.assertEqual(issues, expected)
        self.assertLessEqual(set(range(18, 27)), issues)
        self.assertTrue(issues.isdisjoint(self.HELD.values()))
        for slug in self.HELD:
            self.assertIn(slug, coll.withheld)

    def test_a_new_number_never_reuses_a_withheld_briefs_number(self):
        issues = author_brief.existing_issues()
        number = contract.next_issue_number(issues)
        self.assertNotIn(number, set(self.HELD.values()))
        self.assertGreater(number, max(self.HELD.values()))


if __name__ == '__main__':
    unittest.main()
