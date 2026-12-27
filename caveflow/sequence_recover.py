"""Estimate missing poses from a fixed photographic reference and test both flanks."""
import argparse
from collections import defaultdict
import hashlib
from pathlib import Path
import sqlite3

import numpy as np

from .__main__ import sha, write
from .sequence_bundle import families
from .sequence_candidates import features, inventory, read, stamp
from .sequence_network import fingerprints
from .sequence_links import spread
from .storage import parse_paths


def unique_hits(rows, family):
    """Count each reference family and rounded query pixel at most once."""
    votes = defaultdict(set)
    ranked = []
    for idx,x,y,pid,view,_,ratio in rows:
        key = (round(x),round(y)),family[int(pid)]
        votes[key].add(int(view))
        ranked.append((float(ratio),key,int(idx),int(pid)))
    seen,used,result = set(),set(),[]
    for ratio,key,idx,pid in sorted(ranked):
        uv,fam=key
        if (len(votes[key])<2 and ratio>.71) or uv in seen or fam in used:
            continue
        seen.add(uv)
        used.add(fam)
        result.append((idx,pid,fam))
    return result


def split(fams):
    # Keep the same rock on one side for the full sequence.
    return np.array([hashlib.sha256(f'23/{i}'.encode()).digest()[0]%2 for i in fams])


def centre(p):
    return -p[:,:3].T @ p[:,3]


def summary(values):
    if not len(values) or not np.isfinite(values).all():
        raise ValueError('No finite check measurements')
    return dict(n=len(values),median=float(np.median(values)),p90=float(np.percentile(values,90)))


def errors(p, xyz, uv, cam):
    x=xyz@p[:,:3].T+p[:,3]
    valid=x[:,2]>0
    d=np.full(len(x),1.e9)
    if valid.any():
        d[valid]=np.linalg.norm(cam.img_from_cam(x[valid])-uv[valid],axis=1)
    d[~np.isfinite(d)]=1.e9
    return d


def polish(cam, xyz, uv, seeds):
    """Compare competing PnP solutions with bounded, robust reprojection costs."""
    from scipy.optimize import least_squares
    from scipy.spatial.transform import Rotation
    def cost(p):
        return np.minimum(errors(p,xyz,uv,cam),12).sum()
    def matrix(v):
        return np.column_stack((Rotation.from_rotvec(v[:3]).as_matrix(),v[3:]))
    def residual(v):
        p=matrix(v)
        raw=xyz@p[:,:3].T+p[:,3]
        mask=raw[:,2]>0
        d=np.full_like(uv,30.,dtype=float)
        if mask.any():
            d[mask]=cam.img_from_cam(raw[mask])-uv[mask]
        return np.clip(np.nan_to_num(d,nan=30.),-30.,30.).ravel()
    candidates=[]
    for p in seeds:
        v=np.r_[Rotation.from_matrix(p[:,:3]).as_rotvec(),p[:,3]]
        solution=least_squares(residual,v,loss='cauchy',f_scale=4.,max_nfev=50)
        if solution.success:
            candidates.append(matrix(solution.x))
    return min(candidates or seeds,key=cost)


def estimate(cam, xyz, uv, seed, robust=False):
    if len(xyz)<10:
        return None
    import pycolmap as pc
    opts=pc.AbsolutePoseEstimationOptions()
    opts.ransac.random_seed=seed
    opts.ransac.max_error=12
    opts.ransac.max_num_trials=40000
    opts.ransac.min_inlier_ratio=.02
    opts.ransac.num_threads=1
    solutions=[]
    for offset in ([0,48,83] if robust else [0]):
        opts.ransac.random_seed=seed+offset
        pose=pc.estimate_and_refine_absolute_pose(uv,xyz,cam,opts)
        if pose is not None:
            solutions.append(pose['cam_from_world'].matrix())
    if solutions:
        return polish(cam,xyz,uv,solutions) if robust else solutions[0]
    return None


def solve(cam, xyz, uv, fams, robust=False):
    """Predict on two disjoint sets. No query trajectory or neighbour constraints."""
    flags=split(fams)
    both=np.ones(len(uv),bool)
    fits=[estimate(cam,xyz[k],uv[k],seed,robust) for k,seed in zip((both,flags==0,flags==1),(23,41,59))]
    reasons=[]
    result=dict(candidates=len(uv),reasons=reasons)
    if fits[0] is None:
        reasons.append('No pose')
        return result, np.zeros(len(uv),bool)
    p=fits[0]
    err=errors(p,xyz,uv,cam)
    good=err<=12
    result.update(matrix=p.tolist(),centre=centre(p).tolist(),inliers=int(good.sum()))
    if good.sum()<24:
        reasons.append('Too few inliers')
    if good.any():
        result['fit_px']=summary(err[good])
    size=np.array([cam.width,cam.height])
    cells=spread(uv[good],size) if good.any() else 0
    result['cells']=cells
    if cells<4:
        reasons.append('Limited image coverage')
    if any(x is None for x in fits[1:]) or not good.any():
        reasons.append('Incomplete split')
        return result,good
    a,b=fits[1:]
    dist=float(np.linalg.norm(centre(a)-centre(b)))
    scale=float(np.median(np.linalg.norm(xyz[good]-centre(p),axis=1)))
    angle=float(np.rad2deg(np.arccos(np.clip((np.trace(a[:,:3]@b[:,:3].T)-1)*.5,-1,1))))
    result.update(range_units=scale,split_separation=dist/max(1.e-12,scale),angle_deg=angle,checks=[])
    if result['split_separation']>.025 or angle>1:
        reasons.append('Split poses diverge')
    for side,own,test in ((0,a,b),(1,b,a)):
        # Test the full independent consensus from the other fit. Do not
        # prefilter by the pose under test or the combined solution.
        mask=(flags==side)&(errors(own,xyz,uv,cam)<=12)
        if mask.sum()<10:
            reasons.append('Insufficient split support')
            continue
        transfer=summary(errors(test,xyz[mask],uv[mask],cam))
        transfer.update(side=side,cells=spread(uv[mask],size))
        result['checks'].append(transfer)
        if transfer['cells']<3 or transfer['median']>10 or transfer['p90']>25:
            reasons.append('Weak split transfer')
    return result,good


def epipolar(a,b,u,v,cam):
    """First-order symmetric epipolar distance in equivalent focal-plane pixels."""
    r=b[:,:3]@a[:,:3].T
    t=b[:,3]-r@a[:,3]
    if np.linalg.norm(t)<1e-10:
        raise ValueError('Zero baseline')
    x=np.column_stack((cam.cam_from_img(u),np.ones(len(u))))
    y=np.column_stack((cam.cam_from_img(v),np.ones(len(v))))
    second=np.cross(t,x@r.T)
    first=np.cross(y,t)@r
    norm=np.minimum(np.linalg.norm(first[:,:2],axis=1),np.linalg.norm(second[:,:2],axis=1))
    err=np.abs((second*y).sum(axis=1))*cam.mean_focal_length()/np.maximum(norm,1e-14)
    err[(norm<1e-14)|~np.isfinite(err)]=1.e9
    return err


def pair_checks(query,photos,observations,cam):
    """Reserve query-query two-view observations unused by either pose."""
    by_id={x['id']:x['name'] for x in photos}
    con=sqlite3.connect((query/'images.db').resolve().as_uri()+'?mode=ro',uri=True)
    checks=[]
    try:
        for pair,n,blob in con.execute('SELECT pair_id,rows,data FROM two_view_geometries WHERE rows>=15 ORDER BY pair_id'):
            i,j=divmod(pair,2147483647)
            if i not in by_id or j not in by_id or i not in observations or j not in observations:
                continue
            a,u,left=observations[i]
            b,v,right=observations[j]
            rows=np.frombuffer(blob,'<u4').reshape(n,2)
            used1,used2=set(left),set(right)
            unique=[]
            for m,k in rows:
                s,t=tuple(np.rint(u[m])),tuple(np.rint(v[k]))
                if s not in used1 and t not in used2:
                    unique.append((m,k))
                    used1.add(s)
                    used2.add(t)
            row=dict(first=by_id[i],second=by_id[j],raw=n,unused=len(unique),ok=False)
            if len(unique)>=15:
                x,y=np.asarray(unique).T
                try:
                    d=summary(epipolar(a,b,u[x],v[y],cam))
                    row.update(pixels=d,ok=d['median']<=10 and d['p90']<=25)
                except ValueError:
                    row['error']='Undefined pair geometry'
            checks.append(row)
    finally:
        con.close()
    return checks


def run(query,reference,calibration,candidates,out,component,robust=False):
    import pycolmap as pc
    if out.exists() or any(out.resolve().is_relative_to(p.resolve()) for p in
                           (query,reference,calibration,candidates)):
        raise ValueError('Use a separate new output')
    source=candidates/'candidates.json'
    index=read(source)
    model=index['model']
    if not isinstance(model,int) or min(component,model)<0 or index['version']!=1:
        raise ValueError('Invalid input selection')
    origin=reference/'models'/str(model)
    calib=calibration/'models'/str(component)
    def state():
        return dict(reference=stamp(reference),query=stamp(query),model=fingerprints(origin))
    before=state()
    if before!=index['inputs']:
        raise ValueError('Changed observations')
    hashes=dict(model=fingerprints(calib),source=sha(calibration/'input.json'),index=sha(source))
    fixed=pc.Reconstruction(origin)
    lens=pc.Reconstruction(calib)
    if not fixed.is_valid() or not lens.is_valid() or len(lens.cameras)!=1:
        raise ValueError('Invalid reference or calibration')
    cam=next(iter(lens.cameras.values()))
    q=inventory(query)
    aux=inventory(calibration)
    r=inventory(reference)
    photos=index['photos']
    names=[photo['name'] for photo in photos]
    streams=[read(d/'input.json') for d in (query,calibration)]
    if (not names or len(names)!=len(set(names)) or
        [cam.width,cam.height]!=streams[0]['size'] or streams[0]['camera']!=streams[1]['camera'] or
        {q[n] for n in names} & ({aux[im.name] for im in lens.images.values()}|
                                 {r[im.name] for im in fixed.images.values()})):
        raise ValueError('Use distinct query, reference and lens observations at matching query resolution')
    family=families(fixed)
    info={}
    observations={}
    for k, (photo,(name,iid,xy,_)) in enumerate(zip(photos,features(query,names),strict=True)):
        f=candidates/f'photo-{k:04d}.npz'
        if photo['id']!=iid or photo['file']!=f.name or sha(f)!=photo['sha256']:
            raise ValueError('Changed feature matches')
        with np.load(f,allow_pickle=False) as cache:
            rows=cache['hits']
        if (rows.shape!=(photo['count'],7) or not np.isfinite(rows).all() or
            (rows[:,0]<0).any() or not np.array_equal(xy[rows[:,0].astype(int)],rows[:,1:3])):
            raise ValueError('Invalid cached observations')
        pairs=unique_hits(rows,family)
        uv=xy[[p[0] for p in pairs]].astype(float)
        xyz=np.asarray([fixed.points3D[p[1]].xyz for p in pairs]).reshape(-1,3)
        fams=[p[2] for p in pairs]
        result,good=solve(cam,xyz,uv,fams,robust)
        result['id']=iid
        result['tracks']=[[*t,int(flag),bool(ok)] for t,flag,ok in zip(pairs,split(fams),good)]
        info[name]=result
        if 'matrix' in result:
            observations[iid]=np.array(result['matrix']),xy,set(map(tuple,np.rint(uv)))
        print(name,result.get('inliers'),result['reasons'],flush=True)
    edges=pair_checks(query,photos,observations,cam)
    if state()!=before or hashes!=dict(model=fingerprints(calib),source=sha(calibration/'input.json'),index=sha(source)):
        raise ValueError('Source changed during run')
    out.mkdir(parents=True)
    write(out/'poses.json',dict(inputs=before,checksums=hashes,model=model,calibration=component,
          camera=cam.model.name,params=cam.params.tolist(),size=[cam.width,cam.height],
          units='arbitrary',convention='camera from reference',photos=info,pairs=edges,robust=robust,
          track_columns=['query_index','reference_point','family','split','consensus']))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('query','reference','calibration','candidates','out'):
        parser.add_argument(arg,type=Path)
    parser.add_argument('--component',type=int,required=True)
    parser.add_argument('--robust',action='store_true',help='Repeat PnP and polish with robust loss')
    run(**vars(parse_paths(parser,writes='',exports='out')))
