"""Retrieve 2D to 3D track candidates for unplaced photos in a separate stream."""
import argparse
import json
from pathlib import Path
import sqlite3
import numpy as np

from .__main__ import sha, write
from .sequence_bundle import families
from .sequence_network import fingerprints
from .storage import parse_paths


def read(path):
    return json.loads(path.read_bytes())


def features(root, names):
    db = (root/'images.db').resolve(strict=True)
    con = sqlite3.connect(db.as_uri()+'?mode=ro', uri=True)
    try:
        con.execute('BEGIN')
        for name in names:
            row = con.execute(
                'SELECT i.image_id,k.rows,k.cols,k.data,d.rows,d.cols,d.data '
                'FROM images i JOIN descriptors d USING(image_id) JOIN keypoints k '
                'USING(image_id) WHERE i.name=?', (name,)).fetchone()
            if not row or row[1] != row[4] or row[5] != 128 or row[2] < 2:
                raise ValueError('Missing or incompatible SIFT observations for '+name)
            iid, count, cols, key, _, width, desc = row
            xy = np.frombuffer(key,'<f4').reshape(count,cols)[:,:2].copy()
            if not np.isfinite(xy).all():
                raise ValueError('Non-finite image observations')
            yield name, iid, xy, np.frombuffer(desc,'u1').reshape(count,width)
    finally:
        con.close()


def bank(root, model):
    names = {im.name:im for im in model.images.values() if im.has_pose}
    ids, data = [], []
    for name, iid, xy, desc in features(root,sorted(names)):
        im = names[name]
        if im.image_id != iid or im.num_points2D() != len(xy):
            raise ValueError('Reference database and reconstruction differ')
        selected = []
        for j, p in enumerate(im.points2D):
            if not p.has_point3D():
                continue
            pid = p.point3D_id
            pt = model.points3D[pid]
            if pt.track.length() >= 3 and 0 <= pt.error <= 3:
                selected.append(j)
                ids.append((pid,iid,j))
        if selected:
            if np.max(np.abs(xy[selected]-np.array([im.points2D[j].xy for j in selected])))>.02:
                raise ValueError('Reference keypoints have changed')
            data.append(desc[selected])
    if not data:
        raise ValueError('No eligible reference observations')
    return np.array(ids,dtype=np.int64),np.vstack(data).astype(np.float32)


def match(xy, desc, rows, data):
    import cv2
    if len(desc)<2:
        return np.empty((0,7))
    cv2.setRNGSeed(23)
    tree = cv2.flann_Index(desc.astype(np.float32), dict(algorithm=1, trees=5))
    indices, distances = tree.knnSearch(data, 2, params=dict(checks=96))
    keep = distances[:,0] < (.88**2)*distances[:,1]
    query_ids = indices[keep,0]
    ratio = np.sqrt(distances[keep,0]/distances[keep,1])
    return np.column_stack((query_ids,xy[query_ids],rows[keep],ratio))


def inventory(root):
    meta = read(root/'input.json')
    rows = {r['name']:r['sha256'] for r in meta['images']}
    if len(rows)!=len(meta['images']) or not rows:
        raise ValueError('Missing or duplicate names')
    return rows


def stamp(root):
    db = root/'images.db'
    return {p.name:sha(p) for p in (root/'input.json',db,root/'images.db-wal')
            if p.is_file() and p.stat().st_size}


def run(query, reference, out, model=0, span=None):
    import cv2
    import pycolmap as pc
    cv2.setNumThreads(4)
    if model<0 or out.exists() or any(out.resolve().is_relative_to(p.resolve()) for p in (query,reference)):
        raise ValueError('Choose a valid model and a new separate output folder')
    origin = reference/'models'/str(model)
    def state():
        return dict(reference=stamp(reference),query=stamp(query),model=fingerprints(origin))
    initial = state()
    fixed = pc.Reconstruction(origin)
    if not fixed.is_valid():
        raise ValueError('Invalid reference')
    q,r = inventory(query),inventory(reference)
    names = list(q)
    if span:
        names = names[names.index(span[0]):names.index(span[1])+1]
    if not names or {q[n] for n in names} & {r[i.name] for i in fixed.images.values()}:
        raise ValueError('Need a forward selection disjoint from the reference photos')
    rows, data = bank(reference,fixed)
    fam = families(fixed)
    out.mkdir(parents=True)
    results = []
    for k,(name,iid,xy,desc) in enumerate(features(query,names)):
        hits = match(xy,desc,rows,data)
        f = out/f'photo-{k:04d}.npz'
        with f.open('xb') as stream:
            np.savez_compressed(stream,hits=hits)
        results.append(dict(name=name,id=iid,count=len(hits),file=f.name,sha256=sha(f)))
        print(name,len(hits),len(set(fam[int(i)] for i in hits[:,3])),flush=True)
    if initial!=state():
        raise ValueError('Inputs changed during retrieval')
    write(out/'candidates.json',dict(version=1,inputs=initial,model=model,photos=results,
          columns=['index','x','y','reference_point','reference_image','reference_index','ratio'],
          opencv=cv2.__version__,pycolmap=pc.__version__))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('query','reference','out'):
        parser.add_argument(arg,type=Path)
    parser.add_argument('--model',type=int,default=0)
    parser.add_argument('--span',nargs=2)
    run(**vars(parse_paths(parser,writes='',exports='out')))
