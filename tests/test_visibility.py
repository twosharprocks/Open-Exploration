import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from PIL import Image

from caveflow import visibility as v


class TestVisibility(unittest.TestCase):
    def test_projection(self):
        image, indices = v.rasterize((1, 2), [[-.5, 0], [.4, 0], [.5, 0],
                                             [1.5, 0], [np.nan, 0], [0, 0]],
                                     [8, 3, 2, 1, 4, -1])
        np.testing.assert_array_equal(indices, [0, 0, 1, -1, -1, -1])
        np.testing.assert_array_equal(image, [[3, 2]])
        with self.assertRaises(ValueError):
            v.rasterize((1, 1), [[1]], [1])

    def test_depth_classes(self):
        obs = [[8, 9, 10, 11, np.nan, -4, 0]]
        points = [[i, 0] for i in range(8)]+[[2, 0]]
        result = v.screen(points, [10]*8+[13], obs, radius=0, min_support=1)
        np.testing.assert_array_equal(result.status, [v.FOREGROUND, v.NEAR,
            v.CONSISTENT, v.FAR, v.UNKNOWN, v.UNKNOWN, v.UNKNOWN, v.OUTSIDE, v.HIDDEN])
        np.testing.assert_allclose(result.relative[:4], [-.2, -.1, 0, .1])
        np.testing.assert_array_equal(result.usable, [[0, 1, 1, 1, 0, 0, 0]])
        self.assertEqual(result.counts()["unknown"], 3)
        self.assertEqual(result.foreground.sum(), 1)

    def test_conflicting_pixel(self):
        result = v.screen([[0, 0]]*2, [10, 10.4], [[8.7]], radius=0, min_support=1)
        self.assertFalse(result.usable.any())
        self.assertFalse(v.shared_rays(result, result).any())
        self.assertTrue(result.foreground[0, 0])

    def test_edges_and_views(self):
        def check(row):
            return v.screen([[1, 0]], [10], [row])
        edge = check([4, 4, 10])
        hole = check([4, 4, np.nan])
        self.assertEqual(edge.status[0], v.BOUNDARY)
        self.assertEqual(hole.status[0], v.UNKNOWN)
        self.assertEqual(hole.support[0], 2)
        near, far = check([9]*3), check([11]*3)
        self.assertTrue(v.shared_rays(near, far)[0])
        self.assertFalse(v.shared_rays(near, far, edge)[0])
        with self.assertRaises(ValueError):
            v.shared_rays()

    def test_reciprocal(self):
        b = [[1, 0], [1, 0], [0, 0], [1.1, 0], [0, np.nan]]
        result = v.cycle_mask(np.zeros((5, 2)), b, [True, False, True, True, True],
                              [True, True, False, True, True], max_error=1)
        np.testing.assert_array_equal(result, [True, False, False, False, False])
        with self.assertRaises(ValueError):
            v.cycle_mask([[1, 1]], [[2, 2]], [True], [np.nan], max_error=1)

    def test_parameters(self):
        for options in (dict(radius=6), dict(min_support=10), dict(edge_spread=0),
                        dict(tolerance=.16), dict(foreground_gap=np.nan)):
            with self.assertRaises(ValueError):
                v.screen([[0, 0]], [10], [[9]], **options)

    def test_report(self):
        with TemporaryDirectory() as d:
            source = Path(d)/"test.npz"
            out = Path(d)/"check"
            np.savez(source, uv=[[0, 0]], distance=[5], observed=[[3, 3], [3, 3]])
            original = source.read_bytes()
            v.run(source, out)
            report = json.loads((out/"report.json").read_bytes())
            self.assertEqual(report["counts"]["foreground"], 1)
            self.assertEqual(report["options"]["min_support"], 3)
            with Image.open(out/"foreground.png") as im:
                self.assertEqual(im.getpixel((0, 0)), 255)
            with self.assertRaises(FileExistsError):
                v.run(source, out)
            self.assertEqual(source.read_bytes(), original)
