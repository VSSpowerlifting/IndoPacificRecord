"""Publication-aware Archive projection, adapted from reviewed PR #766.

The renderer supplies its current compact projection and already-public loader
results. This module never reads generated output or enumerates private packs.
"""
from __future__ import annotations

from collections import Counter
from datetime import date
import calendar
import hashlib
import json
import re
from urllib.parse import urlsplit

from scripts.reconcile_db import read_only
from core.mindef_permissions import MINDEF_SOURCE_SLUG, mindef_metadata_label
from core.korea_corpus_bridge import ENGLISH_WITHHELD_NOTE
from core.retired_article_urls import url_sha256, verify_no_active_retired_urls
from core.title_translation import english_title, receipts, processing_note

ORIGIN = 'https://indopacificrecord.org'
SCHEMA = 'ipr-archive-research/1'
FIELDS = ('id', 'title', 'original_title', 'summary', 'text', 'date', 'date_kind', 'desks',
          'source', 'issuer', 'record_type', 'processing', 'ipr_url', 'source_url', 'citation')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True,
                       separators=(',', ':'), allow_nan=False) + '\n').encode('utf-8')


def public_url(value, *, ipr=False):
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 2048 or any(ord(c) < 33 for c in value):
        raise ValueError('unsafe_public_url')
    try:
        u = urlsplit(value)
        safe = (u.scheme in ('https', 'http') and u.hostname and not u.username
                and not u.password and u.port in (None, 80, 443) and '\\' not in value)
    except ValueError:
        safe = False
    if not safe or (ipr and (u.scheme != 'https' or u.netloc != 'indopacificrecord.org')):
        raise ValueError('unsafe_public_url')
    return value


def projection(**values):
    """Never pass arbitrary dictionaries or row serialization across this boundary."""
    if set(values) - set(FIELDS):
        raise ValueError('unknown_public_field')
    result = {key: values.get(key) for key in FIELDS}
    if not isinstance(result['id'], str) or not result['id']:
        raise ValueError('missing_public_identity')
    for key in ('title', 'original_title', 'summary', 'text', 'source', 'issuer', 'processing', 'citation', 'date_kind'):
        if result[key] is not None and not isinstance(result[key], str):
            raise ValueError('invalid_public_text')
    if result['date'] is not None:
        day = result['date']
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day) or date.fromisoformat(day).isoformat() != day:
            raise ValueError('invalid_publication_date')
    if not isinstance(result['desks'], list) or not all(isinstance(s, str) for s in result['desks']):
        raise ValueError('invalid_public_desk')
    result['desks'] = sorted(set(result['desks']))
    public_url(result['ipr_url'], ipr=True)
    public_url(result['source_url'])
    if result['record_type'] in ('official_link', 'independent_link', 'ipr_link'):
        # Title may be copied ONLY by a loader that explicitly permits it. No body,
        # summary, model draft or private capture fields can cross this boundary.
        if result['summary'] is not None or result['text'] is not None:
            raise ValueError('official_link_text_prohibited'
                             if result['record_type'] == 'official_link'
                             else 'link_reference_text_prohibited')
    return result


def as_held_citation(work, ident, collected_at, analyzed_at):
    """How a reader cites the record as IPR holds it.

    Only this record's own stored dates. A sitewide date or count here would
    rewrite every Record page whenever any record changed.
    """
    dates = [label + str(value)[:10] for label, value in
             (('collected ', collected_at), ('analyzed ', analyzed_at)) if value]
    return ', '.join(['As held. %s, Record %d' % (work, ident), *dates]) + '.'


def archive_projection(index, con, cite_record, processing_notes, excluded,
                       english_withheld=None):
    """Intersection of existing public metadata, exact current rows and tombstones.

    Original URLs are used ONLY for retirement checks, never serialized. The
    existing bulk-index contract explicitly excludes bodies, summaries and URLs.
    """
    if index.get('fields') != ['id', 'date', 'source', 'state', 'title_en', 'title_orig']:
        raise ValueError('unknown_public_archive_projection')
    if len(index.get('records', [])) != index['snapshot']['records']:
        raise ValueError('public_archive_count_drift')
    retired = con.execute('SELECT original_article_id, url_sha256 FROM retired_article_urls').fetchall()
    retired_ids, retired_urls = {r[0] for r in retired}, {r[1] for r in retired}
    # Explicit metadata select; never SELECT *, source bodies or model summaries.
    current = {r[0]: r for r in con.execute(
        'SELECT a.id, a.url, a.published_date, a.title_english, a.title_original, '
        's.slug, a.scraped_at, a.analyzed_at '
        'FROM articles a JOIN sources s ON s.id=a.source_id')}
    # A Record shown only for its released original publishes no English:
    # its stored machine title is withheld here exactly as on the Record, and
    # its honest English status ({article id: label}) replaces the note.
    english_withheld = dict(english_withheld or {})
    for ident in english_withheld:
        if ident in current:
            row = current[ident]
            current[ident] = (*row[:3], None, *row[4:])
    title_receipts = receipts(con, metadata=True)
    source_columns = {r[1] for r in con.execute('PRAGMA table_info(sources)')}
    languages = ({r[0]: (r[1], r[2]) for r in con.execute(
        'SELECT slug, desk_id, language_tag FROM sources')}
        if {'desk_id', 'language_tag'} <= source_columns else {})
    seen = set()
    for row in index['records']:
        if not isinstance(row, list) or len(row) != 6 or type(row[0]) is not int:
            raise ValueError('invalid_public_archive_row')
        ident, day, source_pos, state_pos, english, original = row
        if type(source_pos) is not int or type(state_pos) is not int or not (0 <= source_pos < len(index['sources'])) or not (0 <= state_pos < len(index['states'])):
            raise ValueError('invalid_public_archive_facet')
        if ident in seen:
            raise ValueError('duplicate_public_archive_identity')
        seen.add(ident)
        if ident in retired_ids or (ident in current and url_sha256(current[ident][1]) in retired_urls):
            excluded['retired_candidate'] += 1
            continue
        if ident not in current:
            excluded['stale_public_projection'] += 1
            continue
        source, state = index['sources'][source_pos], index['states'][state_pos]
        stored = current[ident]
        desk_id, language = languages.get(stored[5], (None, None))
        title_record = dict(title_original=stored[4], title_english=stored[3],
            desk_id=desk_id, language_tag=language, state=state['code'])
        title_record.update(title_receipts.get(ident, {}))
        mindef = stored[5] == MINDEF_SOURCE_SLUG
        # MINDEF's stored headline is withheld; the public row carries IPR's
        # neutral label instead, so that label (not NULL) is the expected value.
        expected = ((stored[2], '', mindef_metadata_label(ident), stored[5]) if mindef else
                    (stored[2], english_title(title_record) or '', stored[4] or '', stored[5]))
        if (day, english or '', original or '', source['code']) != expected:
            excluded['changed_public_projection'] += 1
            continue
        desk = source.get('desk') or {}
        institution_pos = source.get('institution')
        issuer = (index['institutions'][institution_pos]['label'] if institution_pos is not None else None)
        ipr = ORIGIN + '/record/%d.html' % ident
        # Reuse only the helper's As-held block; its source-text block is NOT a
        # permitted bulk export. Sparse records retain a precise record locator.
        analyzed_at = stored[7] if state['code'] == 'analyzed' else None
        citation = as_held_citation('Indo-Pacific Record', ident, stored[6], analyzed_at)
        title = english or original or None
        if mindef:
            # A label is not a publisher headline: no quoted original title, no
            # title-derived citation. The sparse record locator below is used.
            title, original = original, None
        if original and day and issuer and source.get('label'):
            citation = cite_record({'id': ident, 'institution': issuer,
                'title_original': original, 'source_name': source['label'],
                'published_date': day, 'url': stored[1], 'state': state['code'],
                'scraped_at': stored[6], 'analyzed_at': analyzed_at},
                'Indo-Pacific Record')['as_held']
        yield projection(id='record:%d' % ident, title=title,
            original_title=original or None, date=day or None, date_kind=('document issue date' if source['code']=='vn_vpcp_official_documents_vi' else 'source-stated publication'),
            desks=[desk['code']] if desk.get('code') else [], source=source['label'], issuer=issuer,
            record_type='archive_record', processing=(
                'Historical processing status: ' + state['label'] + ". This record's title, text, translation and "
                'summary are not published.' if mindef else
                english_withheld[ident] + ' · ' + ENGLISH_WITHHELD_NOTE
                if ident in english_withheld else
                state['label'] + ' · ' + processing_note(title_record, processing_notes)),
            ipr_url=ipr, citation=citation + ' ' + ipr)
    excluded['active_not_in_public_projection'] += len(set(current) - seen)


def official(rows, desk, source, issuer):
    for r in rows:
        url = public_url(r['source_url'])
        title = r.get('title_original')
        neutral = r.get('neutral_label')
        ident = str(r.get('source_identity') or r.get('id') or digest(url.encode()))
        display = title or neutral  # No invented substitute publisher headline.
        hold = r.get('editorial_hold') or ''
        record_issuer = issuer or r.get('issuer_label') or r.get('source_name')
        citation = '. '.join(s for s in [record_issuer, ('“%s”' % title) if title else neutral,
                              r.get('published_date'), url, hold] if s) + '.'
        yield projection(id='official:' + ident, title=display, original_title=title,
            date=r.get('published_date'), date_kind=r.get('date_kind') or 'source-stated publication',
            desks=[desk], source=r.get('source_name') or source, issuer=record_issuer,
            record_type='official_link', processing=r.get('processing_note') or ('Official-link metadata only; this reference includes no source text or independent verification' + ('. ' + hold if hold else '')),
            source_url=url, citation=citation)


def deduplicate(records, retired_ids=(), retired_urls=(), excluded=None):
    """Exact canonical artifact identity only. No fuzzy title/URL/event matching."""
    excluded = excluded if excluded is not None else Counter()
    by_key, by_id = {}, {}
    for record in records:
        r = projection(**record)
        url = r['ipr_url']
        match = re.search(r'/(?:record|article)/(\d+)\.html$', url or '')
        if ((match and int(match.group(1)) in retired_ids) or
                (r['source_url'] and url_sha256(r['source_url']) in retired_urls)):
            excluded['retired_candidate'] += 1
            continue
        key = url or r['source_url']
        if not key:
            raise ValueError('missing_canonical_identity')
        if key in by_key:
            prior = by_key[key]
            if prior != r:
                # Different approved registers can name the same outbound
                # document. Earliest loader is production's explicit priority;
                # do not combine text/claims from duplicate manifestations.
                if prior['record_type'] != 'official_link' or r['record_type'] != 'official_link':
                    raise ValueError('conflicting_canonical_artifact')
            excluded['duplicate_canonical_identity'] += 1
            continue
        if r['id'] in by_id:
            raise ValueError('conflicting_stable_identity')
        by_key[key], by_id[r['id']] = r, key
    return sorted(by_key.values(), key=lambda r: r['id'])



def published_artifacts(originals, english_publications):
    """Only public-register results supplied by the renderer, never review packs."""
    for r in originals:
        ipr = ORIGIN + '/' + r['route']
        # IPR's own description, the heading of the original's page; without
        # a title the Archive would head the entry with its internal id.
        yield projection(id='original:' + r['source_identity'],
            title='Korean MND official release ' + r['news_id'],
            text=r['text_original'], date=r['publisher_posted_date'], date_kind='source-stated publication',
            desks=['korea'], source=r['publisher_label'], issuer=r['issuer_label'],
            record_type='preserved_original', processing='Published original source text; source statements are not independently verified',
            ipr_url=ipr, source_url=r['official_url'],
            citation='%s. Original source text, %s. %s. %s' % (r['issuer_label'], r['publisher_posted_date'], ipr, r['official_url']))
    for release, review, original in english_publications:
        number = original['news_id']
        for kind, route, title, summary, text in (
            ('reviewed_translation', 'korea-translations/',
             'English translation — Korean MND release ' + number, None,
             '\n\n'.join(p['text_en'] for p in review['translations'])),
            ('reviewed_analysis', 'korea-analysis/', review['analysis']['heading_en'],
             review['analysis']['thesis_en'], '\n\n'.join(
                 c['heading_en'] + '\n' + c['analysis_en'] for c in review['analysis']['claims'])
                 + '\n\n' + review['analysis']['limitations_en'])):
            ipr = ORIGIN + '/' + route + number + '.html'
            issued = release['released_at_utc'][:10]
            yield projection(id=kind + ':' + original['source_identity'],
                title=title, summary=summary, text=text, date=issued, date_kind='IPR publication',
                desks=['korea'], source='Indo-Pacific Record', issuer=original['issuer_label'],
                record_type=kind, processing='Machine-assisted; reviewed by an editor. Source statements are not independent verification.',
                ipr_url=ipr, source_url=original['official_url'],
                citation='“%s.” Indo-Pacific Record, %s. Machine-assisted, editor-reviewed. Source published %s. %s' % (
                    title, issued, original['publisher_posted_date'], ipr))


def analysis_records(collection, catalog, historical, *, brief_publication_dates,
                     edition_citation, state_labels, state_order, language_label,
                     brief_topics=None):
    from core.brief_collection import brief_view, brief_citation
    from core.edition_identity import resolve_identity
    catalog = {ORIGIN + '/' + r['ipr_page']: r for r in catalog}
    for row in collection.rows:
        e = row['entry']
        ipr = e['url'] if e['url'].startswith('https://') else ORIGIN + '/' + e['url']
        if row['kind'] == 'brief':
            view = brief_view(e['slug'], collection.sidecars[e['slug']],
                desk_names={}, state_labels=state_labels, state_order=state_order,
                language_label=language_label)
            citation = brief_citation(view, origin=ORIGIN)
            # Topic navigation for the analysis only. The edition's evidence
            # desks and its independently cited Records stay exactly as issued.
            desks = e['desks'] + (brief_topics or {}).get(e['slug'], [])
        else:
            citation = edition_citation(e)
            desks = ['china']
        stored = historical.get(e['slug'], {}) if row['kind'] == 'issue' else {}
        author = e.get('author_name') or (resolve_identity(stored)['author_name'] if stored else None)
        publication = catalog.pop(ipr, None)
        issued = publication['published_on'] if publication else stored.get('published_date')
        if row['kind'] == 'brief':
            issued = brief_publication_dates.get(e['slug'], issued)
        # An issue with no recorded publication date keeps the week ending
        # date its own edition data states, and says that is what it is.
        week = None if issued else stored.get('week_ending')
        yield projection(id='analysis:' + e['slug'], title=e['title'] or None,
            summary=e['dek'] or None, date=issued or week,
            date_kind='IPR publication' if issued else 'Week ending date; publication date unrecorded' if week
            else 'Publication date unrecorded; week ending ' + e['date'],
            desks=desks, source=e.get('series_name'), issuer=author,
            record_type='human_analysis', processing='Human-controlled analytical collection',
            ipr_url=ipr, citation=citation)
    for ipr, r in catalog.items():
        yield projection(id='analysis:' + r['ipr_page'], title=r['ipr_title'],
            date=r['published_on'], date_kind='IPR publication', desks=[r['desk']],
            source='Indo-Pacific Record Briefs', record_type='human_analysis',
            processing='Human-controlled analytical collection', ipr_url=ipr,
            citation='“%s.” Indo-Pacific Record, %s. %s' % (r['ipr_title'], r['published_on'], ipr))


def with_cited(records, cited):
    """Brief-cited Records replace a desk register's unpaged link to the same URL.

    The register's desks carry over; its title and wording do not. One
    outbound document then has one Record, wherever it was found.
    """
    from core.cited_source_records import url_key
    cited = [dict(r) for r in cited]
    by_url = {url_key(r['source_url']): r for r in cited}
    kept = []
    for r in records:
        match = by_url.get(url_key(r['source_url'])) if r.get('source_url') else None
        if match is not None and r['record_type'] == 'official_link' and not r.get('ipr_url'):
            match['desks'] = sorted(set(match['desks']) | set(r['desks']))
            continue
        kept.append(r)
    return kept + cited


def fold_into_records(records, korea_records):
    """One Korean release with a Record is ONE archive entry: record:<id>.

    ``korea_records`` maps a source identity to its Record's article id. The
    parallel ``original:<identity>`` exhibit entry and any ``official:``
    link entry for that identity are dropped; the Record links to both. No
    text or source URL moves into the record entry (bulk-text rule).
    """
    if not korea_records:
        return list(records)
    folded = {'original:' + i for i in korea_records} | {
        'official:' + i for i in korea_records}
    return [r for r in records if r['id'] not in folded]


def with_daily_records(records, daily_records, holds):
    """Link an existing register entry to the same publisher's Daily Record.

    Register titles and citations remain scoped to the already published
    Archive entry. They are never copied into the Daily Record or its DB.
    """
    pages = list(daily_records)
    by_reference = {(tuple(r['desks']), r['source_url'], r['date']): r for r in pages}
    labels = {'Kemhan': 'Kemhan', 'USCC press releases': 'USCC'}
    matched = set()
    for r in records:
        # The ministry's Berita register and its Daily Records are one source.
        if r['source'] == 'Kemhan Berita':
            r = dict(r, source='Kemhan')
        page = by_reference.get((tuple(r['desks']), r['source_url'], r['date']))
        if (page is None or r['record_type'] != 'official_link' or r['ipr_url']
                or r['id'] in holds or labels.get(r['source']) != page['source']):
            yield r
            continue
        matched.add(page['id'])
        if page['record_type'] == 'official_link':
            yield dict(r, ipr_url=page['ipr_url'])
        else:
            yield dict(page, id=r['id'], title=r['title'] or page['title'],
                       original_title=r['original_title'] or page['original_title'])
    yield from (r for r in pages if r['id'] not in matched)


def build_index(db_path, compact, *, cite_record, processing_notes,
                official_groups=(), originals=(), english_publications=(), analyses=(),
                machine_records=(), cited=(), title_kinds=None, korea_records=None,
                english_withheld=None, addresses=None):
    """One build's selected DB + current public projection/loaders, fail closed.

    `title_kinds` maps a corpus record id to generate_preview.title_kind(), so
    the Records page marks a row's English exactly as every other list does.

    Source URLs are read for retirement checks on archive rows and never enter
    their exported records. `addresses` adds the official address to the display
    fields only. Counts and digests describe public data only.
    """
    excluded = Counter()
    with read_only(str(db_path)) as con:
        count = verify_no_active_retired_urls(con)
        tombstones = con.execute('SELECT original_article_id,url_sha256 FROM retired_article_urls').fetchall()
        records = list(archive_projection(compact, con, cite_record, processing_notes, excluded,
                                          english_withheld))
    holds = {}
    for rows, desk, source, issuer in official_groups:
        rows = list(rows)
        group = list(official(rows, desk, source, issuer))
        records.extend(group)
        for raw, record in zip(rows, group):
            if raw.get('editorial_hold'):
                holds.setdefault(record['id'], raw['editorial_hold'])
    records.extend(published_artifacts(originals, english_publications))
    # Fold only where the record:<id> entry actually exists; a Record the
    # archive projection excluded keeps its exhibit entry rather than vanish.
    present = {r['id'] for r in records}
    records = fold_into_records(records, {
        ident: aid for ident, aid in (korea_records or {}).items()
        if 'record:%d' % aid in present})
    records.extend(analyses)
    records = with_cited(with_daily_records(records, machine_records, holds), cited)
    records = deduplicate(records, {r[0] for r in tombstones}, {r[1] for r in tombstones}, excluded)
    # Per-type rules also bind any future caller of the public projection API.
    for r in records:
        if r['record_type'] == 'archive_record' and any(r[k] is not None for k in ('summary', 'text', 'source_url')):
            raise ValueError('archive_bulk_text_prohibited')
    return {'schema': SCHEMA, 'snapshot': compact['snapshot'],
            'archive_sha256': digest(encoded(compact)), 'digest': digest(encoded(records)),
            'records': records, 'holds': {r['id']: holds[r['id']] for r in records if r['id'] in holds}, 'display': display_records(compact, records, title_kinds, addresses),
            'days': {day: [int(day[8:10]), calendar.month_name[int(day[5:7])] + ' ' + day[:4],
                           calendar.day_name[date.fromisoformat(day).weekday()]]
                     for day in sorted({r['date'] for r in records if r['date']})}, 'retirement_ledger_entries': count,
            'excluded': dict(sorted(excluded.items()))}


def display_records(compact, records, title_kinds=None, addresses=None):
    """Reader labels and closed facets from the same six-field public projection.

    Kept outside the export records. This avoids a second set of browser-side
    metadata joins and keeps stored state/language codes out of reading labels.
    `addresses` maps a record id to the official address its page already shows,
    so a reader holding a publisher's link can find the record. It stays out of
    the exported record, which carries no address.
    """
    by_id = {r['id']: r for r in records}
    result = {}
    for position, row in enumerate(compact['records']):
        ident, day, source_pos, state_pos, english, original = row
        r = by_id.get('record:' + str(ident))
        if r is None:
            continue
        source = compact['sources'][source_pos]
        state = compact['states'][state_pos]
        institution = source.get('institution')
        who = compact['institutions'][institution] if institution is not None else {}
        language = source.get('language')
        lang = compact['languages'][language] if language is not None else {}
        desk = source.get('desk') or {}
        result[r['id']] = dict(
            english=bool(english), source=source['code'], institution=who.get('code'), language=lang.get('code'), status=state['code'],
            focus=ident in compact['focus_ids'], trail=ident in compact['trail_ids'], order=position,
            who=who.get('label') or source['label'],
            via=' · '.join(v for v in (source['label'] if who else '', lang.get('label')) if v),
            desk_name=desk.get('label'), desk_route=desk.get('route'), lang=lang.get('code'), title_lang=lang.get('code') if not english else None,
            analyzed=state['label'] if state['code'] == 'analyzed' else None,
            state=state['label'] if state['code'] != 'analyzed' else None,
            state_class='state state--' + state['code'],
            trail_label='In an analysis source trail' if ident in compact['trail_ids'] else None)
        if (addresses or {}).get(ident):
            result[r['id']]['url'] = addresses[ident]
        # The Records page states once, above the list, that English titles
        # are machine translations; only rows whose English is something
        # else carry a mark. The kind comes from generate_preview.title_kind(),
        # the rule every other list uses; without it, the stored language
        # alone decides, and no Vietnam row is called a headline unverified.
        kind = (title_kinds or {}).get(ident)
        if kind is None and english and lang.get('code') == 'en' and source['code'] != 'sg_mindef_releases':
            kind = 'published_english'
        # Separate keys because the two marks are styled apart, as
        # `_records.html` renders them: a title the institution published in
        # English is not machine output (`title-mark`), a headline is.
        if kind == 'published_english':
            result[r['id']]['title_published'] = 'Title published in English'
        elif kind == 'machine_headline':
            result[r['id']]['title_note'] = 'Machine-written headline, not a translation'
    return result


def dossier_records(dossiers):
    """Approved bibliographic metadata only; no cited originals or export expansion."""
    for d in dossiers:
        if d['is_review'] or d['editorial_status'] != 'approved':
            continue
        yield projection(id='dossier:' + d['slug'], title=d['title'], summary=d['dek'],
            date=d['updated_on'], date_kind='IPR editorial update',
            desks=d['scope']['jurisdictions'], source='Indo-Pacific Record',
            issuer='Indo-Pacific Record', record_type='living_dossier',
            processing='Editorial dossier; machine-assisted preparation, human-approved version',
            ipr_url=ORIGIN + '/' + d['route'], citation=d['citation'])
