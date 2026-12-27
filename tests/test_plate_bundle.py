"""Synthetic registered scene. A known perturbation is isolated from private field results."""
import csv
import importlib.util
import json
import shutil
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
from caveflow import pilots, project, processing, preview, doctor, tags, tag_tri
from caveflow import plate_stage, plate_bundle, photopoint as pp
from caveflow.__main__ import sha, write
from test_processing import system

try:
    tag_tri.opencv()
    extras=importlib.util.find_spec("scipy") is not None
except ValueError:
    extras=False


def fixture(root,noise=.0008,wrong=False):
    """Six targets, seven cameras and static natural tracks. Units are 0.25 m."""
    rng = np.random.default_rng(181)
    photos = root/"images"
    folder = root/"sparse"/"models"/"0"
    photos.mkdir()
    folder.mkdir(parents=True)
    codes=tags.reference(tag_tri.opencv())[2]
    lens=pp.Lens((1600,960),1,(1600.,1600.,800.,480.))
    (folder/"cameras.bin").write_bytes(struct.pack("<QIIQQ4d",1,1,1,*lens.size,*lens.params))
    pts = rng.uniform([-.24,-.25,.9],[.24,.25,1.5],(480,3))
    hashes = {}
    with (folder/"images.bin").open("xb") as h:
        h.write(struct.pack("<Q",7))
        for i in range(7):
            name=f"img{i}.png"
            c=np.array([.04*(i-3),0.,0.])
            frame=pp.Frame(lens,np.eye(3),c)
            img=Image.new("L",lens.size,220)
            for j in range(6):
                size=128 if not wrong or j!=5 else 132
                patch_image=Image.fromarray(codes[tags.label(j+1)]).resize((size,size),Image.Resampling.NEAREST)
                centre=frame.project(np.array([.19*(j%3-1),.1*(2*(j//3)-1),.8]))
                img.paste(patch_image,tuple(np.rint(centre-size/2).astype(int)))
            img.save(photos/name)
            hashes[name]=sha(photos/name)
            # Include smooth depth drift along the traverse as well as jitter.
            error=noise*np.array([.4*np.sin(2*i),.35*np.sin(i),(i-3)/3+.25*np.cos(i)])
            h.write(struct.pack("<I7dI",i+1,1,0,0,0,*(-4*(c+error)),1)+name.encode()+bytes(1))
            h.write(struct.pack("<Q",len(pts)))
            for j,p in enumerate(pts):
                uv=frame.project(p)+rng.normal(0,.05,2)
                h.write(struct.pack("<2dQ",*uv,j+1))
    ply=root/"sparse"/"0.ply"
    with (folder/"points3D.bin").open("xb") as h,ply.open("x") as f:
        f.write(f"ply\nformat ascii 1.0\nelement vertex {len(pts)}\nproperty float x\nproperty float y\nproperty float z\nend_header\n")
        h.write(struct.pack("<Q",len(pts)))
        for i,p in enumerate(pts):
            print(*(4*p),file=f)
            h.write(struct.pack("<Q3d3BdQ",i+1,*(4*p),88,102,116,.5,7))
            for j in range(7):
                h.write(struct.pack("<II",j+1,i))
    write(ply.with_name("run.json"),dict(images=hashes,components={ply.name:sha(ply)}))
    reg=root/"registry.csv"
    log=root/"placement.csv"
    with reg.open("x",newline="") as f,log.open("x",newline="") as g:
        a,b=csv.writer(f),csv.writer(g)
        a.writerow(tags.FIELDS)
        b.writerow(tags.LOG)
        for k in tags.IDS:
            a.writerow([tags.label(k),tags.FAMILY,k,100,64,64,64,.1,"2026-01-01",""])
            b.writerow(["synthetic",tags.label(k),"10:00","rock","img0.png","fixed","11:00","",""] if k<=6
                       else ["synthetic",tags.label(k),"","","","unused","","",""])
    cfg=pilots.settings(dict(photos="sparse",plates="adjust",plate_registry=str(reg),
                        plate_log=str(log),deployment="synthetic",withhold="OE-003,OE-006"))
    return photos,folder,cfg


def run_stage(root,noise=.0008,wrong=False):
    photos,folder,cfg=fixture(root,noise,wrong)
    dest=root/"out"
    dest.mkdir()
    plate_stage.review(photos,folder.parent.parent,folder.parent,dest,cfg,lambda _:None)
    return pilots.read(dest,"decision.json")


class Disabled(unittest.TestCase):
    def test_old_settings_and_planning(self):
        old=dict(photos='sparse',raven=False,camera='SIMPLE_RADIAL',params='',reserve_gib=50)
        cfg=pilots.settings(old)
        self.assertEqual(cfg['plates'],'off')
        src=dict(kind="photo",folder="inputs",medium="wet")
        self.assertEqual([r[0] for r in pilots.stages(dict(sources=[src]),[],cfg)],['sparse'])
        self.assertEqual(pilots.settings(dict(old,plates='off',plate_log='missing')),cfg)
        with self.assertRaises(ValueError):
            pilots.settings(dict(old,plates='adjust'))

    def test_processing_without_detector(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            photos=root/"photos"
            photos.mkdir()
            for i in range(5):
                Image.new("RGB",(30,20),(11+i,34,56)).save(photos/f"{i}.png")
            reg=root/"tags"
            reg.mkdir()
            (reg/"apriltag.csv").write_text("tag_id,family\n1,tag36h11\n")
            p=project.save(project.make(root/"test",[project.source("photo",photos,"wet"),
                                                        project.source("tags",reg,"unknown")]))
            def register(source,dest,*args):
                (dest/"sparse").mkdir()
                write(dest/"sparse"/"run.json",dict(images=pilots.inventory(source)))
                return "sparse",True
            with patch.object(doctor,"diagnose",system),patch.object(doctor,"executable",return_value="stub"), \
                 patch.object(pilots,"register",register),patch.object(plate_stage,"review",side_effect=AssertionError):
                state=processing.run(p,action="run",reconstruction=dict(photos="sparse"))
                self.assertEqual(state["status"],"Complete",processing.describe(state))
                plan=pilots.read(Path(state["rows"][1]["folder"]),"plan.json")
                self.assertNotIn("OpenCV",plan["required"])
                self.assertNotIn("AprilTags",plan["required"])
                self.assertNotIn("plates",[s["kind"] for s in state["rows"]])
                with patch.object(pilots,"verify_records",side_effect=AssertionError):
                    saved=processing.last_settings(p)
                    self.assertEqual((saved["photos"],saved["plates"]),("sparse","off"))

    def test_opencv_without_aruco(self):
        from types import SimpleNamespace
        with patch.object(doctor,"import_module",return_value=SimpleNamespace(__version__="4.11.0")):
            self.assertTrue(doctor.package("OpenCV")[0])
            self.assertFalse(doctor.package("AprilTags")[0])


@unittest.skipUnless(extras,"Needs the optional marker and solver dependencies")
class Calibration(unittest.TestCase):
    def test_held_checks(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            d=run_stage(root)
            self.assertTrue(d['use_candidate'],str(d.get('held',d['detail'])))
            r=d['validation']
            self.assertFalse(set(r['fit_ids'])&set(r['check_ids']))
            self.assertGreaterEqual(r['check_tracks'],8)
            self.assertAlmostEqual(r['metres_per_input_unit'],.25,delta=.005)
            self.assertLess(max(r['held_plate_error_pct']['after'].values()),1)
            self.assertTrue((root/'out/candidate/plate-scale.html').is_file())
            pilots.verify_records(root/'out')
            with (root/'placement.csv').open('a') as f:
                f.write('changed')
            with self.assertRaises(ValueError):
                pilots.verify_records(root/'out')

    def test_wrong_check(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            d=run_stage(root,wrong=True)
            self.assertFalse(d['use_candidate'])
            self.assertFalse((root/'out/candidate').exists())

    def test_no_improvement(self):
        with TemporaryDirectory() as tmp:
            d=run_stage(Path(tmp).resolve(),noise=0)
            self.assertFalse(d['use_candidate'])

    def test_detect_only(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            source,folder,cfg=fixture(root)
            dest=root/"out"
            dest.mkdir()
            with patch.object(plate_bundle,"evaluate",side_effect=AssertionError):
                plate_stage.review(source,folder.parent.parent,folder.parent,dest,
                                   pilots.settings(dict(photos='sparse',plates='detect')),lambda _:None)
            record=pilots.read(dest,'decision.json')
            self.assertEqual(len(record['components'][0]['ids']),6)
            self.assertFalse(record['use_candidate'])

    def test_unmarked_images_do_not_adjust(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            source,folder,cfg=fixture(root)
            sparse=folder.parent.parent
            # New test registration with no plate pixels.
            for n,image in enumerate(sorted(source.glob("*.png"))):
                Image.new("RGB",(1600,960),(n+50,90,140)).save(image)
            doc=pilots.read(sparse,"run.json")
            doc["images"]=pilots.inventory(source)
            (sparse/"run.json").write_text(json.dumps(doc))
            dest=root/"empty"
            dest.mkdir()
            with patch.object(plate_bundle,"evaluate",side_effect=AssertionError):
                plate_stage.review(source,sparse,folder.parent,dest,cfg,lambda _:None)
            record=pilots.read(dest,"decision.json")
            self.assertFalse(record["use_candidate"])
            self.assertEqual(record["components"][0]["ids"],[])

    def test_stage_and_stereo_handoff(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            src,folder,cfg=fixture(root)
            cfg.update(photos="checked",reserve_gib=0)
            info=project.save(project.make(root/"test",[project.source("photo",src,"wet")]))
            def registered(source,dest,*args):
                shutil.copytree(folder.parent.parent,dest/"sparse")
                return "Synthetic registration",True
            with patch.object(doctor,"diagnose",system),patch.object(doctor,"executable",return_value="stub"), \
                 patch.object(pilots,"register",registered),patch.object(pilots,"densify") as dense:
                state=processing.run(info,action="run",reconstruction=cfg)
                self.assertEqual(state["status"],"Paused",processing.describe(state))
                with patch.object(pilots,"verify_records",side_effect=AssertionError):
                    off=processing.last_settings(info)
                    self.assertEqual((off["photos"],off["plates"],off["plate_log"]),("checked","off",""))
                    no_plates=processing.run(info,fresh=True,reconstruction=off)
                    self.assertNotIn("plates",[s["kind"] for s in no_plates["rows"]])
                dense.assert_not_called()
                out=Path(state["rows"][state["done"]-1]["folder"])
                self.assertEqual(preview.catalog(info)[-1][1],"plate-scale")
                self.assertEqual(preview.load(preview.catalog(info)[-1]).units,"m")
                dense.return_value=("finish here",True)
                processing.run(info,action="next")
                self.assertEqual(dense.call_args.args[-1],out/"candidate/model")

    def test_missing_fixed_check(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            src,folder,cfg=fixture(root)
            log=Path(cfg["plate_log"])
            log.write_text(log.read_text().replace("fixed","moved"))
            dest=root/"moved"
            dest.mkdir()
            plate_stage.review(src,folder.parent.parent,folder.parent,dest,cfg,lambda _:None)
            self.assertFalse(pilots.read(dest,"decision.json")["use_candidate"])
