"""Materialize the checked-in UTD release without network access."""
import gzip
import json
import sqlite3
import tempfile
from pathlib import Path
import utd, jm

def restore():
    manifest=json.loads((utd.OUT/'manifest.json').read_text('utf8'))
    data=gzip.decompress(b''.join(p.read_bytes() for p in sorted((utd.ROOT/'snapshot').glob('utd.gz.*'))))
    if utd.digest(data)!=manifest['files']['utd.jsonl']:
        raise ValueError('Snapshot checksum mismatch')
    if utd.digest(jm.ARTISTS.read_bytes())!=manifest['jm']['ja_artists_sha256']:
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
            jm.export(db,Path(folder)/'jm-projected.jsonl')
            if 'jm-projected.jsonl' in manifest['files'] and utd.digest((Path(folder)/'jm-projected.jsonl').read_bytes())!=manifest['files']['jm-projected.jsonl']:
                raise ValueError('JM projection checksum mismatch')
            if db.execute('pragma integrity_check').fetchone()[0]!='ok' or db.execute('select count(*) from concept').fetchone()[0]!=manifest['concepts']:
                raise ValueError('Database failed integrity check')
        finally:
            db.close()
        (Path(folder)/'utd.jsonl').write_bytes(data)
        (Path(folder)/'jm-projected.jsonl').replace(utd.OUT/'jm-projected.jsonl')
        tmp.replace(utd.DB)
        (Path(folder)/'utd.jsonl').replace(utd.OUT/'utd.jsonl')
    print('Restored',manifest['concepts'],'concepts. SQLite SHA256:',utd.digest(utd.DB.read_bytes()))
if __name__=='__main__':
    restore()
