"""Required Chromium contracts against a real isolated production render."""
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
import unicodedata
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.sync_api import sync_playwright
from core.frontend_budget import measure_page
from tests.archive_browser_support import wait_for_archive

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'site/preview'))
import generate_preview as gp


# A select is as wide as it needs to be when it holds only its longest
# option and may size itself; an input when its placeholder fits.
CUT_OFF = '''() => ['f-q', 'f-scope', 'f-desk', 'f-sort'].filter(id => {
    const e = document.getElementById(id), s = getComputedStyle(e);
    const ink = document.createElement('canvas').getContext('2d');
    ink.font = s.fontWeight + ' ' + s.fontSize + ' ' + s.fontFamily;
    // Not clientWidth: on a search input Chrome already leaves the padding out.
    if (!e.options) return ink.measureText(e.placeholder).width >
        e.offsetWidth - ['borderLeftWidth', 'borderRightWidth', 'paddingLeft', 'paddingRight']
            .reduce((sum, side) => sum + parseFloat(s[side]), 0);
    return [...e.options].some(option => {
        const probe = e.cloneNode(false);
        probe.removeAttribute('id');
        probe.style.cssText = 'position:absolute;width:auto;max-width:none;font:'
            + ink.font + ';padding:' + s.padding;
        probe.add(new Option(option.text));
        e.parentNode.append(probe);
        const need = probe.offsetWidth;
        probe.remove();
        return need > e.offsetWidth;
    });
})'''

# Every pair among the finder's controls, and the open panel, that share pixels;
# and every control that a pointer at its centre or near a corner would miss.
FINDER_CLASHES = '''() => {
    const parts = ['#f-q', '.finder-row>.btn', '#f-scope', '#f-desk', '#f-sort',
        '.finder-more>summary', '.finder-more[open]>.finder-more-body']
        .map(q => [q, document.querySelector(q)]).filter(([, e]) => e);
    const clashes = [];
    parts.forEach(([name, e], i) => {
        const a = e.getBoundingClientRect();
        parts.slice(i + 1).forEach(([other, f]) => {
            const b = f.getBoundingClientRect();
            if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > .5 &&
                Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > .5)
                clashes.push(name + ' overlaps ' + other);
        });
        if (name.endsWith('body')) return;
        e.scrollIntoView({block: 'center'});
        const r = e.getBoundingClientRect();
        for (const [x, y] of [[.5, .5], [.05, .15], [.95, .15], [.05, .85], [.95, .85]]) {
            const hit = document.elementFromPoint(r.left + r.width * x, r.top + r.height * y);
            if (!e.contains(hit)) { clashes.push(name + ' is covered'); break; }
        }
    });
    return clashes;
}'''


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


class ArchiveIntegrationBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = Path(tempfile.mkdtemp(prefix='ipr-production-archive-'))
        cls.site = cls.temp / 'site'
        gp.build(cls.site, gp.PUBLIC_TITLE, ROOT / 'pla_watch.db',
                 snapshot=gp.snapshot_from_corpus(ROOT / 'pla_watch.db'), legacy_routes=True,
                 site_origin='https://indopacificrecord.org')
        cls.compact = json.loads((cls.site / 'corpus-index.json').read_text())
        cls.index = json.loads((cls.site / 'archive-research-index.json').read_text())
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(cls.site)))
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True); cls.thread.start()
        cls.origin = 'http://127.0.0.1:%d' % cls.server.server_port
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close(); cls.playwright.stop()
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join(5)
        shutil.rmtree(cls.temp)

    def context(self, **kwargs):
        context = self.browser.new_context(**kwargs)
        self.addCleanup(context.close)
        return context

    def open(self, page, query):
        page.goto(self.origin + '/archive.html?' + urlencode(query), wait_until='networkidle')
        wait_for_archive(page)
        self.assertFalse(page.locator('#index-error').is_visible())
        self.assertFalse(page.locator('#research-error').is_visible())

    # -- the scope a reader did not choose ---------------------------------
    def assert_opening_list(self, page):
        page.wait_for_url('**/archive.html')
        self.assertEqual(page.locator('#f-scope').input_value(), 'focus')
        page.wait_for_function("document.querySelector('#result-range').textContent.includes('selected records')")
        self.assertIn('{:,} selected records'.format(len(self.compact['focus_ids'])),
                      page.locator('#result-range').inner_text())

    def total(self, page):
        """The number the finder says it found."""
        text = page.locator('#result-live').text_content()
        if text.startswith('No records match.'):
            return 0
        return int(text.split(' of ')[1].split()[0].replace(',', ''))

    def test_searches_on_a_desk_cover_all_published_material(self):
        """Five searches a first-time reader saw answered "No records match"."""
        for q, desk in (('Philippines', 'philippines'), ('Indonesia', 'indonesia'),
                        ('Quad', 'japan'), ('exercise', 'us-indopacific'), ('navy', 'us-indopacific')):
            with self.subTest(q=q, desk=desk):
                expected = [r for r in self.title_matches(q) if desk in r['desks']]
                page = self.context().new_page()
                self.open(page, dict(q=q, desk=desk))
                self.assertEqual(page.locator('#f-scope').input_value(), 'published')
                self.assertEqual(self.total(page), len(expected))
                self.assertNotIn('scope=', page.url)
        # The three whose words the public index carries find something.
        for q, desk in (('Philippines', 'philippines'), ('Indonesia', 'indonesia'), ('Quad', 'japan')):
            self.assertTrue([r for r in self.title_matches(q) if desk in r['desks']], q)

    def test_typing_covers_published_material_and_every_way_of_clearing_returns(self):
        page = self.context().new_page(); self.open(page, {})
        box = page.locator('#f-q')
        box.focus(); page.keyboard.type('Quad')
        page.wait_for_selector('#results [data-from-index]')
        self.assertEqual(page.locator('#f-scope').input_value(), 'published')
        # The home page's search names the widest scope: the two counts agree.
        found = self.total(page)
        self.open(page, dict(scope='published', q='Quad'))
        self.assertEqual(self.total(page), found)
        self.open(page, dict(q='Quad'))
        # Emptying the box, the chip and Clear all each restore the opening list.
        box.fill(''); self.assert_opening_list(page)
        for control in ('#chips button', '#f-reset'):
            with self.subTest(control=control):
                self.open(page, dict(q='Quad', desk='japan'))
                if control == '#chips button':
                    page.locator(control).first.click()
                    self.assertEqual(page.locator('#f-scope').input_value(), 'published')
                page.locator(control).first.focus(); page.keyboard.press('Enter')
                self.assert_opening_list(page)
        page.go_back()
        page.wait_for_url('**desk=japan')
        self.assertEqual(page.locator('#f-scope').input_value(), 'published')
        page.go_forward(); self.assert_opening_list(page)

    def test_a_named_scope_is_kept(self):
        page = self.context().new_page()
        self.open(page, dict(scope='focus', q='Philippines'))
        self.assertEqual(page.locator('#f-scope').input_value(), 'focus')
        self.assertIn('scope=focus', page.url)
        self.assertIn('selected records matching filters', page.locator('#result-live').text_content())
        # One the reader picks is kept too, through a change of search.
        self.open(page, dict(q='Philippines'))
        page.locator('#f-scope').select_option('focus')
        page.wait_for_url('**scope=focus**')
        page.locator('#f-q').fill('Indonesia')
        page.wait_for_url('**q=Indonesia**')
        self.assertIn('scope=focus', page.url)
        self.assertEqual(page.locator('#f-scope').input_value(), 'focus')

    def test_each_desk_filter_with_no_scope_holds_what_its_option_says(self):
        desks = sorted({d for r in self.index['records'] for d in r['desks']})
        self.assertGreaterEqual(len(desks), 8)
        page = self.context().new_page()
        for desk in desks:
            with self.subTest(desk=desk):
                held = sum(desk in r['desks'] for r in self.index['records'])
                self.open(page, dict(desk=desk))
                self.assertEqual(page.locator('#f-scope').input_value(), 'published')
                self.assertEqual(self.total(page), held)
                self.assertIn('({:,})'.format(held),
                              page.locator('#f-desk option[value="%s"]' % desk).text_content())

    def test_plain_search_finds_briefs_across_words_and_apostrophes(self):
        page = self.context(viewport={"width": 375, "height": 812}).new_page()
        for q, title in (("Taiwan F-16", "Taiwan’s F-16 Deliveries and the Costs of Delay"),
                         ("Taiwan's F-16 Deliveries and the Costs of Delay",
                          "Taiwan’s F-16 Deliveries and the Costs of Delay"),
                         ("Singapore's Rules on Fighting Abroad", "Singapore’s Rules on Fighting Abroad")):
            with self.subTest(q=q):
                self.open(page, dict(q=q))
                self.assertTrue(page.locator("#results h3").filter(has_text=title).count())
        self.open(page, dict(q='"Taiwan F-16"'))
        self.assertFalse(page.locator("#results h3").filter(has_text="Taiwan’s F-16 Deliveries").count())

    def test_source_names_and_explanations_are_found_and_labelled(self):
        row = next(r for r in self.index['records'] if r['record_type'] == 'machine_explanation')
        words = row['summary'][-40:].strip()
        self.assertNotIn(words.lower(), row['title'].lower())
        page = self.context().new_page()
        self.open(page, dict(q=words))
        item = page.locator('#results .record-row').filter(
            has=page.locator('h3 a[href="%s"]' % row['ipr_url']))
        self.assertEqual(item.locator('.archive-snippet').inner_text(),
                         'Machine explanation: ' + row['summary'])
        self.assertNotIn(words, item.locator('h3').inner_text())
        self.open(page, dict(q='Armed Forces of the Philippines'))
        self.assertEqual(self.total(page), len(self.title_matches('Armed Forces of the Philippines')))
        self.assertGreater(self.total(page), 0)
        # A desk's name is not searched; the desk filter is for that.
        self.open(page, dict(q='US Desk'))
        self.assertEqual(self.total(page), len(self.title_matches('US Desk')))

    def test_stored_source_text_is_not_searched_by_the_box(self):
        """The page says the box does not search stored source text."""
        def only_in_text():
            for row in self.index['records']:
                text = ' '.join((row.get('text') or '').split(' '))
                for start in range(0, len(text) - 24, 24):
                    words = text[start:start + 24].strip()
                    # No dot or slash, so the web address is not read either.
                    if (words and not set(words) & set('./\n\r\t')
                            and words.lower() in row['text'].lower()
                            and not self.title_matches(words)):
                        return words
        words = only_in_text()
        self.assertTrue(words, 'no record has words found only in its stored text')
        page = self.context().new_page()
        for query in (dict(q=words), dict(q=words, scope='published'),
                      dict(q=words, scope='all')):
            with self.subTest(scope=query.get('scope')):
                self.open(page, query)
                self.assertEqual(self.total(page), 0)

    def test_the_note_is_true_and_its_wider_links_keep_the_search(self):
        page = self.context().new_page(); self.open(page, {})
        note = page.locator('.focus-note')
        text = note.inner_text()
        # "every stored source record from desks other than China"
        display = self.index['display']
        others = [r for r in self.index['records']
                  if r['id'] in display and 'china' not in r['desks']]
        self.assertTrue(all(display[r['id']]['focus'] for r in others))
        self.assertIn('every stored source record from desks other than China', text)
        for kind in ('links to official pages', 'briefs', 'machine explanations', 'published originals'):
            self.assertIn(kind, text.lower())
        outside = [r for r in self.index['records'] if not display.get(r['id'], {}).get('focus')]
        self.assertFalse([r for r in outside if r['id'] in display and 'china' not in r['desks']])
        self.open(page, dict(q='Philippines', desk='philippines', sort='old', scope='focus'))
        for scope in ('published', 'all'):
            query = parse_qs(urlsplit(note.locator('a[data-scope=%s]' % scope).get_attribute('href')).query)
            self.assertEqual(query, dict(q=['Philippines'], desk=['philippines'],
                                         sort=['old'], scope=[scope]))
        note.locator('a[data-scope=published]').click()
        page.wait_for_url('**scope=published**'); wait_for_archive(page)
        self.assertEqual(page.locator('#f-q').input_value(), 'Philippines')
        self.assertGreater(self.total(page), 0)

    def test_research_list_tracks_the_record_across_component_changes(self):
        page = self.context().new_page()
        row = next(r for r in self.index["records"] if r["record_type"] == "machine_explanation"
                   and "/record/source-" in r["ipr_url"])
        self.open(page, {"scope": "published"})
        # An earlier browser stored component IDs. Upgrade the still-visible
        # selection to the canonical URL before the next index change.
        page.evaluate("id => sessionStorage.setItem('ipr/1', JSON.stringify([id]))", row["id"])
        page.reload(wait_until="networkidle")
        wait_for_archive(page)
        self.assertEqual(page.evaluate("JSON.parse(sessionStorage.getItem('ipr/1'))"), [row["ipr_url"]])
        # A component ID from an earlier index must not duplicate the saved
        # Record or transfer the selection to another page.
        page.evaluate("""url => sessionStorage.setItem('ipr/1',
                      JSON.stringify([url, url, 'metadata:retired:absent']))""", row["ipr_url"])
        page.reload(wait_until="networkidle")
        wait_for_archive(page)
        self.assertEqual(page.locator("#selection-count").inner_text(), "1")
        self.assertEqual(page.locator("#selected-list h3 a").get_attribute("href"), row["ipr_url"])
        with page.expect_download() as download:
            page.locator("#export-json").click()
        self.assertEqual(json.loads(Path(download.value.path()).read_text())["records"], [row])

    def test_legacy_urls_preserve_every_filter_order_and_page(self):
        data = self.compact
        first = data['records'][0]; source = data['sources'][first[2]]
        # The newest record may have no English title, so probe the search
        # with the newest one that has; browse.source.js trims the value.
        titled = next(r for r in data['records'] if len(r[4].strip()) >= 12)
        probe = titled[4][:12].strip(); self.assertTrue(probe)
        cases = [dict(scope='all'), dict(scope='all',page='2'), dict(scope='all',sort='old'),
                 dict(scope='focus'), dict(scope='all',source=source['code']),
                 dict(scope='all',desk=source['desk']['code']),
                 dict(scope='all',institution=data['institutions'][source['institution']]['code']),
                 dict(scope='all',language=data['languages'][source['language']]['code']),
                 dict(scope='all',status=data['states'][first[3]]['code']),
                 dict(scope='all',trail='1'), dict(scope='all',q=probe),
                 dict(scope='all',**{'from':first[1], 'to':first[1]})]
        original_only = next(r for r in data['records'] if not r[4] and r[5])
        # Legacy title matching must not duplicate an absent English title.
        cases.append(dict(scope='all', q='"' + original_only[5] + ' ' + original_only[5] + '"'))
        page = self.context().new_page()
        for query in cases:
            with self.subTest(query=query):
                expected = []
                for r in data['records']:
                    s = data['sources'][r[2]]
                    values = dict(source=s['code'],desk=s['desk']['code'],status=data['states'][r[3]]['code'],
                                  institution=data['institutions'][s['institution']]['code'],language=data['languages'][s['language']]['code'])
                    if query.get('scope')=='focus' and r[0] not in data['focus_ids']: continue
                    if any(query.get(k) and query[k]!=v for k,v in values.items()): continue
                    q = query.get('q', '').strip().lower()
                    names = (s['label']+' '+data['institutions'][s['institution']]['label']).lower()
                    terms = [q[1:-1]] if q.startswith('"') else q.split()
                    if not all(t in (r[4]+' '+r[5]).lower() or t in names for t in terms): continue
                    if query.get('trail') and r[0] not in data['trail_ids']: continue
                    if query.get('from') and r[1]<query['from'] or query.get('to') and r[1]>query['to']: continue
                    expected.append('record/%d.html' % r[0])
                if query.get('q') == probe:
                    self.assertIn('record/%d.html' % titled[0], expected)
                if query.get('sort')=='old': expected.reverse()
                start=(int(query.get('page','1'))-1)*50
                expected=expected[start:start+50]
                self.open(page,query)
                self.assertEqual(page.locator('#results h3 a').evaluate_all('(xs)=>xs.map(x=>x.getAttribute("href"))'), expected)

    def test_an_official_page_is_found_by_its_web_address(self):
        rows = [r for r in self.index['records'] if r['record_type'] == 'official_link'
                and r['source_url'] and r['source_url'].count('/') > 3]
        page = self.context().new_page()
        # The newest and the oldest link, and a source record's own title words.
        for row in (rows[0], rows[-1]):
            address = row['source_url']
            found = {r.get('ipr_url') or r['source_url'] for r in self.index['records']
                     if address.lower() in (r['source_url'] or '').lower()}
            for query in (dict(q=address), dict(keywords=address),
                          dict(q=address.split('//', 1)[1].upper())):
                with self.subTest(query=query):
                    self.open(page, dict(scope='published', **query))
                    links = page.locator('#results h3 a').evaluate_all(
                        '(xs)=>xs.map(x=>x.getAttribute("href"))')
                    self.assertEqual(set(links), found)
            # The first list holds source records only. It offers the wider one.
            self.open(page, dict(scope='focus', q=address))
            self.assertTrue(page.locator('#no-results').is_visible())
            self.assertIn('Try fewer words or remove a filter', page.locator('#no-results').inner_text())
            self.assertTrue(page.locator('#no-results button[value=published]').is_visible())
        # A stored record is found by the address its own page shows, and neither
        # the exported record nor a search by title carries that address.
        held = {k: d['url'] for k, d in self.index['display'].items() if d.get('url')}
        for ident in (min(held), max(held)):
            address = held[ident]
            with self.subTest(record=ident):
                # Publishers answer on http and https, so either finds the record.
                for scheme in ('http://', 'https://', ''):
                    self.open(page, dict(scope='all', q=scheme + address.split('://', 1)[1]))
                    self.assertIn('record/%s.html' % ident[7:], page.locator('#results h3 a').evaluate_all(
                        '(xs)=>xs.map(x=>x.getAttribute("href"))'))
                self.assertIsNone(next(r for r in self.index['records'] if r['id'] == ident)['source_url'])
        # Words without a dot or a slash still match titles only.
        self.open(page, dict(scope='published', q='pressReleaseView'))
        self.assertTrue(page.locator('#no-results').is_visible())

    def test_published_search_citations_selection_exports_and_history(self):
        context = self.context(permissions=['clipboard-read','clipboard-write'])
        page = context.new_page(); errors=[]; page.on('pageerror',lambda e:errors.append(str(e)))
        self.open(page,dict(scope='published',record_type='human_analysis',q='Laos',keywords='Laos'))
        self.assertIn('Title, source or summary: Laos',page.locator('#chips').inner_text())
        self.assertIn('Keywords',page.locator('#chips').inner_text())
        links=page.locator('#results h3 a')
        self.assertGreater(links.count(),0)
        href=links.first.get_attribute('href')
        record=next(r for r in self.index['records'] if r['ipr_url']==href)
        # Keep full CI offline: follow the actual canonical link into the
        # isolated mirror of the same real generated article, not a fixture.
        page.route(href, lambda route: route.fulfill(status=302,
                   headers={'location':self.origin+urlsplit(href).path}))
        with page.expect_navigation(): links.first.click()
        self.assertEqual(urlsplit(page.url).path,urlsplit(href).path)
        page.go_back(wait_until='networkidle')
        wait_for_archive(page)
        row=page.locator('#results .record-row').first
        row.locator('summary').click()
        self.assertEqual(row.locator('.archive-citation').inner_text(),record['citation'])
        row.locator('details button').click()
        self.assertEqual(page.evaluate('navigator.clipboard.readText()'),record['citation'])
        row.locator('input').check()
        self.assertEqual(page.locator('#selection-count').inner_text(),'1')
        for extension in ('csv','json'):
            with page.expect_download() as download: page.locator('#export-'+extension).click()
            raw=Path(download.value.path()).read_text(encoding='utf-8-sig')
            self.assertIn(record['citation'],raw) if extension=='json' else self.assertIn('citation',raw)
            if extension=='json':
                exported=json.loads(raw)
                self.assertEqual(exported['records'],[record])
                self.assertEqual(exported['corpus_digest'],self.index['digest'])
        kept = page.locator('#selected-list .record-row')
        self.assertEqual(kept.count(),1)
        self.assertEqual(kept.locator('h3 a').get_attribute('href'),href)
        kept.locator('input').click()
        self.assertEqual(page.locator('#selection-count').inner_text(),'0')
        self.assertFalse(page.locator('#results input').first.is_checked())
        self.assertTrue(page.locator('#research-list > summary').evaluate('e=>e===document.activeElement'))
        page.locator('#results input').first.check()
        page.reload(wait_until='networkidle')
        wait_for_archive(page)
        self.assertEqual(page.locator('#selection-count').inner_text(),'1')
        self.assertTrue(page.locator('#results input').first.is_checked())
        page.locator('#f-scope').select_option('all')
        page.wait_for_url('**scope=all**')
        page.go_back(wait_until='networkidle')
        self.assertEqual(page.locator('#f-scope').input_value(),'published')
        self.assertEqual(errors,[])

    def title_matches(self, query):
        """All search terms must match the reader-visible fields of
        the English title (where one is shown), the original title, the summary
        a row shows and the source and issuer names. Not the desk's name."""
        def fold(text):
            return unicodedata.normalize("NFKC", text).lower().replace("’", "'").replace("‘", "'")
        display, words = self.index['display'], fold(query).split()
        def hay(r):
            m = display.get(r['id'])
            return ' '.join(v or '' for v in (
                None if m and not m['english'] else r['title'], r['original_title'],
                r['summary'], r['source'], r['issuer']))
        return [r for r in self.index['records'] if all(w in fold(hay(r)) for w in words)]

    def published_only_title(self):
        """A real published item whose title is found only outside the
        preserved record: the case where a narrower scope used to dead-end."""
        for r in self.index['records']:
            if r['id'] in self.index['display'] or not r['title'] or not r['ipr_url']:
                continue
            hits = self.title_matches(r['title'])
            if hits and not any(h['id'] in self.index['display'] for h in hits):
                return r, hits
        self.skipTest('no published-only title in this snapshot')

    def test_empty_scope_offers_published_matches_and_keeps_the_query(self):
        record, hits = self.published_only_title()
        count = '{:,}'.format(len(hits))
        offer = 'Search all published material (%s matching)' % count
        for scope in ('focus', 'all'):
            with self.subTest(scope=scope):
                page = self.context().new_page(); errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                self.open(page, dict(scope=scope, q=record['title']))
                wide, clear = page.locator('#no-results button[value=published]'), page.locator('#no-results button[value=clear]')
                self.assertTrue(wide.is_visible()); self.assertFalse(clear.is_visible())
                self.assertEqual(wide.inner_text().strip(), offer)
                self.assertEqual(page.locator('#result-live').text_content(), 'No records match. ' + offer + '.')
                wide.focus(); page.keyboard.press('Enter')
                page.wait_for_url('**scope=published**')
                self.assertEqual(page.locator('#f-q').input_value(), record['title'])
                self.assertTrue(page.locator('#f-q').evaluate('e=>e===document.activeElement'))
                hrefs = page.locator('#results h3 a').evaluate_all('xs=>xs.map(x=>x.getAttribute("href"))')
                self.assertEqual(len(hrefs), len(hits)); self.assertIn(record['ipr_url'], hrefs)
                self.assertFalse(page.locator('#no-results').is_visible())
                page.go_back(wait_until='networkidle')
                self.assertEqual(page.locator('#f-scope').input_value(), scope)
                self.assertTrue(wide.is_visible())
                self.assertEqual(errors, [])

    def test_genuine_no_match_offers_only_clearing_in_every_scope(self):
        for scope in ('focus', 'all', 'published'):
            with self.subTest(scope=scope):
                page = self.context().new_page()
                self.open(page, dict(scope=scope, q='zzqxjvk-no-such-title'))
                self.assertFalse(page.locator('#no-results button[value=published]').is_visible())
                clear = page.locator('#no-results button[value=clear]')
                self.assertTrue(clear.is_visible())
                self.assertEqual(page.locator('#result-live').text_content(), 'No records match.')
                clear.click()
                self.assertEqual(page.locator('#f-q').input_value(), '')
                self.assert_opening_list(page)

    def test_home_search_lands_in_published_material_and_reaches_the_citation(self):
        record, hits = self.published_only_title()
        for width in (375, 1280):
            with self.subTest(width=width):
                page = self.context(viewport={'width': width, 'height': 900}).new_page()
                page.goto(self.origin + '/index.html', wait_until='networkidle')
                page.locator('#home-q').focus(); page.keyboard.type(record['title']); page.keyboard.press('Enter')
                page.wait_for_url('**archive.html?scope=published**'); page.wait_for_load_state('networkidle')
                wait_for_archive(page)
                self.assertEqual(page.locator('#f-scope').input_value(), 'published')
                row = page.locator('#results .record-row').filter(has=page.locator('h3 a[href="%s"]' % record['ipr_url'])).first
                row.locator('summary').focus(); page.keyboard.press('Enter')
                self.assertEqual(row.locator('.archive-citation').inner_text(), record['citation'])
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), width)

    def test_mobile_disclosure_focus_overflow_and_clipboard_fallback(self):
        for width in (320,375,768,1280):
            with self.subTest(width=width):
                context=self.context(viewport={'width':width,'height':900},reduced_motion='reduce')
                page=context.new_page(); self.open(page,dict(scope='all'))
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width)
                panel=page.locator('#research-list')
                if width<=680:
                    self.assertFalse(panel.evaluate('e=>e.open'))
                    self.assertLessEqual(panel.bounding_box()['height'],50)
                checkbox=page.locator('#results input').first
                checkbox.focus(); before=page.evaluate('scrollY'); checkbox.press('Space')
                self.assertEqual(page.locator('#selection-count').inner_text(),'1')
                self.assertTrue(checkbox.evaluate('e=>e===document.activeElement'))
                self.assertEqual(page.evaluate('scrollY'),before)
                self.assertEqual(panel.evaluate('e=>e.open'),width>680)
                self.assertEqual(page.locator('#selection-note').get_attribute('aria-live'),'polite')
                self.assertFalse(page.locator('#selection-note').evaluate('e=>!!e.closest("details")'))
                self.assertIn('Exports',page.locator('#selection-note').inner_text())
                if width<=680:
                    panel.locator(':scope > summary').focus(); panel.locator(':scope > summary').press('Enter')
                    self.assertTrue(panel.evaluate('e=>e.open'))
                    panel.locator(':scope > summary').press('Space'); self.assertFalse(panel.evaluate('e=>e.open'))
                row=page.locator('#results .record-row').first; row.locator('summary').click()
                page.evaluate('Object.defineProperty(navigator,"clipboard",{value:{writeText:()=>Promise.reject(Error("denied"))},configurable:true})')
                row.locator('details button').click()
                self.assertEqual(page.evaluate('getSelection().toString()'),row.locator('.archive-citation').inner_text())
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width)

    def test_finder_controls_show_their_whole_text(self):
        for width in (320, 340, 356, 360, 374, 375, 600, 768, 1280):
            with self.subTest(width=width):
                page = self.context(viewport={'width': width, 'height': 900}).new_page()
                self.open(page, {})
                self.assertEqual(page.evaluate(CUT_OFF), [])

    def test_finder_text_survives_a_scrollbar(self):
        # A desktop window this narrow loses 17px to a classic scrollbar, which
        # headless Chrome hides; the padding takes the same width away.
        for width in (375, 390):
            with self.subTest(width=width):
                page = self.context(viewport={'width': width, 'height': 900}).new_page()
                self.open(page, {})
                page.add_style_tag(content='html{padding-right:17px}')
                self.assertEqual(page.evaluate(CUT_OFF), [])

    def test_open_more_filters_leaves_every_control_clickable(self):
        controls = ('#f-q', '#f-scope', '#f-desk', '#f-sort', '.finder-row>.btn')
        # The added letter spacing stands for a wider fallback font, which
        # puts the filters on more than one line.
        for width in (768, 1100, 1126, 1200, 1280):
            for spacing in ('normal', '.12em'):
                with self.subTest(width=width, spacing=spacing):
                    page = self.context(viewport={'width': width, 'height': 900}).new_page()
                    self.open(page, {})
                    page.add_style_tag(content='.finder *{letter-spacing:%s!important}' % spacing)
                    page.locator('.finder-more>summary').click()
                    self.assertEqual(page.evaluate(FINDER_CLASHES), [])
                    for control in controls:
                        page.locator(control).click(trial=True, timeout=2000)

    def test_finder_holds_together_at_every_width(self):
        page = self.context().new_page()
        self.open(page, {})
        longest = page.locator('#f-desk option').evaluate_all(
            'xs => xs.reduce((a, b) => b.text.length > a.text.length ? b : a).value')
        page.locator('#f-desk').select_option(longest)
        page.wait_for_url('**desk=' + longest)
        for width in range(320, 1401, 10):
            page.set_viewport_size({'width': width, 'height': 900})
            for opened in (False, True):
                with self.subTest(width=width, opened=opened):
                    page.locator('.finder-more').evaluate('(e, open) => e.open = open', opened)
                    self.assertEqual(page.evaluate(FINDER_CLASHES), [])
                    self.assertEqual(page.evaluate(CUT_OFF), [])
                    self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), width)

    def test_stale_research_index_fails_closed_without_erasing_server_content(self):
        page=self.context().new_page()
        stale=dict(self.index); stale['records']=[]
        page.route('**/archive-research-index.json*',lambda route:route.fulfill(json=stale))
        page.goto(self.origin+'/archive.html?scope=published',wait_until='networkidle')
        wait_for_archive(page)
        self.assertTrue(page.locator('#index-error').is_visible())
        self.assertEqual(page.locator('#results .record-row').count(),50)
        self.assertEqual(page.locator('#results [data-from-index]').count(),0)
        self.assertFalse(page.locator('#controls').is_visible())

    def test_official_hold_is_visible_before_opening_provenance(self):
        self.assertTrue(self.index['holds'])
        ident, hold = next(iter(self.index['holds'].items()))
        record = next(r for r in self.index['records'] if r['id']==ident)
        page = self.context().new_page()
        self.open(page,dict(scope='published',record_type='official_link',q=record['title']))
        row = page.locator('#results .record-row').filter(has_text=hold).first
        self.assertTrue(row.locator('.archive-hold').is_visible())
        self.assertEqual(row.locator('.archive-hold').inner_text(),hold)
        self.assertFalse(row.locator('details').evaluate('e=>e.open'))

    def test_invalid_query_is_reported_and_no_javascript_keeps_week_browsing(self):
        page=self.context().new_page(); page.goto(self.origin+'/archive.html?keywords=%22unclosed',wait_until='networkidle')
        wait_for_archive(page)
        self.assertTrue(page.locator('#research-error').is_visible())
        self.assertEqual(page.locator('#results .record-row').count(),50)
        page=self.context(java_script_enabled=False,viewport={'width':375,'height':900}).new_page()
        page.goto(self.origin+'/archive.html')
        self.assertFalse(page.locator('#controls').is_visible())
        self.assertEqual(page.locator('#results .record-row').count(),50)
        page.locator('a[href="corpus.html"]').first.click()
        page.locator('a[href^="week-"]').first.click()
        page.wait_for_url('**/week-*')
        self.assertGreater(page.locator('a[href^="record/"]').count(),0)

    def test_complete_raw_page_budget_includes_shell_and_has_no_remote_dependencies(self):
        measured=measure_page(self.site/'archive.html',self.site)
        self.assertLessEqual(measured['js_bytes'],10300)
        self.assertLessEqual((self.site/'browse.js').stat().st_size,9900)
        self.assertLessEqual(measured['html_css_bytes'],300000)
        self.assertEqual(measured['external'],[])
        self.assertEqual(measured['js'],['browse.js','shell.js'])
