from pathlib import Path
from tempfile import TemporaryDirectory
import json
import shutil
import sqlite3
import unittest
from PIL import Image
from caveflow.sequence import inventory, pairs, sha
from caveflow.sequence_graph import analyse, screen
from caveflow.sequence_review import coverage, runs


class SequenceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        for i in (11, 2, 3, 9, 1):
            Image.new('RGB',(40,32),(i*15,3,4)).save(self.path/f'f{i}.png')

    def test_natural_order(self):
        record = inventory(self.path)
        self.assertEqual([r['name'] for r in record['images']],
                         ['f1.png','f2.png','f3.png','f9.png','f11.png'])
        self.assertEqual(record['size'], [40,32])
        self.assertNotIn('center',record)

    def test_interval(self):
        for i in (10, 12):
            Image.new('RGB', (40, 32), (i*15, 3, 4)).save(self.path/f'f{i}.png')
        files = inventory(self.path, ('f2.png', 'f11.png'))['images']
        self.assertEqual([f['name'] for f in files], ['f2.png','f3.png','f9.png','f10.png','f11.png'])
        for span in [('f2.png', 'missing'), ('f11.png', 'f2.png'), ('f3.png','f10.png')]:
            with self.assertRaises(ValueError):
                inventory(self.path, span)

    def test_duplicate(self):
        shutil.copyfile(self.path/'f1.png',self.path/'copy.png')
        with self.assertRaisesRegex(ValueError,'Duplicate'):
            inventory(self.path)

    def test_mixed(self):
        Image.new('RGB',(32,40)).save(self.path/'other.png')
        with self.assertRaisesRegex(ValueError,'Split'):
            inventory(self.path)

    def test_prior_model_rejected(self):
        (self.path/'cameras.bin').touch()
        with self.assertRaises(ValueError):
            inventory(self.path)

    def test_pairs(self):
        self.assertEqual(list(pairs(list('abcd'),2)),
            [('a','b'),('a','c'),('b','c'),('b','d'),('c','d')])
        with self.assertRaises(ValueError):
            list(pairs(['a','b'],0))

    def test_spans(self):
        self.assertEqual(runs(list('abcdef'),set('acef')),
                         [['a','a',1],['c','c',1],['e','f',2]])

    def test_overlap_not_double_counted(self):
        s = coverage(list('abcdef'),[list('abc'),list('cde')])
        self.assertEqual(s['registered'],5)
        self.assertEqual(s['largest_fraction'],0.5)
        self.assertEqual(s['multiple'],['c'])
        self.assertEqual(s['unregistered'],[['f','f',1]])

    def test_no_fit(self):
        self.assertEqual(coverage(list('abc'),[])['registered'],0)
        with self.assertRaises(ValueError):
            coverage(list('abc'),[['d']])

    def test_weak_crossing(self):
        result = screen(list('abcd'),[('a','b',17),('c','b',19),('b','c',17),('c','d',9)])
        self.assertEqual(result['groups'],[3,1])
        self.assertEqual(result['edges'],2)
        self.assertEqual(result['isolated'],['d'])
        self.assertEqual(result['fragile_cuts'][-1]['pairs'],0)

    def test_wal_snapshot(self):
        p=self.path
        (p/'pairs.txt').write_text('a b\n')
        (p/'input.json').write_text(json.dumps(dict(images=[dict(name='a'),dict(name='b')],
                                                    pair_hash=sha(p/'pairs.txt'))))
        (p/'matches_importer.json').write_text('{"exit":0}')
        conn=sqlite3.connect(p/'images.db')
        try:
            conn.executescript('PRAGMA journal_mode=WAL; CREATE TABLE images(image_id,name);'
                               'CREATE TABLE two_view_geometries(pair_id,rows);'
                               "INSERT INTO images VALUES(1,'a'),(2,'b');"
                               'INSERT INTO two_view_geometries VALUES(2147483649,27);')
            conn.execute('DELETE FROM two_view_geometries')
            r=analyse(p)
            self.assertEqual([v['edges'] for v in r['checks']],[1,0,0])
        finally:
            conn.close()
        (p/'pairs.txt').write_text('b a\n')
        with self.assertRaisesRegex(ValueError,'Changed pair'):
            analyse(p)
