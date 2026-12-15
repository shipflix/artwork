import copy
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import build, spotlight
from app.client import Client, SourceUnavailable


def movie(i):
    return {'id': i, 'media_type': 'movie', 'title': 'Film ' + str(i),
            'poster_path': '/' + str(i) + '.jpg', 'backdrop_path': '/back-' + str(i) + '.jpg',
            'release_date': '2020-01-01'}


def recipe():
    return {'id': 'saga', 'key': 'spotlight--the-saga', 'title': 'The Saga',
            'category': 'Spotlight', 'style': 'stack', 'recommended': False,
            'sources': [{'tmdbList': {'_0': {'listId': 8687278}}}]}


class SpotlightTests(unittest.TestCase):
    def test_full_snapshot_fetches_every_page_and_rechecks_before_rendering(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Client(token='test', today=dt.date(2026, 12, 15), cache=Path(tmp))
            calls = []
            def api(endpoint, params, refresh=False):
                calls.append((params['page'], refresh))
                page = params['page']
                return {'id': 8687278, 'item_count': 3,
                        'items': [movie(1), movie(2)] if page == 1 else [movie(3)]}
            with patch.object(client, 'api', side_effect=api):
                row = build.prepare(recipe(), client, {'titles': [movie(999)]}, None)
            self.assertEqual([r['id'] for r in row['titles']], [1, 2, 3])
            self.assertEqual(calls, [(1, True), (2, True), (1, True)])
            self.assertEqual(row['spotlightSource']['members'], [['movie', 1], ['movie', 2], ['movie', 3]])
            self.assertEqual(row['spotlightCheck']['status'], 'verified')

    def test_changed_rotation_changes_fingerprint_and_does_not_keep_old_films(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Client(token='test', cache=Path(tmp))
            def read(ids):
                return {'item_count': len(ids), 'items': [movie(i) for i in ids]}
            with patch.object(client, 'api', return_value=read([1, 2, 3])):
                first = build.prepare(recipe(), client, None, None)
            with patch.object(client, 'api', return_value=read([4, 5, 6])):
                second = build.prepare(recipe(), client, None, first)
            self.assertNotEqual(first['spotlightSource']['fingerprint'], second['spotlightSource']['fingerprint'])
            self.assertEqual([t['id'] for t in second['titles']], [4, 5, 6])
            self.assertTrue(second['spotlightCheck']['sourceChanged'])
            with self.assertRaises(SourceUnavailable):
                spotlight.validate_membership(second, first['titles'])

    def test_rotation_during_pagination_or_repeated_page_is_not_published(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Client(token='test', cache=Path(tmp))
            with patch.object(client, 'api', side_effect=[{'item_count': 1, 'items': [movie(1)]},
                                                        {'item_count': 1, 'items': [movie(2)]}]):
                with self.assertRaises(SourceUnavailable):
                    spotlight.snapshot(recipe(), client)
            with patch.object(client, 'api', return_value={'item_count': 2, 'items': [movie(1)]}):
                with self.assertRaisesRegex(SourceUnavailable, 'Incomplete'):
                    spotlight.snapshot(recipe(), client)

    def test_fresh_api_read_bypasses_same_day_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Client(token='test', cache=Path(tmp))
            with patch.object(client, 'download', return_value=b'{"old": true}'):
                # Seed the normal daily JSON cache exactly as Client.api does.
                url = 'https://api.themoviedb.org/3/list/8687278?'
                from app.render import digest
                (client.cache / 'api' / (digest(str(client.today) + '|' + url) + '.json')).write_text('{"old":true}')
                self.assertTrue(client.api('list/8687278')['old'])
            with patch.object(client, 'download', return_value=b'{"new": true}') as download:
                self.assertTrue(client.api('list/8687278', refresh=True)['new'])
                self.assertIsNone(download.call_args.args[1])

    def test_small_or_overlapping_spotlight_uses_only_matching_scene(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Client(token='test', cache=Path(tmp))
            rows = client.released([movie(i) for i in range(1, 7)])
        core = {'key': 'core', 'category': 'Genres', 'style': 'stack', 'titles': rows[:3]}
        saga = {**recipe(), 'titles': rows[:3]}
        other = {**recipe(), 'key': 'spotlight--other', 'titles': rows[3:]}
        chosen = build.assign_stacks([core, saga, other])
        self.assertEqual(saga['style'], 'scene')
        self.assertNotIn(saga['key'], chosen)
        self.assertEqual([t['id'] for t in chosen[other['key']]], [4, 5, 6])
        self.assertEqual({t['id'] for ts in chosen.values() for t in ts}, set(range(1, 7)))

    def test_source_and_render_failures_keep_verified_pair_and_old_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); old = root / 'old'; new = root / 'new'
            (old / 'images').mkdir(parents=True); new.mkdir()
            client = Client(token='test', cache=root / 'cache')
            with patch.object(client, 'api', return_value={'item_count': 3, 'items': [movie(i) for i in (1, 2, 3)]}):
                prior = build.prepare(recipe(), client, None, None)
            prior.update(tileTitles=prior['titles'], tile='images/spotlight--the-saga.webp',
                         wallpaper='images/spotlight--the-saga-background.webp', builtAt='old-date')
            prior.pop('_spotlightPrevious')
            for name, data in [('spotlight--the-saga.webp', b'old-cover'),
                               ('spotlight--the-saga-background.webp', b'old-wall')]:
                (old / 'images' / name).write_bytes(data)
            with patch.object(client, 'api', side_effect=SourceUnavailable('offline')):
                unavailable = build.prepare(recipe(), client, None, prior)
                with self.assertRaises(SourceUnavailable):
                    build.prepare(recipe(), client, None, None)
            retained = build.render_record(unavailable, client, {}, {}, new, old)
            self.assertEqual(retained['spotlightSource'], prior['spotlightSource'])
            self.assertEqual(retained['builtAt'], 'old-date')
            self.assertEqual(retained['spotlightCheck']['status'], 'retained-last-good')
            self.assertEqual((new / prior['tile']).read_bytes(), b'old-cover')
            current = copy.deepcopy(prior)
            current['_spotlightPrevious'] = prior
            current['style'] = 'scene'
            with patch.object(client, 'image', side_effect=SourceUnavailable('bad image')):
                result = build.render_record(current, client, {}, {}, new, old)
            self.assertEqual(result['spotlightSource'], prior['spotlightSource'])
            self.assertEqual((new / prior['wallpaper']).read_bytes(), b'old-wall')
            self.assertEqual(result['spotlightCheck']['reason'], 'render-failed')
            # Retained Spotlight posters are reserved before allocating other covers.
            core = {'key': 'core', 'category': 'Genres', 'style': 'stack',
                    'titles': client.released([movie(i) for i in range(1, 7)])}
            stacks = build.assign_stacks([core, unavailable])
            self.assertEqual([t['id'] for t in stacks['core']], [4, 5, 6])


if __name__ == '__main__':
    unittest.main()
