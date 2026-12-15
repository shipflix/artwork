"""Verified snapshots of Kaptain's eight rotating public Spotlight lists."""
import copy
import datetime as dt
import hashlib
import json
import shutil

from .client import SourceUnavailable


def timestamp():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def member(item):
    return (item.get('media_type') or ('tv' if item.get('first_air_date') else 'movie'), item['id'])


def signature(data):
    fields = ('id', 'media_type', 'poster_path', 'backdrop_path', 'release_date', 'first_air_date', 'adult')
    return {'count': data['item_count'], 'items': [{k: r.get(k) for k in fields} for r in data['items']]}


def snapshot(recipe, client):
    sources = recipe['sources']
    if len(sources) != 1 or set(sources[0]) != {'tmdbList'}:
        raise SourceUnavailable('Spotlight requires one public TMDB list')
    list_id = int(sources[0]['tmdbList']['_0']['listId'])
    if list_id not in range(8687275, 8687283):
        raise SourceUnavailable('Unexpected Spotlight list identity')

    def page(number):
        data = client.api('list/' + str(list_id), {'language': 'en-US', 'page': number}, refresh=True)
        if str(data.get('id', list_id)) != str(list_id) or not isinstance(data.get('items'), list):
            raise SourceUnavailable('Invalid Spotlight response')
        if not isinstance(data.get('item_count'), int) or not 0 < data['item_count'] <= 5000:
            raise SourceUnavailable('Spotlight is empty or has an invalid item count')
        return data

    first = page(1)
    expected = first['item_count']
    items, seen = [], set()
    current = first
    for number in range(1, 101):
        if number > 1:
            current = page(number)
        if current['item_count'] != expected:
            raise SourceUnavailable('Spotlight changed during its source check')
        added = 0
        for item in current['items']:
            key = member(item)
            if key not in seen:
                items.append(item)
                seen.add(key)
                added += 1
        if len(items) >= expected:
            break
        if not added:
            raise SourceUnavailable('Incomplete Spotlight list; repeated or missing page')
    if len(items) != expected or signature(page(1)) != signature(first):
        raise SourceUnavailable('Spotlight changed during its source check')
    titles = client.released(items)
    if not titles:
        raise SourceUnavailable('Spotlight has no released titles with usable posters')
    payload = {'listId': list_id, 'items': signature({'item_count': expected, 'items': items}),
               'eligible': [(r['type'], r['id'], r['poster_path']) for r in titles]}
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return titles, {'listId': list_id, 'itemCount': expected,
                    'members': [list(member(item)) for item in items],
                    'fingerprint': fingerprint, 'checkedAt': timestamp()}


def prepare(recipe, client, previous):
    result = copy.deepcopy(recipe)
    result['notes'] = []
    result['_spotlightPrevious'] = previous
    try:
        titles, source = snapshot(recipe, client)
        result.update(titles=titles, spotlightSource=source,
                      spotlightCheck={'status': 'verified', 'checkedAt': source['checkedAt'],
                                      'sourceChanged': source['fingerprint'] != (previous or {}).get('spotlightSource', {}).get('fingerprint')})
    except SourceUnavailable:
        if not previous or not previous.get('spotlightSource', {}).get('fingerprint'):
            raise
        result.update(titles=previous['titles'], _retainSpotlight=True)
    return result


def validate_membership(record, tile_titles):
    members = {tuple(value) for value in record['spotlightSource']['members']}
    if not record['titles'] or not all((r['type'], r['id']) in members for r in record['titles'] + tile_titles):
        raise SourceUnavailable('Spotlight artwork contains a title outside its verified source')


def retain(record, site, previous_site, reason):
    previous = record.get('_spotlightPrevious')
    if not previous or not previous.get('spotlightSource', {}).get('fingerprint'):
        raise SourceUnavailable('No verified last-good Spotlight artwork is available')
    names = [record['key'] + suffix + '.webp' for suffix in ('', '-background')]
    if not all((previous_site / 'images' / name).is_file() for name in names):
        raise SourceUnavailable('The last-good Spotlight image pair is incomplete')
    (site / 'images').mkdir(exist_ok=True)
    for name in names:
        shutil.copy2(previous_site / 'images' / name, site / 'images' / name)
    result = copy.deepcopy(previous)
    result['spotlightCheck'] = {'status': 'retained-last-good', 'reason': reason, 'checkedAt': timestamp()}
    result['notes'] = ['Spotlight check or rendering failed; the verified last-good artwork pair was retained.']
    return result


def status(tiles):
    rows = [r for r in tiles if r['category'] == 'Spotlight']
    return {'checkedDaily': True, 'slots': len(rows),
            'verified': sum(r.get('spotlightCheck', {}).get('status') == 'verified' for r in rows),
            'retainedLastGood': sum(r.get('spotlightCheck', {}).get('status') == 'retained-last-good' for r in rows),
            'checks': {r['key']: r.get('spotlightCheck', {'status': 'not-yet-checked'}) for r in rows}}
