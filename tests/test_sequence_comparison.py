import unittest

import numpy as np

from caveflow.sequence_comparison import compare, similarity, thirds


class Comparison(unittest.TestCase):
    def setUp(self):
        a = np.linspace(0, 9, 30)
        self.x = np.column_stack((a, np.sin(a), np.cos(2*a)))
        self.r = np.array([[0.,-1,0],[1,0,0],[0,0,1]])
        self.y = 2.5 * self.x @ self.r.T + [6,3,1]
        self.c = np.tile(np.eye(3), (30,1,1))
        self.d = self.r @ self.c
        self.i, self.j, _ = thirds(['A']*30, list(range(30)),range(30))

    def test_control(self):
        z = compare(self.x,self.y,self.c,self.d,self.i,self.j)
        np.testing.assert_allclose(z['percent'], 0, atol=1e-10)
        np.testing.assert_allclose(z['degrees'], 0, atol=1e-5)
        self.assertAlmostEqual(z['scale'],2.5)
        self.assertFalse(z['weak'])

    def test_bend(self):
        self.x[self.j] += [1,0,0]
        self.c[self.j] = self.r
        z = compare(self.x,self.y,self.c,self.d,self.i,self.j)
        np.testing.assert_allclose(z['residual'], [[0,2.5,0]]*10, atol=1e-10)
        np.testing.assert_allclose(z['degrees'], 90)

    def test_scale_drift(self):
        self.x[self.j] *= 1.1
        a = compare(self.x,self.y,self.c,self.d,self.i,self.j)
        b = compare(self.x,self.y,self.c,self.d,self.j,self.i)
        self.assertAlmostEqual(a['scale']/b['scale'],1.1)
        self.assertGreater(a['percent'].min(),1)

    def test_split(self):
        self.assertEqual(thirds('abaabb',[1,0,0,2,1,2],range(6),[2]),([1],[3,5],[2]))
        with self.assertRaises(ValueError):
            thirds('aaa',[1,2,3],[1,2,1])
        with self.assertRaises(ValueError):
            compare(self.x,self.y,self.c,self.d,self.i,[0])

    def test_geometry(self):
        with self.assertRaises(ValueError):
            similarity(np.eye(3)*0, np.eye(3))
        line = np.arange(9).reshape(3,3)
        with self.assertRaises(ValueError):
            similarity(line,line)
        self.assertGreater(np.linalg.det(similarity(self.x,-self.x)[1]),.999999)
        self.x[:,1:] *= .001
        self.assertTrue(compare(self.x,self.y,self.c,self.d,self.i,self.j)['weak'])
        with self.assertRaises(ValueError):
            compare(self.x,self.y,self.c,-self.d,self.i,self.j)
