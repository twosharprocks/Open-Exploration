"""Withhold all shared keypoints of a neighbouring pair and independently refit both cameras."""
import argparse
from pathlib import Path
import sqlite3
import numpy as np

from .__main__ import sha, write
from .sequence_candidates import features, read, stamp
from .sequence_network import fingerprints
from .sequence_recover import centre, epipolar, errors, estimate, summary
from .storage import parse_paths


def independent_pairs(u,v,raw):
    used1,used2=set(),set()
    keep=[]
    for i,j in raw:
        a,b=tuple(np.rint(u[i])),tuple(np.rint(v[j]))
        if a not in used1 and b not in used2:
            keep.append((i,j))
            used1.add(a)
            used2.add(b)
    return np.array(keep,dtype=int).reshape(-1,2)


def reserve(track_rows,xy,indices):
    """Remove alias pixels for every endpoint, including dropped duplicates."""
    excluded=set(map(tuple,np.rint(xy[indices])))
    return [(i,p) for i,p,*_ in track_rows if tuple(np.rint(xy[i])) not in excluded]


def positive_fraction(a,b,u,v,cam):
    rays=[]
    for p,uv in ((a,u),(b,v)):
        vec=np.column_stack((cam.cam_from_img(uv),np.ones(len(uv))))@p[:,:3]
        rays.append(vec/np.linalg.norm(vec,axis=1,keepdims=True))
    x,y=rays
    base=centre(b)-centre(a)
    dot=(x*y).sum(axis=1)
    dx,dy=x@base,y@base
    return float(((dx-dot*dy>0)&(dot*dx-dy>0)).mean())


def check(a,b,u,v,cam):
    if np.linalg.norm(centre(a)-centre(b))<1e-10:
        return dict(ok=False,reason='Missing baseline')
    d=summary(epipolar(a,b,u,v,cam))
    front=positive_fraction(a,b,u,v,cam)
    return dict(pixels=d,front=front,ok=d['n']>=15 and d['median']<=10 and d['p90']<=25 and front>=.9)


def judge(first,second,raw,reference,cam,robust=False):
    f,u=first
    g,v=second
    pairs=independent_pairs(u,v,raw)
    result=dict(distinct=len(pairs),ok=False)
    if len(pairs)<15:
        return dict(result,reason='Insufficient pair support')
    x,y=u[pairs[:,0]],v[pairs[:,1]]
    solved=[]
    support=[]
    for data,xy,indices in [(f,u,raw[:,0]),(g,v,raw[:,1])]:
        if data['reasons']:
            return dict(result,reason='Split fit failed')
        ties=reserve(data['tracks'],xy,indices)
        if len(ties)<24:
            return dict(result,reason='Insufficient remaining matches')
        uv=np.asarray([xy[i] for i,_ in ties],float)
        xyz=np.array([reference.points3D[p].xyz for _,p in ties])
        pose=estimate(cam,xyz,uv,71,robust)
        if pose is None:
            return dict(result,reason='Refit unavailable')
        solved.append(pose)
        support.append(int((errors(pose,xyz,uv,cam)<=12).sum()))
    result['support']=support
    result['withheld']=check(*solved,x,y,cam)
    result['final']=check(np.array(f['matrix']),np.array(g['matrix']),x,y,cam)
    result['ok']=min(support)>=20 and result['withheld']['ok'] and result['final']['ok']
    return result


def run(query, reference, poses, out):
    import pycolmap as pc
    if out.exists() or any(out.resolve().is_relative_to(p.resolve()) for p in (query,reference,poses)):
        raise ValueError('Choose a fresh sibling output')
    record=poses/'poses.json'
    info=read(record)
    photos=info['photos']
    model=reference/'models'/str(info['model'])
    def state():
        return dict(reference=stamp(reference),query=stamp(query),model=fingerprints(model))
    digest=sha(record)
    if state()!=info['inputs']:
        raise ValueError('Inputs have changed')
    rec=pc.Reconstruction(model)
    cam=pc.Camera(model=info['camera'],params=info['params'],width=info['size'][0],height=info['size'][1])
    names=list(photos)
    xy={n:k.astype(float) for n,_,k,_ in features(query,names)}
    results=[]
    db=sqlite3.connect((query/'images.db').resolve().as_uri()+'?mode=ro',uri=True)
    try:
        for a,b in zip(names,names[1:]):
            i,j=photos[a]['id'],photos[b]['id']
            key=min(i,j)*2147483647+max(i,j)
            row=db.execute('SELECT data FROM two_view_geometries WHERE pair_id=? AND rows>0',(key,)).fetchone()
            raw=np.frombuffer(row[0],'<u4').reshape(-1,2) if row else np.empty((0,2),int)
            if i>j:
                raw=raw[:,::-1]
            result=judge((photos[a],xy[a]),(photos[b],xy[b]),raw,rec,cam,info.get('robust',False))
            results.append(dict(first=a,second=b,**result))
            print(a,b,result['distinct'],result['ok'],result.get('reason',result.get('withheld')),flush=True)
    finally:
        db.close()
    if state()!=info['inputs'] or sha(record)!=digest:
        raise ValueError('Inputs changed during checks')
    out.mkdir(parents=True)
    write(out/'flanks.json',dict(poses=digest,edges=results))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('query','reference','poses','out'):
        parser.add_argument(arg,type=Path)
    run(**vars(parse_paths(parser,writes='',exports='out')))
