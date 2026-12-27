import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from caveflow import sequence_stability as st
from caveflow import sequence_unplaced as un


class Stability(unittest.TestCase):
    def setUp(self):
        self.old = self.values(12)
        self.new = self.values(8)

    @staticmethod
    def values(target, near=3):
        return {"wall": {str(i): target for i in range(15)},
                "near": {str(i): near for i in range(15)}}

    def check(self, **trials):
        return st.assess(self.old, trials, target="wall")["status"]

    def test_controls(self):
        self.assertEqual(self.check(a=self.new, b=self.values(7)), "review")
        self.assertEqual(self.check(a=self.new), "hold")
        self.assertEqual(self.check(a=self.new, b=self.values(7, 3.2)), "hold")
        self.assertEqual(self.check(a=self.new, b=self.values(11)), "hold")

    def test_tail_and_invalid(self):
        for value in (20, 1e9):
            row = self.values(7)
            for i in range(3):
                row["near"][str(i)] = value
            self.assertEqual(self.check(a=self.new, b=row), "hold")

    def test_sparse(self):
        for data in (self.old, self.new):
            data["wall"] = {"x": 1}
        self.assertEqual(self.check(a=self.new, b=self.new), "hold")

    def test_changed_ids(self):
        self.new["wall"]["dropped"] = self.new["wall"].pop("1")
        with self.assertRaises(ValueError):
            self.check(a=self.new, b=self.new)
        with self.assertRaises(ValueError):
            self.check(a={"near": self.new["near"]})

    def test_report(self):
        with TemporaryDirectory() as d:
            folder = Path(d)
            file = folder/"source.json"
            file.write_text(json.dumps(dict(baseline=self.old, target="wall",
                                            trials=dict(a=self.new, b=self.values(7)))))
            self.assertEqual(st.run(file, folder/"run")["status"], "review")
            with self.assertRaises(FileExistsError):
                st.run(file, folder/"run")
            file.write_text('{"trial": 1, "trial": 2}')
            with self.assertRaises(ValueError):
                st.run(file, folder/"duplicate")

    def test_bad_inputs(self):
        for x in (float("nan"), float("inf"), True, -1):
            with self.assertRaises(ValueError):
                self.check(a=self.values(x))


class Unplaced(unittest.TestCase):
    def test_unambiguous(self):
        xy = np.array([[1., 2.], [1.1, 2.1], [4., 5.], [7., 8.]])
        rows = [(0, 1), (1, 2), (2, 3), (3, 3)]
        self.assertEqual(un.distinct(rows, xy, {1: 8, 2: 8, 3: 9}), [(0, 1, 8)])
        self.assertEqual(un.distinct(rows, xy, {1: 8, 2: 7, 3: 9}), [])

    def test_pending_transactions(self):
        try:
            import pycolmap
        except ImportError:
            self.skipTest("Requires features extra")
        with TemporaryDirectory() as d:
            folder = Path(d)
            src = folder/"sequence"
            src.mkdir()
            (src/"images.db-wal").write_bytes(b"pending")
            with self.assertRaisesRegex(ValueError, "transactions"):
                un.audit(src, folder/"audit")
            with self.assertRaisesRegex(ValueError, "outside"):
                un.audit(src, src/"result")
            self.assertFalse((folder/"audit").exists())
