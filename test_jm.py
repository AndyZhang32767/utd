import sqlite3, unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import utd, jm
from jm_semantic import classify, summarize
from export_native import export_jm_ignore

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
        document = dict(model='fixture', thresholds=jm.SEMANTIC_THRESHOLDS, matches=[
            dict(name='【作品甲】', id='parody:c', namespace='parody', score=0.948280),
            dict(name='示例 标籤', id='female:sample', namespace='female', score=0.96),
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
        document['matches'][0]['score'] = 0.948279
        with self.assertRaises(ValueError):
            jm.install_semantic(self.db, utd.fold, document)

    def test_semantic_filter_and_coverage(self):
        self.add_semantic_fixture()
        scores = {
            '【作品甲】': {'parody:c': (0.948280, '【作品甲】', '作品甲!')},
            '作品甲': {'parody:c': (0.99, '作品甲', '作品甲!')},
            '示例 标籤': {'female:sample': (0.953999, '示例 标籤', '示例標籤')},
            '误判标签': {'language:chinese': (0.99, '误判标签', '中文')},
        }
        matches, exact, review = classify(self.db, scores)
        self.assertEqual([(row['name'], row['id']) for row in matches],
                         [('【作品甲】', 'parody:c')])
        self.assertEqual([row['name'] for row in exact], ['作品甲'])
        self.assertEqual([row['reasons'] for row in review], [['restricted_native_spelling']])
        stats = summarize(self.db, matches, exact, review)
        self.assertEqual(stats['tag']['review_names'], 1)
        self.assertEqual(stats['tag']['unmatched_names'], 6)
        self.assertEqual(stats['parody']['utd_concepts_covered'], 1)

    def test_semantic_threshold_allows_multiple_concepts(self):
        self.add_semantic_fixture()
        scores = {
            '作品甲': {'female:sample': (0.96, '作品甲', '示例标签')},
            '误判标签': {
                'female:sample': (0.96, '误判标签', '示例标签'),
                'parody:c': (0.955, '误判标签', '作品甲!'),
            },
        }
        matches, _, review = classify(self.db, scores)
        self.assertFalse(review)
        self.assertEqual(len(matches), 3)
        document = dict(model='fixture', thresholds=jm.SEMANTIC_THRESHOLDS, matches=matches)
        jm.install_semantic(self.db, utd.fold, document)
        self.assertEqual({row[0] for row in self.db.execute(
            "SELECT id FROM native WHERE site='jm' AND name='误判标签'"
        )}, {'female:sample', 'parody:c'})
        self.assertEqual({row[0] for row in self.db.execute(
            "SELECT kind FROM native WHERE site='jm' AND name='作品甲'"
        )}, {'translation', 'semantic'})


    def test_character_semantic_threshold(self):
        self.add_semantic_fixture()
        matches, _, _ = classify(self.db, {
            '示例 标籤': {'character:d': (0.969, '示例 标籤', '未采集角色')},
            '误判标签': {'character:d': (0.968999, '误判标签', '未采集角色')},
        })
        self.assertEqual([row['name'] for row in matches], ['示例 标籤'])
        document = dict(model='fixture', thresholds=jm.SEMANTIC_THRESHOLDS, matches=matches)
        jm.install_semantic(self.db, utd.fold, document)
        result = utd.convert(self.db, 'eh', 'jm', 'character:未采集角色')
        self.assertEqual(result['results'][0]['targets'], [
            dict(namespace='character', name='示例 标籤', kind='semantic', lossy=False),
        ])
        matches[0]['score'] = 0.968999
        with self.assertRaisesRegex(ValueError, 'outside accepted range'):
            jm.install_semantic(self.db, utd.fold, document)


    def test_export_jm_ignore(self):
        self.add_semantic_fixture()
        jm.install_semantic(self.db, utd.fold, dict(model='fixture', thresholds=jm.SEMANTIC_THRESHOLDS,
            matches=[dict(name='【作品甲】', id='parody:c', namespace='parody', score=0.96)]))
        # A source author with the same spelling is independent of the raw tag.
        self.db.execute("INSERT INTO native VALUES('jm','artist','同名标签','artist:a','translation')")
        with TemporaryDirectory() as folder:
            source = Path(folder) / 'source.sqlite'
            destination = source.with_name('JM_ignore.sqlite')
            self.db.commit()
            with closing(sqlite3.connect(source)) as copy:
                self.db.backup(copy)
            export_jm_ignore(source, destination)
            with closing(sqlite3.connect(destination)) as result:
                self.assertCountEqual(
                    result.execute('SELECT ns,name,albums FROM JM_ignore').fetchall(),
                    [('tag', '未收录标签', 1), ('tag', '示例 标籤', 1),
                     ('tag', '误判标签', 1), ('tag', '同名标签', 1)],
                )
