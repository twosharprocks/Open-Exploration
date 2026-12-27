import copy
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Struct

import numpy as np

from caveflow.sequence_batch import select_roots, support
from caveflow.sequence_discover import expand
from caveflow.sequence_network import compatible, eligible, similarity, identity, assemble
from caveflow.sequence_edge import interval, rigid_gate
from caveflow.__main__ import write


def metrics(px=4):
    measures=dict(pixels=dict(median=px,p90=px*2),relative=dict(median=.01,p90=.02))
    return dict(overall=measures,thirds=[copy.deepcopy(measures) for i in range(3)],
                controls_px=[dict(median=2,p90=4)]*2,invalid=0)


def edge():
    result=dict(streams=['a','b'],models=[0,1],span=['start','end'],status='similarity',
                reasons=[],rocks=100,trials=[])
    for k in range(3):
        result['trials'].append(dict(seed=k,train=[(i,i) for i in range(45)],
            tests=[(i//5,i+45+20*k,i+45+20*k) for i in range(15)],before=metrics()))
    return result


class NetworkTests(unittest.TestCase):
    def test_neighbours_bounded(self):
        left=[(0,'one'),(0,'two'),(0,'three')]
        b=[(1,'end'),(1,'last')]
        self.assertEqual(expand([(left[0],b[1])],left,b,1),{(i,j) for i in left[:2] for j in b})

    def test_minimum_distinct(self):
        self.assertEqual(1,support({'pairs':[dict(a=i,b=1) for i in range(100)]}))

    def test_span_selection(self):
        rows=[(f'f{i}',1,2) for i in range(1,13)]
        self.assertEqual(interval(rows[::-1]),['f6','f7'])
        with self.assertRaises(ValueError):
            interval(rows[:5])

    def test_already_consistent(self):
        self.assertEqual([],rigid_gate(metrics()))
        self.assertTrue(eligible(edge()))

    def test_bad_local_fit(self):
        x=edge()
        x['trials'][2]['before']['thirds'][0]['pixels']['median']=11
        self.assertFalse(eligible(x))

    def test_no_repeat(self):
        x=edge()
        x['trials'][1]=x['trials'][0]
        self.assertFalse(eligible(x))

    def test_track_leak(self):
        x=edge()
        x['trials'][1]['tests'][0]=(0,100,41)
        with self.assertRaises(ValueError):
            eligible(x)

    def test_unique_root(self):
        x=edge()
        x['status']='adjusted'
        for t in x['trials']:
            t['solver']=dict(termination='CONVERGENCE')
            t['after']=metrics()
            for key in t['before']['overall'].values():
                for f in key:
                    key[f]*=3
        y=dict(x,models=[0,2],rocks=120)
        self.assertEqual([k for k,_ in select_roots(set(),[('small',x),('large',y)])],['large'])
        self.assertEqual(list(select_roots({('a',0)},[('large',y)])),[])

    def test_duplicate_exposures(self):
        self.assertTrue(compatible(dict(count=0)))
        self.assertFalse(compatible(dict(count=2,max_relative=.01,max_degrees=.1)))
        self.assertTrue(compatible(dict(count=10,max_relative=.01,max_degrees=.5)))
        self.assertFalse(compatible(dict(count=10,max_relative=.01,max_degrees=2)))
        self.assertFalse(compatible(dict(count=10,max_relative=.03,max_degrees=.1)))

    def test_no_reflection(self):
        with self.assertRaises(ValueError):
            similarity(Struct(),dict(initial=dict(rotation=np.diag([1,1,-1]),scale=1.,translation=[0]*3)))

    def test_distinct_calibrations(self):
        self.assertNotEqual(identity('s',1,{'cameras':'A'}),identity('s',1,{'cameras':'B'}))
        with self.assertRaises(ValueError):
            identity('s',1,{})

    def test_reject_unknown_sources(self):
        with TemporaryDirectory() as folder:
            path=Path(folder)
            write(path/'recipe.json',dict(streams={'../bad':'x'}))
            with self.assertRaises(ValueError):
                assemble(path/'recipe.json',path/'out')
            self.assertFalse((path/'out').exists())
