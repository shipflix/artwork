"""Refresh and restore Spotlight without changing any other shelf's artwork."""
import concurrent.futures as cf
import datetime as dt
import hashlib
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.build import ROOT, Client, prepare, assign_stacks, render_record, safe_catalog
from app.spotlight import status, validate_membership


def publish(site):
    manifest = json.loads((site / 'manifest.json').read_text())
    catalog = json.loads((ROOT / 'data/catalog.json').read_text())['folders']
    safe_catalog(catalog)
    recipes = [r for r in catalog if r['category'] == 'Spotlight']
    assert len(recipes) == 8 and not any(r['recommended'] for r in recipes)
    keys = {r['key'] for r in recipes}
    previous = {r['key']: r for r in manifest['tiles']}
    reserved = [t for r in manifest['tiles'] if r['key'] not in keys for t in r.get('tileTitles', [])]
    protected = {p.name: hashlib.sha256(p.read_bytes()).digest() for p in (site / 'images').iterdir()
                 if not any(p.name == key + suffix + '.webp' for key in keys for suffix in ('', '-background'))}
    client = Client()
    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        records = list(pool.map(lambda r: prepare(r, client, None, None), recipes))
    chosen = assign_stacks(records, reserved_titles=reserved)
    curated = json.loads((ROOT / 'data/curated.json').read_text())
    # A restoration requires eight fresh, successful pairs. Render all before
    # touching the previous bundle, and stop the deployment on any failure.
    with tempfile.TemporaryDirectory(prefix='shipflix-spotlight-') as tmp:
        stage = Path(tmp)
        with cf.ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda r: render_record(r, client, chosen, curated, stage,
                                                            Path('/nonexistent-last-spotlight')), records))
        for r in results:
            assert r['spotlightCheck']['status'] == 'verified' and not r['notes']
            validate_membership(r, r['tileTitles'])
            assert r['tileDimensions'] == [2560, 1440]
        for p in (stage / 'images').iterdir():
            (site / 'images' / p.name).write_bytes(p.read_bytes())
    for name, digest in protected.items():
        assert hashlib.sha256((site / 'images' / name).read_bytes()).digest() == digest, name
    previous.update((r['key'], r) for r in results)
    manifest['tiles'] = [previous[r['key']] for r in catalog]
    titles = [t for r in manifest['tiles'] for t in r.get('tileTitles', [])]
    assert len(titles) == len({(t['type'], t['id']) for t in titles}) == len({t['poster_path'] for t in titles})
    manifest['globallyDistinctStackPosters'] = len(titles)
    manifest['spotlightUpdatedAt'] = dt.datetime.now(dt.timezone.utc).isoformat()
    manifest['spotlight'] = status(manifest['tiles'])
    assert manifest['spotlight']['verified'] == 8
    (site / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, separators=(',', ':')))
    print(json.dumps({'verifiedSpotlights': 8, 'preservedOtherImages': len(protected),
                      'coverStyles': {r['title']: r['style'] for r in results}}), flush=True)


if __name__ == '__main__':
    publish(Path(sys.argv[1]))
