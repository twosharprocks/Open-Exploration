import unittest
import numpy as np
from caveflow.sequence_links import spread
from caveflow.sequence_check import compare, fit


class HeldOutTests(unittest.TestCase):
    def observations(self):
        rng = np.random.default_rng(42)
        xyz = rng.normal(size=(72,3))
        return [(str(i//8), str(20+i//8), i, i+100, x, 2*x+3, 8.)
                for i,x in enumerate(xyz)]

    def test_similarity(self):
        result = compare(self.observations())
        self.assertEqual(len(result),3)
        for fold in result:
            self.assertAlmostEqual(fold['scale_ratio'],2)
            self.assertLess(fold['p90_fraction'],1e-9)
            self.assertEqual(fold['test'],24)

    def test_local_drift(self):
        rows=self.observations()
        for row in rows[48:]:
            row[5][0] += 1.
        self.assertAlmostEqual(compare(rows)[-1]['median_fraction'],.125)

    def test_track_leakage(self):
        rows=self.observations()
        rows=[(a,b,i%8,j,x,y,d) for a,b,i,j,x,y,d in rows]
        for fold in compare(rows):
            self.assertEqual(fold['train'],0)
            self.assertNotIn('scale_ratio',fold)

    def test_repeat_view_leakage(self):
        rows=[(a,'only',i,j,x,y,d) for a,b,i,j,x,y,d in self.observations()]
        self.assertFalse(any('scale_ratio' in fold for fold in compare(rows)))

    def test_line_degenerate(self):
        x=np.arange(90).reshape(-1,3).astype(float)
        self.assertIsNone(fit(x,x,.5))

    def test_image_spread(self):
        self.assertEqual(spread([[8,8],[20,12],[75,78],[99,99]],[100,100]),2)
