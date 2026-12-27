"""Guard the pilot's assets, source geometry and complete delivery accounting."""
import hashlib
import json
import re
from pathlib import Path
import tempfile
import unittest
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET
from PIL import Image
from core.frontend_budget import measure_page
from scripts.verify_frontend_delivery import html_css_cap, verify

ROOT = Path(__file__).resolve().parents[1]


class MaterialIntegrity(unittest.TestCase):
    def test_material_receipt_and_seamless_edges(self):
        directory = ROOT / 'site/assets/material'
        receipt = json.loads((directory / 'ASSET_RECEIPT.json').read_text())
        for name, values in receipt['assets'].items():
            content = (directory / name).read_bytes()
            self.assertEqual(hashlib.sha256(content).hexdigest(), values['sha256'])
            self.assertEqual(len(content), values['bytes'])
        with Image.open(directory / 'chart-paper.png') as image:
            self.assertEqual(list(image.size), receipt['paper']['dimensions'])
            self.assertEqual(list(image.crop((0, 0, 1, image.height)).getdata()), list(image.crop((image.width - 1, 0, image.width, image.height)).getdata()))
            self.assertEqual(list(image.crop((0, 0, image.width, 1)).getdata()), list(image.crop((0, image.height - 1, image.width, image.height)).getdata()))
            # Detail survives optimization; neutral paper stays in a small range.
            self.assertGreater(len(set(image.getdata())), 2)
            extrema = image.convert('RGB').getextrema()
            self.assertTrue(all(high - low <= 7 for low, high in extrema))
        self.assertLess((directory / 'chart-paper.png').stat().st_size, 60000)

    def test_curves_are_original_and_no_operational_marks_are_added(self):
        # topography.css, which once embedded these curves, is retired
        # (2026-11-16); the committed SVGs keep their pinned structure.
        for name in ('hero', 'paper'):
            svg = ET.parse(ROOT / ('site/assets/material/contours-%s.svg' % name))
            paths = list(svg.getroot().iter('{http://www.w3.org/2000/svg}path'))
            self.assertEqual(len(paths), 36)
            self.assertEqual(len(set(path.attrib['d'] for path in paths)), 12)
            self.assertEqual(set(e.tag.split('}')[-1] for e in svg.getroot().iter()), {'svg', 'g', 'path'})


class CompleteDelivery(unittest.TestCase):
    def test_every_committed_generated_route_meets_complete_budgets(self):
        root = ROOT / 'output'
        result = verify(root)
        # The pre-retirement site had >7,000 HTML routes; October's cull
        # deliberately reduced that number. Assert every CURRENT committed
        # HTML route was checked rather than demanding deleted pages return.
        html_routes = {p.relative_to(root).as_posix()
                       for p in root.rglob('*.html') if p.is_file()}
        self.assertTrue(html_routes, "published site has no HTML routes")
        self.assertEqual(result['routes_checked'], len(html_routes))
        index = json.loads((root / 'corpus-index.json').read_text('utf-8'))
        living = {str(r[0]) + '.html' for r in index['records']}
        # Machine records come from the same committed snapshot as `living`.
        # The tracked DB may be ahead of output/ (a Daily whose render step
        # failed commits pla_watch.db alone), so it bounds the committed set
        # instead of defining it: a committed machine page whose record is not
        # released in the DB still fails.
        from core.daily_machine_records import load_all as load_machine_records
        archive = json.loads((root / 'archive-research-index.json').read_text('utf-8'))
        machine = {Path(urlsplit(r['ipr_url']).path).name for r in archive['records']
                   if str(r['id']).startswith(('machine:', 'metadata:'))
                   or (r['id'].startswith('official:') and re.fullmatch(
                       r'https://indopacificrecord\.org/record/source-[0-9a-f]{24}\.html',
                       r['ipr_url'] or ''))}
        self.assertLessEqual(machine, {Path(r['record_path']).name for r in
                                       load_machine_records(ROOT / 'pla_watch.db')})
        from core.brief_collection import load_collection
        from core.cited_source_records import released, resolve
        from core.desk_registry import load_registry
        briefs = load_collection([], load_registry(), briefs_dir=ROOT / 'briefs')
        # The *committed* output is a publication snapshot. A newly eligible
        # reference obtains its cited page only when its Brief is re-rendered
        # and released. Check the actual IPR Record links on published Brief
        # pages: every linked cited route must exist, and every committed
        # cited page must be justified by such a link. In a fresh render,
        # all eligible references gain their links, enforcing completeness.
        cited = set()
        for record in released(resolve(briefs)[0], root):
            route = '../' + record['record_path']
            if any(route in (root / citing['url']).read_text('utf-8')
                   for citing in record['cited_in']
                   if (root / citing['url']).is_file()):
                cited.add(Path(record['record_path']).name)
        self.assertEqual({p.name for p in (root / 'record').glob('*.html')},
                         living | machine | cited,
                         "retired, missing or extra record pages would go unchecked")
        self.assertEqual(result['failures'], [])

    def test_fonts_css_graphics_srcset_icons_and_inline_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / 'css').mkdir()
            (root / 'index.html').write_text('<link rel="stylesheet" href="css/main.css"><link rel="icon" href="icon.png"><img src="small.png" srcset="small.png 320w, large.png 640w"><style>i{background:url(small.png)}</style>')
            (root / 'css/main.css').write_text('@import url(nested.css);i{background:url(../small.png)}')
            (root / 'css/nested.css').write_text('@font-face{src:url(../face.woff2)}')
            for name, size in [('small.png', 5), ('large.png', 9), ('face.woff2', 11), ('icon.png', 3)]:
                (root / name).write_bytes(b'x' * size)
            values = measure_page(root / 'index.html', root)
            self.assertEqual(values['asset_bytes'], 28)
            self.assertEqual(values['assets'], ['face.woff2', 'icon.png', 'large.png', 'small.png'])
            self.assertEqual(len(values['css']), 2)

    def test_missing_graphic_or_font_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'index.html').write_text('<style>i{background:url(absent.png)}</style>')
            with self.assertRaises(ValueError): measure_page(root / 'index.html', root)

    def test_all_route_gate_catches_large_record_and_combined_scripts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / 'record').mkdir()
            (root / 'index.html').write_text('x' * 130000)
            (root / 'record/large.html').write_text('x' * 120001)
            (root / 'record/scripts.html').write_text('<script src="../a.js"></script><script src="../b.js"></script>')
            (root / 'a.js').write_text('x' * 6000); (root / 'b.js').write_text('x' * 6000)
            values = verify(root)
            self.assertEqual(values['routes_checked'], 3)
            self.assertEqual([v['route'] for v in values['failures']], ['record/large.html', 'record/scripts.html'])

    def test_dossier_allowance_covers_only_individual_dossier_pages(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for folder in ('dossier/nested', 'record', 'briefs', 'the-pla-watch/posts'):
                (root / folder).mkdir(parents=True)
            # Linked CSS counts toward the dossier's combined allowance.
            (root / 'dossiers.css').write_text('x' * 50000)
            link = '<link rel="stylesheet" href="../dossiers.css">'
            (root / 'dossier/within.html').write_text(link + 'x' * (230000 - 50000 - len(link)))
            (root / 'dossier/over.html').write_text(link + 'x' * (230001 - 50000 - len(link)))
            (root / 'dossier/plain.html').write_text('x' * 229999)
            (root / 'dossier/large.html').write_text('x' * 230001)
            for route in ('dossiers.html', 'dossier/index.html', 'dossier/nested/page.html', 'record/1.html',
                          'briefs/brief.html', 'the-pla-watch/posts/week.html'):
                (root / route).write_text('x' * 120001)
            (root / 'dossier/scripts.html').write_text('<script src="../a.js"></script>')
            (root / 'a.js').write_text('x' * 10001)
            values = verify(root)
            failed = {v['route']: v['html_css_limit'] for v in values['failures']}
            self.assertEqual(failed, {'briefs/brief.html': 120000, 'dossier/index.html': 120000,
                                      'dossier/large.html': 230000, 'dossier/nested/page.html': 120000,
                                      'dossier/over.html': 230000, 'dossier/scripts.html': 230000,
                                      'dossiers.html': 120000, 'record/1.html': 120000,
                                      'the-pla-watch/posts/week.html': 120000})
            limits = {v['route']: (v['html_css_limit'], v['js_limit']) for v in values['routes']}
            self.assertEqual(limits['dossier/within.html'], (230000, 10000))
            self.assertEqual(limits['dossier/plain.html'], (230000, 10000))

    def test_record_476_allowance_covers_only_that_record(self):
        # Owner, DECISION_LOG 2026-11-13 (#1055): temporary 125 KB for record/476.html only.
        for route, cap in (('record/476.html', 125000), ('record/475.html', 120000),
                           ('record/4760.html', 120000), ('record/1476.html', 120000),
                           ('nested/record/476.html', 120000), ('476.html', 120000),
                           ('record/source-476.html', 120000)):
            self.assertEqual(html_css_cap(route), cap, route)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'record').mkdir()
            (root / 'record.css').write_text('x' * 50000)
            link = '<link rel="stylesheet" href="../record.css">'
            (root / 'record/476.html').write_text(link + 'x' * (125000 - 50000 - len(link)))
            (root / 'record/477.html').write_text('x' * 120001)
            values = verify(root)
            self.assertEqual({v['route']: v['html_css_limit'] for v in values['failures']},
                             {'record/477.html': 120000})
            (root / 'record/476.html').write_text(link + 'x' * (125001 - 50000 - len(link)))
            failed = {v['route']: v['html_css_bytes'] for v in verify(root)['failures']}
            self.assertEqual(failed['record/476.html'], 125001)

    def test_korea_allowance_covers_only_the_root_desk_page(self):
        # Owner, DECISION_LOG 2026-11-16 (#1064): temporary 130 KB for korea.html only;
        # raised to 160 KB by the founder on 21 Nov 2026.
        for route, cap in (('korea.html', 160000), ('vietnam.html', 120000),
                           ('korea-translations/1.html', 120000),
                           ('korea-originals/1.html', 120000),
                           ('korea-analysis/1.html', 120000),
                           ('desks/korea.html', 120000), ('record/korea.html', 120000)):
            self.assertEqual(html_css_cap(route), cap, route)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'nested').mkdir()
            (root / 'korea-shell.css').write_text('x' * 40000)
            link = '<link rel="stylesheet" href="korea-shell.css">'
            (root / 'korea.html').write_text(link + 'x' * (160000 - 40000 - len(link)))
            (root / 'nested/korea.html').write_text('x' * 120001)
            values = verify(root)
            self.assertEqual({v['route']: v['html_css_limit'] for v in values['failures']},
                             {'nested/korea.html': 120000})
            (root / 'korea.html').write_text(link + 'x' * (160001 - 40000 - len(link)))
            failed = {v['route']: v['html_css_bytes'] for v in verify(root)['failures']}
            self.assertEqual(failed['korea.html'], 160001)

    def test_indonesia_allowance_covers_only_the_root_desk_page(self):
        # Owner, DECISION_LOG 2026-11-13: temporary 130 KB for indonesia.html only;
        # raised to 160 KB by the founder on 21 Nov 2026.
        for route, cap in (('indonesia.html', 160000), ('philippines.html', 120000),
                           ('vietnam.html', 120000), ('desks/indonesia.html', 120000),
                           ('record/indonesia.html', 120000), ('desks.html', 300000)):
            self.assertEqual(html_css_cap(route), cap, route)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'nested').mkdir()
            (root / 'indonesia-shell.css').write_text('x' * 40000)
            link = '<link rel="stylesheet" href="indonesia-shell.css">'
            (root / 'indonesia.html').write_text(link + 'x' * (160000 - 40000 - len(link)))
            (root / 'philippines.html').write_text('x' * 120001)
            (root / 'nested/indonesia.html').write_text('x' * 120001)
            values = verify(root)
            self.assertEqual({v['route']: v['html_css_limit'] for v in values['failures']},
                             {'philippines.html': 120000, 'nested/indonesia.html': 120000})
            (root / 'indonesia.html').write_text(link + 'x' * (160001 - 40000 - len(link)))
            failed = {v['route']: v['html_css_bytes'] for v in verify(root)['failures']}
            self.assertEqual(failed['indonesia.html'], 160001)
