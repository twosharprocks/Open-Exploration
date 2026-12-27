"""Attach one photo sequence to several fixed components in an accepted local frame."""
import argparse
from itertools import combinations
import hashlib
from pathlib import Path
import re

import numpy as np

from . import sequence_bundle as ba
from .__main__ import sha, write
from .sequence import order
from .sequence_edge import interval, rigid_gate
from .sequence_network import append_model, fingerprints, read, save_group
from .storage import parse_paths


def orient(data, stream, model, reference, component, prefix):
    """Normalise each bridge to moving first, fixed second, including the pixel columns."""
    sides = list(zip(data['streams'], data['models']))
    expect = [(stream, model), (reference, component)]
    if sides not in (expect, expect[::-1]) or stream == reference:
        raise ValueError('Bridge does not match the two declared components')
    reverse = sides != expect
    result = []
    for row in data['pairs']:
        a, b = (row['b'], row['a']) if reverse else (row['a'], row['b'])
        coords = np.asarray(row['pixels'], float)
        if coords.ndim != 2 or coords.shape[1] != 4 or not np.isfinite(coords).all():
            raise ValueError('Invalid pixel correspondences')
        if reverse:
            coords = coords[:, [2,3,0,1]]
        result.append(dict(a=a, b=prefix+'/'+b, pixels=coords))
    return result


def partition(routes, families):
    """Keep only unambiguous rock families. Never split a rock across routes."""
    candidates = {}
    for label, rows in routes.items():
        for name, i, j in ba.representatives(rows, families, 2):
            key = families[0][i], families[1][j]
            candidates.setdefault(key, []).append((label, name, i, j))
    clean = {k: [] for k in routes}
    for key in ba.one_to_one(candidates):
        # Shared tracks may be observed by two anchors. Count them only once.
        label, name, i, j = min(candidates[key], key=lambda x: (order(x[1]), x[0]))
        clean[label].append((name, i, j))
    return clean


def closure(fixed,raw,cameras,families):
    """Check the fixed routes directly, using moving IDs only for correspondence."""
    geometry=ba.geometry(fixed)
    ties={}
    for label,rows in raw.items():
        ties[label]={families[0][i]:(name,j) for name,i,j in ba.representatives(rows,families,2)}
    results=[]
    for left,right in combinations(ties,2):
        invalid=[]
        checks=[]
        for key in sorted(ties[left].keys() & ties[right].keys()):
            name,i=ties[left][key]
            other,j=ties[right][key]
            u=obs(fixed,i,cameras[left])
            v=obs(fixed,j,cameras[right])
            x=ba.ray_fit(u,geometry,fixed)
            y=ba.ray_fit(v,geometry,fixed)
            depth=np.median([np.linalg.norm(y-geometry[k][1]) for k,_ in v])
            px=(ba.pixel_error(x,v,geometry,fixed,invalid)+ba.pixel_error(y,u,geometry,fixed,invalid))/2
            checks.append(dict(family=key,images=[name,other],point_ids=[i,j],pixels=px,
                               relative=float(np.linalg.norm(x-y)/depth)))
        results.append(dict(left=left,right=right,invalid=len(invalid),checks=checks,
                            pixels=ba.stats([t['pixels'] for t in checks]) if checks else None))
    return results


def obs(rec, pid, camera=None):
    return [(e.image_id,e.point2D_idx) for e in rec.points3D[pid].track.elements
            if camera is None or rec.images[e.image_id].camera_id == camera]


def spans(rows, moving, family):
    windows = {}
    for label, group in rows.items():
        names = sorted({row[0] for row in group},key=order)
        if not names:
            raise ValueError('No supported matches in '+label)
        # A short overlap is a check on the other routes, never its own anchor.
        windows[label] = interval(group) if len(names)>=6 else [names[0],names[-1]]
    held = set()
    for im in moving.images.values():
        if any(order(lo)<=order(im.name)<=order(hi) for lo,hi in windows.values()):
            held.update(family[p.point3D_id] for p in im.points2D if p.has_point3D())
    return windows, held


def blocked(group, families, held):
    train, test = [], []
    for name, i, j in sorted(group,key=lambda row: order(row[0])):
        (test if families[i] in held else train).append((i,j))
    if len(test)<30 or (train and (len(train)<30 or
            len({name for name,i,j in group if families[i] not in held})<6)):
        raise ValueError(f'Insufficient interval support ({len(train)} train, {len(test)} test)')
    return train, [(k,int(i),int(j)) for k,g in enumerate(np.array_split(test,3)) for i,j in g]


def controls(rec, family, excluded, seed):
    choices = {}
    for pid, point in sorted(rec.points3D.items(),key=lambda p:p[0]):
        if family[pid] not in excluded and point.track.length()>=4 and 0<=point.error<=3:
            choices.setdefault(family[pid],pid)
    count = min(800,len(choices)//10)
    if count < 30:
        raise ValueError('Insufficient separate internal controls')
    return sorted(choices.values(),key=lambda i:hashlib.sha256(f'{seed}/0/{i}'.encode()).digest())[:count]


def internal(rec, geo, guards):
    errors=[]
    for track in guards:
        seq=sorted(track)
        x=ba.ray_fit(seq[:-1],geo,rec)
        errors.append(ba.pixel_error(x,seq[-1:],geo,rec))
    return ba.stats(errors)


def score(rec, fixed, geo, ref_geo, samples):
    rows=[]
    invalid=[]
    for third, a, b in samples:
        x=ba.ray_fit(a,geo,rec)
        y=ba.ray_fit(b,ref_geo,fixed)
        scale=np.median([np.linalg.norm(y-ref_geo[i][1]) for i,_ in b])
        if scale<=0:
            raise ValueError('Non-positive reference depth')
        px=(ba.pixel_error(x,b,ref_geo,fixed,invalid)+ba.pixel_error(y,a,geo,rec,invalid))/2
        rows.append((third,float(np.linalg.norm(x-y)/scale),px))
    def metrics(items):
        return dict(relative=ba.stats([r[1] for r in items]),pixels=ba.stats([r[2] for r in items]))
    return dict(overall=metrics(rows),thirds=[metrics([r for r in rows if r[0]==k]) for k in range(3)],
                invalid=len(invalid),controls_px=[],residuals=rows)


def optimize(pc, rec, locked, refine, frozen=()):
    conf=pc.BundleAdjustmentConfig()
    for iid in sorted(rec.reg_image_ids()):
        conf.add_image(iid)
    for pid in sorted(locked):
        conf.add_constant_point(pid)
    for i in frozen:
        im=rec.images[i]
        conf.set_constant_rig_from_world_pose(im.frame_id)
        conf.set_constant_cam_intrinsics(im.camera_id)
    options=pc.BundleAdjustmentOptions()
    options.refine_focal_length=options.refine_extra_params=refine
    options.refine_principal_point=False
    options.print_summary=False
    opt=options.ceres
    opt.use_gpu=False
    opt.loss_function_type=pc.LossFunctionType.HUBER
    opt.loss_function_scale=3.
    opt.max_num_images_direct_sparse_cpu_solver=max(
        opt.max_num_images_direct_dense_cpu_solver+1,rec.num_images()+1)
    solver=opt.solver_options
    solver.num_threads=6
    solver.max_num_iterations=100
    solver.initial_trust_region_radius=1e7
    solver.function_tolerance=1e-7
    adjuster=pc.create_default_bundle_adjuster(options,conf,rec)
    result=adjuster.solve()
    if not result.is_solution_usable():
        raise ValueError(result.brief_report())
    rec.update_point_3d_errors()
    return dict(termination=result.termination_type.name,summary=result.brief_report())


def image_solve(pc,rec,fixed,targets,refine,calibrations):
    """Optimise transient tie landmarks against fixed views, then discard those views."""
    joint=pc.Reconstruction(rec)
    frozen={}
    cameras={}
    for pid,target in targets.items():
        for i,j in obs(fixed,target,calibrations[pid]):
            im=fixed.images[i]
            if im.camera_id not in cameras:
                c=im.camera
                cid=max(joint.cameras.keys())+1
                cameras[im.camera_id]=cid
                joint.add_camera_with_trivial_rig(pc.Camera(camera_id=cid,model=c.model,
                    width=c.width,height=c.height,params=c.params.copy()))
            if i not in frozen:
                iid=max(joint.images.keys())+1
                frozen[i]=iid
                view=pc.Image(name=im.name,image_id=iid,camera_id=cameras[im.camera_id],
                              keypoints=np.array([p.xy for p in im.points2D]))
                joint.add_image_with_trivial_frame(view,im.cam_from_world())
            joint.add_observation(pid,pc.TrackElement(frozen[i],j))
    result=optimize(pc,joint,[],refine,frozen.values())
    for i,j in frozen.items():
        if not np.allclose(fixed.images[i].cam_from_world().matrix(),
                           joint.images[j].cam_from_world().matrix(),rtol=0,atol=1e-10):
            raise ValueError('Fixed reference moved')
    for i,im in rec.images.items():
        im.frame.set_cam_from_world(im.camera_id,joint.images[i].cam_from_world())
    for i,c in rec.cameras.items():
        c.params=joint.cameras[i].params.copy()
    for pid,point in rec.points3D.items():
        point.xyz=joint.points3D[pid].xyz.copy()
    rec.update_point_3d_errors()
    return result


def closure_failures(cross):
    """Veto supported contradictions, never promote on sparse closure alone."""
    failures=[]
    for pair in cross:
        px=pair['pixels']
        if px and px['n']>=30 and (pair['invalid'] or px['median']>10 or px['p90']>25):
            failures.append(f"Reference disagreement {pair['left']} / {pair['right']}")
    return failures


def validate(routes, before, after, solver):
    reasons=[]
    if solver['termination']!='CONVERGENCE':
        reasons.append('Solver did not converge')
    for metric in ('median','p90'):
        if after[metric] > 1.05*before[metric]:
            reasons.append('Internal control regression '+metric)
    for label,d in routes.items():
        failures=ba.gate(d['before'],d['after'])+rigid_gate(d['after'])
        reasons.extend(label+' / '+s for s in sorted(set(failures)))
    return reasons


def trial(pc, src, fixed, routes, cameras, family, seed, held, refine, image_ties, omitted=None):
    rec=pc.Reconstruction(src)
    excluded={family[i] for group in routes.values() for _,i,j in group}
    guard_ids=controls(src,family,excluded,seed)
    guards=[obs(src,i) for i in guard_ids]
    excluded.update(family[i] for i in guard_ids)
    samples={}
    checks={}
    targets={}
    calibrations={}
    for label,group in routes.items():
        if held is None or (omitted in routes and label!=omitted):
            train,test,_=ba.split(group,seed)
        else:
            train,test=blocked(group,family,held)
        targets.update(train)
        calibrations.update({pid:cameras[label] for pid,_ in train})
        samples[label]=[(k,obs(src,i),obs(fixed,j,cameras[label])) for k,i,j in test]
        checks[label]=dict(train=train,test=test)
    if sum(bool(z['train']) for z in checks.values()) < 2:
        raise ValueError('Need two independent training routes')
    initial=ba.align(pc,rec,fixed,sorted(targets.items()))
    for pid,fam in family.items():
        if fam in excluded and pid not in targets:
            rec.delete_point3D(pid)
    if min(im.num_points3D for im in rec.images.values())<12:
        raise ValueError('Poorly constrained moving image')
    reference=ba.geometry(fixed)
    def measure(which):
        geo=ba.geometry(rec)
        for label,group in samples.items():
            checks[label][which]=score(rec,fixed,geo,reference,group)
        return internal(rec,geo,guards)
    before=measure('before')
    for pid,target in targets.items():
        rec.points3D[pid].xyz=fixed.points3D[target].xyz.copy()
    if image_ties:
        solver=image_solve(pc,rec,fixed,targets,refine,calibrations)
    else:
        solver=optimize(pc,rec,targets,refine)
        for pid,target in targets.items():
            if not np.array_equal(rec.points3D[pid].xyz,fixed.points3D[target].xyz):
                raise ValueError('Protected control moved')
    after=measure('after')
    reasons=validate(checks,before,after,solver)
    summary=dict(seed=seed,interval=held is not None,guard_ids=guard_ids,
                 before=before,after=after,initial=initial,solver=solver,
                 routes=checks,reasons=reasons)
    return rec,summary


def prepare(src,fixed,spec,roots):
    moving=spec['moving']
    stream=sha(roots[moving]/'input.json')
    families=[ba.families(r) for r in (src,fixed)]
    raw={}
    cameras={}
    for item in spec['links']:
        label=item['stream']
        key=f"{label}-{item['model']}"
        if key in raw:
            raise ValueError('Duplicate route')
        refs=orient(read(Path(item['file'])),stream,spec['model'],sha(roots[label]/'input.json'),
                    item['model'],label)
        partners={row['b'] for row in refs}
        ids={im.camera_id for im in fixed.images.values() if im.name in partners}
        if len(ids)!=1:
            raise ValueError('Bridge must identify one reference calibration')
        cid=ids.pop()
        if cid in cameras.values():
            raise ValueError('Repeat reference calibration')
        cameras[key]=cid
        pairs=ba.linked(src,fixed,refs)
        raw[key]=[row for row in pairs if len(obs(fixed,row[2],cid))>=3]
    if len(raw)<2:
        raise ValueError('Need multiple references')
    routes=partition(raw,families)
    return routes,cameras,families[0],closure(fixed,raw,cameras,families)


def verify_base(base, saved):
    if not saved.is_valid():
        raise ValueError('Invalid assembly')
    for i,im in base.images.items():
        new=saved.images[i]
        if (new.name!=im.name or new.camera_id!=im.camera_id or
                not np.allclose(im.cam_from_world().matrix(),new.cam_from_world().matrix(),atol=1e-10,rtol=0)
                or not np.array_equal(im.camera.params,new.camera.params)):
            raise ValueError('Existing pose or calibration changed')
    for i,p in base.points3D.items():
        if (not np.array_equal(p.xyz,saved.points3D[i].xyz) or
                obs(base,i)!=obs(saved,i)):
            raise ValueError('Existing rock or track changed')


def run(recipe,out,fixed_lens=False,image_ties=False,leave_routes=False):
    import pycolmap as pc
    spec=read(recipe)
    roots={k:Path(v) for k,v in spec['streams'].items()}
    if any(not re.fullmatch('[A-Za-z0-9_-]+',s) for s in roots):
        raise ValueError('Unsafe stream name')
    group=spec['group']
    master=Path(spec['assembly'])
    if type(group)!=int or group<1 or type(spec['model'])!=int or spec['model']<0:
        raise ValueError('Invalid group or model')
    origin=roots[spec['moving']]/'models'/str(spec['model'])
    base=master/f'group-{group}'/'model'
    if out.exists() or any(out.resolve().is_relative_to(p.resolve()) for p in [master,*roots.values()]):
        raise ValueError('Choose a separate fresh output')
    def inputs():
        return dict(recipe=sha(recipe),network=sha(master/'network.json'),
                    source=fingerprints(origin),base=fingerprints(base),
                    links=[sha(Path(u['file'])) for u in spec['links']],
                    streams={k:sha(v/'input.json') for k,v in roots.items()})
    hashes=inputs()
    if hashes['base']!=read(master/'network.json')['groups'][group-1]['hashes']:
        raise ValueError('Changed base model')
    src=pc.Reconstruction(origin)
    fixed=pc.Reconstruction(base)
    if not src.is_valid() or not fixed.is_valid() or len(src.cameras)!=1:
        raise ValueError('Invalid source or calibration')
    if {spec['moving']+'/'+im.name for im in src.images.values()} & {im.name for im in fixed.images.values()}:
        raise ValueError('Overlapping image names require a separate duplicate review')
    routes,cameras,family,cross=prepare(src,fixed,spec,roots)
    windows,held=spans(routes,src,family)
    counts={k:len(v) for k,v in routes.items()}
    print('Rocks',counts,'windows',windows,flush=True)
    results=[]
    out.mkdir(parents=True)
    write(out/'closure.json',cross)
    trials=[(23,None,None),(41,None,None),(23,held,'intervals')]
    if leave_routes:
        if len(routes)<3:
            raise ValueError('Need three or more routes for leave-one-out validation')
        for label,group in routes.items():
            trials.append((23,{family[i] for _,i,_ in group},label))
    for seed,block,omitted in trials:
        rec,summary=trial(pc,src,fixed,routes,cameras,family,seed,block,not fixed_lens,image_ties,omitted)
        summary['withheld']=omitted
        if not results:
            main=rec
        results.append(summary)
        write(out/f'trial-{len(results)}.json',summary)
        print(seed,block is not None,summary['reasons'],flush=True)
    conflicts=closure_failures(cross)
    ok=not conflicts and not any(d['reasons'] for d in results)
    report=dict(status='passed' if ok else 'hold',inputs=hashes,windows=windows,
                fixed_lens=fixed_lens,image_ties=image_ties,counts=counts,base_images=fixed.num_reg_images(),
                moving_images=src.num_reg_images(),closure=sha(out/'closure.json'),
                closure_failures=conflicts,leave_routes=leave_routes,
                trials=[sha(out/f'trial-{i+1}.json') for i in range(len(results))])
    if inputs()!=hashes:
        raise ValueError('Inputs changed')
    if ok:
        for im in main.images.values():
            im.name=spec['moving']+'/'+im.name
        merged=pc.Reconstruction(fixed)
        append_model(pc,merged,main)
        verify_base(fixed,merged)
        report['model']=save_group(merged,out/'joined','Multi-component adjustment')
        verify_base(fixed,pc.Reconstruction(out/'joined'/'model'))
    write(out/'report.json',report)
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('recipe',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--fixed-lens',action='store_true')
    p.add_argument('--leave-routes',action='store_true',help='Also withhold each reference in turn')
    p.add_argument('--image-ties',action='store_true',help='Use fixed-image rays instead of locked 3D ties')
    run(**vars(parse_paths(p,writes='',exports='out')))


if __name__=='__main__':
    main()
