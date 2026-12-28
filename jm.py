"""Independent JM vocabulary overlay. Keep each source spelling intact."""
import json
import re
import unicodedata
from pathlib import Path

FILE = Path(__file__).with_name('jm.json')
ARTISTS = FILE.parent / 'snapshot' / 'ja-artists.json'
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

def projections(db, artists):
    """Project exact dictionary labels, never invent translations or change spelling."""
    for uid,ns,en,cn,tw in db.execute('select id,ns,en,cn,tw from concept order by id'):
        if ns in ('female','male','other'):
            labels = [('zh-CN',cn,'utd:projection:zh-CN')]
            target = 'tag'
        elif ns == 'artist':
            # The Chinese dictionary sometimes preserves the original Japanese
            # pen name. Only use unannotated kana-bearing labels as fallback.
            ja=artists.get(en)
            if ja:
                labels = [('ja',ja,'utd:projection:ja:ehpanda')]
            elif cn and re.search(r'[ぁ-ゖァ-ヺ]',unicodedata.normalize('NFKC',cn)) and not re.search(r'[\[\]()（）/／、]',cn):
                labels = [('ja',cn,'utd:projection:ja:ehtag-original-kana')]
            else:
                labels = []
            target = ns
        elif ns in ('character','parody'):
            labels = [('zh-CN',cn,'utd:projection:zh-CN'),('zh-TW',tw,'utd:projection:zh-TW')]
            target = ns
        else:
            continue
        for language,label,origin in labels:
            if label and label.strip():
                yield uid,target,label.strip(),language,origin

def install(db, fold, records=None, artists=None):
    if records is None:
        records=json.loads(FILE.read_text('utf8'))
        if artists is None:
            artists=json.loads(ARTISTS.read_text('utf8'))
    db.executescript("""
    CREATE TABLE jm_term(ns TEXT,name TEXT,translation TEXT,spelling TEXT,label TEXT,sources TEXT,
                         PRIMARY KEY(ns,name,translation));
    CREATE INDEX jm_spelling ON jm_term(spelling,ns);
    CREATE INDEX jm_label ON jm_term(label,ns);
    CREATE INDEX jm_name ON jm_term(ns,name);
    CREATE TABLE jm_projection(id TEXT,ns TEXT,name TEXT,language TEXT,source TEXT,
                               PRIMARY KEY(id,ns,name,language));
    CREATE INDEX jm_projection_name ON jm_projection(ns,name);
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
    # Store projections as separate evidence. Duplicate labels across languages
    # and observed sources collapse to a single native (namespace,name,id).
    projected=list(projections(db,artists)) if artists is not None else []
    db.executemany('insert into jm_projection values(?,?,?,?,?)',projected)
    terms={}
    for uid,ns,name,language,origin in projected:
        terms.setdefault((ns,name),set()).add(origin)
    for (ns,name),origins in sorted(terms.items()):
        row=db.execute('select sources from jm_term where ns=? and name=? and translation=?',(ns,name,name)).fetchone()
        if row:
            origins.update(json.loads(row[0]))
        db.execute('insert or replace into jm_term values(?,?,?,?,?,?)',
                   (ns,name,name,fold(name),fold(name),json.dumps(sorted(origins),ensure_ascii=False)))
    # Reviewed/observed evidence wins over rule-based evidence for the same tuple.
    existing=set(db.execute("select ns,name,id from native where site='jm'"))
    all_links={(ns,name,uid):'projected' for uid,ns,name,language,origin in projected}
    all_links.update({link:'translation' for link in links})
    for (ns,name,uid),kind in sorted(all_links.items()):
        if (ns,name,uid) not in existing:
            db.execute("insert into native values('jm',?,?,?,?)",(ns,name,uid,kind))
        db.execute("insert into alias values(?,?,?,'jm',?)",(fold(name),fold(name),uid,name))
    db.commit()

def export(db,path):
    """Stable projection rows for consumers which use JSON rather than SQLite."""
    with path.open('w',encoding='utf8',newline='\n') as f:
        for uid,ns,name,language,origin in db.execute('select id,ns,name,language,source from jm_projection order by id,ns,name,language'):
            f.write(json.dumps(dict(id=uid,namespace=ns,name=name,language=language,source=origin,kind='projected'),ensure_ascii=False,separators=(',',':'))+'\n')

def entries(db,fold,value,ns,source,matches):
    keys=set()
    if source in ('jm','auto'):
        keys.update(db.execute('select ns,label from jm_term where (spelling=? or label=?) and (?="" or ns=?)',
                               (fold(value),fold(value),ns,ns)))
    for uid in matches:
        keys.update(db.execute("""select distinct t.ns,t.label from native n join jm_term t
            on n.ns=t.ns and n.name=t.name join alias a on a.folded=t.label and a.id=n.id
            where n.site='jm' and n.id=?""",(uid,)))
    out={}
    for n,key in sorted(keys):
        for name,label,origins in db.execute('select name,translation,sources from jm_term where ns=? and label=?',(n,key)):
            item=out.setdefault((n,name),dict(namespace=n,name=name,translations=[],sources=[],ids=[]))
            item['translations']=sorted(set(item['translations'])|{label})
            item['sources']=sorted(set(item['sources'])|set(json.loads(origins)))
            item['ids']=sorted({r[0] for r in db.execute("select id from native where site='jm' and ns=? and name=?",(n,name))})
    for item in out.values():
        rows=db.execute("select distinct kind from native where site='jm' and ns=? and name=?",
                        (item['namespace'],item['name']))
        item['kinds']=sorted({r[0] for r in rows})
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
                multi_name=count("select id from native where site='jm' group by id having count(distinct name)>1"),
                projection_rows=count('select * from jm_projection'),
                projected_names=count('select distinct ns,name from jm_projection'),
                projection_sources=dict(db.execute('select source,count(*) from jm_projection group by source order by source')),
                projected_concepts={ns:dict(total=total,mapped=mapped,missing=total-mapped) for ns,total,mapped in
                    db.execute('''select c.ns,count(*),sum(exists(select 1 from jm_projection p where p.id=c.id))
                        from concept c where c.ns in ('female','male','other','artist','character','parody')
                        group by c.ns order by c.ns''')},
                ja_artists_sha256=sha256(ARTISTS.read_bytes()).hexdigest())
