import sqlite3, unittest
import utd, jm
from jm_semantic import classify, summarize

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

    def add_semantic_fixture(self):
        uid = 'female:sample'
        self.db.execute('INSERT INTO concept VALUES(?,?,?,?,?)',
                        (uid, 'female', 'sample', '示例标签', '示例標籤'))
        for alias in ('示例标签', '示例標籤'):
            self.db.execute('INSERT INTO alias VALUES(?,?,?,?,?)',
                            (utd.norm(alias), utd.fold(alias), uid, 'fixture', alias))
        for name in ('【作品甲】', '示例 标籤', '误判标签', '同名标签'):
            key = utd.fold(name)
            self.db.execute("INSERT INTO jm_observed VALUES('tag',?,1)", (name,))
            self.db.execute("INSERT INTO jm_term VALUES('tag',?,?,?,?,?)",
                            (name, name, key, key, '[]'))

    def test_semantic_threshold_and_shared_native_id(self):
        self.add_semantic_fixture()
        document = dict(model='fixture', threshold=0.90, direct_threshold=0.91, matches=[
            dict(name='【作品甲】', id='parody:c', namespace='parody', score=0.90),
            dict(name='示例 标籤', id='female:sample', namespace='female', score=0.92),
        ])
        jm.install_semantic(self.db, utd.fold, document)
        jm.install_semantic(self.db, utd.fold, document)
        result = utd.convert(self.db, 'auto', 'jm', '作品甲！')
        self.assertEqual(len(result['results']), 1)
        self.assertCountEqual(
            [(target['name'], target['kind']) for target in result['results'][0]['targets']],
            [('作品甲', 'translation'), ('【作品甲】', 'semantic')],
        )
        result = utd.convert(self.db, 'eh', 'jm', 'female:示例标签')
        self.assertEqual(result['results'][0]['targets'], [
            dict(name='示例 标籤', namespace='tag', kind='semantic', lossy=False),
        ])
        document['matches'][0]['score'] = 0.89
        with self.assertRaises(ValueError):
            jm.install_semantic(self.db, utd.fold, document)

    def test_semantic_review_and_coverage(self):
        self.add_semantic_fixture()
        scores = {
            '【作品甲】': {'parody:c': (0.91, '【作品甲】', '作品甲!')},
            '作品甲': {'parody:c': (0.92, '作品甲', '作品甲!')},
            '示例 标籤': {
                'female:sample': (0.91, '示例 标籤', '示例標籤'),
                'parody:c': (0.91, '示例 标籤', '作品甲!'),
            },
            '误判标签': {'female:sample': (0.91, '误判标签', '示例标签')},
        }
        matches, exact, review = classify(self.db, scores)
        self.assertEqual([(row['name'], row['id']) for row in matches],
                         [('【作品甲】', 'parody:c')])
        self.assertEqual([row['name'] for row in exact], ['作品甲'])
        self.assertEqual(len(review), 3)
        self.assertEqual(
            next(row for row in review if row['id'] == 'female:sample'
                 and row['name'] == '示例 标籤')['reasons'],
            ['multiple_semantic_concepts'],
        )
        stats = summarize(self.db, matches, exact, review)
        self.assertEqual(stats['tag']['review_names'], 2)
        self.assertEqual(stats['tag']['unmatched_names'], 4)
        self.assertEqual(stats['parody']['utd_concepts_covered'], 1)

    def test_semantic_install_requires_evidence(self):
        self.add_semantic_fixture()
        document = dict(model='fixture', threshold=0.90, direct_threshold=0.91, matches=[
            dict(name='误判标签', id='female:sample', namespace='female', score=0.91),
        ])
        with self.assertRaisesRegex(ValueError, 'unique alias evidence'):
            jm.install_semantic(self.db, utd.fold, document)


    def test_semantic_direct_threshold_allows_multiple_concepts(self):
        self.add_semantic_fixture()
        scores = {
            '作品甲': {'female:sample': (0.92, '作品甲', '示例标签')},
            '误判标签': {
                'female:sample': (0.94, '误判标签', '示例标签'),
                'parody:c': (0.93, '误判标签', '作品甲!'),
            },
        }
        matches, _, review = classify(self.db, scores)
        self.assertFalse(review)
        self.assertEqual(len(matches), 3)
        document = dict(model='fixture', threshold=0.90, direct_threshold=0.91, matches=matches)
        jm.install_semantic(self.db, utd.fold, document)
        self.assertEqual({row[0] for row in self.db.execute(
            "SELECT id FROM native WHERE site='jm' AND name='误判标签'"
        )}, {'female:sample', 'parody:c'})
        self.assertEqual({row[0] for row in self.db.execute(
            "SELECT kind FROM native WHERE site='jm' AND name='作品甲'"
        )}, {'translation', 'semantic'})
