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
    def test_candidate(self):
        r=self.query('ht','jm','series:one piece')
        self.assertEqual(r['results'][0]['targets'][0]['kind'],'candidate')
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
