"""Nominate overlapping views in independent streams without poses or a shared clock."""
import argparse
import json
from pathlib import Path
import sqlite3

import numpy as np

from .__main__ import sha, write
from .storage import parse_paths


def features(run, stride, limit):
    manifest = json.loads((run/'input.json').read_bytes())
    if json.loads((run/'matches_importer.json').read_bytes())['exit']:
        raise ValueError('Matching must be complete')
    con = sqlite3.connect((run/'images.db').resolve().as_uri()+'?mode=ro',uri=True)
    try:
        con.execute('BEGIN')
        views = []
        for row in manifest['images'][::stride]:
            record = con.execute('SELECT k.rows,k.cols,k.data,d.cols,d.data FROM images i '
                    'JOIN keypoints k USING(image_id) JOIN descriptors d USING(image_id) '
                    'WHERE i.name=?',(row['name'],)).fetchone()
            if not record or record[0]<32:
                continue
            count,cols,raw,width,features = record
            if width != 128 or cols < 2:
                raise ValueError('Expected COLMAP SIFT features')
            xy=np.frombuffer(raw,dtype='<f4').reshape(count,cols)[:limit,:2].copy()
            desc=np.frombuffer(features,dtype='u1').reshape(count,width)[:limit].copy()
            views.append((row['name'],xy,desc))
        if not views:
            raise ValueError('No suitable frames')
        return views, manifest['size']
    finally:
        con.close()


def spread(xy, size):
    cells = np.clip(np.floor(np.asarray(xy)*[4,4]/size).astype(int),0,3)
    return len(set(map(tuple,cells)))


def verify(a,b,size_a,size_b):
    import cv2
    matcher=cv2.BFMatcher(cv2.NORM_L2)
    def strict(u,v):
        return {(x.queryIdx,x.trainIdx) for x,y in matcher.knnMatch(u,v,k=2)
                if x.distance<.8*y.distance}
    pairs = sorted(strict(a[2],b[2]) & {(j,i) for i,j in strict(b[2],a[2])})
    if len(pairs)<16:
        return None
    x=a[1][[i for i,j in pairs]]
    y=b[1][[j for i,j in pairs]]
    F,mask=cv2.findFundamentalMat(x,y,cv2.USAC_MAGSAC, max(*size_a,*size_b)/1000, .999, 3000)
    if F is None or mask is None or not np.isfinite(F).all():
        return None
    keep=mask.ravel().astype(bool)
    cells=min(spread(x[keep],size_a),spread(y[keep],size_b))
    if keep.sum()<16 or keep.mean()<.5 or cells<4:
        return None
    return dict(a=a[0],b=b[0],inliers=int(keep.sum()),mutual=len(pairs),cells=cells,
                pixels=np.column_stack([x[keep],y[keep]]).round(2).tolist())


def search(first,second,stride=5):
    import cv2
    if first.resolve()==second.resolve() or not 1<=stride<=100:
        raise ValueError('Select two different streams and a positive stride up to 100')
    cv2.setNumThreads(4)
    cv2.setRNGSeed(23)
    a,sa=features(first,stride,1600)
    b,sb=features(second,1,1600)
    # Descriptor votes only rank proposals. They cannot establish a join.
    train=np.vstack([r[2][:256] for r in b]).astype('float32')
    owner=np.repeat(np.arange(len(b)),[len(r[2][:256]) for r in b])
    tree=cv2.flann_Index(train,dict(algorithm=1,trees=4))
    hits=[]
    checks=0
    for item in a:
        ids,d=tree.knnSearch(item[2][:384].astype('float32'),2,params={'checks':64})
        keep=d[:,0]<.8*d[:,1]
        votes=np.bincount(owner[ids[keep,0]],minlength=len(b))
        for idx in np.argsort(-votes,kind='stable')[:3]:
            if votes[idx]<2:
                break
            result=verify(item,b[idx],sa,sb)
            checks+=1
            if result:
                hits.append(result)
    return dict(streams=[sha(r/'input.json') for r in (first,second)],stride=stride,
                queries=len(a),candidates=checks,pairs=hits,
                status='Review only. No camera poses or models changed.')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('first','second','report'):
        p.add_argument(name,type=Path)
    p.add_argument('--stride',default=5,type=int)
    a=parse_paths(p,writes='',exports='report')
    if a.report.exists():
        p.error('Choose a new report path')
    result=search(a.first,a.second,a.stride)
    a.report.parent.mkdir(parents=True,exist_ok=True)
    write(a.report,result)
    print(result['queries'],result['candidates'],len(result['pairs']))


if __name__=='__main__':
    main()
