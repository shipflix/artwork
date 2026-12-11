"""Convert audited public Kaptain additions to Strand sources; never reset existing rows."""
import copy
import datetime as dt
import json
import re
import uuid
from pathlib import Path

NAMESPACE = uuid.UUID('dadc864f-41dc-45b6-9edf-2440db73221c')
PEOPLE = {'Cinematographers', 'Film Composers', 'Screenwriters'}
FILTERS = {
    'genres': ('withGenres', 'with_genres'),
    'excludeGenres': ('withoutGenres', 'without_genres'),
    'keywords': ('withKeywords', 'with_keywords'),
    'excludeKeywords': ('withoutKeywords', 'without_keywords'),
    'originalLanguage': ('withOriginalLanguage', 'with_original_language'),
    'voteCountGte': ('voteCountGte', 'vote_count.gte'),
    'voteAverageGte': ('voteAverageGte', 'vote_average.gte'),
    'releaseDateGte': ('releaseDateGte',),
    'releaseDateLte': ('releaseDateLte',),
}
ARRAYS = {'genres', 'excludeGenres', 'keywords', 'excludeKeywords'}


def slug(value):
    return re.sub('[^a-z0-9]+', '-', value.lower()).strip('-')


def identity(value):
    return str(uuid.uuid5(NAMESPACE, value)).upper()


def source(value):
    if value.get('provider') != 'tmdb':
        raise ValueError('Only audited public TMDB sources may be imported')
    name = value.get('title') or value.get('name') or 'Titles'
    media = 'tv' if value.get('mediaType') in ('TV', 'SERIES', 'SHOW') else 'movie'
    if value['tmdbSourceType'] == 'LIST':
        sorts = {'original': 'original', 'vote_average.desc': 'rating',
                 'primary_release_date.desc': 'release_date', 'release_date.desc': 'release_date'}
        return {'tmdbList': {'_0': {
            'itemCount': 0, 'listId': int(value['tmdbId']), 'listName': name,
            'mediaType': media, 'sortBy': sorts[value.get('sortBy', 'original')],
        }}}
    if value['tmdbSourceType'] != 'DISCOVER':
        raise ValueError('Unsupported TMDB source type')
    filters = value.get('filters', {})
    known = {alias for aliases in FILTERS.values() for alias in aliases}
    if set(filters) - known:
        raise ValueError('Unmapped discovery filters: ' + str(set(filters) - known))
    result = {'mediaType': media, 'name': name, 'sortBy': value.get('sortBy') or 'popularity.desc'}
    for field, aliases in FILTERS.items():
        raw = next((filters[key] for key in aliases if filters.get(key) not in (None, '', [])), None)
        if raw is None:
            continue
        if field in ARRAYS:
            if isinstance(raw, list):
                result[field] = list(dict.fromkeys(int(i) for i in raw))
            else:
                result[field] = list(dict.fromkeys(int(i) for i in re.split(r'[,| ]+', str(raw)) if i))
            # Native Strand explicitly distinguishes AND genres and OR keywords.
            if field == 'genres':
                result['genresMatchAny'] = '|' in str(raw)
            if field == 'keywords':
                result['keywordsMatchAll'] = ',' in str(raw) and '|' not in str(raw)
        elif field == 'voteCountGte':
            result[field] = int(raw)
        elif field == 'voteAverageGte':
            result[field] = float(raw)
        else:
            result[field] = raw
    return {'tmdbDiscover': {'_0': result}}


def import_additions(root, additions, snapshot_date):
    root = Path(root)
    catalog_path = root / 'data/catalog.json'
    template_path = root / 'data/strand-template.json'
    catalog = json.loads(catalog_path.read_text())
    template = json.loads(template_path.read_text())
    existing = {r['key']: copy.deepcopy(r) for r in catalog['folders']}
    existing_shelves = {s['title']: s for s in template}
    added = []
    for row in additions:
        category, title = row['category'], row['title']
        key = slug(category) + '--' + slug(title)
        if key in existing:
            continue
        sources = [source(s) for s in row['sources']]
        if not sources:
            raise ValueError('A folder must have public browsing sources: ' + title)
        folder = {
            'id': identity(key), 'title': title, 'sources': sources,
            'coverImageURL': '__BASE_URL__/images/' + key + '.webp',
            'backgroundImageURL': '__BASE_URL__/images/' + key + '-background.webp',
            'hideTitle': True, 'showsSourceRows': True, 'tileShape': 'wide',
        }
        record = {
            'id': folder['id'], 'key': key, 'category': category, 'title': title,
            'style': 'person' if category in PEOPLE else 'stack',
            'sources': sources, 'native': copy.deepcopy(folder),
            'originalLogoURL': '', 'originalCoverURL': '', 'originalBackgroundURL': '',
            'recommended': False, 'upstreamFolderId': row['id'],
        }
        if category not in existing_shelves:
            shelf = {'id': identity('shelf:' + category), 'title': category,
                     'isEnabled': True, 'sortOrder': len(template), 'style': 'collections_row',
                     'source': {'group': {'_0': {'title': category, 'contentSources': [],
                                               'coverFillsHero': True, 'hideTitle': True,
                                               'tileShape': 'wide'}}}}
            template.append(shelf)
            existing_shelves[category] = shelf
            catalog['categories'].append(category)
        existing_shelves[category]['source']['group']['_0']['contentSources'].append(folder)
        catalog['folders'].append(record)
        added.append(key)
    # Every original record, ID, URL, source and curation decision survives intact.
    after = {r['key']: r for r in catalog['folders']}
    assert all(after[key] == value for key, value in existing.items())
    assert len(after) == len(catalog['folders'])
    assert len({r['id'] for r in catalog['folders']}) == len(after)
    for path, value in ((catalog_path, catalog), (template_path, template)):
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    receipt = {'snapshotDate': snapshot_date, 'source': 'https://kaptain.stream/',
               'addedFolderKeys': added, 'preservedExistingFolders': len(existing)}
    receipt_path = root / 'data/catalogue-update.json'
    if added or not receipt_path.exists():
        receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n')
    return receipt
