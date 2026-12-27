import unittest
import numpy as np

from caveflow import sequence_gap as gap
from caveflow import sequence_recover as recovery
from caveflow import sequence_flanks as flanks
from caveflow.sequence_candidates import match

try:
    import pycolmap as pc
except ImportError:
    pc=None


class TestScreen(unittest.TestCase):
    def test_edges_and_ends(self):
        names=list('abcdefgh')
        placed=set('bdeg')
        poses={k:dict(reasons=[],matrix=True) for k in names}
        checks=[dict(first=a,second=b,ok=True) for a,b in zip(names,names[1:])]
        checks[5]['ok']=False
        res=gap.screen(names,placed,poses,checks)
        self.assertEqual([row['status'] for row in res],['hold','candidate','hold','hold'])
        self.assertEqual([row['missing'] for row in res],[['a'],['c'],['f'],['h']])

    def test_no_partial_bridge(self):
        poses={k:dict(reasons=[],matrix=True) for k in 'abcd'}
        checks=[dict(first=a,second=b,ok=True) for a,b in zip('abc','bcd')]
        def result():
            return gap.screen(list('abcd'),set('ad'),poses,checks)[0]['status']
        self.assertEqual(result(),'candidate')
        poses['d']['reasons'].append('Bad flank')
        self.assertEqual(result(),'hold')
        poses['d']['reasons'].clear()
        checks.pop(1)
        self.assertEqual(result(),'hold')

    def test_independent_aliases(self):
        xy=np.array([[1,1],[1.1,1.2],[2,2],[3,3]])
        raw=np.array([[0,2],[1,0],[2,2],[3,3]])
        self.assertEqual(flanks.independent_pairs(xy,xy,raw).tolist(),[[0,2],[3,3]])
        self.assertEqual(flanks.reserve([[k,k] for k in range(4)],xy,[0,2]),[(3,3)])

    def test_repeat_orientations(self):
        rows=np.array([[3,1,1,12,1,2,.77],[3,1,1,12,1,3,.77],
                       [4,2,2,14,1,4,.78],[4,2,2,14,2,4,.81],
                       [5,3,3,15,2,5,.60],[7,3.2,3.2,16,3,1,.64]])
        self.assertEqual(recovery.unique_hits(rows,{12:12,14:14,15:14,16:16}),[(5,15,14)])
        self.assertEqual(recovery.unique_hits(rows[:4],{12:12,14:14}),[(4,14,14)])
        self.assertEqual(recovery.split([1,2,1])[0],recovery.split([1])[0])

    def test_empty_and_small(self):
        pose,ok=recovery.solve(None,np.empty((0,3)),np.empty((0,2)),[])
        self.assertFalse(ok.any())
        self.assertIn('No pose',pose['reasons'])

    def test_descriptor_retrieval(self):
        try:
            import cv2
        except ImportError:
            self.skipTest('OpenCV unavailable')
        rng=np.random.default_rng(3)
        desc=rng.integers(256,size=(80,128),dtype=np.uint8)
        xy=rng.random((80,2))
        hit=match(xy,desc,np.array([[3,11,7]]),desc[4:5].astype(np.float32))
        self.assertEqual(hit.shape,(1,7))
        self.assertEqual(hit[0,[0,3,4,5]].tolist(),[4,3,11,7])


@unittest.skipIf(pc is None,'Requires pycolmap')
class TestResection(unittest.TestCase):
    def setUp(self):
        self.cam=pc.Camera(camera_id=1,model='RADIAL',width=1500,height=1100,
                           params=np.array([950.,750,550,-.05,.01]))
        self.xyz=np.random.default_rng(23).uniform([-2,-1.6,4],[2,1.6,7],(180,3))
        self.a=np.column_stack((np.eye(3),np.zeros(3)))
        self.b=np.column_stack((np.eye(3),[-.5,.05,.02]))
        self.u=self.cam.img_from_cam(self.xyz)
        self.v=self.cam.img_from_cam(self.xyz+self.b[:,3])

    def test_robust_pose(self):
        v=self.v.copy()
        v[:50]=v[:50][::-1]
        result,good=recovery.solve(self.cam,self.xyz,v,range(len(v)),True)
        self.assertFalse(result['reasons'])
        np.testing.assert_allclose(result['matrix'],self.b,atol=.001)
        self.assertGreaterEqual(good.sum(),130)

    def test_wrong_pose_and_cheirality(self):
        def check(b):
            return flanks.check(self.a,b,self.u,self.v,self.cam)['ok']
        self.assertTrue(check(self.b))
        self.assertFalse(check(self.a))
        other=self.b.copy()
        other[:,3]*=-1
        self.assertFalse(check(other))
        other[:,3]=[0,-.5,.1]
        self.assertFalse(check(other))

    def test_conflicting_families(self):
        uv=self.u.copy()
        flags=recovery.split(range(len(uv)))
        uv[flags==1]=self.v[flags==1]
        result,_=recovery.solve(self.cam,self.xyz,uv,range(len(uv)))
        self.assertIn('Split poses diverge',result['reasons'])

    def test_unobserved_side_rejected(self):
        raw=np.array([[i,i] for i in range(14)])
        res=flanks.judge(({},self.u),({},self.v),raw,None,self.cam)
        self.assertFalse(res['ok'])
        self.assertEqual(res['distinct'],14)
