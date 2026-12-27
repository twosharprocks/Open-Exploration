import unittest
import numpy as np
from caveflow.sequence_parallax import intersect,triangulate,ranges


class Camera:
    def cam_from_img(self,p):
        return p/1000

    def img_from_cam(self,p):
        return p[:,:2]/p[:,2:]*1000

    def mean_focal_length(self):
        return 1000.


class TestParallax(unittest.TestCase):
    def test_outlier_and_degenerate_rays(self):
        c=np.array([[0,0,0],[1,0,0],[0,1,0],[0,0,1]])
        d=np.array([.5,.5,4])-c
        d[-1]=[1,0,0]
        score,x,mask=intersect(c,d,.002)
        self.assertEqual(score[0],3)
        np.testing.assert_allclose(x,[.5,.5,4])
        self.assertFalse(mask[-1])
        self.assertIsNone(intersect(c[:2],-d[:2],.002))
        self.assertIsNone(intersect(c[:2],np.tile(d[0],(2,1)),.002))
        self.assertIsNone(intersect(c[:2],[[0,0,100],[-1,0,100]],.002))

    def test_no_target_leakage(self):
        camera=Camera()
        poses={1:np.c_[np.eye(3),[1,0,0]],2:np.c_[np.eye(3),[-1,0,0]]}
        pixels={0:np.array([[40,30],[40.1,30.1]]),
                1:np.array([[250,0]]),2:np.array([[-250,0]])}
        links={1:[(0,0),(1,0)],2:[(0,0),(1,0)]}
        points=triangulate(0,poses,pixels,links,camera)
        self.assertEqual(len(points),1)
        self.assertEqual(points[0][4],0)
        np.testing.assert_allclose(points[0][1],[0,0,4],atol=1e-9)
        with self.assertRaises(ValueError):
            triangulate(0,poses,pixels,{0:[(0,0)]},camera)
        with self.assertRaises(ValueError):
            triangulate(0,poses,pixels,{1:[(0,0),(0,0)]},camera)

    def test_distance_bins(self):
        mat=np.c_[np.eye(3),np.zeros(3)]
        xyz=np.array([[0,0,1],[0,0,5]])
        values=ranges(mat,xyz,np.array([[3,4],[30,40]]),Camera(),5)
        self.assertEqual(values['near']['median'],5.)
        self.assertEqual(values['far']['median'],50.)
        self.assertEqual(values['all']['n'],2)
        with self.assertRaises(ValueError):
            ranges(mat,xyz,np.zeros((2,2)),Camera(),0)
