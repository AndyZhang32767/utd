"""Independent JM vocabulary overlay. Keep each source spelling intact."""
import json
from pathlib import Path

FILE = Path(__file__).with_name('jm.json')
FIELDS = {'author':'artist','works':'parody','actors':'character','tags':'tag'}
GROUPS = {'tag':{'female','male','mixed','other','cosplayer','location'},
          'artist':{'artist'},'parody':{'parody'},'character':{'character'}}

def merge(rows):
    pairs={}
    for ns,name,label,source in rows:
        if ns not in GROUPS or not all(isinstance(s,str) and s.strip() for s in (name,label,source)):
            raise ValueError('invalid JM row')
        pairs.setdefault((ns,name.strip(),label.strip()),set()).add(source)
    return [dict(namespace=n,name=v,translation=t,sources=sorted(origins))
            for (n,v,t),origins in sorted(pairs.items())]

def install(db, fold, records=None):
    if records is None:
        records=json.loads(FILE.read_text('utf8'))
    db.executescript("""
    CREATE TABLE jm_term(ns TEXT,name TEXT,translation TEXT,spelling TEXT,label TEXT,sources TEXT,
                         PRIMARY KEY(ns,name,translation));
    CREATE INDEX jm_spelling ON jm_term(spelling,ns);
    CREATE INDEX jm_label ON jm_term(label,ns);
    CREATE INDEX jm_name ON jm_term(ns,name);
    """)
    for row in records:
        ns,name,label=(row[k] for k in ('namespace','name','translation'))
        db.execute('insert into jm_term values(?,?,?,?,?,?)',
                   (ns,name,label,fold(name),fold(label),json.dumps(row['sources'],ensure_ascii=False)))
    # Keep the lookup on the original aliases to prevent order-dependent alias chaining.
    links=set()
    for ns,name,label in db.execute('select ns,name,label from jm_term'):
        for uid, in db.execute('select distinct id from alias where folded=?',(label,)):
            if uid.partition(':')[0] in GROUPS[ns]:
                links.add((ns,name,uid))
    for ns,name,uid in sorted(links):
        db.execute("insert into native values('jm',?,?,?,'translation')",(ns,name,uid))
        db.execute("insert into alias values(?,?,?,'jm',?)",(fold(name),fold(name),uid,name))
    db.commit()

def entries(db,fold,value,ns,source,matches):
    keys=set()
    if source in ('jm','auto'):
        keys.update(db.execute('select ns,label from jm_term where (spelling=? or label=?) and (?="" or ns=?)',
                               (fold(value),fold(value),ns,ns)))
    for uid in matches:
        keys.update(db.execute("""select t.ns,t.label from native n join jm_term t
            on n.ns=t.ns and n.name=t.name join alias a on a.folded=t.label and a.id=n.id
            where n.site='jm' and n.id=?""",(uid,)))
    out={}
    for n,key in sorted(keys):
        for name,label,origins in db.execute('select name,translation,sources from jm_term where ns=? and label=?',(n,key)):
            item=out.setdefault((n,name),dict(namespace=n,name=name,translations=[],sources=[],ids=[]))
            item['translations'].append(label)
            item['sources']=sorted(set(item['sources'])|set(json.loads(origins)))
            item['ids']=sorted({r[0] for r in db.execute("select id from native where site='jm' and ns=? and name=?",(n,name))})
    return [out[k] for k in sorted(out)]

def stats(db):
    from hashlib import sha256
    def count(sql):
        return db.execute('select count(*) from ('+sql+')').fetchone()[0]
    return dict(sha256=sha256(FILE.read_bytes()).hexdigest(),
                terms=count('select distinct ns,name from jm_term'),
                linked=count("select distinct ns,name from native where site='jm'"),
                links=count("select * from native where site='jm'"),
                multi_concept=count("select ns,name from native where site='jm' group by ns,name having count(distinct id)>1"),
                multi_name=count("select id from native where site='jm' group by id having count(distinct name)>1"))
