"""Export standalone native mappings and unmatched JM tags from a restored UTD database."""
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import utd


@contextmanager
def export_database(source, destination):
    with TemporaryDirectory(dir=destination.parent) as folder:
        tmp = Path(folder) / destination.name
        with closing(sqlite3.connect(tmp, uri=True)) as db, db:
            db.execute('ATTACH DATABASE ? AS utd', (source.as_uri() + '?mode=ro',))
            yield db
            if db.execute('PRAGMA main.integrity_check').fetchone()[0] != 'ok':
                raise ValueError(f'{destination.name} failed integrity check')
        tmp.replace(destination)


def export_native(source, destination):
    with export_database(source, destination) as db:
        table, = db.execute(
            "SELECT sql FROM utd.sqlite_schema WHERE type='table' AND name='native'").fetchone()
        db.execute(table)
        db.execute('INSERT INTO main.native SELECT * FROM utd.native')
        for sql, in db.execute("""
            SELECT sql FROM utd.sqlite_schema
            WHERE type='index' AND tbl_name='native' AND sql IS NOT NULL
        """):
            db.execute(sql)


def export_jm_ignore(source, destination):
    with export_database(source, destination) as db:
        db.execute("""
            CREATE TABLE JM_ignore (
                ns TEXT NOT NULL CHECK (ns = 'tag'),
                name TEXT NOT NULL,
                albums INTEGER NOT NULL,
                PRIMARY KEY (ns, name)
            ) WITHOUT ROWID
        """)
        db.execute("""
            INSERT INTO JM_ignore
            SELECT observed.ns, observed.name, observed.albums
            FROM utd.jm_observed AS observed
            WHERE observed.ns='tag' AND NOT EXISTS (
                SELECT 1 FROM utd.native AS native
                WHERE native.site='jm' AND native.ns IN ('tag', 'parody', 'character')
                    AND native.name=observed.name
            )
        """)


if __name__ == '__main__':
    export_native(utd.DB, utd.OUT / 'native.sqlite')
    export_jm_ignore(utd.DB, utd.OUT / 'JM_ignore.sqlite')
