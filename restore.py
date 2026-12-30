"""Materialize the checked-in UTD release without network access."""
import argparse
import gzip
import json
import sqlite3
import tempfile
from pathlib import Path
import utd, jm

def restore(refresh_manifest=False):
    manifest=json.loads((utd.OUT/'manifest.json').read_text('utf8'))
    data=gzip.decompress(b''.join(p.read_bytes() for p in sorted((utd.ROOT/'snapshot').glob('utd.gz.*'))))
    data_digest = utd.digest(data)
    if data_digest != manifest['files']['utd.jsonl']:
        raise ValueError('Snapshot checksum mismatch')
    if jm.SEMANTIC.exists():
        semantic = json.loads(jm.SEMANTIC.read_text('utf8'))
        if semantic['utd_snapshot_sha256'] != data_digest:
            raise ValueError('JM semantic crosswalk uses a different UTD snapshot')
    if not refresh_manifest and utd.digest(jm.snapshot_bytes())!=manifest['jm']['snapshot_sha256']:
        raise ValueError('JM observed snapshot checksum mismatch')
    if not refresh_manifest and utd.digest(jm.ARTISTS.read_bytes())!=manifest['jm']['ja_artists_sha256']:
        raise ValueError('Japanese artist snapshot checksum mismatch')
    with tempfile.TemporaryDirectory(dir=utd.OUT) as folder:
        tmp=Path(folder)/'utd.sqlite'
        db=sqlite3.connect(tmp)
        try:
            db.executescript(utd.SCHEMA)
            for line in data.splitlines():
                row=json.loads(line)
                uid=row['id']
                labels=row['labels']
                db.execute('insert into concept values(?,?,?,?,?)',(uid,uid.split(':',1)[0],labels['en'],labels['zh-CN'],labels['zh-TW']))
                db.executemany('insert into native values(?,?,?,?,?)',[(s,n,v,uid,k) for s,n,v,k in row['native']])
                db.executemany('insert into alias values(?,?,?,?,?)',[(utd.norm(v),utd.fold(v),uid,s,v) for s,v in row['terms']])
            db.executescript(utd.INDEXES)
            jm.install(db,utd.fold)
            jm.export(db,Path(folder)/'jm-observed.jsonl')
            stats=jm.stats(db)
            if not refresh_manifest and 'jm-observed.jsonl' in manifest['files'] and utd.digest((Path(folder)/'jm-observed.jsonl').read_bytes())!=manifest['files']['jm-observed.jsonl']:
                raise ValueError('JM observed crosswalk checksum mismatch')
            if db.execute('pragma integrity_check').fetchone()[0]!='ok' or db.execute('select count(*) from concept').fetchone()[0]!=manifest['concepts']:
                raise ValueError('Database failed integrity check')
        finally:
            db.close()
        (Path(folder)/'utd.jsonl').write_bytes(data)
        (Path(folder)/'jm-observed.jsonl').replace(utd.OUT/'jm-observed.jsonl')
        tmp.replace(utd.DB)
        (Path(folder)/'utd.jsonl').replace(utd.OUT/'utd.jsonl')
    if refresh_manifest:
        manifest['version']='0.3.0'
        manifest['jm']=stats
        manifest['files']={p.name:utd.digest(p.read_bytes()) for p in (utd.DB,utd.OUT/'utd.jsonl',utd.OUT/'jm-observed.jsonl')}
        (utd.OUT/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n','utf8')
    print('Restored',manifest['concepts'],'concepts. SQLite SHA256:',utd.digest(utd.DB.read_bytes()))
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--refresh-manifest', action='store_true', help='maintainer: regenerate JM checksums after a reviewed source update')
    restore(p.parse_args().refresh_manifest)
