import sqlite3, unittest
import utd, jm

class JMTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript(utd.SCHEMA)
        for ns,key,label in [('artist','a','青山'),('artist','b','青山'),
                             ('parody','c','作品甲！'),('character','d','未采集角色')]:
            uid=ns+':'+key
            self.db.execute('insert into concept values(?,?,?,?,?)',(uid,ns,key,label,label))
            self.db.execute('insert into alias values(?,?,?,?,?)',(utd.norm(label),utd.fold(label),uid,'test',label))
        self.db.executescript(utd.INDEXES)
        rows=[dict(namespace='artist',name='筆名'+str(i),albums=1) for i in range(15)]
        rows += [dict(namespace='artist',name='青山',albums=3),
                 dict(namespace='tag',name='作品甲',albums=2),
                 dict(namespace='tag',name='未收录标签',albums=1)]
        jm.install(self.db,utd.fold,rows,artists={'a':'筆名0','b':'筆名0'})

    def test_many(self):
        r=utd.convert(self.db,'jm','eh','author:笔名0')
        self.assertEqual(r['count'],2)
        self.assertEqual(r['status'],'ambiguous')
        self.assertEqual({x['id'] for x in r['results']},{'artist:a','artist:b'})
        self.assertEqual({t['name'] for t in utd.convert(self.db,'eh','jm','artist:青山')['results'][0]['targets']},{'筆名0','青山'})

    def test_namespace(self):
        r=utd.convert(self.db,'auto','jm','作品甲！')
        self.assertEqual(r['results'][0]['targets'][0]['name'],'作品甲')
        self.assertEqual(utd.convert(self.db,'jm','eh','actors:青山')['jmCount'],0)

    def test_no_guesses(self):
        r=utd.convert(self.db,'eh','jm','character:未采集角色')
        self.assertEqual(r['results'][0]['targets'],[])
        self.assertEqual(r['status'],'unsupported')

    def test_unlinked(self):
        r=utd.convert(self.db,'jm','eh','tags:未收录标签')
        self.assertEqual(r['status'],'jm_only')
        self.assertEqual(r['jmEntries'][0]['name'],'未收录标签')

    def test_no_partial_link(self):
        self.assertEqual(utd.convert(self.db,'jm','eh','author:筆名')['jmCount'],0)

    def test_semantic_threshold_and_shared_native_id(self):
        document = dict(model='fixture', threshold=0.80, matches=[
            dict(name='未收录标签', id='parody:c', score=0.80),
        ])
        jm.install_semantic(self.db, utd.fold, document)
        jm.install_semantic(self.db, utd.fold, document)
        result = utd.convert(self.db, 'auto', 'jm', '作品甲！')
        self.assertEqual(len(result['results']), 1)
        self.assertCountEqual(
            [(target['name'], target['kind']) for target in result['results'][0]['targets']],
            [('作品甲', 'translation'), ('未收录标签', 'semantic')],
        )
        document['matches'][0]['score'] = 0.79
        with self.assertRaises(ValueError):
            jm.install_semantic(self.db, utd.fold, document)
