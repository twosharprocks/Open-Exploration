"""Densify an ordered overlap using tracked descriptors, without projected 3D coordinates."""
import argparse
import json
from pathlib import Path
import sqlite3

import numpy as np

from .__main__ import sha, write
from .sequence_links import verify
from .storage import parse_paths


def neighbours(a, b, seed, window):
    """Use nearby image ranks only to nominate pairs, including reverse passes."""
    x, y = [{s: i for i, s in enumerate(names)} for names in (a, b)]
    pairs = sorted({(x[p['a']], y[p['b']]) for p in seed if p['a'] in x and p['b'] in y})
    if len({i for i, _ in pairs}) < 6 or len({j for _, j in pairs}) < 6:
        raise ValueError('Insufficient image anchors')
    per = {}
    for i,j in pairs:
        per.setdefault(i, []).append(j)
    indices = list(per)
    predicted = np.interp(range(len(a)), indices, [np.median(per[i]) for i in indices])
    candidates = set(pairs)
    for i, j in enumerate(predicted):
        if indices[0]-window <= i <= indices[-1]+window:
            candidates.update((i,k) for k in range(max(0,round(j)-window),
                                                     min(len(b),round(j)+window+1)))
    return sorted(candidates)


def views(root, model, manifest):
    import pycolmap as pc
    rec = pc.Reconstruction(root/'models'/str(model))
    images = {im.name: im for im in rec.images.values() if im.has_pose}
    names = [row['name'] for row in manifest['images'] if row['name'] in images]
    if len(names)!=len(images):
        raise ValueError('Mismatched camera inventory')
    result = {}
    con = sqlite3.connect((root/'images.db').resolve().as_uri()+'?mode=ro',uri=True)
    try:
        con.execute('BEGIN')
        for name in names:
            im = images[name]
            row = con.execute('SELECT d.rows,d.cols,d.data,k.cols,k.data FROM images i '
                              'JOIN descriptors d USING(image_id) JOIN keypoints k USING(image_id) '
                              'WHERE i.name=? AND i.image_id=?',(name,im.image_id)).fetchone()
            if not row or row[0]!=im.num_points2D() or row[1]!=128:
                raise ValueError('Descriptor or image mismatch')
            ids = [i for i,p in enumerate(im.points2D) if p.has_point3D()
                   and rec.points3D[p.point3D_id].track.length()>=3
                   and 0<=rec.points3D[p.point3D_id].error<=3]
            if len(ids)<32:
                continue
            xy = np.frombuffer(row[4],'<f4').reshape(row[0],row[3])[ids,:2].copy()
            if np.max(np.abs(xy-np.array([im.points2D[i].xy for i in ids])))>.02:
                raise ValueError('Keypoint order differs from the model')
            result[name] = (name,xy,np.frombuffer(row[2],'u1').reshape(-1,128)[ids])
    finally:
        con.close()
    return names, result


def run(first, second, links, report, models, window=4):
    import cv2
    cv2.setNumThreads(4)
    cv2.setRNGSeed(23)
    if report.exists() or not 1<=window<=20 or min(models)<0 or first.resolve()==second.resolve():
        raise ValueError('Use distinct inputs, a fresh report and a window between 1 and 20')
    seed = json.loads(links.read_bytes())
    inputs = [r/'input.json' for r in (first,second)]
    if seed['streams'] != [sha(p) for p in inputs]:
        raise ValueError('Wrong camera pair')
    sources = [json.loads(p.read_bytes()) for p in inputs]
    (a,x),(b,y) = [views(r,k,m) for r,k,m in zip((first,second),models,sources)]
    pairs = neighbours(a,b,seed['pairs'],window)
    hits = []
    for i,j in pairs:
        if a[i] in x and b[j] in y:
            match = verify(x[a[i]],y[b[j]],sources[0]['size'],sources[1]['size'])
            if match:
                hits.append(match)
    report.parent.mkdir(exist_ok=True,parents=True)
    write(report,dict(streams=seed['streams'], seed_links=sha(links), models=models,
                      candidates=len(pairs), window=window, pairs=hits,
                      status='Tracked descriptors only. Review hypotheses, not accepted joins.'))
    print(len(pairs),len(hits),len({p['a'] for p in hits}),sum(p['inliers'] for p in hits))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('first','second','links','report'):
        p.add_argument(name,type=Path)
    p.add_argument('--models', nargs=2, type=int, required=True)
    p.add_argument('--window',type=int,default=4)
    run(**vars(parse_paths(p,writes='',exports='report')))


if __name__=='__main__':
    main()
