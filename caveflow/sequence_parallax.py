"""Check a registered view by triangulating its matches from other views only."""
from itertools import combinations
import numpy as np

from .sequence_recover import centre,errors,summary


def intersect(origins, directions, tolerance, min_angle=3.):
    """Return the strongest positive-depth ray consensus, or None if degenerate."""
    c=np.asarray(origins,float)
    d=np.asarray(directions,float)
    if c.shape!=d.shape or c.ndim!=2 or c.shape[1]!=3 or tolerance<=0:
        raise ValueError('Expected aligned Nx3 rays and positive tolerance')
    if len(c)<2:
        return None
    norm=np.linalg.norm(d,axis=1)
    if np.any(norm<1e-12) or not np.isfinite(c).all() or not np.isfinite(norm).all():
        raise ValueError('Invalid rays')
    d=d/norm[:,None]
    proj=np.eye(3)-d[:,:,None]*d[:,None,:]
    rhs=np.einsum('ijk,ik->ij',proj,c)
    def support(x):
        v=x-c
        return np.linalg.norm(v/np.maximum(np.linalg.norm(v,axis=1)[:,None],1e-12)-d,axis=1)<=tolerance
    best=None
    for i,j in combinations(range(len(d)),2):
        angle=np.rad2deg(np.arccos(np.clip(d[i]@d[j],-1,1)))
        if not min_angle<=angle<=80 or np.linalg.norm(c[i]-c[j])<1e-10:
            continue
        x=np.linalg.solve(proj[i]+proj[j],rhs[i]+rhs[j])
        good=support(x)
        if not (good[i] and good[j]):
            continue
        x=np.linalg.solve(proj[good].sum(0),rhs[good].sum(0))
        if not support(x)[good].all():
            continue
        key=(int(good.sum()),float(angle))
        if best is None or key>best[0]:
            best=(key,x,good)
    return best


def triangulate(target,poses,pixels,links,camera,threshold=7.):
    """links maps each supporting view to (target, support) feature indices.

    Each target pixel generates at most one point. Its camera pose and ray
    never participate in estimating that point.
    """
    if target in links:
        raise ValueError('Target must not contribute a ray')
    rays={}
    for view,pairs in links.items():
        if not len(pairs):
            continue
        indices=np.asarray(pairs,int)
        mat=poses[view]
        uv=pixels[view][indices[:,1]]
        directions=np.column_stack((camera.cam_from_img(uv),np.ones(len(uv))))@mat[:,:3]
        c=centre(mat)
        for idx,direction in zip(indices[:,0],directions):
            views=rays.setdefault(idx,{})
            if view in views:
                raise ValueError('Ambiguous support view')
            views[view]=(c,direction)
    results={}
    for idx,views in rays.items():
        if len(views)<2:
            continue
        match=intersect(*zip(*views.values()),threshold/camera.mean_focal_length())
        if match is None:
            continue
        score,x,mask=match
        uv=pixels[target][idx]
        key=tuple(np.rint(uv))
        if key not in results or results[key][0]<score:
            results[key]=(score,x,uv,tuple(k for k,take in zip(views,mask) if take),idx)
    return list(results.values())


def ranges(matrix,xyz,uv,camera,cut):
    """Score a fixed pose without trimming by its own predicted error."""
    if not np.isfinite(cut) or cut<=0:
        raise ValueError('Expected positive range in model units')
    if not len(xyz):
        return {}
    distances=np.linalg.norm(xyz-centre(matrix),axis=1)
    err=errors(matrix,xyz,uv,camera)
    return {key:summary(err[mask]) for key,mask in (
        ('near',distances<cut),('far',distances>=cut),('all',distances>=0)) if mask.any()}
