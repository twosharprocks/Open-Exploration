import unittest
from types import SimpleNamespace

import numpy as np

from caveflow import sequence_multi as multi

try:
    import pycolmap as pc
except ImportError:
    pc=None


class MultiTests(unittest.TestCase):
    def test_closure_veto(self):
        row=dict(left='a',right='b',invalid=0,pixels=dict(median=9,p90=25,n=30))
        self.assertFalse(multi.closure_failures([row]))
        row['pixels']['p90']=26
        self.assertTrue(multi.closure_failures([row]))
        row['pixels']['n']=29
        self.assertFalse(multi.closure_failures([row]))

    def test_reverse(self):
        data=dict(streams=['b','a'],models=[2,1],pairs=[
            dict(a='B.jpg',b='A.jpg',pixels=[[1,2,3,4]])])
        r=multi.orient(data,'a',1,'b',2,'fixed')[0]
        self.assertEqual((r['a'],r['b']),('A.jpg','fixed/B.jpg'))
        np.testing.assert_equal(r['pixels'],[[3,4,1,2]])
        with self.assertRaises(ValueError):
            multi.orient(data,'a',2,'b',1,'fixed')

    def test_ambiguous(self):
        def rows(i,j):
            return [('1',i,j,'a'),('2',i,j,'b')]
        f=[{1:1,2:1,3:3,4:4},{10:10,11:11,12:12}]
        a=rows(1,10)+rows(3,12)
        b=rows(2,11)+rows(3,12)+[('1',4,11,'a')]
        result=multi.partition({'a':a,'b':b},f)
        self.assertEqual(result,{'a':[('1',3,12)],'b':[]})

    def test_withhold_whole_short_route(self):
        pts=[SimpleNamespace(point3D_id=n,has_point3D=lambda:True) for n in range(36)]
        rec=SimpleNamespace(images={n:SimpleNamespace(name=str(n),points2D=pts[n::4]) for n in range(4)})
        rows=[(str(n%4),n,n+50) for n in range(36)]
        family={n:n for n in range(36)}
        windows,held=multi.spans({'short':rows},rec,family)
        self.assertEqual(windows['short'],['0','3'])
        train,test=multi.blocked(rows,family,held)
        self.assertEqual(len(train),0)
        self.assertEqual(len(test),36)

    def test_partial_holdout_alias(self):
        rows=[(str(i),i,i+100) for i in range(100)]
        family={i:i for i in range(100)}
        family[3]=33
        train,test=multi.blocked(rows,family,set(range(30,60)))
        self.assertEqual(len(test),31)
        self.assertNotIn((3,103),train)
        with self.assertRaises(ValueError):
            multi.blocked(rows,family,{33})

    def test_repeated_controls_veto(self):
        def report(px):
            scores=dict(pixels=dict(median=px,p90=2*px),relative=dict(median=.01*px,p90=.02*px))
            return dict(overall=scores,thirds=[scores]*3,invalid=0,controls_px=[])
        routes={'a':dict(before=report(2),after=report(1))}
        base=dict(median=2,p90=4)
        def reasons(control):
            return multi.validate(routes,base,control,{'termination':'CONVERGENCE'})
        self.assertEqual(reasons(base),[])
        self.assertTrue(reasons(dict(base,p90=4.3)))
        routes['b']=dict(before=report(10),after=report(5))
        self.assertTrue(any(r.startswith('b /') for r in reasons(base)))


@unittest.skipIf(pc is None,'Requires pycolmap')
class BundleFixture(unittest.TestCase):
    def model(self, offset=0.):
        rec=pc.Reconstruction()
        camera=pc.Camera(camera_id=1,model='RADIAL',width=1000,height=800,
                         params=np.array([600,500,400,0,0.]))
        rec.add_camera_with_trivial_rig(camera)
        xyz=np.random.default_rng(9).uniform([-1,-1,4],[1,1,6],(60,3))
        for i in range(1,5):
            pos=np.array([i/5,0.,0.])
            uv=camera.img_from_cam(xyz-pos)
            image=pc.Image(name=f'image-{i}',image_id=i,camera_id=1,keypoints=uv)
            pose=pc.Rigid3d(pc.Rotation3d(),-pos+[0,offset,0])
            rec.add_image_with_trivial_frame(image,pose)
        for n,x in enumerate(xyz):
            rec.add_point3D(x,pc.Track([pc.TrackElement(i,n) for i in range(1,5)]))
        return rec

    def test_synthetic_pose_recovery(self):
        fixed=self.model()
        moving=self.model(.04)
        targets={pid:pid for pid in fixed.points3D}
        result=multi.optimize(pc,moving,targets,False)
        self.assertEqual(result['termination'],'CONVERGENCE')
        for i,im in moving.images.items():
            np.testing.assert_allclose(im.projection_center(),fixed.images[i].projection_center(),atol=1e-5)

    def test_fixed_views(self):
        fixed=self.model()
        before=pc.Reconstruction(fixed)
        moving=self.model(.04)
        for im in moving.images.values():
            im.name='moving/'+im.name
        targets={pid:pid for pid in fixed.points3D}
        result=multi.image_solve(pc,moving,fixed,targets,False,dict.fromkeys(targets,1))
        self.assertEqual(result['termination'],'CONVERGENCE')
        multi.verify_base(before,fixed)
        for i,im in moving.images.items():
            np.testing.assert_allclose(im.projection_center(),fixed.images[i].projection_center(),atol=1e-5)

    def test_immutable_copy(self):
        fixed=self.model()
        modified=pc.Reconstruction(fixed)
        multi.verify_base(fixed,modified)
        modified.points3D[1].xyz=np.zeros(3)
        with self.assertRaises(ValueError):
            multi.verify_base(fixed,modified)
