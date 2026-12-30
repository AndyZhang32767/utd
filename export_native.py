"""Export the complete UTD native mapping table as a standalone SQLite database."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import utd


def export_native(source, destination):
    with TemporaryDirectory(dir=destination.parent) as folder:
        tmp = Path(folder) / destination.name
        with closing(sqlite3.connect(tmp, uri=True)) as db, db:
            db.execute('attach database ? as utd', (source.as_uri() + '?mode=ro',))
            table, = db.execute(
                "select sql from utd.sqlite_schema where type='table' and name='native'").fetchone()
            db.execute(table)
            db.execute('insert into main.native select * from utd.native')
            for sql, in db.execute("""
                select sql from utd.sqlite_schema
                where type='index' and tbl_name='native' and sql is not null
            """):
                db.execute(sql)
            if db.execute('pragma main.integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Standalone native database failed integrity check')
        tmp.replace(destination)


if __name__ == '__main__':
    export_native(utd.DB, utd.OUT / 'native.sqlite')
