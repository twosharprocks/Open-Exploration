import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from caveflow.trajectory_review import scan, main, analyse, load


def poses(n=30):
    data = []
    for i in range(n):
        x = np.array([i, 2*np.sin(i), np.cos(.5*i)])
        data.append(dict(stream='a', photo=f'a/{i}.jpg', time=i,
                         x=x, rx=np.eye(3), y=3*x+5, ry=np.eye(3)))
    return data


def write_csv(path, rows):
    with path.open('x', newline='') as f:
        w = csv.writer(f)
        w.writerow(['photo','stream','x','y','z']+[f'r{i}{j}' for i in range(3) for j in range(3)])
        for r in rows:
            w.writerow([r['photo'], r['stream'], *r['x'], *r['rx'].ravel()])


class TrajectoryTests(unittest.TestCase):
    def test_similarity_and_order(self):
        rows = poses()
        rot = np.array([[0,-1,0],[1,0,0],[0,0,1]])
        for row in rows:
            row.update(y=rot @ row['y'], ry=rot)
        result = scan(rows[::-1])
        self.assertEqual(result['flagged'], 0)
        self.assertFalse(result['summary']['review_scale'])
        self.assertAlmostEqual(result['summary']['forward']['scale'], 3)
        self.assertEqual(result['rows'][0]['photo'], rows[0]['photo'])

    def test_compression_and_rotation(self):
        rows = poses()
        for r in rows[19:]:
            r['x'] = rows[18]['x'] + .5*(r['x']-rows[18]['x'])
        rows[5]['rx'] = np.diag([-1,-1,1])
        report = scan(rows)
        self.assertTrue(report['summary']['review_scale'])
        self.assertIn('orientation', report['rows'][5]['reasons'])
        self.assertIn('compressed run', report['rows'][-1]['reasons'])
        self.assertIn('held position', report['rows'][-1]['reasons'])
        self.assertAlmostEqual(report['rows'][-1]['five_step_ratio'], .5)

    def test_single_and_stream_break(self):
        rows = poses()
        for r in rows:
            del r['y'],r['ry']
        rows[1]['x'] = rows[0]['x']
        rows[9]['x'] *= 12
        rows[10]['stream'] = 'b'
        report = scan(rows)
        self.assertIn('stationary step',report['rows'][1]['reasons'])
        self.assertIn('long relative step',report['rows'][9]['reasons'])
        self.assertEqual(report['rows'][-1]['reasons'],['isolated'])
        self.assertFalse(report['paired'])

    def test_degenerate(self):
        rows = poses()
        for i,r in enumerate(rows):
            r['x'] = np.array([i,0,0])
        self.assertIn('insufficient',scan(rows)['summary'])
        rows[2]['x'] = [0,0,np.nan]
        with self.assertRaises(ValueError):
            scan(rows)
        with self.assertRaises(ValueError):
            scan(poses(),step_factor=1)
        with self.assertRaises(ValueError):
            scan(poses()*2)

    def test_cli_pair_and_protection(self):
        with TemporaryDirectory() as tmp:
            a,b,c = (Path(tmp)/p for p in ['one.csv','two.csv','result.json'])
            rows = poses()
            write_csv(a,rows)
            rows[0]['photo'] = 'b/0.jpg'
            write_csv(b,rows[::-1])
            original = a.read_bytes()
            with patch('sys.argv',['review',str(a),str(c),'--second',str(b)]):
                main()
                with self.assertRaises(FileExistsError):
                    main()
            result = json.loads(c.read_text())
            self.assertEqual(result['unmatched'],[1,1])
            self.assertEqual(result['flagged'],0)
            self.assertEqual(original,a.read_bytes())

    def test_csv_errors(self):
        with TemporaryDirectory() as tmp:
            a,b,c = (Path(tmp)/p for p in ['one.csv','two.csv','three.csv'])
            a.write_text('photo,x\na,0\n')
            write_csv(b,poses()*2)
            write_csv(c,poses(2))
            for f in (a,b):
                with self.assertRaises(ValueError):
                    load(f)
            with self.assertRaises(ValueError):
                analyse(c,c)
