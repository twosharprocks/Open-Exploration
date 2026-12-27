"""Test a recovered local window against two sides of a fixed network."""
import argparse
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from .__main__ import sha, write
from .camera_pose_check import similarity
from .sequence_candidates import features, read, stamp
from .sequence_network import fingerprints
from .sequence_recover import centre, errors, summary
from .storage import parse_paths


def transform(x,t):
    return np.exp(t[6])*Rotation.from_rotvec(t[:3]).apply(x)+t[3:6]


def fit(rows):
    """Recover a similarity from camera centres then refine on training pixels."""
    if len(rows)<5:
        raise ValueError('Need at least five independent camera positions')
    a=np.stack([centre(r['local']) for r in rows])
    b=np.stack([centre(r['placed']) for r in rows])
    rot,scale,shift=similarity(a,b)
    start=np.r_[Rotation.from_matrix(rot.T).as_rotvec(),shift,np.log(scale)]
    def residual(t):
        parts=[]
        for row in rows:
            mat=row['placed']
            x=transform(row['xyz'],t)@mat[:,:3].T+mat[:,3]
            visible=x[:,2]>0
            diff=np.full(x.shape[:1]+(2,),1.e6)
            if visible.any():
                diff[visible]=row['camera'].img_from_cam(x[visible])-row['uv'][visible]
            parts.append(diff.ravel())
        return np.concatenate(parts)
    result=least_squares(residual,start,loss='soft_l1',f_scale=5.,max_nfev=150)
    if not result.success or np.max(np.abs(result.fun))>=1.e6:
        raise ValueError('Similarity refinement failed')
    return result.x


def measure(rows,t,exclude):
    values=[]
    families=set()
    per={}
    for row in rows:
        mask=np.array([k not in exclude for k in row['families']],dtype=bool)
        if not mask.any():
            continue
        families.update(row['families'][mask])
        err=errors(row['placed'],transform(row['xyz'][mask],t),row['uv'][mask],row['camera'])
        per[row['name']]=summary(err)
        values.extend(err)
    if not values:
        return dict(passed=False,reason='No unused controls')
    px=summary(values)
    adequate=[v for v in per.values() if v['n']>=10]
    ok=(len(families)>=30 and px['median']<=10 and px['p90']<=25 and len(adequate)==len(rows)
        and all(v['median']<=10 and v['p90']<=25 for v in adequate))
    return dict(passed=ok,px=px,images=per,held_families=len(families))


def split_rows(rows,train):
    subset=[]
    for row in rows:
        mask=np.array([f in train for f in row['families']],dtype=bool)
        if mask.sum()>=10:
            subset.append(dict(row,**{k:row[k][mask] for k in ('xyz','uv','families')}))
    return subset


def audit(sides):
    records={}
    for rows in sides.values():
        if len({r['name'] for r in rows})<5:
            raise ValueError('Need at least five views per side')
    for name,training in [('left',['left']),('right',['right']),('joint',list(sides))]:
        rows=[row for s in training for row in sides[s]]
        ids=sorted({int(f) for r in rows for f in r['families']})
        train=set(ids)-set(ids[::4])
        t=fit(split_rows(rows,train))
        records[name]=dict(transform=t.tolist(),scale=float(np.exp(t[6])),train_families=len(train),
                           checks={k:measure(v,t,train) for k,v in sides.items()})
    return records


def compare_centres(tests,photos):
    """Quantify sensitivity to the anchor choice without assigning a metric scale."""
    l,r=(np.array(tests[k]['transform']) for k in ('left','right'))
    rot=Rotation.from_rotvec(l[:3]).inv()*Rotation.from_rotvec(r[:3])
    scale=(np.exp(l[6])+np.exp(r[6]))/2
    gaps={}
    for name,row in photos.items():
        if row.get('reasons') or not row.get('range_units',0)>0:
            continue
        x=np.array(row['centre'])
        gap=float(np.linalg.norm(transform(x,l)-transform(x,r)))
        gaps[name]=dict(gap_units=gap,range_fraction=float(gap/(scale*row['range_units'])))
    return dict(rotation_deg=float(np.degrees(rot.magnitude())),photos=gaps)


def run(query,reference,poses,group,out,left,right,prefix):
    import pycolmap as pc
    if out.exists() or any(out.resolve().is_relative_to(p.resolve()) for p in (query,reference,poses,group)):
        raise ValueError('Provide a separate new output')
    info=read(poses/'poses.json')
    src=reference/'models'/str(info['model'])
    def state():
        return dict(query=stamp(query),reference=stamp(reference),model=fingerprints(src))
    h=sha(poses/'poses.json')
    keys=fingerprints(group)
    if state()!=info['inputs']:
        raise ValueError('Recovery source changed')
    ref=pc.Reconstruction(src)
    fixed=pc.Reconstruction(group)
    bank={i.name:i for i in fixed.images.values() if i.has_pose}
    names=list(info['photos'])
    a,b,c,d=[names.index(n) for n in (*left,*right)]
    if not a<b<c<d:
        raise ValueError('Need two disjoint ordered windows')
    sides={}
    for key,selected in [('left',names[a:b+1]),('right',names[c:d+1])]:
        rows=[]
        for name,_,xy,_ in features(query,selected):
            data=info['photos'][name]
            if data['reasons'] or prefix+name not in bank:
                raise ValueError('Choose validated overlapping camera views')
            im=bank[prefix+name]
            if [im.camera.width,im.camera.height]!=info['size']:
                raise ValueError('Incompatible image dimensions')
            obs=[(i,k,f) for i,k,f,_,ok in data['tracks'] if ok]
            rows.append(dict(name=name,local=np.array(data['matrix']),placed=im.cam_from_world().matrix(),
                             camera=im.camera,xyz=np.array([ref.points3D[k].xyz for _,k,_ in obs]),
                             uv=xy[[i for i,_,_ in obs]],families=np.array([f for _,_,f in obs])))
        sides[key]=rows
    tests=audit(sides)
    sensitivity=compare_centres(tests,{n:info['photos'][n] for n in names[b+1:c]})
    passed=all(v['passed'] for test in tests.values() for v in test['checks'].values())
    if state()!=info['inputs'] or fingerprints(group)!=keys or sha(poses/'poses.json')!=h:
        raise ValueError('Inputs changed')
    out.mkdir(parents=True)
    write(out/'transfer.json',dict(status='review' if passed else 'hold',tests=tests,
          left=left,right=right,poses=h,group=keys,prefix=prefix,units='arbitrary',sensitivity=sensitivity))
    for k,test in tests.items():
        print(k,round(test['scale'],5),[(name,r.get('px'),r['passed']) for name,r in test['checks'].items()])
    return tests


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('query','reference','poses','group','out'):
        parser.add_argument(arg,type=Path)
    for arg in ('left','right'):
        parser.add_argument('--'+arg,nargs=2,required=True)
    parser.add_argument('--prefix',default='')
    run(**vars(parse_paths(parser,writes='',exports='out')))
