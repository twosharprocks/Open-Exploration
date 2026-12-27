import copy
from types import SimpleNamespace as Item
import unittest

import numpy as np

from caveflow.sequence_bridge import neighbours
from caveflow.sequence_decision import decide
from caveflow.sequence_bundle import (
    gate, one_to_one, pixel_error, ray_fit, representatives, span_split, split, stats,
)


class BundleTests(unittest.TestCase):
    def test_mutual_and_unique(self):
        self.assertEqual(one_to_one([(2,1),(1,1),(2,3),(4,2),(4,2)]), [(4,2)])

    def test_duplicate_families(self):
        aliases = [{1:1, 2:1, 3:3, 4:4}, {10:10,11:10,12:12}]
        rows = [('img10',2,10), ('img9',1,11), ('img1',3,12), ('img2',4,12)]
        self.assertEqual(representatives(rows,aliases), [('img9',1,11)])

    def test_minimum_both_sides(self):
        aliases = [{1:1}, {10:10}]
        rows = [('img1',1,10,'b1'),('img2',1,10,'b1')]
        self.assertEqual(representatives(rows,aliases,2), [])
        self.assertEqual(representatives(rows+[('img2',1,10,'b2')],aliases,2), [('img1',1,10)])

    def test_stratification(self):
        rows = [(str(i),i,i+10) for i in range(90)]
        train, test, _ = split(rows, 23)
        self.assertEqual(split(rows[::-1],23)[:2], (train,test))
        self.assertEqual(len(test),21)
        self.assertFalse({i for i,j in train} & {i for k,i,j in test})
        self.assertTrue(all(30*k<=i<30*(k+1) for k,i,j in test))

    def test_sparse(self):
        with self.assertRaises(ValueError):
            split([(str(i),i,i) for i in range(59)], 0)

    def test_contiguous_holdout_includes_alias(self):
        rows = [(str(i),i,i+100) for i in range(100)]
        family = {i:i for i in range(100)}
        family[1000] = 3
        def pt(pid):
            return Item(point3D_id=pid, has_point3D=lambda: True)
        images = {i:Item(name=str(i),has_pose=True,points2D=[pt(i)]) for i in range(100)}
        images[41].points2D.append(pt(1000))
        train,test,_ = span_split(rows,Item(images=images),family,('40','70'))
        self.assertEqual({i for k,i,j in test},set(range(40,71))|{3})
        self.assertEqual(len(train),68)

    def test_reverse_order_candidates(self):
        names = list('abcdefghij')
        pairs = [dict(a=n,b=m) for n,m in zip(names,reversed(names)) if n!='d']
        self.assertIn((3,6),neighbours(names,names,pairs,1))
        with self.assertRaises(ValueError):
            neighbours(names,names,pairs[:2],1)

    def test_evaluate_fresh_rays(self):
        target = np.array([2.,1.,5.])
        camera = Item(cam_from_img=lambda x:x, img_from_cam=lambda p:p[:2]/p[2])
        geo, images = {}, {}
        for i in range(4):
            centre = np.array([i,0.,0.])
            geo[i] = (np.column_stack([np.eye(3),-centre]),centre,camera)
            images[i] = Item(points2D=[Item(xy=camera.img_from_cam(target-centre))])
        obs = [(i,0) for i in range(4)]
        rec = Item(images=images)
        actual = ray_fit(obs[:3],geo,rec)
        np.testing.assert_allclose(actual,target)
        self.assertLess(pixel_error(actual,obs[-1:],geo,rec),1e-10)

    def test_no_bad_stats(self):
        for bad in ([],[np.inf],[np.nan]):
            with self.assertRaises(ValueError):
                stats(bad)

    def metrics(self,px,relative):
        item = dict(pixels=stats([px]),relative=stats([relative]))
        return dict(overall=item,thirds=[copy.deepcopy(item) for _ in range(3)],
                    controls_px=[stats([3]),stats([4])])

    def test_guard_blocks_aggregate_gain(self):
        a = self.metrics(50,.1)
        b = self.metrics(5,.01)
        self.assertFalse(gate(a,b))
        b['controls_px'][1]['p90'] *= 1.06
        self.assertIn('Within-camera regression B',gate(a,b))

    def test_absolute_limit(self):
        self.assertIn('Excessive pixels median',gate(self.metrics(300,.2),self.metrics(105,.04)))

    def test_behind_camera(self):
        b = self.metrics(3,.01)
        b['invalid'] = 1
        self.assertIn('Unprojectable cross-camera checks',gate(self.metrics(6,.02),b))

    def test_local_regression(self):
        b = self.metrics(3,.01)
        b['thirds'][0]['relative']['median'] = .05
        self.assertIn('Local regression 1 relative',gate(self.metrics(6,.02),b))

    def reports(self):
        data = dict(models=[0,1], streams=['x','y'], source_hashes=['a','b'],
                    links='links', anchor=None, refine=True, polish=False,
                    steps=60, min_views=2, hold_span=None, seed=23, tests=[[1,2,3]],
                    status='candidate', reasons=[], before=self.metrics(55,.1),
                    after=self.metrics(3,.01), result={'termination':'CONVERGENCE'},
                    output_hashes={'cameras.bin':'example'})
        return data, dict(data,seed=41,tests=[[4,5,6]]), dict(data,hold_span=['1','8'])

    def test_require_distinct_holdouts(self):
        a,b,c = self.reports()
        self.assertEqual(decide(a,b,c),[])
        with self.assertRaises(ValueError):
            decide(a,a,c)
        with self.assertRaises(ValueError):
            decide(a,b,dict(c,anchor='A'))

    def test_repeat_failure_veto(self):
        a,b,c = self.reports()
        b['after'] = self.metrics(12,.01)
        self.assertIn('repeat / Excessive pixels median',decide(a,b,c))
