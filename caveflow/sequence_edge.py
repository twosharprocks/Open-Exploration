"""Validate an edge between ordered components before adding it to a network."""
import argparse
import json
from pathlib import Path

import numpy as np

from .__main__ import sha, write
from . import sequence_bundle as ba
from .sequence import order
from .storage import parse_paths


def interval(rows):
    names = sorted({name for name,_,_ in rows},key=order)
    if len(names)<6:
        raise ValueError('Insufficient independent query photographs')
    width = max(2,len(names)//6)
    start = (len(names)-width)//2
    return [names[start],names[start+width-1]]


def rigid_gate(metrics):
    reasons = []
    if metrics['invalid']:
        reasons.append('Unprojectable checks')
    for key, md, hi in (('relative',.025,.05),('pixels',10.,25.)):
        group = metrics['overall'][key]
        if group['median'] > md or group['p90'] > hi:
            reasons.append(key+' outside limits')
        if any(x[key]['median'] > md for x in metrics['thirds']):
            reasons.append(key+' local error')
    return reasons


def refine_similarity(pc,a,b,train,initial):
    """Minimise symmetric pixel transfer on training observations only."""
    from scipy.optimize import least_squares
    from scipy.spatial.transform import Rotation
    def pack(rec,side):
        geo=ba.geometry(rec)
        observations=[(k,e.image_id,e.point2D_idx) for k,p in enumerate(train)
                      for e in rec.points3D[p[side]].track.elements]
        idx=np.array([k for k,_,_ in observations])
        poses=np.array([geo[i][0] for _,i,_ in observations])
        uv=np.array([rec.images[i].points2D[j].xy for _,i,j in observations])
        camera=next(iter(rec.cameras.values()))
        def project(x):
            q=np.einsum('nij,nj->ni',poses[:,:,:3],x[idx])+poses[:,:,3]
            err=camera.img_from_cam(q)-uv
            err[q[:,2]<=0]=5000.
            return np.clip(err,-5000,5000).ravel()
        return np.stack([rec.points3D[p[side]].xyz for p in train]),project
    x,pa=pack(a,0)
    y,pb=pack(b,1)
    def unpack(z):
        return Rotation.from_rotvec(z[:3]).as_matrix(),np.exp(z[3]),z[4:]
    def objective(z):
        r,s,t=unpack(z)
        return np.concatenate((pb(s*x@r.T+t),pa((y-t)@r/s)))
    fit=least_squares(objective,np.zeros(7),loss='soft_l1',f_scale=3.,max_nfev=50)
    if not fit.success or not np.isfinite(fit.x).all():
        raise ValueError('Similarity optimisation failed')
    r,s,t=unpack(fit.x)
    a.transform(pc.Sim3d(s,pc.Rotation3d(r),t))
    initial.update(scale=float(s*initial['scale']),rotation=(r@initial['rotation']).tolist(),
                   translation=(s*r@initial['translation']+t).tolist(),pixel_refined=True)


def run(first, second, links, out, anchor=None, fixed_model=None, pixel_fit=False, fixed_other=None,
        fixed_lenses=False):
    import pycolmap as pc
    roots = [p.resolve() for p in (first,second)]
    if roots[0]==roots[1] or out.exists() or any(out.resolve().is_relative_to(p) for p in roots):
        raise ValueError('Use distinct streams and a fresh output')
    data = json.loads(links.read_bytes())
    if data['streams'] != [sha(p/'input.json') for p in roots]:
        raise ValueError('Stream identity changed')
    models = data['models']
    if len(models)!=2 or any(type(m)!=int or m<0 for m in models):
        raise ValueError('Bad model IDs')
    paths = [root/'models'/str(i) for root,i in zip(roots,models)]
    if fixed_other is not None and fixed_model is None:
        raise ValueError('Provide both placed models')
    for which,placed in enumerate((fixed_model,fixed_other)):
        if placed is None:
            continue
        if anchor not in ('A','B'):
            raise ValueError('A placed model must be locked')
        slot = int(anchor=='B') ^ which
        origin = json.loads((placed/'origin.json').read_bytes())
        if (origin['stream'] != data['streams'][slot] or origin['model'] != models[slot]
                or origin['hashes'] != {p.name:sha(p) for p in placed.glob('*.bin')}):
            raise ValueError('Wrong or changed placed component')
        paths[slot] = placed
    def digests():
        return [{p.name:sha(p) for p in d.glob('*.bin')} for d in paths]
    hashes = digests()
    if any(not h for h in hashes) or any(json.loads((r/'mapper.json').read_bytes())['exit'] for r in roots):
        raise ValueError('Unfinished source models')
    sources = [pc.Reconstruction(p) for p in paths]
    groups = [ba.families(r) for r in sources]
    out.mkdir(parents=True)
    report = dict(hashes=hashes, links=sha(links), models=models, streams=data['streams'],
                  anchor=anchor, pixel_fit=pixel_fit,fixed_lenses=fixed_lenses,
                  status='hold', trials=[], reasons=[],version=1)
    try:
        rows = ba.representatives(ba.linked(*sources,data['pairs']),groups,2)
        report['rocks'] = len(rows)
        span = interval(rows)
        report['span'] = span
        splits = [ba.split(rows,seed)[:2] for seed in (23,41)]
        splits.append(ba.span_split(rows,sources[0],groups[0],span)[:2])
        if splits[0][1]==splits[1][1]:
            raise ValueError('Identical test split')
        candidates = []
        for (train,test),seed in zip(splits,(23,41,23)):
            a,b = [pc.Reconstruction(p) for p in paths]
            initial = ba.align(pc,a,b,train)
            if pixel_fit:
                refine_similarity(pc,a,b,train,initial)
            rec,pairs,guards,shared = ba.assemble(pc,[a,b],train,test,seed,groups)
            before = ba.measure(rec,pairs,guards)
            report['trials'].append(dict(seed=seed, train=train, tests=test, initial=initial,
                    before=before, guards=[[i for i,_ in g] for g in guards],
                    rigid_reasons=rigid_gate(before)))
            candidates.append((rec,pairs,guards,shared))
        if not any(t['rigid_reasons'] for t in report['trials']):
            report['status']='similarity'
        elif pixel_fit or fixed_other is not None:
            report['reasons']=sorted(set(r for t in report['trials'] for r in t['rigid_reasons']))
        else:
            for trial,(rec,pairs,guards,shared) in zip(report['trials'],candidates):
                solution=ba.solve(pc,rec,not fixed_lenses,100,anchor)
                after=ba.measure(rec,pairs,guards)
                reasons=ba.gate(trial['before'],after)
                if solution['termination']!='CONVERGENCE':
                    reasons.append('No convergence')
                trial.update(after=after,solver=solution,reasons=reasons,shared=shared)
                if reasons:
                    report['reasons']=reasons
                    break
            else:
                report['status']='adjusted'
                model=out/'model'
                model.mkdir()
                candidates[0][0].write_binary(model)
                report['adjusted_hashes']={p.name:sha(p) for p in model.glob('*.bin')}
    except (ValueError,np.linalg.LinAlgError) as exc:
        report['reasons']=[str(exc)]
    if hashes!=digests() or sha(links)!=report['links']:
        raise ValueError('Sources changed')
    write(out/'edge.json',report)
    print(out.name,report['status'],report.get('rocks'),report['reasons'],flush=True)
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ('first','second','links','out'):
        p.add_argument(arg,type=Path)
    p.add_argument('--anchor',choices=['A','B'])
    p.add_argument('--fixed-lenses',action='store_true',help='Preserve both input calibrations')
    p.add_argument('--pixel-fit',action='store_true',help='Test a similarity optimised on image pixels only')
    p.add_argument('--fixed-model',type=Path,help='Placed single-camera view of the locked side')
    p.add_argument('--fixed-other',type=Path,help='Also lock the other model and only test a similarity')
    run(**vars(parse_paths(p)))


if __name__=='__main__':
    main()
