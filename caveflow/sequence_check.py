"""Test relative shape on held-out camera groups. Never join or rescale models."""
from collections import defaultdict
import argparse
import json
from pathlib import Path
import numpy as np

from .camera_pose_check import similarity
from .__main__ import sha, write
from .sequence import order
from .storage import parse_paths


def fit(x, y, tolerance):
    """Robust similarity, then refit using only the agreeing training tracks."""
    rng=np.random.default_rng(23)
    best=np.zeros(len(x),bool)
    if len(x)<12 or tolerance<=0:
        return
    for _ in range(256):
        ids=rng.choice(len(x),5,replace=False)
        if np.linalg.matrix_rank(x[ids]-x[ids].mean(0))<2:
            continue
        r,s,t=similarity(x[ids],y[ids])
        residual=np.linalg.norm(s*x@r+t-y,axis=1)
        good=residual<=tolerance
        if good.sum()>best.sum():
            best=good
    if best.sum()>=max(10,.5*len(x)):
        r,s,t=similarity(x[best],y[best])
        return r,s,t,int(best.sum())


def compare(rows):
    # A track (or a second-camera frame) seen in a test group cannot also fit that fold.
    names=sorted({r[0] for r in rows},key=order)
    if len(names)<6:
        return []
    tests=[]
    for group in np.array_split(names,3):
        held=set(group)
        test=[r for r in rows if r[0] in held]
        exclude=[{row[i] for row in test} for i in (1,2,3)]
        train=[r for r in rows if r[0] not in held and
               all(r[i] not in exclude[i-1] for i in (1,2,3))]
        def unique(items):
            found=set()
            for row in items:
                if ('a',row[2]) not in found and ('b',row[3]) not in found:
                    found.update([('a',row[2]),('b',row[3])])
                    yield row
        train=list(unique(train))
        test=list(unique(test))
        result=dict(start=str(group[0]),end=str(group[-1]),train=len(train),test=len(test))
        tests.append(result)
        if len(test)<6 or len(train)<12 or min(len({r[i] for r in train}) for i in [0,1])<3:
            continue
        depth=float(np.median([r[6] for r in train]))
        solution=fit(np.stack([r[4] for r in train]),np.stack([r[5] for r in train]),.025*depth)
        if solution is None:
            continue
        R,s,t,n=solution
        d=np.array([np.linalg.norm(s*r[4]@R+t-r[5])/r[6] for r in test])
        result.update(scale_ratio=s,training_inliers=n,median_fraction=float(np.median(d)),
                      p90_fraction=float(np.quantile(d,.9)),within_025=float(np.mean(d<=.025)))
    return tests


def lookup(folder, wanted):
    import pycolmap
    from scipy.spatial import cKDTree
    result=defaultdict(list)
    for path in sorted((folder/'models').iterdir()):
        if not path.is_dir() or not path.name.isdigit():
            continue
        model=pycolmap.Reconstruction(path)
        for image in model.images.values():
            if image.name not in wanted or not image.has_pose:
                continue
            centre=image.projection_center()
            pts=[]
            for p in image.points2D:
                if p.has_point3D():
                    q=model.points3D[p.point3D_id]
                    if q.track.length()>=3 and 0<=q.error<=3:
                        pts.append((p.xy.copy(),int(p.point3D_id),q.xyz.copy(),
                                    float(np.linalg.norm(centre-q.xyz))))
            if pts:
                tree=cKDTree([p[0] for p in pts])
                result[image.name].append((path.name,tree,pts))
    return result


def check(first,second,links):
    obj=json.loads(links.read_bytes())
    if obj['streams']!=[sha(folder/'input.json') for folder in (first,second)]:
        raise ValueError('Wrong input pair')
    for d in (first,second):
        if json.loads((d/'mapper.json').read_bytes())['exit']:
            raise ValueError('Incomplete mapper run')
    a,b=[lookup(d,{r[k] for r in obj['pairs']}) for d,k in [(first,'a'),(second,'b')]]
    groups=defaultdict(list)
    for r in obj['pairs']:
        uv=np.array(r['pixels'])
        for i,tree,x in a[r['a']]:
            da,ia=tree.query(uv[:,:2])
            for j,other,y in b[r['b']]:
                db,ib=other.query(uv[:,2:])
                for k in np.flatnonzero((da<.02)&(db<.02)):
                    u,v=x[ia[k]],y[ib[k]]
                    if v[3]>0:
                        groups[i,j].append((r['a'],r['b'],u[1],v[1],u[2],v[2],v[3]))
    result=[]
    for (i,j),rows in sorted(groups.items()):
        result.append(dict(first=i,second=j,matches=len(rows),images=len({r[0] for r in rows}),
                           folds=compare(rows)))
    return dict(links=sha(links),groups=result,
                unit='3D discrepancy divided by range from second camera to rock',
                status='Relative agreement only. Not a metric survey or an accepted join.')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('first','second','links','report'):
        p.add_argument(name,type=Path)
    a=parse_paths(p,writes='',exports='report')
    data=check(a.first,a.second,a.links)
    write(a.report,data)
    print(len(data['groups']),'component pairs with 3D tracks')


if __name__=='__main__':
    main()
