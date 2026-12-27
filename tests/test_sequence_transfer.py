import unittest

import numpy as np
from importlib.util import find_spec

if find_spec('pycolmap') and find_spec('scipy'):
    import pycolmap as pc
    from scipy.spatial.transform import Rotation
    from caveflow import sequence_transfer as transfer
else:
    pc=None


@unittest.skipIf(pc is None, 'Requires pycolmap and scipy')
class TestTransfer(unittest.TestCase):
    def fixture(self,shift=0):
        camera=pc.Camera(model='RADIAL',width=4000,height=3000,params=[2100,2000,1500,-.02,.001])
        rotation=Rotation.from_rotvec([.04,-.06,.14]).as_matrix()
        scale=1.8
        points=np.random.default_rng(16).uniform([-1,-1,5],[1,1,10],(160,3))
        sides={'left':[],'right':[]}
        for i in range(10):
            name='left' if i<5 else 'right'
            translation=np.array([1.,-1.,.1])
            if name=='right':
                translation[1]+=shift
            x=np.array([.25*i-1,.15*(i%2),.06*(i%3)])
            sides[name].append(dict(name=str(i),local=np.c_[np.eye(3),-x],
                placed=np.c_[rotation.T,-scale*x-rotation.T@translation],
                xyz=points,uv=camera.img_from_cam(points-x),camera=camera,
                families=np.arange(len(points))))
        return sides

    def test_transfer_with_shared_tracks(self):
        tests=transfer.audit(self.fixture())
        for record in tests.values():
            self.assertAlmostEqual(record['scale'],1.8)
            for check in record['checks'].values():
                self.assertTrue(check['passed'])
                self.assertEqual(check['held_families'],40)
                self.assertEqual(check['px']['n'],200)
        gaps=transfer.compare_centres(tests,{'gap':dict(centre=[0,0,0],range_units=4)})
        self.assertAlmostEqual(gaps['photos']['gap']['range_fraction'],0)

    def test_incompatible_sides(self):
        tests=transfer.audit(self.fixture(.6))
        for side in ('left','right'):
            self.assertTrue(tests[side]['checks'][side]['passed'])
            self.assertFalse(tests['joint']['checks'][side]['passed'])
        self.assertFalse(tests['left']['checks']['right']['passed'])
        gaps=transfer.compare_centres(tests,{'gap':dict(centre=[0,0,0],range_units=4)})
        self.assertAlmostEqual(gaps['photos']['gap']['range_fraction'],.6/(4*1.8))

    def test_missing_controls(self):
        rows=self.fixture()['left']
        t=transfer.fit(rows)
        self.assertFalse(transfer.measure(rows,t,set(range(140)))['passed'])
        rows[0]['families']+=200
        self.assertFalse(transfer.measure(rows,t,set(range(200,360)))['passed'])
        self.assertFalse(transfer.measure(rows,t,set(range(360)))['passed'])

    def test_insufficient_views(self):
        sides=self.fixture()
        sides['left'].pop()
        with self.assertRaises(ValueError):
            transfer.audit(sides)
