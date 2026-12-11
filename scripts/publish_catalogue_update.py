"""Render an approved catalogue expansion while preserving every existing image."""
import concurrent.futures as cf
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.build import ROOT, Client, prepare, assign_stacks, render_record, safe_catalog


def publish(site, workers=4):
    manifest = json.loads((site / 'manifest.json').read_text())
    catalog = json.loads((ROOT / 'data/catalog.json').read_text())['folders']
    safe_catalog(catalog)
    receipt = json.loads((ROOT / 'data/catalogue-update.json').read_text())
    approved = set(receipt['addedFolderKeys'])
    previous = {r['key']: r for r in manifest['tiles']}
    recipes = [r for r in catalog if r['key'] in approved and r['key'] not in previous]
    assert set(previous) <= {r['key'] for r in catalog}, 'An existing folder would be lost'
    images = site / 'images'
    images.mkdir(exist_ok=True)
    hashes = {p.name: hashlib.sha256(p.read_bytes()).digest() for p in images.iterdir() if p.is_file()}
    if recipes:
        client = Client()
        curated = json.loads((ROOT / 'data/curated.json').read_text())
        with cf.ThreadPoolExecutor(max_workers=workers) as pool:
            records = list(pool.map(lambda r: prepare(r, client, None, None), recipes))
        used_ids = {(t['type'], t['id']) for r in previous.values() for t in r.get('tileTitles', [])}
        used_paths = {t['poster_path'] for r in previous.values() for t in r.get('tileTitles', [])}
        candidates = [{**r, 'titles': [t for t in r['titles']
                                      if (t['type'], t['id']) not in used_ids
                                      and t['poster_path'] not in used_paths]} for r in records]
        chosen = assign_stacks(candidates)
        with cf.ThreadPoolExecutor(max_workers=workers) as pool:
            updated = list(pool.map(lambda r: render_record(r, client, chosen, curated, site,
                                                            Path('/nonexistent-last-site')), records))
        previous.update((r['key'], r) for r in updated)
    for name, digest in hashes.items():
        assert hashlib.sha256((images / name).read_bytes()).digest() == digest, name
    assert set(previous) == {r['key'] for r in catalog}, 'Artwork is missing from the expanded catalogue'
    manifest['tiles'] = [previous[r['key']] for r in catalog]
    stacks = [t for r in manifest['tiles'] for t in r.get('tileTitles', [])]
    assert len(stacks) == len({(t['type'], t['id']) for t in stacks}) == len({t['poster_path'] for t in stacks})
    for r in manifest['tiles']:
        assert (site / r['tile']).is_file() and (site / r['wallpaper']).is_file()
    manifest['globallyDistinctStackPosters'] = len(stacks)
    manifest['catalogueUpdatedAt'] = dt.datetime.now(dt.timezone.utc).isoformat()
    manifest['catalogueUpdate'] = {'snapshotDate': receipt['snapshotDate'], 'addedFolders': len(approved),
                                   'preservedExistingImages': len(hashes)}
    (site / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, separators=(',', ':')))
    print(json.dumps({'renderedNewFolders': len(recipes), 'preservedExistingImages': len(hashes)}), flush=True)


if __name__ == '__main__':
    publish(Path(sys.argv[1]))
