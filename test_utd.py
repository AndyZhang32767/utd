import unittest, sqlite3, itertools, json
import utd

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db=sqlite3.connect(utd.DB.as_uri()+'?mode=ro',uri=True)
    def query(self,*args):
        return utd.convert(self.db,*args)
    def test_six_directions(self):
        for a,b in itertools.permutations(['eh','nh','ht'],2):
            r=self.query(a,b,'language:japanese')
            self.assertEqual(r['status'],'exact')
            self.assertEqual(r['results'][0]['targets'][0]['name'],'japanese')
    def test_jm(self):
        for term,uid in [('actors:愛丽絲','character:alice'),('works:海賊王','parody:one piece'),('author:2L可乐','artist:2l cola')]:
            r=self.query('jm','eh',term)
            self.assertIn(uid,[v['id'] for v in r['results']])
            self.assertEqual(r['input'],term)
    def test_partial(self):
        r=self.query('jm','nh','works:one 海賊')
        self.assertEqual(r['match'],'partial')
        self.assertIn('parody:one piece',[v['id'] for v in r['results']])
    def test_unknown(self):
        self.assertEqual(self.query('jm','ht','author:utdZZZZnoMatch765')['status'],'unknown')
    def test_collision(self):
        name=self.db.execute("select name from native where site='nh' and ns='tag' group by name having count(*)>1 limit 1").fetchone()[0]
        r=self.query('nh','eh','tag:'+name)
        self.assertEqual(r['status'],'ambiguous')
        self.assertTrue(self.query('eh','nh',r['results'][0]['id'])['results'][0]['targets'][0]['lossy'])
    def test_projected_works(self):
        r=self.query('ht','jm','series:one piece')
        targets=r['results'][0]['targets']
        self.assertEqual({t['name'] for t in targets},{'海贼王','海賊王'})
        self.assertTrue(all(t['kind']=='projected' for t in targets))
        self.assertEqual(r['jmCount'],2)
    def test_projection_coverage(self):
        # Every requested Chinese name has a mapping in the correct namespace.
        rules=[(n,'cn','zh-CN','tag') for n in ('female','male','other')]
        rules += [(n,c,l,n) for n in ('character','parody') for c,l in [('cn','zh-CN'),('tw','zh-TW')]]
        for ns,col,lang,target in rules:
            missing=self.db.execute(f"""select count(*) from concept c where c.ns=? and c.{col} is not null
                and not exists(select 1 from jm_projection p where p.id=c.id and p.ns=? and p.name=c.{col} and p.language=?)""",(ns,target,lang)).fetchone()[0]
            self.assertEqual(missing,0,(ns,col))
        self.assertEqual(self.db.execute("select count(*) from jm_projection where ns='artist' and language!='ja'").fetchone()[0],0)
        self.assertFalse(self.db.execute("select 1 from native where site='jm' group by ns,name,id having count(*)>1 limit 1").fetchone())
    def test_artist_source(self):
        import jm
        a=json.loads(jm.ARTISTS.read_text('utf8'))
        for key,label in self.db.execute("select c.en,p.name from jm_projection p join concept c on c.id=p.id where p.source='utd:projection:ja:ehpanda'"):
            self.assertEqual(a[key],label)
        key,label=self.db.execute("select c.en,p.name from jm_projection p join concept c on c.id=p.id where p.source='utd:projection:ja:ehtag-original-kana' limit 1").fetchone()
        hit=self.query('eh','jm','artist:'+key)
        self.assertIn(label,{t['name'] for r in hit['results'] for t in r['targets']})
        key=self.db.execute("select c.en from concept c where c.ns='artist' and not exists(select 1 from native n where n.id=c.id and n.site='jm') limit 1").fetchone()[0]
        self.assertEqual(self.query('eh','jm','artist:'+key)['results'][0]['targets'],[dict(namespace='artist',name=key,kind='candidate')])
    def test_alias(self):
        self.assertEqual(self.query('auto','ht','日文')['results'][0]['id'],'language:japanese')
    def test_integrity(self):
        m=json.loads((utd.OUT/'manifest.json').read_text())
        for file,h in m['files'].items():
            if file=="utd.sqlite":  # Binary header varies by SQLite version.
                self.assertEqual(self.db.execute("pragma integrity_check").fetchone()[0],"ok")
                continue
            self.assertEqual(utd.digest((utd.OUT/file).read_bytes()),h)
        self.assertEqual(self.db.execute('select count(*) from concept').fetchone()[0],m['concepts'])
        self.assertFalse(self.db.execute('select id from concept where tw is null limit 1').fetchone())
if __name__=='__main__':
    unittest.main()
