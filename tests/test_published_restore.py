import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts.download_published_site import image_paths, restore


class PublishedRestoreTests(unittest.TestCase):
    def test_only_owned_relative_artwork_paths_are_downloaded(self):
        manifest = {'tiles': [{'tile': 'images/a.webp', 'wallpaper': 'images/a-background.webp'}]}
        self.assertEqual(len(image_paths(manifest)), 2)
        for path in ('../secret.webp', 'https://example.com/a.webp', '/images/a.webp',
                     'images/../../secret.webp', 'images/a.webp?token=x'):
            bad = copy.deepcopy(manifest)
            bad['tiles'][0]['tile'] = path
            with self.assertRaises(ValueError):
                image_paths(bad)
        with self.assertRaises(ValueError):
            image_paths({**manifest, 'partialSmokeBuild': True})

    def test_restore_validates_images_and_rejects_mixed_releases(self):
        manifest = {'builtAt': 'old', 'tiles': [{'tile': 'images/a.webp', 'wallpaper': 'images/b.webp'}]}
        def get(path):
            return json.dumps(manifest).encode() if path == 'manifest.json' else b'RIFF1234WEBPdata'
        with tempfile.TemporaryDirectory() as tmp, patch('scripts.download_published_site.get', side_effect=get):
            site = Path(tmp)
            restore(site)
            self.assertEqual(json.loads((site / 'manifest.json').read_text()), manifest)
            self.assertEqual(len(list((site / 'images').iterdir())), 2)
        calls = 0
        def changing(path):
            nonlocal calls
            if path != 'manifest.json':
                return b'RIFF1234WEBPdata'
            calls += 1
            return json.dumps({**manifest, 'builtAt': str(calls)}).encode()
        with tempfile.TemporaryDirectory() as tmp, patch('scripts.download_published_site.get', side_effect=changing):
            with self.assertRaisesRegex(ValueError, 'changed during download'):
                restore(Path(tmp))


if __name__ == '__main__':
    unittest.main()
