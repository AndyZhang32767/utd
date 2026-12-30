"""Observed JM vocabulary overlay; no synthetic native search terms."""
import gzip
import hashlib
import json
import math
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ARTISTS = ROOT / 'snapshot' / 'ja-artists.json'
SOURCE = ROOT / 'jm-source.json'
SEMANTIC = ROOT / 'snapshot' / 'jm-semantic.json'
SEMANTIC_THRESHOLD = 0.90
SEMANTIC_DIRECT_THRESHOLD = 0.91
TYPOGRAPHIC_MARKS = str.maketrans({'‐': '-', '‑': '-', '’': "'", '‘': "'", '・': '·'})
CJK_SPACE = re.compile(r'(?<=[㐀-鿿぀-ヿ]) (?=[㐀-鿿぀-ヿ])')
ORIGIN = 'heat-harvester:data-2026-12-14'
FLAT = {'female', 'male', 'mixed', 'other', 'cosplayer', 'location'}
TAG_TARGETS = FLAT | {'parody', 'character', 'language'}
SEMANTIC_TARGETS = TAG_TARGETS - {'character'}
# Site-specific policy: Chinese maps only to the observed JM spelling 中文.
# Other concepts retain all independently observed matches.

def snapshot_bytes():
    parts = sorted((ROOT / 'snapshot').glob('jm-observed.gz.[0-9][0-9]'))
    if not parts:
        raise ValueError('JM observed vocabulary snapshot is missing')
    return gzip.decompress(b''.join(p.read_bytes() for p in parts))

def snapshot_rows():
    return (json.loads(line) for line in snapshot_bytes().splitlines())

def trim_title(value):
    # Comparison only: never strip punctuation from the returned native spelling.
    return value.rstrip('!?！？').rstrip()

def typography_key(value):
    return CJK_SPACE.sub('', value.translate(TYPOGRAPHIC_MARKS))


def semantic_alias_key(folded):
    # Keep meaningful symbols such as "+" while ignoring spacing and punctuation.
    key = ''.join(ch for ch in folded if unicodedata.category(ch)[0] not in 'PZ')
    return key if sum(ch.isalnum() for ch in key) >= 2 else ''


def semantic_aliases(db):
    aliases = defaultdict(lambda: defaultdict(set))
    for folded, uid, source, original in db.execute(
            "SELECT folded, id, source, original FROM alias WHERE source!='jm'"):
        key = semantic_alias_key(folded)
        if key:
            aliases[key][uid].add((source, original))
    return aliases


def semantic_namespace(concept_ns):
    if concept_ns not in SEMANTIC_TARGETS:
        raise ValueError('Unsupported JM semantic namespace')
    return 'parody' if concept_ns == 'parody' else 'tag'


def install_semantic(db, fold, document):
    if (document['threshold'] != SEMANTIC_THRESHOLD or
            document['direct_threshold'] != SEMANTIC_DIRECT_THRESHOLD):
        raise ValueError('Unexpected JM semantic threshold')
    sources = json.dumps([ORIGIN + ':jm_tags.csv.gz:tag', 'embedding:' + document['model']])
    aliases = semantic_aliases(db)
    seen = set()
    for row in document['matches']:
        name, uid, score = row['name'], row['id'], row['score']
        if not math.isfinite(score) or not SEMANTIC_THRESHOLD <= score <= 1:
            raise ValueError('JM semantic match outside accepted range')
        if (name, uid) in seen or (uid == 'language:chinese' and name != '中文'):
            raise ValueError('Conflicting JM semantic match')
        seen.add((name, uid))
        if not db.execute("SELECT 1 FROM jm_observed WHERE ns='tag' AND name=?", (name,)).fetchone():
            raise ValueError('JM semantic match is absent from the snapshot')
        concept = db.execute('SELECT ns FROM concept WHERE id=?', (uid,)).fetchone()
        if concept is None or row['namespace'] != concept[0]:
            raise ValueError('JM semantic match has an unknown or inconsistent concept ID')
        ns = semantic_namespace(concept[0])
        key = fold(name)
        if score <= SEMANTIC_DIRECT_THRESHOLD:
            if aliases.get(semantic_alias_key(key), {}).keys() != {uid}:
                raise ValueError('JM semantic match lacks unique alias evidence')
            if db.execute("""
                SELECT 1 FROM native
                WHERE site='jm' AND ns!='artist' AND name=? AND kind!='semantic' AND id!=?
            """, (name, uid)).fetchone():
                raise ValueError('JM semantic match conflicts with an existing exact association')
        if db.execute("""
            SELECT 1 FROM native WHERE site='jm' AND ns=? AND name=? AND id=?
        """, (ns, name, uid)).fetchone():
            continue
        term = db.execute('SELECT sources FROM jm_term WHERE ns=? AND name=? AND translation=?',
                          (ns, name, name)).fetchone()
        if term:
            combined = list(dict.fromkeys(json.loads(term[0]) + json.loads(sources)))
            db.execute("UPDATE jm_term SET sources=? WHERE ns=? AND name=? AND translation=?",
                       (json.dumps(combined), ns, name, name))
        else:
            db.execute("INSERT INTO jm_term VALUES(?,?,?,?,?,?)",
                       (ns, name, name, key, key, sources))
        db.execute("INSERT INTO native VALUES('jm',?,?,?,'semantic')", (ns, name, uid))
        db.execute("INSERT INTO alias VALUES(?,?,?,'jm',?)", (key, key, uid, name))


def install(db, fold, records=None, artists=None):
    use_snapshot = records is None
    if records is None:
        records = snapshot_rows()
        if artists is None:
            artists = json.loads(ARTISTS.read_text('utf8'))
    db.executescript("""
    CREATE TABLE jm_observed(ns TEXT,name TEXT,albums INTEGER,PRIMARY KEY(ns,name));
    CREATE TABLE jm_term(ns TEXT,name TEXT,translation TEXT,spelling TEXT,label TEXT,sources TEXT,
                         PRIMARY KEY(ns,name,translation));
    CREATE INDEX jm_spelling ON jm_term(spelling,ns);
    CREATE INDEX jm_label ON jm_term(label,ns);
    CREATE INDEX jm_name ON jm_term(ns,name);
    """)
    # Only confirmed upstream spellings can create a JM native record.
    aliases = defaultdict(set)
    title_aliases = defaultdict(set)
    for value, uid in db.execute("select folded,id from alias where source!='jm'"):
        aliases[value].add(uid)
        if uid.startswith('parody:'):
            title_aliases[trim_title(value)].add(uid)
    for key, name in (artists or {}).items():
        aliases[fold(name)].add('artist:'+key)
    concept_ids = {r[0] for r in db.execute('select id from concept')}
    typography_aliases = defaultdict(set)
    for value, ids in aliases.items():
        typography_aliases[typography_key(value)].update(ids & concept_ids)
    # No old projected or manual native records leak into the new dataset.
    db.execute("delete from native where site='jm'")
    db.execute("delete from alias where source='jm'")
    for row in records:
        source_ns, name, count = row['namespace'], row['name'], row['albums']
        if source_ns not in ('tag','artist') or not name.strip() or count < 0:
            raise ValueError('invalid JM source row')
        db.execute('insert into jm_observed values(?,?,?)',(source_ns,name,count))
        key = fold(name)
        allowed = {'artist'} if source_ns == 'artist' else TAG_TARGETS
        compatible = {uid for uid in aliases[key] & concept_ids if uid.split(':',1)[0] in allowed}
        if name != '中文':
            compatible.discard('language:chinese')
        # A punctuation-only discrepancy can align a work; never it creates a spelling.
        if source_ns == 'tag' and not any(uid.startswith('parody:') for uid in compatible):
            compatible.update(title_aliases[trim_title(key)] & concept_ids)
        if not compatible:
            candidates = {uid for uid in typography_aliases[typography_key(key)]
                          if uid.split(':', 1)[0] in allowed}
            if len(candidates) == 1 and 'language:chinese' not in candidates:
                compatible = candidates
        mapped = defaultdict(set)
        for uid in compatible:
            ns=uid.split(':',1)[0]
            mapped['tag' if ns in FLAT | {'language'} else ns].add(uid)
        if not mapped:
            mapped[source_ns] = set()
        source = ORIGIN + (':jm_album.csv.gz:authors' if source_ns=='artist' else ':jm_tags.csv.gz:tag')
        for ns, ids in sorted(mapped.items()):
            db.execute('insert into jm_term values(?,?,?,?,?,?)',
                       (ns,name,name,key,key,json.dumps([source],ensure_ascii=False)))
            for uid in sorted(ids):
                db.execute("insert into native values('jm',?,?,?,'translation')",(ns,name,uid))
                db.execute("insert into alias values(?,?,?,'jm',?)",(key,key,uid,name))
    if use_snapshot and SEMANTIC.exists():
        document = json.loads(SEMANTIC.read_text('utf8'))
        if document['snapshot_sha256'] != hashlib.sha256(snapshot_bytes()).hexdigest():
            raise ValueError('JM semantic crosswalk uses a different snapshot')
        install_semantic(db, fold, document)
    db.commit()

def entry(db, ns, name):
    row=db.execute('select sources from jm_term where ns=? and name=?',(ns,name)).fetchone()
    links=list(db.execute("select id,kind from native where site='jm' and ns=? and name=?",(ns,name)))
    ids=sorted({uid for uid, _ in links})
    translations={name}
    for uid in ids:
        translations.update(v for v in db.execute('select cn,tw from concept where id=?',(uid,)).fetchone() if v)
    raw_ns='artist' if ns=='artist' else 'tag'
    albums=db.execute('select albums from jm_observed where ns=? and name=?',(raw_ns,name)).fetchone()[0]
    return dict(namespace=ns,name=name,translations=sorted(translations),
                sources=json.loads(row[0]),ids=ids,kinds=sorted({kind for _, kind in links}) if links else ['observed'],albums=albums)

def entries(db,fold,value,ns,source,matches):
    keys=set()
    if source in ('jm','auto'):
        keys.update(db.execute('select ns,name from jm_term where spelling=? and (?="" or ns=?)',
                               (fold(value),ns,ns)))
    for uid in matches:
        keys.update(db.execute("select ns,name from native where site='jm' and id=?",(uid,)))
    return [entry(db,n,name) for n,name in sorted(keys)]

def export(db,path):
    with path.open('w',encoding='utf8',newline='\n') as f:
        for ns,name in db.execute('select distinct ns,name from jm_term order by ns,name'):
            f.write(json.dumps(entry(db,ns,name),ensure_ascii=False,separators=(',',':'))+'\n')

def stats(db):
    def count(sql):
        return db.execute('select count(*) from ('+sql+')').fetchone()[0]
    return dict(source=json.loads(SOURCE.read_text('utf8')),
                snapshot_sha256=hashlib.sha256(snapshot_bytes()).hexdigest(),
                ja_artists_sha256=hashlib.sha256(ARTISTS.read_bytes()).hexdigest(),
                observed_tags=count("select * from jm_observed where ns='tag'"),
                observed_artists=count("select * from jm_observed where ns='artist'"),
                terms=count('select distinct ns,name from jm_term'),
                linked=count("select distinct ns,name from native where site='jm'"),
                links=count("select * from native where site='jm'"),
                multi_concept=count("select ns,name from native where site='jm' group by ns,name having count(distinct id)>1"),
                multi_name=count("select id from native where site='jm' group by id having count(distinct name)>1"))
