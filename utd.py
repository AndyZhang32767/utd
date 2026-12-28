"""Universal Tag Database 0.2.0 | Python 3.10+"""
import jm
import argparse, hashlib, json, re, sqlite3, unicodedata, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'dist'
DB = OUT / 'utd.sqlite'
PANDA = 'https://github.com/EhPanda-Team/ehpanda-tag-database/releases/latest/download/'
SOURCES = {'db.text.json':'https://raw.githubusercontent.com/EhTagTranslation/DatabaseReleases/master/db.text.json',
           'zh-Hans.json':PANDA+'zh-Hans.json','zh-Hant.json':PANDA+'zh-Hant.json',
           'ja.json':PANDA+'ja.json'}
FOLD = {}
for line in (ROOT/'TSCharacters.txt').read_text('utf8').splitlines():
    if line and not line.startswith('#') and '\t' in line:
        k,v = line.split('\t',1)
        FOLD[k] = v.split()[0]
TABLE = str.maketrans(FOLD)
COMMON = {'language','artist','character','group','parody'}
FLAT = {'female','male','other','mixed','location','cosplayer'}
JM = {'author':'artist','actors':'character','works':'parody','tags':'tag'}
ALIASES = {'language:japanese':['日文','日本語'],'language:chinese':['中文','汉语','華語'],
           'language:english':['英文','英語']}
def norm(x):
    return ' '.join(unicodedata.normalize('NFKC',x).casefold().split())
def fold(x):
    return norm(x).translate(TABLE)
def clean(x):
    x = re.sub(r"\\([_*#~])", r"\1", x)
    x = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', x)
    return re.sub(r'\[([^\]]+)\]\([^)]*\)',r'\1',x).strip()
def digest(b):
    return hashlib.sha256(b).hexdigest()
def load_sources(folder):
    data,meta = [],{}
    for file,url in SOURCES.items():
        if folder:
            b = (Path(folder)/file).read_bytes()
        else:
            with urllib.request.urlopen(url, timeout=90) as resp:
                b = resp.read(32*1024*1024)
        doc = json.loads(b)
        values = {(row['namespace'],name):clean(v.get('name') or '')
                  for row in doc['data'] if row['namespace']!='rows'
                  for name,v in row['data'].items()}
        if len(values)<30000:
            raise ValueError('unexpected upstream size: '+file)
        data.append(values)
        meta[file] = dict(url=url,sha256=digest(b),count=len(values),revision=doc.get('head',{}).get('sha'))
    return data,meta

def projections(ns,name):
    yield 'eh',ns,name,'source'
    if ns in COMMON|FLAT:
        yield 'nh','tag' if ns in FLAT else ns,name,'projected'
        yield 'ht','tag' if ns in FLAT-{'male','female'} else ns,name,'projected'

SCHEMA = """
    CREATE TABLE concept(id TEXT PRIMARY KEY,ns TEXT,en TEXT,cn TEXT,tw TEXT);
    CREATE TABLE alias(term TEXT,folded TEXT,id TEXT,source TEXT,original TEXT);
    CREATE TABLE native(site TEXT,ns TEXT,name TEXT,id TEXT,kind TEXT);
    """

INDEXES = """
    CREATE INDEX lookup ON alias(term);
    CREATE INDEX simplified ON alias(folded);
    CREATE INDEX reverse_map ON native(site,ns,name);
    CREATE INDEX forward_map ON native(id,site);
    """

def build(folder=None):
    (eh,cn,tw,ja),meta = load_sources(folder)
    artists={name:label for (ns,name),label in ja.items() if ns=='artist' and label}
    jm.ARTISTS.write_text(json.dumps(artists,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n','utf8')
    OUT.mkdir(exist_ok=True)
    tmp = OUT/'build.tmp'
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    overrides = json.loads((ROOT/'overrides.json').read_text('utf8'))
    keys = sorted(set(eh)|set(cn)|set(tw))
    seen = set()
    with (OUT/'utd.jsonl.tmp').open('w',encoding='utf8') as f:
        for key in keys:
            ns,name = key
            uid = ns+':'+name
            seen.add(uid)
            patch = overrides.get(uid,{})
            hans = patch.get('zh-CN') or eh.get(key) or cn.get(key) or None
            hant = patch.get('zh-TW') or tw.get(key) or None
            con.execute('insert into concept values(?,?,?,?,?)',(uid,ns,name,hans,hant))
            labels = {'en':name,'zh-CN':hans,'zh-TW':hant}
            terms = [('key',name),('ehtag',eh.get(key)),('panda-cn',cn.get(key)),('panda-tw',tw.get(key))]
            terms += [('alias',a) for a in ALIASES.get(uid,[])+patch.get('aliases',[])]
            terms += [('override',patch.get(l)) for l in ['zh-CN','zh-TW']]
            native = list(projections(ns,name))
            for row in patch.get('native',[]):
                site,n,value = row
                native = [r for r in native if r[0]!=site or r[3]=='reviewed']
                native.append((site,n,value,'reviewed'))
                terms.append((site,value))
            con.executemany('insert into native values(?,?,?,?,?)',[(s,n,v,uid,k) for s,n,v,k in native])
            terms = [(src,val) for src,val in terms if val]
            con.executemany('insert into alias values(?,?,?,?,?)',[(norm(v),fold(v),uid,s,v) for s,v in terms])
            f.write(json.dumps(dict(id=uid,labels=labels,terms=terms,native=native),ensure_ascii=False)+'\n')
    if set(overrides)-seen:
        raise ValueError('Unknown override keys: '+str(set(overrides)-seen))
    con.executescript(INDEXES)
    jm.install(con,fold)
    stats = dict(version='0.2.0',sources=meta,concepts=len(keys),
                 missing_tw=con.execute('select count(*) from concept where tw is null').fetchone()[0],
                 collisions={s:con.execute('select count(*) from (select ns,name from native where site=? group by ns,name having count(distinct id)>1)',(s,)).fetchone()[0] for s in ('nh','ht')})
    if con.execute('pragma integrity_check').fetchone()[0]!='ok':
        raise ValueError('bad database')
    stats['jm']=jm.stats(con)
    jm.export(con,OUT/'jm-projected.jsonl')
    con.close()
    tmp.replace(DB)
    (OUT/'utd.jsonl.tmp').replace(OUT/'utd.jsonl')
    stats['files']={p.name:digest(p.read_bytes()) for p in (DB,OUT/'utd.jsonl',OUT/'jm-projected.jsonl')}
    (OUT/'manifest.json').write_text(json.dumps(stats,indent=2),'utf8')
    print(stats)

def convert(db,source,target,text,limit=12):
    source = 'eh' if source=='ex' else source
    target = 'eh' if target=='ex' else target
    ns,sep,value = text.strip().partition(':')
    if not sep:
        ns,value='',ns
    ns=norm(ns)
    if source in ('jm','auto'):
        ns=JM.get(ns,ns)
    if source=='ht' and ns=='series':
        ns='parody'
    value=value.strip().strip('"').removesuffix('$').strip()
    if not value:
        raise ValueError('empty tag')
    def ids(sql,args):
        return {r[0] for r in db.execute(sql,args)}
    def lookup(col,q):
        found=ids('select distinct id from alias where '+col+'=?',(q,))
        if ns:
            allowed={ns}
            if ns=='tag':
                allowed=FLAT-({'male','female'} if source=='ht' else set())
            found={uid for uid in found if uid.split(':',1)[0] in allowed}
        return found
    matches=set()
    mode='exact'
    if ns and source!='auto':
        matches=ids('select id from native where site=? and ns=? and name=?',(source,ns,value))
    if not matches:
        matches=lookup('term',norm(value))
    if not matches:
        matches=lookup('folded',fold(value))
        mode='variant'
    direct=jm.entries(db,fold,value,ns,source,set()) if source in ('jm','auto') else []
    if direct:
        matches.update(uid for entry in direct for uid in entry['ids'])
    if not direct and not matches and source=='jm':
        # Mixed-script fragments are suggestions only; intersect across the same concept.
        parts=re.findall(r'[a-z0-9]+|[一-鿿]+',fold(value))
        if 2<=len(parts)<=6 and len(value)<=128:
            mode='partial'
            groups=[ids('select distinct id from alias where instr(folded,?)>0',(p,)) for p in parts]
            matches=set.intersection(*groups)
            if ns:
                matches={u for u in matches if u.split(':',1)[0] in (FLAT if ns=='tag' else {ns})}
    if not direct and not matches and len(fold(value))>=2:
        mode='partial'
        matches=ids('select distinct id from alias where instr(folded,?)>0',(fold(value),))
        if ns:
            matches={u for u in matches if u.split(':',1)[0] in (FLAT if ns=='tag' else {ns})}
    if mode=='partial':
        jm_entries=[]
    elif target=='jm' or source in ('jm','auto'):
        jm_entries=jm.entries(db,fold,value,ns,source,matches)
    else:
        jm_entries=[]
    results=[]
    for uid in sorted(matches)[:None if (source=="jm" or target=="jm") and mode!="partial" else limit]:
        n,en,cn,tw=db.execute('select ns,en,cn,tw from concept where id=?',(uid,)).fetchone()
        outputs=[]
        for a,b,k in db.execute("select ns,name,kind from native where site=? and id=? order by case kind when 'reviewed' then 0 when 'translation' then 1 when 'source' then 2 else 3 end, ns,name",(target,uid)):
            count=db.execute('select count(distinct id) from native where site=? and ns=? and name=?',(target,a,b)).fetchone()[0]
            outputs.append(dict(namespace=a,name=b,kind=k,lossy=count>1))
        if not outputs and target=='jm' and n in {'artist','character','parody'}|FLAT:
            outputs=[dict(namespace='tag' if n in FLAT else n,name=v,kind='candidate')
                     for v in dict.fromkeys([en] if n=='artist' else [tw,cn,en]) if v]
        results.append(dict(id=uid,labels={'en':en,'zh-CN':cn,'zh-TW':tw},targets=outputs))
    status='unknown' if not matches else 'ambiguous' if len(matches)>1 else mode
    if results and not results[0]['targets'] and len(matches)==1:
        status='unsupported'
    if jm_entries and not matches:
        status='jm_only'
    return dict(input=text,jmEntries=jm_entries,jmCount=len(jm_entries),status=status,match=mode if matches else None,count=len(matches),results=results)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest='cmd',required=True)
    sub.add_parser('build').add_argument('--folder')
    p=sub.add_parser('convert')
    p.add_argument('source',choices=['auto','eh','ex','nh','ht','jm'])
    p.add_argument('target',choices=['eh','ex','nh','ht','jm'])
    p.add_argument('text')
    args=parser.parse_args()
    if args.cmd=='build':
        build(args.folder)
    else:
        db=sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True)
        print(json.dumps(convert(db,args.source,args.target,args.text),ensure_ascii=False,indent=2))
