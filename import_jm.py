"""Rebuild the observed JM vocabulary from a checksummed upstream release."""
import argparse
import collections
import csv
import gzip
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'jm-source.json'
SNAPSHOT = ROOT / 'snapshot'

def read_asset(path, name, meta):
    expected = meta['assets'][name]['sha256']
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f'Checksum mismatch: {name}')
    with gzip.open(path, 'rt', encoding='utf-8-sig', newline='') as f:
        yield from csv.DictReader(f)

def generate(folder, snapshot=SNAPSHOT, source=SOURCE):
    meta = json.loads(source.read_text('utf8'))
    folder = Path(folder)
    tags = {}
    source_rows = 0
    for row in read_asset(folder / 'jm_tags.csv.gz', 'jm_tags.csv.gz', meta):
        source_rows += 1
        name = row['tag']
        if not name.strip():
            continue
        if name in tags:
            raise ValueError('Unexpected duplicate source tag')
        tags[name] = int(row['albums'])
    authors = collections.Counter()
    albums = 0
    for row in read_asset(folder / 'jm_album.csv.gz', 'jm_album.csv.gz', meta):
        albums += 1
        # Upstream documents this column as comma-separated. Count once per album.
        authors.update({v.strip() for v in row['authors'].split(',') if v.strip()})
    if source_rows != meta['counts']['tags'] or albums != meta['counts']['albums']:
        raise ValueError('Unexpected source snapshot size')
    rows = [dict(namespace=n, name=k, albums=v) for n, data in
            [('tag', tags), ('artist', authors)] for k, v in sorted(data.items())]
    payload = ''.join(json.dumps(r, ensure_ascii=False, separators=(',', ':'))+'\n' for r in rows).encode('utf8')
    compressed = gzip.compress(payload, compresslevel=9, mtime=0)
    snapshot.mkdir(exist_ok=True)
    for p in snapshot.glob('jm-observed.gz.[0-9][0-9]'):
        p.unlink()
    for i, start in enumerate(range(0, len(compressed), 400000)):
        (snapshot / f'jm-observed.gz.{i:02d}').write_bytes(compressed[start:start+400000])
    print(f'Observed tags: {len(tags)}, authors: {len(authors)}, albums: {albums}; SHA256: {hashlib.sha256(payload).hexdigest()}')

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder', help='Directory containing both original gzip CSV assets')
    generate(p.parse_args().folder)
