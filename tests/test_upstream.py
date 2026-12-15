import copy
import datetime as dt
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from app.client import Client
from app.upstream import source, import_additions
from app.site import write_site

ROOT = Path(__file__).resolve().parents[1]


class UpstreamUpdateTests(unittest.TestCase):
    def test_horror_intersections_survive_native_import_and_artwork_queries(self):
        for raw, ids in [('27,878', [27, 878]), ('27,35', [27, 35])]:
            native = source({'provider': 'tmdb', 'tmdbSourceType': 'DISCOVER', 'mediaType': 'MOVIE',
                             'title': 'Popular Movies', 'filters': {'withGenres': raw}})
            value = native['tmdbDiscover']['_0']
            self.assertEqual(value['genres'], ids)
            self.assertIs(value['genresMatchAny'], False)
            with tempfile.TemporaryDirectory() as tmp:
                client = Client(token='test', cache=Path(tmp))
                with patch.object(client, 'api', return_value={'results': []}) as api:
                    client.discover(value)
                self.assertEqual(api.call_args.args[1]['with_genres'], raw)
        native = source({'provider': 'tmdb', 'tmdbSourceType': 'DISCOVER',
                         'filters': {'withGenres': '35|10751', 'withKeywords': '10|20'}})
        value = native['tmdbDiscover']['_0']
        self.assertTrue(value['genresMatchAny'])
        self.assertFalse(value['keywordsMatchAll'])

    def test_list_sorts_are_native_strand_values(self):
        for raw, expected in [('original', 'original'), ('vote_average.desc', 'rating'),
                               ('primary_release_date.desc', 'release_date')]:
            converted = source({'provider': 'tmdb', 'tmdbSourceType': 'LIST', 'mediaType': 'MOVIE',
                                'title': 'Movies', 'tmdbId': 8724101, 'sortBy': raw})
            self.assertEqual(converted['tmdbList']['_0']['sortBy'], expected)
        with self.assertRaises(ValueError):
            source({'provider': 'personal-server', 'tmdbSourceType': 'LIST'})

    def test_repeat_import_preserves_original_ids_urls_curation_and_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'data').mkdir()
            original = {'id': 'custom', 'key': 'seasonal--christmas', 'category': 'Seasonal',
                        'title': 'Christmas', 'artworkStackMovieIds': [632856, 10719, 771],
                        'native': {'id': 'custom', 'title': 'Christmas'}, 'recommended': False}
            (root / 'data/catalog.json').write_text(json.dumps({'categories': ['Seasonal'], 'folders': [original]}))
            shelf = {'id': 'original-shelf', 'title': 'Seasonal',
                     'source': {'group': {'_0': {'contentSources': [original['native']]}}}}
            (root / 'data/strand-template.json').write_text(json.dumps([shelf]))
            additions = [{'category': 'Seasonal', 'title': 'Thanksgiving', 'id': 'upstream-thanksgiving',
                          'sources': [{'provider': 'tmdb', 'tmdbSourceType': 'DISCOVER',
                                       'filters': {'withKeywords': '4543'}}]}]
            first = import_additions(root, additions, '2026-12-12')
            catalog = json.loads((root / 'data/catalog.json').read_text())
            template = json.loads((root / 'data/strand-template.json').read_text())
            self.assertEqual(catalog['folders'][0], original)
            self.assertEqual(template[0]['id'], 'original-shelf')
            self.assertEqual(template[0]['source']['group']['_0']['contentSources'][0], original['native'])
            second = import_additions(root, additions, '2026-12-12')
            self.assertEqual(len(first['addedFolderKeys']), 1)
            self.assertEqual(second['addedFolderKeys'], [])
            self.assertEqual(json.loads((root / 'data/catalog.json').read_text()), catalog)

    def test_full_update_exports_all_141_as_optional_wide_source_rows(self):
        catalog = json.loads((ROOT / 'data/catalog.json').read_text())['folders']
        receipt = json.loads((ROOT / 'data/catalogue-update.json').read_text())
        keys = set(receipt['addedFolderKeys'])
        added = [r for r in catalog if r['key'] in keys]
        self.assertEqual(len(added), 141)
        self.assertEqual(Counter(r['category'] for r in added), {
            'Themes & Subgenres': 25, 'Seasonal': 7, 'Settings & Worlds': 17,
            'Cinematographers': 24, 'Film Composers': 26, 'Screenwriters': 22, 'Horror Vault': 20})
        for r in added:
            self.assertFalse(r['recommended'])
            self.assertTrue(r['native']['showsSourceRows'])
            self.assertEqual(r['native']['tileShape'], 'wide')
            self.assertEqual(r['native']['sources'], r['sources'])
            self.assertEqual(r['style'], 'person' if r['category'] in {
                'Cinematographers', 'Film Composers', 'Screenwriters'} else 'stack')
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            write_site(site, catalog, {'tiles': []}, 'https://shipflix.github.io/artwork', catalog)
            public = json.loads((site / 'catalogue.json').read_text())
            self.assertEqual({r['key'] for r in public if r['isNew']}, keys | set(receipt.get('restoredFolderKeys', [])))
            full = json.loads((site / 'downloads/complete.json').read_text())
            recommended = json.loads((site / 'downloads/recommended.json').read_text())
            self.assertEqual(len(full), 25)
            self.assertEqual(sum(len(s['source']['group']['_0']['contentSources']) for s in full), 928)
            self.assertEqual(sum(len(s['source']['group']['_0']['contentSources']) for s in recommended), 163)
            for name in ('themes-subgenres', 'settings-worlds', 'cinematographers',
                         'film-composers', 'screenwriters', 'horror-vault'):
                self.assertTrue((site / 'downloads' / (name + '.json')).is_file())


if __name__ == '__main__':
    unittest.main()
