"""Read a verified joint model as a fixed single-camera view, without changing it."""
import argparse
import json
from pathlib import Path

import numpy as np

from .__main__ import sha, write
from .storage import parse_paths


def extract(joint, side, out):
    import pycolmap as pc
    report = joint/'report.json'
    if not report.is_file():
        report = joint/'edge.json'
    meta=json.loads(report.read_bytes())
    hashes = {p.name:sha(p) for p in (joint/'model').glob('*.bin')}
    if (meta['status'] not in ('candidate','adjusted') or not hashes or
            hashes!=meta.get('output_hashes',meta.get('adjusted_hashes'))):
        raise ValueError('Expected intact joint model')
    if side not in ('A','B') or out.exists() or out.resolve().is_relative_to(joint.resolve()):
        raise ValueError('Use a fresh output and choose one side')
    k = int(side=='B')
    src=pc.Reconstruction(joint/'model')
    rec=pc.Reconstruction()
    c=src.cameras[k+1]
    rec.add_camera_with_trivial_rig(pc.Camera(camera_id=1,model=c.model,width=c.width,
                                             height=c.height,params=c.params.copy()))
    keep=set()
    for i,im in src.images.items():
        if im.camera_id!=k+1:
            continue
        if not im.name.startswith(side+'/'):
            raise ValueError('Unexpected joint namespace')
        keep.add(i)
        view=pc.Image(name=im.name[2:],image_id=i,camera_id=1,
                      keypoints=np.array([p.xy for p in im.points2D]))
        rec.add_image_with_trivial_frame(view,im.cam_from_world())
    for pid in sorted(src.points3D):
        point=src.points3D[pid]
        track=[e for e in point.track.elements if e.image_id in keep]
        if len(track)>=2:
            rec.add_point3D(point.xyz,pc.Track(track),point.color)
    rec.update_point_3d_errors()
    out.mkdir(parents=True)
    rec.write_binary(out)
    write(out/'origin.json',dict(side=side,parent=sha(report),hashes={p.name:sha(p) for p in out.glob('*.bin')},
                                  stream=meta['streams'][k],model=meta['models'][k]))
    print(side,len(keep),rec.num_points3D())


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('joint',type=Path)
    p.add_argument('side',choices=('A','B'))
    p.add_argument('out',type=Path)
    extract(**vars(parse_paths(p)))


if __name__=='__main__':
    main()
