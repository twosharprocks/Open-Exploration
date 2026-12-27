"""Check natural feature support in a registered binary COLMAP model."""
import argparse
import json
from pathlib import Path
import re

import numpy as np

from .holdout import camera
from .photopoint import lenses
from .selection import views


def _rays(lens,uv):
    """Batched inverse of Lens.pixel, rejecting singular regions as in Lens.ray."""
    f,c,_=lens.parts()
    if not np.all((uv>=0)&(uv<lens.size)):
        raise ValueError("Observation outside its calibrated image")
    x=(uv-c)/f
    for _ in range(24):
        err=lens.pixel(x)-uv
        j=np.stack([(lens.pixel(x+d)-lens.pixel(x-d))/2e-6 for d in np.eye(2)*1e-6],axis=2)
        if (not np.isfinite(j).all() or np.any(np.linalg.det(j)<=1e-7)
                or np.any(np.diagonal(j,axis1=1,axis2=2)<=0)):
            break
        if np.all(np.linalg.norm(err,axis=1)<1e-7):
            v=np.column_stack((x,np.ones(len(x))))
            return v/np.linalg.norm(v,axis=1)[:,None]
        x-=np.linalg.solve(j,err[...,None])[...,0]
    raise ValueError("Check calibration and lens coverage")


def _omit(track,origins,directions):
    """Subtract each ray's contribution before solving. Coordinates are recentred."""
    ref=origins.mean(axis=0)
    a=np.eye(3)-directions[:,:,None]*directions[:,None,:]
    b=np.einsum('ijk,ik->ij',a,origins-ref)
    def others(array):
        total=np.zeros((track.max()+1,*array.shape[1:]))
        np.add.at(total,track,array)
        return total[track]-array
    system=others(a)
    rhs=others(b)
    # Smallest eigenvalue per ray bounds the spread around the best common axis.
    spread=np.linalg.eigvalsh(system)[:,0]/(np.bincount(track)[track]-1)
    ok=spread>=np.sin(np.deg2rad(1.5))**2
    points=np.full_like(rhs,np.nan)
    points[ok]=np.linalg.solve(system[ok],rhs[ok,:,None])[...,0]+ref
    return points,ok


def _predict(track,photo,uv,frames):
    origins=np.array([f[2] for f in frames])[photo]
    rays=np.empty_like(origins)
    edges=np.r_[0,np.cumsum(np.bincount(photo,minlength=len(frames)))]
    for i,(lens,r,_) in enumerate(frames):
        sl=slice(edges[i],edges[i+1])
        if sl.start!=sl.stop:
            rays[sl]=_rays(lens,uv[sl])@r
    points,ok=_omit(track,origins,rays)
    errors=np.full(len(track),np.nan)
    for i,(lens,r,c) in enumerate(frames):
        idx=np.arange(edges[i],edges[i+1])
        idx=idx[ok[idx]]
        x=(points[idx]-c)@r.T
        front=x[:,2]>0
        x=x[front]
        err=lens.pixel(x[:,:2]/x[:,2:])-uv[idx[front]]
        errors[idx[front]]=np.linalg.norm(err,axis=1)
    return errors,ok,edges,points


def _trial(frame,xyz,pixels,cells):
    """Hold all other cameras fixed. Require agreement on two disjoint halves."""
    from scipy.optimize import least_squares
    from scipy.spatial.transform import Rotation
    lens,r,c=frame
    if len(xyz)<60:
        return dict(status="insufficient")
    # Stratify across the image, with no selection by original pixel error.
    parts=[[],[]]
    rng=np.random.default_rng(19)
    for cell in np.unique(cells):
        ids=rng.permutation(np.flatnonzero(cells==cell))
        for i,half in enumerate(parts):
            half.extend(ids[i::2])
    if any(len(h)<25 or len(set(cells[h]))<4 for h in parts):
        return dict(status="insufficient")
    depth=float(np.median(np.linalg.norm(xyz-c,axis=1)))
    x=(xyz-c)@r.T/depth
    def project(p,idx):
        local=(x[idx]-p[3:])@Rotation.from_rotvec(p[:3]).as_matrix().T
        return lens.pixel(local[:,:2]/np.maximum(local[:,2:],1e-6))-pixels[idx]
    fits=[]
    checks=[]
    for train,test in (parts,parts[::-1]):
        fit=least_squares(lambda p:project(p,train).ravel(),np.zeros(6),loss="soft_l1",
                          f_scale=2.,max_nfev=40,bounds=(-.025,.025))
        if not fit.success or np.any(fit.active_mask):
            return dict(status="unstable")
        fits.append(fit.x)
        old,new=[np.percentile(np.linalg.norm(project(p,test),axis=1),[50,90])
                 for p in (np.zeros(6),fit.x)]
        checks.append(dict(n=len(test),before=old.tolist(),after=new.tolist()))
    result=dict(status="hold",checks=checks)
    if all(q["after"][0]<=.95*q["before"][0] and q["before"][0]-q["after"][0]>=.1
           and q["after"][1]<=q["before"][1] for q in checks):
        # Require compatible predictions even on features outside each training half.
        disagreement=np.linalg.norm(project(fits[0],slice(None))-project(fits[1],slice(None)),axis=1)
        result["difference_p90_px"]=float(np.percentile(disagreement,90))
        if result["difference_p90_px"]<=1.:
            result["status"]="review"
            result["alternatives"]=[dict(rotation=(Rotation.from_rotvec(p[:3]).as_matrix()@r).tolist(),
                                         centre=(c+depth*r.T@p[3:]).tolist()) for p in fits]
    return result


def _confirm(row,frame,xyz,pixels):
    """Test both alternatives on separate three-view tracks, with two rays for depth."""
    trial=row['trial']
    trial['status']='hold'
    trial['extra_n']=len(xyz)
    if len(xyz)<20:
        return
    lens,r,c=frame
    bins=(pixels*3/lens.size).astype(int)@np.array([1,3])
    if len(np.unique(bins))<4:
        return
    def check(rotation,centre):
        x=(xyz-centre)@rotation.T
        if np.any(x[:,2]<=0):
            return None
        return np.percentile(np.linalg.norm(lens.pixel(x[:,:2]/x[:,2:])-pixels,axis=1),[50,90]).tolist()
    old=check(r,c)
    new=[check(np.array(p['rotation']),np.array(p['centre'])) for p in trial['alternatives']]
    trial['extra_before']=old
    trial['extra_after']=new
    if old and all(q and q[0]<old[0] and q[1]<=old[1] for q in new):
        trial['status']='review'
        row['reasons'].append("Check alternative pose")


def analyse(folder,*,test_poses=False):
    """Screen tracks by omission error without moving cameras or reading photographs."""
    folder=Path(folder)
    optics=lenses(folder/'cameras.bin')
    obs={}
    model=views(folder,with_camera=True,observations=obs)
    names=sorted(model,key=lambda s:re.sub(r'\d+',lambda m:m[0].zfill(24),s))
    frames=[]
    repeated=set()
    for n in names:
        pose,_,k=model[n]
        if k not in optics:
            raise ValueError("Unknown lens")
        points,freq=np.unique(obs[n]['point'],return_counts=True)
        repeated.update(points[freq>1].tolist())
        frames.append((optics[k],*camera(pose)))
    raw=np.concatenate([obs[n] for n in names])
    keys,inv,count=np.unique(raw['point'],return_inverse=True,return_counts=True)
    inv=inv.ravel()
    unique=~np.isin(keys,list(repeated))
    eligible=(count>=4)&unique
    use=eligible[inv]
    if use.sum()>1_500_000:
        raise ValueError("Use a smaller component with at most 1.5 million eligible observations")
    image=np.repeat(np.arange(len(names)),[len(obs[n]) for n in names])
    photo=image[use]
    uv=raw['xy'][use]
    track=inv[use]
    if len(track):
        err,ok,edges,points=_predict(track,photo,uv,frames)
    else:
        err,ok,edges=np.array([]),np.array([],bool),np.zeros(len(names)+1,int)
    passed=np.isfinite(err)&(err<=3)
    reliable=(count>=4)&(np.bincount(track[passed],minlength=len(keys))==count)
    # Rank useful pairs by spatial coverage first, then by shared reliable tracks.
    by_photo=[set(track[a:b][reliable[track[a:b]]].tolist()) for a,b in zip(edges,edges[1:])]
    members={}
    for i,items in enumerate(by_photo):
        for key in items:
            members.setdefault(key,[]).append(i)
    rows=[]
    for i,n in enumerate(names):
        sl=slice(edges[i],edges[i+1])
        errors=err[sl]
        valid=errors[np.isfinite(errors)]
        reasons=[]
        if len(valid)<20:
            reasons.append("Few testable features")
        p50,p90=map(float,np.percentile(valid,[50,90])) if len(valid) else (None,None)
        if len(valid)>=20 and (p50>3 or p90>6):
            reasons.append("High omission error")
        if ok[sl].sum()>len(valid):
            reasons.append("Invalid predicted point")
        lens=frames[i][0]
        cells=(uv[sl]*3/lens.size).astype(int)@np.array([1,3])
        bins=set()
        neighbours={}
        for key,cell in zip(track[sl],cells):
            if not reliable[key]:
                continue
            bins.add(int(cell))
            for j in members[key]:
                if j!=i:
                    neighbours.setdefault(j,[]).append(int(cell))
        if len(bins)<4:
            reasons.append("Limited image coverage")
        pairs=sorted((dict(photo=names[j],shared=len(v),cells=len(set(v)))
                      for j,v in neighbours.items()),key=lambda d:(-d['cells'],-d['shared'],d['photo']))
        if not pairs or not any(p['cells']>=3 and p['shared']>=8 for p in pairs):
            reasons.append("Weak overlap")
        trial=None
        if test_poses and len(valid)>=60 and len(valid)==ok[sl].sum():
            mask=np.isfinite(errors)
            trial=_trial(frames[i],points[sl][mask],uv[sl][mask],cells[mask])
        rows.append(dict(photo=n,stream=Path(n).parent.as_posix(),observed=len(obs[n]),
                         eligible=len(errors),weak=int((~ok[sl]).sum()),tested=len(valid),
                         invalid=int(ok[sl].sum()-len(valid)),median_px=p50,p90_px=p90,
                         stable=len(by_photo[i]),cells=len(bins),partners=pairs[:3],reasons=reasons,trial=trial))
    check=[i for i,row in enumerate(rows) if (row["trial"] or {}).get("status")=="review"]
    if check:
        extra=unique&(count==3)
        extra&=np.isin(keys,raw['point'][np.isin(image,check)])
        select=extra[inv]
        if select.any():
            pixels=raw['xy'][select]
            e,_,cuts,xyz=_predict(inv[select],image[select],pixels,frames)
        for i in check:
            if not select.any():
                rows[i]['trial'].update(status="hold",extra_n=0)
                continue
            sl=slice(cuts[i],cuts[i+1])
            good=np.isfinite(e[sl])
            _confirm(rows[i],frames[i],xyz[sl][good],pixels[sl][good])
    return dict(kind="natural",tracks=len(keys),repeated=len(repeated),eligible=int(eligible.sum()),stable=int(reliable.sum()),
                stable_ids=keys[reliable].tolist(),tested=int(np.isfinite(err).sum()),test_poses=test_poses,
                flagged=sum(bool(row['reasons']) for row in rows),rows=rows)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model",type=Path)
    parser.add_argument("report",type=Path)
    parser.add_argument("--test-poses",action="store_true",help="Test separate camera adjustments using SciPy")
    args=parser.parse_args()
    result=analyse(args.model,test_poses=args.test_poses)
    with args.report.open('x',encoding='utf8') as out:
        json.dump(result,out,indent=2,allow_nan=False)
    print(f"{result['stable']} stable tracks, {result['flagged']} photos to review")


if __name__=="__main__":
    main()
