"""Synthetic depth and model checks without a camera or GPU."""
from pathlib import Path
import importlib.util
import json
import struct
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from caveflow import checked_surface as cs, pilots, processing, preview, tag_tri
from test_pilots import system
from caveflow import doctor, project
from PIL import Image


def fixture(path):
    sparse = path/"sparse"
    sparse.mkdir(parents=True)
    depth = path/"stereo"/"depth_maps"
    depth.mkdir(parents=True)
    (sparse/"cameras.bin").write_bytes(struct.pack("<QIIQQ4d",1,1,1,128,128,80,80,64,64))
    with (sparse/"images.bin").open("xb") as h:
        h.write(struct.pack("<Q",3))
        for i in range(3):
            h.write(struct.pack("<I7dI",i+1,1,0,0,0,(i-1)*.5,0.,0.,1))
            h.write(str(i).encode()+bytes(9))
            (depth/f"{i}.photometric.bin").write_bytes(b"128&128&1&"+np.full((128,128),4.,'<f4').tobytes())
    p = np.array([[i*.1,j*.1,4.] for i in range(11) for j in range(11)])
    f = np.array([v for i in range(110) if i%11!=10
                  for v in ((i,i+1,i+11),(i+1,i+12,i+11))])
    for name in ("mesh","fused"):
        with (path/(name+".ply")).open('x') as h:
            h.write("ply\nformat ascii 1.0\nelement vertex 121\nproperty float x\nproperty float y\nproperty float z\n"
                    "property uchar red\nproperty uchar green\nproperty uchar blue\n")
            if name=="mesh":
                h.write("element face 200\nproperty list uchar int vertex_indices\n")
            h.write("end_header\n")
            for x,y,z in p:
                print(x,y,z,80,100,160,file=h)
            if name=="mesh":
                for row in f:
                    print(3,*row,file=h)


class Controls(unittest.TestCase):
    def test_gradual_drift(self):
        plates = {str(i):dict(m_per_unit=1+i*.006,status="Measured") for i in range(9)}
        tag_tri.compare(plates,False)
        self.assertTrue(all(p["status"]=="Measured" for p in plates.values()))
        gap = tag_tri.spread(plates)
        self.assertAlmostEqual(gap["range_pct"],4.8)
        self.assertTrue(gap["review"])
        self.assertEqual(gap["high"],"8")
        self.assertIsNone(tag_tri.spread({"a":plates["0"],"b":{"status":"Tie only"}}))
        self.assertFalse(tag_tri.spread({"a":plates["0"],"b":plates["1"]})["review"])

    def test_pause(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t).resolve()
            src = root/"photos"
            src.mkdir()
            for i in range(5):
                Image.new("RGB",(24,16),(60+i,30,50)).save(src/f"{i}.png")
            info = project.save(project.make(root/"project",[project.source("photo",src,"wet")]))
            def register(source,dest,*args):
                (dest/"evidence.txt").write_text("fixture")
                return "review",True
            with patch.object(doctor,"diagnose",system),patch.object(doctor,"executable",return_value="dummy"), \
                 patch.object(cs,"requirements"),patch.object(pilots,"densify") as stereo, \
                 patch.object(pilots,"register",register):
                state = processing.run(info,action="run",reconstruction={"photos":"checked"})
            stereo.assert_not_called()
            self.assertEqual(state["status"],"Paused",processing.describe(state))
            self.assertEqual([r["kind"] for r in state["rows"][-4:]],["sparse","stereo","supported","validate"])


@unittest.skipUnless(importlib.util.find_spec('scipy'),"Requires surface extras")
class Surfaces(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root/"stereo"
        fixture(self.source)

    def run_build(self,**opts):
        return cs.build(self.source,self.root/"out",reserve=0,progress=lambda msg:None,**opts)

    def test_verified(self):
        results = self.run_build()
        self.assertEqual(results['retained'],200)
        dest = self.root/"out"
        self.assertEqual(preview.read_export(dest/"model.glb").units,"units")
        model = preview.read_export(dest/"model.glb")
        coloured = preview.read_export(dest/"support.glb")
        np.testing.assert_array_equal(model.xyz[model.faces],coloured.xyz[coloured.faces])
        self.assertEqual(results['depth_counts']['three_to_five'],200)
        self.assertEqual(json.loads((dest/"review.json").read_bytes()),results)
        with self.assertRaises(ValueError):
            self.run_build()

    def test_occlusion_and_missing(self):
        path = self.source/"stereo/depth_maps/0.photometric.bin"
        path.write_bytes(b"128&128&1&"+np.full((128,128),1.,'<f4').tobytes())
        with self.assertRaisesRegex(ValueError,"Insufficient"):
            self.run_build()
        path.write_bytes(b"128&128&1&")
        with self.assertRaisesRegex(ValueError,"size mismatch"):
            self.run_build()
        self.assertFalse((self.root/"out").exists())

    def test_scaled_extra_preserves_support(self):
        calibration=dict(metres_per_input_unit=.3,origin=[.5,0,1],reasons=[],
                         fit_ids=['OE-001','OE-002'],check_ids=['OE-003','OE-004'])
        report=self.run_build(calibration=calibration)
        self.assertEqual(report['units'],'unscaled')
        dest=self.root/"out"
        old=preview.read_export(dest/"model.glb")
        new=preview.read_export(dest/"plate-scale.glb")
        self.assertEqual(new.units,'m')
        np.testing.assert_array_equal(old.faces,new.faces)
        np.testing.assert_allclose((old.xyz-calibration['origin'])*.3,new.xyz,atol=1e-6)

    def test_duplicate_angles_fail(self):
        poses,inputs = cs.inspect_inputs(self.source)
        same = dict.fromkeys(poses,next(iter(poses.values())))
        hits,ok = cs.votes(self.source,np.array([[0.,0.,4.]]),same,inputs,lambda msg:None)
        self.assertEqual(int(hits[0]),3)
        self.assertFalse(ok[0])

    def test_inputs_and_gap(self):
        with self.assertRaisesRegex(ValueError,"changed"):
            self.run_build(expected={"cloud":"bad","mesh":"bad"})
        with self.assertRaisesRegex(ValueError,"outside"):
            cs.build(self.source,self.source/"bad")
        pts,rgb,_ = cs.read_ply(self.source/"fused.ply")
        xyz,_,f = cs.read_ply(self.source/"mesh.ply")
        # Remove a central stripe of evidence. No triangles may span its centre.
        ok = (pts[:,0]<.31)|(pts[:,0]>.69)
        _,_,_,_,kept,_ = cs.screen(pts[ok],rgb[ok],xyz,f,
            lambda x:(np.full(len(x),4),np.ones(len(x),bool)))
        self.assertTrue(0<len(kept)<len(f))
        self.assertTrue((np.abs(xyz[f[kept],0]-.5)>.09).all())
