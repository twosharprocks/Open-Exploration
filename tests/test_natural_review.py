"""Ordinary feature checks need neither targets nor raw photographs."""
from importlib.util import find_spec
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from caveflow import natural_review as nr
from caveflow.photopoint import Lens


def scene(folder,shift=0.,repeat=False,rotation_only=False,short=True):
    rng=np.random.default_rng(89)
    xyz=rng.uniform([-1.35,-1.05,3.5],[1.35,1.05,5.],(220,3))
    lens=Lens((960,720),1,(950.,950.,480.,360.))
    (folder/'cameras.bin').write_bytes(struct.pack('<QIIQQ4d',1,1,1,*lens.size,*lens.params))
    with (folder/'images.bin').open('xb') as out:
        out.write(struct.pack('<Q',6))
        for i in range(6):
            centre=0 if rotation_only else .12*(i-2)
            offset=centre+(shift if i==2 else 0)
            out.write(struct.pack('<I7dI',i+1,1,0,0,0,-offset,0,0,1))
            out.write(f'cam/photo{i}.jpg'.encode()+bytes(1))
            ids=list(range(220 if short and i in (0,2,5) else 130))
            if repeat and i==0:
                ids.append(3)
            out.write(struct.pack('<Q',len(ids)))
            for k in ids:
                p=xyz[k]-[centre,0,0]
                out.write(struct.pack('<2dQ',*lens.pixel(p[:2]/p[2]),k))


class NaturalReview(unittest.TestCase):
    def compare(self,trial=False,**kwargs):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)
            scene(path,**kwargs)
            before={p:p.read_bytes() for p in path.iterdir()}
            result=nr.analyse(path,test_poses=trial)
            json.dumps(result,allow_nan=False)
            self.assertEqual(before,{p:p.read_bytes() for p in path.iterdir()})
            return result

    def test_omit_and_rank(self):
        r=self.compare(repeat=True)
        self.assertEqual((r['tracks'],r['repeated'],r['eligible'],r['stable']),(220,1,129,129))
        self.assertEqual(r['tested'],129*6)
        self.assertNotIn(3,r['stable_ids'])
        self.assertEqual(r['flagged'],0)
        self.assertEqual(r['rows'][2]['partners'][0]['shared'],129)
        self.assertLess(r['rows'][2]['p90_px'],1e-6)

    def test_rotation_only(self):
        r=self.compare(rotation_only=True)
        self.assertEqual((r['tested'],r['flagged']),(0,6))
        self.assertEqual(r['rows'][0]['weak'],130)

    def test_lenses(self):
        for model,k in [(1,()),(4,(.05,.01,.002,.003)),(5,(.01,.01,.001,.001))]:
            lens=Lens((960,720),model,(920.,910.,480.,360.,*k))
            uv=np.array([[140.,125.],[480.,360.],[785.,398.]])
            np.testing.assert_allclose(nr._rays(lens,uv),[lens.ray(p) for p in uv],atol=1e-8)

    @unittest.skipUnless(find_spec("scipy"),"optional pose tests need SciPy")
    def test_independent_camera_and_separate_checks(self):
        r=self.compare(shift=.022,trial=True)
        row=r['rows'][2]
        q=row['trial']
        self.assertEqual(q['status'],'review')
        self.assertEqual(q['extra_n'],90)
        self.assertGreater(q['extra_before'][0],4.)
        self.assertLess(max(after[1] for after in q['extra_after']),1e-5)
        for fit in q['alternatives']:
            np.testing.assert_allclose(fit['centre'],np.zeros(3),atol=1e-6)
        held=self.compare(shift=.022,trial=True,short=False)['rows'][2]['trial']
        self.assertEqual((held['status'],held['extra_n']),('hold',0))

    def test_failed_extra_views(self):
        lens=Lens((960,720),1,(960.,960.,480.,360.))
        xyz=np.array([[x,y,4.] for x in (-1.,0.,1.) for y in (-1.,0.,1.)]*5)
        uv=lens.pixel(xyz[:,:2]/4)
        row=dict(trial=dict(status='review',alternatives=[
            dict(rotation=np.eye(3),centre=c) for c in ([0,0,0],[.1,0,0])]),reasons=[])
        nr._confirm(row,(lens,np.eye(3),np.zeros(3)),xyz,uv)
        self.assertEqual(row['trial']['status'],'hold')
