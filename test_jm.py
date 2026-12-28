import sqlite3,unittest
import utd,jm,collect_jm,scrape_jm

class JMTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript(utd.SCHEMA)
        for ns,key,label in [('artist','a','青山'),('artist','b','青山'),('parody','c','青山'),('character','d','青山')]:
            uid=ns+':'+key
            self.db.execute('insert into concept values(?,?,?,?,?)',(uid,ns,key,label,label))
            self.db.execute('insert into alias values(?,?,?,?,?)',(label,label,uid,'test',label))
        rows=[('artist',f'筆名{i}','青山','fixture') for i in range(15)]
        rows+=[('artist','筆名0','另一名','fixture'),('parody','原作名','青山','fixture')]
        jm.install(self.db,utd.fold,jm.merge(rows+rows))

    def test_many(self):
        r=utd.convert(self.db,'jm','eh','author:笔名0')
        self.assertEqual(r['jmCount'],15)
        self.assertEqual(r['count'],2)
        self.assertEqual(r['status'],'ambiguous')
        self.assertEqual({x['id'] for x in r['results']},{'artist:a','artist:b'})
        self.assertEqual(len(utd.convert(self.db,'eh','jm','artist:青山')['results'][0]['targets']),15)

    def test_namespace(self):
        self.assertEqual(utd.convert(self.db,'jm','ht','works:原作名')['jmCount'],1)
        self.assertEqual(utd.convert(self.db,'jm','eh','actors:青山')['jmCount'],0)

    def test_page(self):
        p=scrape_jm.Album()
        p.feed('<span data-type="actor"><a>甲</a></span><span data-type="works"><a>乙</a></span>')
        self.assertEqual(list(collect_jm.extract(p.data,'sample')),[('parody','乙','乙','sample'),('character','甲','甲','sample')])

    def test_no_partial_link(self):
        self.assertEqual(utd.convert(self.db,'jm','eh','author:筆名')['jmCount'],0)
