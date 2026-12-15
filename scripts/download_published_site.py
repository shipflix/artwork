"""Restore the live artwork bundle when a temporary Actions artifact has expired."""
import concurrent.futures as cf
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path, PurePosixPath

BASE = 'https://shipflix.github.io/artwork/'


def image_paths(manifest):
    if manifest.get('preview') or manifest.get('partialSmokeBuild') or not manifest.get('tiles'):
        raise ValueError('Only a complete published artwork release may be restored')
    paths = set()
    for row in manifest['tiles']:
        for field in ('tile', 'wallpaper'):
            value = row[field]
            path = PurePosixPath(value)
            if (path.is_absolute() or len(path.parts) != 2 or path.parts[0] != 'images'
                    or path.suffix != '.webp' or any(x in value for x in ('..', '\\', '?', '#'))):
                raise ValueError('Unexpected published image path')
            paths.add(value)
    return sorted(paths)


def get(path):
    url = BASE + path + '?restore=' + str(time.time_ns())
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers={'Cache-Control': 'no-cache',
                                                           'User-Agent': 'Shipflix-Published-Release'})
            with urllib.request.urlopen(request, timeout=60) as response:
                data = response.read(30 * 1024 * 1024 + 1)
            if len(data) > 30 * 1024 * 1024:
                raise ValueError('Unexpectedly large published file')
            return data
        except (urllib.error.URLError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def restore(site):
    raw = get('manifest.json')
    manifest = json.loads(raw)
    paths = image_paths(manifest)
    site.mkdir(parents=True, exist_ok=True)
    (site / 'images').mkdir(exist_ok=True)

    def download(path):
        data = get(path)
        if data[:4] != b'RIFF' or data[8:12] != b'WEBP':
            raise ValueError('Published image is not a WebP: ' + path)
        (site / path).write_bytes(data)

    with cf.ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(download, paths))
    if json.loads(get('manifest.json')) != manifest:
        raise ValueError('The published release changed during download; retry from a fresh snapshot')
    (site / 'manifest.json').write_bytes(raw)
    (site / 'status.json').write_text(json.dumps({k: v for k, v in manifest.items() if k != 'tiles'}))
    print(json.dumps({'restoredLiveImages': len(paths), 'builtAt': manifest['builtAt']}), flush=True)


if __name__ == '__main__':
    restore(Path(sys.argv[1]))
